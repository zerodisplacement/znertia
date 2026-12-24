from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import types
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
ISO_ROOT = REPO_ROOT / "iso"
LIVE_ROOT = ISO_ROOT / "live"
INCLUDES = LIVE_ROOT / "config" / "includes.chroot"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def shell_syntax(testcase: unittest.TestCase, path: Path) -> None:
    shell = shutil.which("sh")
    if shell is None:
        testcase.skipTest("sh is unavailable")
    result = subprocess.run(
        [shell, "-n", str(path)],
        text=True,
        capture_output=True,
        check=False,
    )
    testcase.assertEqual(result.returncode, 0, f"{path}: {result.stderr}")


class IsoManifestAndConfigTests(unittest.TestCase):
    def test_manifest_declares_disk_install_capabilities(self) -> None:
        with (ISO_ROOT / "manifest.toml").open("rb") as handle:
            manifest = tomllib.load(handle)
        self.assertEqual(manifest["distribution"], "trixie")
        self.assertEqual(manifest["architecture"], "amd64")
        self.assertEqual(manifest["desktop"], "hyprland")
        caps = manifest["capabilities"]
        self.assertTrue(caps["live_boot_uefi"])
        self.assertTrue(caps["live_boot_bios"])
        self.assertTrue(caps["live_usb_boot"])
        self.assertEqual(manifest["boot_mode"], "hybrid")
        self.assertTrue(caps["offline_apt_payload"])
        self.assertTrue(caps["offline_runtime_payload"])
        self.assertTrue(caps["existing_installer_offline_mode"])
        self.assertTrue(caps["kiosk_installer_ui"])
        self.assertTrue(caps["disk_partitioning"])
        self.assertTrue(caps["partition_install"])
        self.assertTrue(caps["target_disk_install"])
        self.assertTrue(caps["bootloader_installation"])
        self.assertTrue(caps["user_account_creation"])
        self.assertTrue(caps["offline_base_install"])
        self.assertFalse(caps["secure_boot_signing"])
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertNotIn("resize_install", caps)
        for capability in (
            "multiple_root_filesystems",
            "luks_root_encryption",
            "raid1_root",
            "zram_swap",
            "additional_users",
            "optional_live_networking",
        ):
            self.assertTrue(caps[capability], capability)
        self.assertNotIn("swap_partition", caps)
        filesystems = manifest["filesystems"]["choices"]
        self.assertEqual(filesystems, ["btrfs", "ext4", "ext3", "ext2", "xfs", "f2fs"])
        self.assertNotIn("shrinkable_filesystems", manifest["filesystems"])
        self.assertTrue(any("fixed gpt layout" in item.lower() for item in manifest["limitations"]["items"]))
        self.assertTrue(any("cfdisk" in item.lower() for item in manifest["limitations"]["items"]))

    def test_auto_config_is_uefi_debian_trixie_live_hybrid(self) -> None:
        path = LIVE_ROOT / "auto" / "config"
        text = path.read_text(encoding="utf-8")
        for expected in (
            "--mode debian",
            "--distribution trixie",
            "--architecture amd64",
            "--backports true",
            "--binary-images iso-hybrid",
            '--bootloaders "grub-pc grub-efi"',
            "--debian-installer none",
            '--image-name "znertia"',
            "--bootappend-live \"boot=live components quiet splash loglevel=3\"",
        ):
            self.assertIn(expected, text)
        # Debian 13 live-build rejects zstd as LB_COMPRESSION; keep its
        # supported default rather than putting an invalid option in config.
        self.assertNotIn("--compression zstd", text)
        shell_syntax(self, path)

    def test_live_package_list_includes_live_foundation_packages(self) -> None:
        packages = {
            line.strip()
            for line in (LIVE_ROOT / "packages-live.list").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        for package in (
            "live-boot",
            "live-config",
            "live-config-systemd",
            "systemd-sysv",
            "dbus-user-session",
            "user-setup",
            "sudo",
            "greetd",
            "plymouth",
            "apt-utils",
            "dpkg-dev",
            "fonts-dejavu-core",
            "python3",
            "grub-efi-amd64",
            "grub-efi-amd64-signed",
            "shim-signed",
            "efibootmgr",
            "gdisk",
            "parted",
            "fdisk",
            "e2fsprogs",
            "dosfstools",
            "xfsprogs",
            "f2fs-tools",
            "cryptsetup",
            "cryptsetup-initramfs",
            "mdadm",
        ):
            self.assertIn(package, packages, package)
        # greetd belongs only to the live image list; Stage E owns it on the
        # installed system and upstream tests assert it is absent from runtime.
        with (REPO_ROOT / "bootstrap" / "upstream.toml").open("rb") as handle:
            upstream = tomllib.load(handle)
        self.assertNotIn("greetd", upstream["apt"]["runtime"])

    def test_live_config_and_greetd_autologin_wrapper(self) -> None:
        live_conf = (
            INCLUDES / "etc" / "live" / "config.conf.d" / "010-znertia.conf"
        ).read_text(encoding="utf-8")
        self.assertIn('LIVE_USERNAME="znertia"', live_conf)
        self.assertIn('LIVE_HOSTNAME="znertia"', live_conf)
        greetd = (INCLUDES / "etc" / "greetd" / "config.toml").read_text(encoding="utf-8")
        self.assertIn("[initial_session]", greetd)
        self.assertIn('user = "znertia"', greetd)
        self.assertIn("/usr/local/bin/znertia-installer-session", greetd)
        self.assertIn("/usr/sbin/agreety", greetd)
        self.assertIn('user = "_greetd"', greetd)
        self.assertNotIn('user = "root"', greetd)
        zram_conf = (
            INCLUDES / "etc" / "systemd" / "zram-generator.conf.d" / "10-znertia.conf"
        ).read_text(encoding="utf-8")
        self.assertIn("zram-size = ram * 2", zram_conf)
        for name in (
            "10-znertia-live-console.conf",
            "20-znertia-live-vt.conf",
        ):
            self.assertTrue(
                (INCLUDES / "etc/systemd/system/greetd.service.d" / name).is_file()
            )


class IsoHooksTests(unittest.TestCase):
    def test_hooks_are_executable_and_cover_required_stages(self) -> None:
        hooks_dir = LIVE_ROOT / "config" / "hooks" / "normal"
        names = sorted(path.name for path in hooks_dir.glob("*.chroot"))
        self.assertEqual(
            names,
            [
                "0200-znertia-backports.chroot",
                "0300-znertia-offline-payload.chroot",
                "0400-znertia-live-branding.chroot",
                "0500-znertia-live-services.chroot",
            ],
        )
        for name in names:
            path = hooks_dir / name
            self.assertTrue(os.access(path, os.X_OK), name)
            shell_syntax(self, path)

        backports = (hooks_dir / "0200-znertia-backports.chroot").read_text(encoding="utf-8")
        self.assertIn("-t \"$SUITE\" install", backports)
        self.assertIn("APT::Keep-Downloaded-Packages=true", backports)
        self.assertIn("apt-get update", backports)
        self.assertIn('dpkg-query -W -f=\'${Status}\\n\'', backports)

        payload = (hooks_dir / "0300-znertia-offline-payload.chroot").read_text(encoding="utf-8")
        self.assertIn("dpkg-scanpackages -m . /dev/null", payload)
        self.assertIn("REPO_ROOT=/opt/znertia/payload/repo", payload)
        self.assertIn("SHA256:", payload)
        self.assertIn("date -u -R", payload)
        self.assertIn("--download-only --reinstall install", payload)
        self.assertIn('chmod 0644 "$REPO_ROOT/Packages" "$REPO_ROOT/Release"', payload)
        self.assertIn("/usr/share/fonts/truetype/znertia", payload)
        self.assertIn("fc-cache -f", payload)

        branding = (hooks_dir / "0400-znertia-live-branding.chroot").read_text(encoding="utf-8")
        self.assertIn("/usr/share/znertia/src/branding/plymouth/znertia", branding)
        self.assertIn("plymouth-set-default-theme znertia", branding)
        self.assertIn("/etc/plymouth/plymouthd.conf", branding)

        services = (hooks_dir / "0500-znertia-live-services.chroot").read_text(encoding="utf-8")
        self.assertIn("display-manager.service", services)
        self.assertIn("graphical.target", services)
        self.assertIn("znertia-live-setup.service", services)

    def test_grub_and_plymouth_branding_sources(self) -> None:
        splash = (LIVE_ROOT / "config" / "bootloaders" / "grub-pc" / "splash.svg").read_text(
            encoding="utf-8"
        )
        self.assertIn('width="800"', splash)
        self.assertIn('height="600"', splash)
        self.assertIn("<title>ZNERTIA</title>", splash)
        self.assertIn('fill="#f4f1ea"', splash)
        self.assertIn('fill="#000000"', splash)
        theme = (
            LIVE_ROOT / "config" / "bootloaders" / "grub-pc" / "live-theme" / "theme.txt"
        ).read_text(encoding="utf-8")
        self.assertIn('title-text: "ZNERTIA"', theme)
        self.assertIn('desktop-image: "../splash.png"', theme)
        grub_cfg = (
            LIVE_ROOT / "config" / "bootloaders" / "grub-pc" / "config.cfg"
        ).read_text(encoding="utf-8")
        self.assertIn("set timeout=5", grub_cfg)
        foot_cfg = (
            INCLUDES / "usr/share/znertia-live/foot-installer.ini"
        ).read_text(encoding="utf-8")
        self.assertIn("background=000000", foot_cfg)
        self.assertIn("foreground=f4f1ea", foot_cfg)
        self.assertNotIn("{{", foot_cfg)
        # The Plymouth theme itself is reused from the canonical source tree.
        plymouth = REPO_ROOT / "src" / "branding" / "plymouth" / "znertia"
        for name in (
            "znertia.plymouth",
            "znertia.script",
            "znertia-wordmark.png",
            "bar-track.png",
            "bar-fill.png",
        ):
            self.assertTrue((plymouth / name).is_file(), name)


class LiveSessionAndSetupTests(unittest.TestCase):
    def test_live_setup_unit_orders_before_greetd(self) -> None:
        unit = (
            INCLUDES / "etc" / "systemd" / "system" / "znertia-live-setup.service"
        ).read_text(encoding="utf-8")
        self.assertIn("After=live-config.service", unit)
        self.assertIn("Before=greetd.service display-manager.service", unit)
        self.assertIn("User=znertia", unit)
        self.assertIn("Type=oneshot", unit)
        self.assertIn("ExecStart=/usr/local/bin/znertia-live-setup", unit)
        self.assertIn("WantedBy=graphical.target", unit)

    def test_live_scripts_are_executable_and_shell_valid(self) -> None:
        for relative in (
            "usr/local/bin/znertia-live-session",
            "usr/local/bin/znertia-install-live",
            "usr/local/bin/znertia-installer-session",
        ):
            path = INCLUDES / relative
            self.assertTrue(os.access(path, os.X_OK), relative)
            shell_syntax(self, path)
        for relative in (
            "usr/local/bin/znertia-live-setup",
            "usr/local/bin/znertia-install-live",
        ):
            path = INCLUDES / relative
            self.assertTrue(path.is_file())
        setup = INCLUDES / "usr/local/bin/znertia-live-setup"
        self.assertTrue(os.access(setup, os.X_OK))
        compile(setup.read_text(encoding="utf-8"), str(setup), "exec")

    def test_session_wrapper_uses_deployed_config_or_static_fallback(self) -> None:
        wrapper = (
            INCLUDES / "usr/local/bin/znertia-live-session"
        ).read_text(encoding="utf-8")
        self.assertIn("/usr/bin/start-hyprland", wrapper)
        self.assertIn("/usr/share/znertia-live/hyprland-fallback.conf", wrapper)
        self.assertIn("deployed configuration unavailable", wrapper)
        installer_session = (
            INCLUDES / "usr/local/bin/znertia-installer-session"
        ).read_text(encoding="utf-8")
        self.assertIn("/usr/share/znertia-live/foot-installer.ini", installer_session)
        self.assertIn("znertia-installer", installer_session)
        fallback = (
            INCLUDES / "usr/share/znertia-live/hyprland-fallback.conf"
        ).read_text(encoding="utf-8")
        self.assertNotIn("{{", fallback)
        self.assertIn("exec-once = foot", fallback)
        self.assertIn("exec-once = swaybg", fallback)
        self.assertIn("$mainMod", fallback)
        self.assertIn("exec-once = waybar", fallback)

    def test_launcher_states_limitations_and_never_adds_install(self) -> None:
        launcher = (
            INCLUDES / "usr/local/bin/znertia-install-live"
        ).read_text(encoding="utf-8")
        self.assertIn("NOT a disk installer", launcher)
        self.assertIn("does not partition", launcher)
        self.assertIn("does not install or configure a bootloader", launcher)
        self.assertIn("set -- --offline", launcher)
        self.assertIn("--payload-path", launcher)
        self.assertNotIn("set -- --install", launcher)
        self.assertIn("PAYLOAD_ROOT=/opt/znertia/payload", launcher)
        self.assertIn("exec python3 -m installer", launcher)

    def test_live_setup_enables_user_units_without_systemd_bus(self) -> None:
        module = load_script(
            "znertia_live_setup_test",
            INCLUDES / "usr/local/bin/znertia-live-setup",
        )
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            unit_dir = home / ".config" / "systemd" / "user"
            unit_dir.mkdir(parents=True)
            (unit_dir / "one.service").write_text(
                "[Unit]\nDescription=one\n[Service]\nExecStart=/bin/true\n"
                "[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            (unit_dir / "two.service").write_text(
                "[Unit]\nDescription=two\n[Service]\nExecStart=/bin/true\n",
                encoding="utf-8",
            )
            (unit_dir / "three.service").write_text(
                "[Unit]\nDescription=three\n[Service]\nExecStart=/bin/true\n"
                "[Install]\nWantedBy=graphical-session.target\n",
                encoding="utf-8",
            )
            (unit_dir / "four.service").write_text(
                "[Unit]\nDescription=four\n[Service]\n"
                "Environment=PATH=/usr/bin:/bin\n"
                "Environment=ZNERTIA_THEME=nord\n"
                "ExecStart=/bin/true\n"
                "[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            enabled = module.enable_user_units(home)
            self.assertEqual(enabled, ["four.service", "one.service"])
            link = unit_dir / "default.target.wants" / "one.service"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), (unit_dir / "one.service").resolve())
            # Idempotent on rerun.
            self.assertEqual(module.enable_user_units(home), ["four.service", "one.service"])

            # A regular file at the enablement path is never clobbered.
            link.unlink()
            link.write_text("user file\n", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                module.enable_user_units(home)
            self.assertEqual(link.read_text(encoding="utf-8"), "user file\n")

    def test_setup_live_home_runs_runtime_and_deploy_with_mocks(self) -> None:
        module = load_script(
            "znertia_live_setup_orchestration_test",
            INCLUDES / "usr/local/bin/znertia-live-setup",
        )
        from installer.lib.log import Logger
        from installer.lib.payload import archive_name, inspect_payload
        from installer.lib.upstream import load_upstream

        upstream = load_upstream(REPO_ROOT / "bootstrap" / "upstream.toml")
        required = list(dict.fromkeys((*upstream.apt.runtime, *upstream.apt.backports)))
        runtime_names = [archive_name(spec) for spec in (*upstream.runtimes, *upstream.fonts)]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            unit_dir = home / ".config/systemd/user"
            unit_dir.mkdir(parents=True)
            (unit_dir / "enabled.service").write_text(
                "[Unit]\nDescription=x\n[Service]\nExecStart=/bin/true\n"
                "[Install]\nWantedBy=default.target\n",
                encoding="utf-8",
            )
            payload = root / "payload"
            (payload / "repo").mkdir(parents=True)
            (payload / "runtime").mkdir()
            (payload / "repo" / "Packages").write_text(
                "\n".join(f"Package: {name}\nVersion: 1\n" for name in required),
                encoding="utf-8",
            )
            (payload / "repo" / "Release").write_text("Suite: trixie\n", encoding="utf-8")
            for name in runtime_names:
                (payload / "runtime" / name).write_bytes(b"x")
            self.assertTrue(inspect_payload(payload, REPO_ROOT).ready)

            logger = Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())
            runtime_report = types.SimpleNamespace(
                installed=["walker", "elephant"], skipped=[]
            )
            deploy_report = types.SimpleNamespace(changed=12)
            with mock.patch(
                "installer.stages.runtime.run_runtime", return_value=runtime_report
            ) as runtime_call, mock.patch(
                "installer.stages.deploy.run_deploy", return_value=deploy_report
            ) as deploy_call:
                marker = module.setup_live_home(
                    home=home,
                    repo_root=REPO_ROOT,
                    payload_root=payload,
                    env={"HOME": str(home), "LANG": "C.UTF-8"},
                    logger=logger,
                )
            self.assertTrue(marker["complete"])
            self.assertEqual(marker["runtime_installed"], ["walker", "elephant"])
            self.assertEqual(marker["deploy_changes"], 12)
            self.assertEqual(marker["enabled_user_units"], ["enabled.service"])
            self.assertTrue(runtime_call.call_args.kwargs["offline"])
            self.assertEqual(runtime_call.call_args.kwargs["payload_path"], payload)
            self.assertEqual(deploy_call.call_args.kwargs["session_id"], "znertia")
            stored = json.loads((home / ".local/state/znertia/live-setup.json").read_text())
            self.assertTrue(stored["complete"])
            self.assertTrue((home / "Downloads").is_dir())
            self.assertIn(
                'XDG_DOWNLOAD_DIR="$HOME/Downloads"',
                (home / ".config/user-dirs.dirs").read_text(encoding="utf-8"),
            )

            # A completed setup is a no-op on rerun once the deployed entry
            # point exists (as it does after a successful Stage D).
            hypr = home / ".config/hypr"
            hypr.mkdir(parents=True)
            (hypr / "hyprland.conf").write_text("source = x\n", encoding="utf-8")
            with mock.patch(
                "installer.stages.runtime.run_runtime", side_effect=AssertionError("called")
            ), mock.patch(
                "installer.stages.deploy.run_deploy", side_effect=AssertionError("called")
            ):
                again = module.setup_live_home(
                    home=home,
                    repo_root=REPO_ROOT,
                    payload_root=payload,
                    env={"HOME": str(home)},
                    logger=logger,
                )
            self.assertTrue(again["already_complete"])

            # Missing payload is recorded honestly and raises.
            empty_payload = root / "empty-payload"
            with self.assertRaises(Exception):
                module.setup_live_home(
                    home=home,
                    repo_root=REPO_ROOT,
                    payload_root=empty_payload,
                    env={"HOME": str(home)},
                    logger=logger,
                    state_dir=root / "failed-state",
                )
            failed = json.loads(
                (root / "failed-state/live-setup.json").read_text(encoding="utf-8")
            )
            self.assertFalse(failed["complete"])
            self.assertIn("payload", failed["error"].lower())

    def test_live_setup_marker_helpers(self) -> None:
        module = load_script(
            "znertia_live_setup_marker_test",
            INCLUDES / "usr/local/bin/znertia-live-setup",
        )
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "state" / "live-setup.json"
            self.assertFalse(module.marker_complete(marker))
            module.write_marker(marker, {"complete": False, "error": "x"})
            self.assertFalse(module.marker_complete(marker))
            module.write_marker(marker, {"complete": True})
            self.assertTrue(module.marker_complete(marker))


if __name__ == "__main__":
    unittest.main()
