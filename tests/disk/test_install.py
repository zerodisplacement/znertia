from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from installer.disk.devices import DiskInfo
from installer.disk.executor import DiskInstallError, Executor, Progress
from installer.disk.install import _bind_efi_vars, run_disk_install
from installer.disk.plan import InstallPlan, confirmation_phrase
from installer.lib.runner import CommandResult


def add_partition(
    root: Path,
    disk_name: str,
    number: int,
    size_bytes: int,
    *,
    majmin: str,
    read_only: bool = False,
    start_bytes: int = 0,
) -> None:
    base = root / "sys" / "block" / disk_name
    part = base / f"{disk_name}p{number}" if disk_name[-1:].isdigit() else base / f"{disk_name}{number}"
    part.mkdir(parents=True, exist_ok=True)
    (part / "partition").write_text(f"{number}\n", encoding="utf-8")
    (part / "size").write_text(f"{size_bytes // 512}\n", encoding="utf-8")
    (part / "start").write_text(f"{start_bytes // 512}\n", encoding="utf-8")
    (part / "dev").write_text(majmin + "\n", encoding="utf-8")
    (part / "ro").write_text("1\n" if read_only else "0\n", encoding="utf-8")


def make_disk_tree(root: Path, *, gib: int = 20, mounted: bool = False) -> Path:
    sys_block = root / "sys" / "block"
    block = sys_block / "sda"
    (block / "device").mkdir(parents=True, exist_ok=True)
    (block / "queue").mkdir(parents=True, exist_ok=True)
    (block / "device" / "model").write_text("Example SSD\n", encoding="utf-8")
    (block / "device" / "vendor").write_text("ACME\n", encoding="utf-8")
    sectors = gib * 1024 * 1024 * 1024 // 512
    (block / "size").write_text(f"{sectors}\n", encoding="utf-8")
    (block / "queue" / "logical_block_size").write_text("512\n", encoding="utf-8")
    (block / "removable").write_text("0\n", encoding="utf-8")
    (block / "ro").write_text("0\n", encoding="utf-8")
    (block / "dev").write_text("8:0\n", encoding="utf-8")
    (root / "proc" / "self").mkdir(parents=True, exist_ok=True)
    (root / "proc" / "self" / "mountinfo").write_text("", encoding="utf-8")
    (root / "proc" / "swaps").write_text("Filename Type Size Used Priority\n", encoding="utf-8")
    if mounted:
        (root / "proc" / "self" / "mountinfo").write_text(
            "100 1 8:0 / /mnt/target rw - ext4 /dev/sda rw\n", encoding="utf-8"
        )
    return sys_block


REPO_ROOT = Path(__file__).resolve().parents[2]


def make_assets(root: Path) -> tuple[Path, Path]:
    source = root / "source"
    staged = source / "usr" / "share" / "znertia"
    for relative in (
        "installer/disk/target_setup.py",
        "installer/disk/target_system.py",
        "bootstrap/upstream.toml",
        "deploy/manifest.toml",
    ):
        path = staged / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture\n", encoding="utf-8")
    # Real update-support assets: the declarative system manifest and every
    # file it references.
    import shutil

    (staged / "deploy").mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        REPO_ROOT / "deploy" / "system-manifest.toml",
        staged / "deploy" / "system-manifest.toml",
    )
    shutil.copytree(REPO_ROOT / "deploy" / "keys", staged / "deploy" / "keys")
    shutil.copytree(REPO_ROOT / "system", staged / "system")
    shutil.copytree(REPO_ROOT / "migrations", staged / "migrations")
    helper_src = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-update-helper"
    helper_dst = staged / "src" / "system-control" / "bin" / "znertia-update-helper"
    helper_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(helper_src, helper_dst)
    payload = root / "payload"
    (payload / "repo").mkdir(parents=True)
    (payload / "repo" / "Packages").write_text("Package: test\n", encoding="utf-8")
    (payload / "repo" / "Release").write_text("Suite: trixie\n", encoding="utf-8")
    (payload / "runtime").mkdir()
    return source, payload


class RecordingRunner:
    def __init__(self, handler=None) -> None:
        self.commands: list[tuple[tuple[str, ...], str | None]] = []
        self.handler = handler

    def run(self, argv, *, timeout=None, check=False, env_extra=None, input_text=None):
        command = tuple(str(item) for item in argv)
        self.commands.append((command, input_text))
        if self.handler is not None:
            result = self.handler(command, input_text)
            if result is not None:
                return result
        if command[0] == "blkid":
            uuid = "ROOT-UUID" if command[-1].endswith("3") else "ESP-UUID"
            return CommandResult(argv=command, returncode=0, stdout=uuid + "\n", stderr="")
        return CommandResult(argv=command, returncode=0, stdout="", stderr="")


class DiskInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.sys_block = make_disk_tree(self.root)
        self.source, self.payload = make_assets(self.root)
        self.target = self.root / "target"
        self.target.mkdir()
        self.disk = DiskInfo(
            name="sda",
            path="/dev/sda",
            model="Example SSD",
            vendor="ACME",
            size_bytes=20 * 1024 ** 3,
            removable=False,
            read_only=False,
        )
        self.plan = InstallPlan(
            disk_name=self.disk.name,
            disk_path=self.disk.path,
            disk_model=self.disk.model,
            disk_size_bytes=self.disk.size_bytes,
            confirmation=confirmation_phrase(self.disk),
            username="alice",
            full_name="Alice Example",
            hostname="znertia-test",
            password="secret-pass-1",
            root_password="root-secret-pass-1",
        )

    def call(self, runner: RecordingRunner, progress: Progress | None = None, plan=None, **overrides):
        kwargs = dict(
            executor=Executor(runner),  # type: ignore[arg-type]
            progress=progress or Progress(),
            target_root=self.target,
            source_root=self.source,
            payload_host=self.payload,
            sys_block_root=self.sys_block,
            dev_root=Path("/dev"),
            mountinfo_path=self.root / "proc" / "self" / "mountinfo",
            swaps_path=self.root / "proc" / "swaps",
            require_root=False,
            check_host_assets=True,
            verify_bootloader_files=False,
        )
        kwargs.update(overrides)
        return run_disk_install(plan or self.plan, **kwargs)

    def test_full_install_sequence_and_secret_handling(self) -> None:
        runner = RecordingRunner()
        progress = Progress()
        result = self.call(runner, progress)
        self.assertEqual(result.name, "sda")
        commands = [command for command, _ in runner.commands]
        flat = [" ".join(command) for command in commands]
        self.assertEqual(commands[0][0], "wipefs")
        self.assertIn("/dev/sda", commands[0])
        self.assertTrue(any("sgdisk" in command and "--new=3:0:0" in " ".join(command) for command in commands))
        self.assertIn(("mkfs.vfat", "-F", "32", "-n", "ZNERTIA_ESP", "/dev/sda2"), commands)
        self.assertIn(("mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", "/dev/sda3"), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvolid=5", "/dev/sda3", str(self.target)), commands)
        self.assertIn(("btrfs", "subvolume", "create", str(self.target / "@")), commands)
        self.assertIn(("btrfs", "subvolume", "create", str(self.target / "@home")), commands)
        self.assertIn(("btrfs", "subvolume", "create", str(self.target / "@snapshots")), commands)
        self.assertIn(("umount", str(self.target)), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvol=@,compress=zstd:3,noatime", "/dev/sda3", str(self.target)), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvol=@home,compress=zstd:3,noatime", "/dev/sda3", str(self.target / "home")), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvol=@snapshots,compress=zstd:3,noatime", "/dev/sda3", str(self.target / ".snapshots")), commands)
        self.assertIn(("mount", "-t", "vfat", "/dev/sda2", str(self.target / "boot" / "efi")), commands)
        self.assertTrue(any(command[0] == "rsync" and command[-1] == str(self.target) + "/" for command in commands))
        self.assertTrue(any(command[:3] == ("chroot", str(self.target), "groupadd") for command in commands))
        self.assertTrue(any(command[:3] == ("chroot", str(self.target), "useradd") for command in commands))
        self.assertTrue(any("--userspec=1000:1000" in command for command in commands))
        self.assertTrue(any("target_setup.py" in " ".join(command) for command in commands))
        target_setup_cmd = next(command for command in commands if "target_setup.py" in " ".join(command))
        self.assertIn("--channel", target_setup_cmd)
        self.assertEqual(target_setup_cmd[target_setup_cmd.index("--channel") + 1], "main")
        self.assertTrue(any("target_system.py" in " ".join(command) for command in commands))
        self.assertTrue(any("grub-install" in command and "--target=x86_64-efi" in command for command in commands))
        self.assertTrue(any("--removable" in command for command in commands))
        self.assertTrue(any("grub-mkconfig" in command for command in commands))
        self.assertTrue(any("update-initramfs" in command for command in commands))
        # No shell strings anywhere.
        self.assertFalse(any(command[0] in {"sh", "bash"} for command in commands))
        # Both passwords only appear through stdin for chpasswd, never argv/log.
        chpasswd = [(cmd, stdin) for cmd, stdin in runner.commands if "chpasswd" in cmd]
        self.assertEqual(len(chpasswd), 2)
        self.assertEqual(chpasswd[0][1], "alice:secret-pass-1\n")
        self.assertEqual(chpasswd[1][1], "root:root-secret-pass-1\n")
        self.assertFalse(any("secret-pass-1" in " ".join(cmd) for cmd in commands))
        self.assertFalse(any("root-secret-pass-1" in " ".join(cmd) for cmd in commands))
        self.assertFalse(any("passwd" in command and "-l" in command for command in commands))
        self.assertNotIn("secret-pass-1", "\n".join(progress.steps))
        self.assertNotIn("root-secret-pass-1", "\n".join(progress.steps))
        # Service cleanup/unmount order: bind mounts removed in reverse.
        umounts = [command[-1] for command in commands if command[0] == "umount"]
        self.assertIn(str(self.target), umounts)
        self.assertIn(str(self.target / "boot" / "efi"), umounts)
        self.assertIn(str(self.target / "run" / "znertia-payload"), umounts)
        self.assertLess(
            umounts.index(str(self.target / "run" / "znertia-payload")),
            len(umounts) - 1 - umounts[::-1].index(str(self.target)),
        )
        # Progress lifecycle.
        for step in ("partition", "format", "mount", "copy", "configure", "deploy", "bootloader", "finish"):
            self.assertIn(step, progress.steps)
        # Target configuration files written.
        self.assertIn("UUID=ROOT-UUID / btrfs subvol=@,", (self.target / "etc/fstab").read_text())
        self.assertIn("UUID=ESP-UUID /boot/efi vfat", (self.target / "etc/fstab").read_text())
        self.assertIn("nameserver 1.1.1.1", (self.target / "etc/resolv.conf").read_text())
        zram = (self.target / "etc/systemd/zram-generator.conf.d/10-znertia.conf").read_text()
        self.assertIn("zram-size = ram * 2", zram)
        self.assertIn("compression-algorithm = zstd", zram)
        self.assertNotIn("swap", (self.target / "etc/fstab").read_text())
        self.assertFalse(any(command[0] == "mkswap" for command in commands))
        self.assertTrue((self.target / "etc/systemd/system/default.target").is_symlink())
        # Privileged update support installed into the target with seeded baseline.
        helper_file = self.target / "usr/libexec/znertia-update-helper"
        self.assertTrue(helper_file.is_file())
        self.assertFalse(helper_file.is_symlink())
        self.assertEqual(
            helper_file.read_bytes(),
            (
                REPO_ROOT
                / "src"
                / "system-control"
                / "bin"
                / "znertia-update-helper"
            ).read_bytes(),
        )
        self.assertEqual(helper_file.stat().st_mode & 0o777, 0o755)
        self.assertTrue(
            (self.target / "usr/share/polkit-1/actions/org.znertia.update.policy").is_file()
        )
        self.assertTrue(
            (self.target / "etc/systemd/system/znertia-rollback-verify.service").is_file()
        )
        self.assertTrue(
            (self.target / "etc/systemd/system/znertia-rollback-verify.timer").is_file()
        )
        import json

        system_state = json.loads(
            (self.target / "var/lib/znertia/system-state.json").read_text(encoding="utf-8")
        )
        self.assertIn(
            "/usr/libexec/znertia-update-helper", system_state["files"]
        )
        self.assertIn("/etc/znertia/update-policy.conf", system_state["files"])
        self.assertNotIn(
            self.plan.password,
            repr(self.plan),
        )
        del flat


    def test_build_channel_marker_is_passed_to_target_and_install_metadata(self) -> None:
        staged = self.source / "usr" / "share" / "znertia"
        (staged / ".znertia-channel").write_text("develop\n", encoding="utf-8")
        runner = RecordingRunner()
        self.call(runner)
        commands = [command for command, _ in runner.commands]
        target_setup_cmd = next(command for command in commands if "target_setup.py" in " ".join(command))
        self.assertEqual(target_setup_cmd[target_setup_cmd.index("--channel") + 1], "develop")
        import json

        metadata = json.loads(
            (self.target / "var/lib/znertia/install.json").read_text(encoding="utf-8")
        )
        self.assertEqual(metadata["channel"], "develop")

    def test_confirmation_mismatch_fails_before_any_command(self) -> None:
        runner = RecordingRunner()
        bad = InstallPlan(
            disk_name=self.plan.disk_name,
            disk_path=self.plan.disk_path,
            disk_model=self.plan.disk_model,
            disk_size_bytes=self.plan.disk_size_bytes,
            confirmation="ERASE /dev/sdb",
            username=self.plan.username,
            full_name=self.plan.full_name,
            hostname=self.plan.hostname,
            password=self.plan.password,
            root_password=self.plan.root_password,
        )
        with self.assertRaises(DiskInstallError) as raised:
            run_disk_install(
                bad,
                executor=Executor(runner),  # type: ignore[arg-type]
                progress=Progress(),
                target_root=self.target,
                source_root=self.source,
                payload_host=self.payload,
                sys_block_root=self.sys_block,
                dev_root=Path("/dev"),
                mountinfo_path=self.root / "proc" / "self" / "mountinfo",
                swaps_path=self.root / "proc" / "swaps",
                require_root=False,
                check_host_assets=False,
                verify_bootloader_files=False,
            )
        self.assertIn("ERASE /dev/sda", str(raised.exception))
        self.assertEqual(runner.commands, [])

    def test_mounted_disk_fails_before_command(self) -> None:
        mounted_root = self.root / "mounted"
        mounted_root.mkdir()
        sys_block = make_disk_tree(mounted_root, mounted=True)
        runner = RecordingRunner()
        with self.assertRaises(DiskInstallError):
            self.call(
                runner,
                sys_block_root=sys_block,
                mountinfo_path=mounted_root / "proc" / "self" / "mountinfo",
                swaps_path=mounted_root / "proc" / "swaps",
            )
        self.assertEqual(runner.commands, [])

    def test_missing_assets_fail_before_command(self) -> None:
        runner = RecordingRunner()
        with self.assertRaises(DiskInstallError) as raised:
            self.call(runner, payload_host=self.root / "missing-payload")
        self.assertIn("missing", str(raised.exception).lower())
        self.assertEqual(runner.commands, [])

    def test_failure_after_mount_cleans_up_mounts_and_reports_failure(self) -> None:
        def fail_rsync(command, stdin):
            if command[0] == "rsync":
                return CommandResult(
                    argv=command, returncode=1, stdout="", stderr="simulated copy failure"
                )
            return None

        runner = RecordingRunner(fail_rsync)
        progress = Progress()
        with self.assertRaises(DiskInstallError) as raised:
            self.call(runner, progress)
        self.assertIn("copy live filesystem", str(raised.exception))
        commands = [command for command, _ in runner.commands]
        umounts = [command[-1] for command in commands if command[0] == "umount"]
        self.assertIn(str(self.target / "boot" / "efi"), umounts)
        self.assertIn(str(self.target), umounts)
        # Progress sink emits a failed result line (capture emitted lines separately).
        emitted: list[str] = []
        progress2 = Progress(emit=emitted.append)
        runner2 = RecordingRunner(fail_rsync)
        with self.assertRaises(DiskInstallError):
            self.call(runner2, progress2)
        self.assertTrue(any(line.startswith("RESULT|failed") for line in emitted))

    def test_bootloader_verification_failure_raises(self) -> None:
        runner = RecordingRunner()
        with self.assertRaises(DiskInstallError) as raised:
            self.call(runner, verify_bootloader_files=True)
        self.assertIn("no EFI bootloader", str(raised.exception))
        commands = [command for command, _ in runner.commands]
        self.assertIn(str(self.target), [command[-1] for command in commands if command[0] == "umount"])

    def test_efivarfs_is_bind_mounted_into_chroot_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "host-efivars"
            source.mkdir()
            target = root / "target"
            target_efi_vars = target / "sys" / "firmware" / "efi" / "efivars"
            target_efi_vars.mkdir(parents=True)
            runner = RecordingRunner()
            mounted: list[str] = []
            _bind_efi_vars(
                Executor(runner),  # type: ignore[arg-type]
                target,
                mounted,
                efi_vars_host=source,
            )
            self.assertIn(
                ("mount", "--bind", str(source), str(target_efi_vars)),
                [command for command, _ in runner.commands],
            )
            self.assertEqual(mounted, [str(target_efi_vars)])
            # Without host efivars (legacy BIOS boot) nothing is mounted.
            runner2 = RecordingRunner()
            mounted2: list[str] = []
            _bind_efi_vars(
                Executor(runner2),  # type: ignore[arg-type]
                target,
                mounted2,
                efi_vars_host=root / "missing",
            )
            self.assertEqual(runner2.commands, [])
            self.assertEqual(mounted2, [])

    def _prepare_partition_sysfs(self) -> None:
        add_partition(self.root, "sda", 1, 512 * 1024 ** 2, majmin="8:1")
        add_partition(self.root, "sda", 3, 18 * 1024 ** 3, majmin="8:3")

    def _partition_plan(self):
        return InstallPlan(
            disk_name=self.plan.disk_name,
            disk_path=self.plan.disk_path,
            disk_model=self.plan.disk_model,
            disk_size_bytes=self.plan.disk_size_bytes,
            confirmation="ERASE /dev/sda3",
            username=self.plan.username,
            full_name=self.plan.full_name,
            hostname=self.plan.hostname,
            password=self.plan.password,
            root_password=self.plan.root_password,
            target_kind="partition",
            partition_name="sda3",
            partition_path="/dev/sda3",
            partition_size_bytes=18 * 1024 ** 3,
            partition_fstype="ext4",
            esp_name="sda1",
            esp_path="/dev/sda1",
            esp_size_bytes=512 * 1024 ** 2,
        )

    def _partition_probe(self) -> dict[str, tuple[str, str]]:
        return {
            "sda1": ("vfat", "c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
            "sda3": ("ext4", "0fc63daf-8483-4772-8e79-3d69d8477de4"),
        }

    def test_partition_install_formats_only_selected_partition_and_keeps_esp(self) -> None:
        self._prepare_partition_sysfs()
        runner = RecordingRunner()
        progress = Progress()
        plan = self._partition_plan()
        result = self.call(
            runner,
            progress,
            plan=plan,
            uefi=True,
            partition_probe=self._partition_probe,
        )
        self.assertEqual(result.name, "sda")
        commands = [command for command, _ in runner.commands]
        flat = [" ".join(command) for command in commands]
        self.assertFalse(any(command[0] == "sgdisk" for command in commands))
        self.assertFalse(any(command[0] == "wipefs" for command in commands))
        self.assertNotIn("mkfs.vfat", [command[0] for command in commands])
        self.assertIn(("mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", "/dev/sda3"), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvolid=5", "/dev/sda3", str(self.target)), commands)
        self.assertIn(("mount", "-t", "btrfs", "-o", "subvol=@,compress=zstd:3,noatime", "/dev/sda3", str(self.target)), commands)
        self.assertIn(("mount", "-t", "vfat", "/dev/sda1", str(self.target / "boot" / "efi")), commands)
        self.assertTrue(any("grub-install" in command and "--target=x86_64-efi" in command for command in commands))
        self.assertFalse(any("--removable" in command for command in commands))
        self.assertFalse(any("--target=i386-pc" in command for command in commands))
        self.assertFalse(any("/dev/sda1" in command and command[0] == "mkfs.vfat" for command in commands))
        self.assertIn("UUID=ROOT-UUID / btrfs subvol=@,", (self.target / "etc/fstab").read_text())
        self.assertIn("UUID=ESP-UUID /boot/efi vfat", (self.target / "etc/fstab").read_text())
        self.assertIn("partition", [step for step in progress.steps])
        helper_installed = self.target / "usr/libexec/znertia-update-helper"
        self.assertTrue(helper_installed.is_file())
        self.assertFalse(helper_installed.is_symlink())
        self.assertTrue((self.target / "usr/local/bin/gtkgreet-znertia").is_file())
        self.assertEqual(
            oct((self.target / "usr/local/bin/gtkgreet-znertia").stat().st_mode & 0o777),
            "0o755",
        )
        del flat

    def test_partition_install_formats_new_esp_when_requested(self) -> None:
        import dataclasses

        self._prepare_partition_sysfs()
        runner = RecordingRunner()
        emitted: list[str] = []
        progress = Progress(emit=emitted.append)
        plan = dataclasses.replace(self._partition_plan(), format_esp=True)
        result = self.call(
            runner,
            progress,
            plan=plan,
            uefi=True,
            partition_probe=self._partition_probe,
        )
        self.assertEqual(result.name, "sda")
        commands = [command for command, _ in runner.commands]
        self.assertIn(
            ("mkfs.vfat", "-F", "32", "-n", "ZNERTIA_ESP", "/dev/sda1"), commands
        )
        self.assertIn(
            ("mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", "/dev/sda3"), commands
        )
        self.assertTrue(
            any(
                line.startswith("STEP|format|")
                and "new EFI system partition" in line
                for line in emitted
            )
        )

    def test_partition_plan_requires_uefi_and_rejects_mounted_partition(self) -> None:
        self._prepare_partition_sysfs()
        plan = self._partition_plan()
        runner = RecordingRunner()
        with self.assertRaises(DiskInstallError) as raised:
            self.call(
                runner,
                plan=plan,
                uefi=False,
                partition_probe=self._partition_probe,
            )
        self.assertIn("UEFI", str(raised.exception))
        self.assertEqual(runner.commands, [])
        (self.root / "proc" / "self" / "mountinfo").write_text(
            "100 1 8:3 / /mnt/data rw - ext4 /dev/sda3 rw\n", encoding="utf-8"
        )
        runner2 = RecordingRunner()
        with self.assertRaises(DiskInstallError) as raised:
            self.call(
                runner2,
                plan=plan,
                uefi=True,
                partition_probe=self._partition_probe,
            )
        self.assertIn("mounted", str(raised.exception))
        self.assertEqual(runner2.commands, [])

    def test_grub_nvram_failure_falls_back(self) -> None:
        def fail_nvram(command, stdin):
            if (
                "grub-install" in command
                and "--bootloader-id=ZNERTIA" in command
                and "--no-nvram" not in command
            ):
                return CommandResult(
                    argv=command, returncode=1, stdout="", stderr="efivars unavailable"
                )
            return None

        runner = RecordingRunner(fail_nvram)
        emitted: list[str] = []
        self.call(runner, Progress(emit=emitted.append))
        commands = [" ".join(command) for command, _ in runner.commands]
        self.assertTrue(any("--no-nvram" in command and "grub-install" in command for command in commands))
        self.assertTrue(any(line.startswith("WARN|") for line in emitted))

    def test_ext4_install_has_no_btrfs_and_records_filesystem(self) -> None:
        import dataclasses
        import json as _json

        runner = RecordingRunner()
        plan = dataclasses.replace(self.plan, root_filesystem="ext4")
        self.call(runner, plan=plan)
        commands = [command for command, _ in runner.commands]
        self.assertIn(("mkfs.ext4", "-L", "ZNERTIA_ROOT", "-F", "/dev/sda3"), commands)
        self.assertFalse(any(command[0] == "mkfs.btrfs" for command in commands))
        self.assertFalse(any("subvolume" in command for command in commands))
        self.assertIn(("mount", "-t", "ext4", "/dev/sda3", str(self.target)), commands)
        fstab = (self.target / "etc/fstab").read_text()
        self.assertIn("/ ext4", fstab)
        self.assertNotIn("subvol=", fstab)
        metadata = _json.loads(
            (self.target / "var/lib/znertia/install.json").read_text()
        )
        self.assertEqual(metadata["filesystem"], "ext4")
        self.assertEqual(metadata["root_subvolume"], "")

    def test_luks_install_keeps_passphrase_off_argv(self) -> None:
        import dataclasses

        runner = RecordingRunner()
        plan = dataclasses.replace(
            self.plan,
            encryption="luks",
            luks_passphrase="disk-secret-9",
        )
        self.call(runner, plan=plan)
        commands = [command for command, _ in runner.commands]
        self.assertTrue(
            any(command[:2] == ("cryptsetup", "luksFormat") for command in commands)
        )
        self.assertTrue(
            any(command[:2] == ("cryptsetup", "open") for command in commands)
        )
        for command, _stdin in runner.commands:
            self.assertNotIn("disk-secret-9", command)
        luks_inputs = [
            stdin
            for command, stdin in runner.commands
            if command[:2] in {("cryptsetup", "luksFormat"), ("cryptsetup", "open")}
        ]
        self.assertTrue(all(stdin and "disk-secret-9" in stdin for stdin in luks_inputs))
        crypttab = (self.target / "etc/crypttab").read_text()
        self.assertIn("znertia_root UUID=", crypttab)
        grub = (self.target / "etc/default/grub").read_text()
        self.assertIn("GRUB_ENABLE_CRYPTODISK=y", grub)
        self.assertTrue(
            any("GRUB_ENABLE_CRYPTODISK=y" in command for command in commands)
        )
        self.assertIn(("mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", "/dev/mapper/znertia_root"), commands)
        self.assertIn(("cryptsetup", "close", "znertia_root"), commands)

    def test_extra_user_created_and_deployed(self) -> None:
        import dataclasses

        from installer.disk.plan import ExtraUser

        runner = RecordingRunner()
        plan = dataclasses.replace(
            self.plan,
            extra_users=(ExtraUser("bob", "Bob Example", "bob-secret-1"),),
        )
        self.call(runner, plan=plan)
        flat = [" ".join(command) for command, _ in runner.commands]
        self.assertTrue(any("useradd" in c and c.endswith("bob") for c in flat))
        self.assertTrue(
            any(stdin and stdin.startswith("bob:") for _c, stdin in runner.commands)
        )
        self.assertTrue(any("/home/bob" in c for c in flat))
        setups = [
            command
            for command, _ in runner.commands
            if "target_setup.py" in " ".join(command)
        ]
        self.assertEqual(len(setups), 2)
        for command in setups:
            self.assertIn("--channel", command)
            self.assertEqual(command[command.index("--channel") + 1], "main")

    def test_resize_install_shrinks_source_and_uses_new_partition(self) -> None:
        make_disk_tree(self.root, gib=64)
        self._prepare_partition_sysfs_resize()
        runner = RecordingRunner()
        plan = self._resize_plan()
        result = self.call(
            runner,
            plan=plan,
            uefi=True,
            partition_probe=self._partition_probe,
        )
        self.assertEqual(result.name, "sda")
        commands = [command for command, _ in runner.commands]
        self.assertIn(("e2fsck", "-f", "-y", "/dev/sda3"), commands)
        self.assertIn(("resize2fs", "/dev/sda3", "24575M"), commands)
        keep_end = 2048 * 1024**2 + 24 * 1024**3
        self.assertTrue(
            any(
                command[:3] == ("parted", "-s", "/dev/sda")
                and "resizepart" in command
                and command[-1] == f"{keep_end}B"
                for command in commands
            )
        )
        self.assertTrue(
            any(
                command[0] == "sgdisk"
                and f"--new=4:{keep_end // 512}:+50331648s" in command
                for command in commands
            )
        )
        self.assertIn(("mkfs.btrfs", "-f", "-L", "ZNERTIA_ROOT", "/dev/sda4"), commands)
        self.assertFalse(any(command[0] == "wipefs" for command in commands))
        self.assertFalse(any(command[0] == "mkswap" for command in commands))

    def _prepare_partition_sysfs_resize(self) -> None:
        add_partition(
            self.root,
            "sda",
            1,
            512 * 1024**2,
            majmin="8:1",
            start_bytes=1024**2,
        )
        add_partition(
            self.root,
            "sda",
            3,
            48 * 1024**3,
            majmin="8:3",
            start_bytes=2048 * 1024**2,
        )

    def _resize_plan(self):
        return InstallPlan(
            disk_name="sda",
            disk_path="/dev/sda",
            disk_model="Example SSD",
            disk_size_bytes=64 * 1024**3,
            confirmation="ERASE /dev/sda4",
            username=self.plan.username,
            full_name=self.plan.full_name,
            hostname=self.plan.hostname,
            password=self.plan.password,
            root_password=self.plan.root_password,
            target_kind="resize",
            partition_name="sda3",
            partition_path="/dev/sda3",
            partition_size_bytes=48 * 1024**3,
            partition_start_bytes=2048 * 1024**2,
            partition_fstype="ext4",
            esp_name="sda1",
            esp_path="/dev/sda1",
            esp_size_bytes=512 * 1024**2,
            resize_new_partition_name="sda4",
            resize_new_partition_path="/dev/sda4",
            resize_new_partition_size_bytes=24 * 1024**3,
        )


if __name__ == "__main__":
    unittest.main()
