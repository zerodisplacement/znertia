from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from installer.disk.plan import InstallPlan, confirmation_phrase
from installer.disk.devices import DiskInfo
from installer.disk.system_config import (
    GRUB_THEME,
    GRUB_THEME_PATH,
    configure_target_system,
    read_build_channel,
    read_build_revision,
    render_crypttab,
    render_fstab,
    render_grub_defaults,
    render_hosts,
    render_keyboard,
    render_locale_gen,
    render_resolv_conf,
    render_zram_config,
    seed_update_state,
)


def make_plan() -> InstallPlan:
    disk = DiskInfo(
        name="sda",
        path="/dev/sda",
        model="Example SSD",
        vendor="ACME",
        size_bytes=20 * 1024 ** 3,
        removable=False,
        read_only=False,
    )
    return InstallPlan(
        disk_name=disk.name,
        disk_path=disk.path,
        disk_model=disk.model,
        disk_size_bytes=disk.size_bytes,
        confirmation=confirmation_phrase(disk),
        username="alice",
        full_name="Alice Example",
        hostname="znertia-test",
        password="secret1",
        root_password="rootsecret1",
    )


class SystemConfigTests(unittest.TestCase):
    def test_renderers(self) -> None:
        btrfs_fstab = render_fstab("root-uuid", "esp-uuid")
        self.assertIn("UUID=root-uuid / btrfs subvol=@,", btrfs_fstab)
        # Btrfs rejects the ext4-only errors=remount-ro option, leaving / ro.
        self.assertNotIn("errors=remount-ro", btrfs_fstab)
        self.assertIn("UUID=root-uuid /home btrfs subvol=@home,", render_fstab("root-uuid", "esp-uuid"))
        self.assertIn("UUID=root-uuid /.snapshots btrfs subvol=@snapshots,", render_fstab("root-uuid", "esp-uuid"))
        self.assertIn("UUID=esp-uuid /boot/efi vfat", render_fstab("root-uuid", "esp-uuid"))
        ext4_fstab = render_fstab("root-uuid", "esp-uuid", filesystem="ext4")
        self.assertIn("UUID=root-uuid / ext4 defaults,noatime", ext4_fstab)
        self.assertNotIn("subvol=", ext4_fstab)
        self.assertNotIn("swap", ext4_fstab)
        zram = render_zram_config()
        self.assertIn("zram-size = ram * 2", zram)
        self.assertIn("compression-algorithm = zstd", zram)
        self.assertIn("swap-priority = 100", zram)
        self.assertIn("znertia_root UUID=luks-uuid", render_crypttab("luks-uuid"))
        self.assertIn("127.0.1.1\tznertia-test", render_hosts("znertia-test"))
        resolv = render_resolv_conf()
        self.assertIn("nameserver 1.1.1.1", resolv)
        self.assertIn("NetworkManager", resolv)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(read_build_channel(repo), "main")
            self.assertEqual(read_build_revision(repo), "")
            (repo / ".znertia-channel").write_text("develop\n", encoding="utf-8")
            self.assertEqual(read_build_channel(repo), "develop")
            (repo / ".znertia-channel").write_text("bogus\n", encoding="utf-8")
            self.assertEqual(read_build_channel(repo, default="develop"), "develop")
            revision = "a" * 40
            (repo / ".znertia-revision").write_text(revision + "\n", encoding="utf-8")
            self.assertEqual(read_build_revision(repo), revision)
            (repo / ".znertia-revision").write_text("not-a-sha\n", encoding="utf-8")
            self.assertEqual(read_build_revision(repo), "")
            (repo / ".znertia-revision").write_text(revision + "\n", encoding="utf-8")
            state = repo / "state"
            self.assertTrue(seed_update_state(state, repo_root=repo, channel="develop"))
            import json

            payload = json.loads((state / "update-state.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["channel"], "develop")
            self.assertEqual(payload["installed_revision"], revision)
            self.assertEqual(payload["installed_revisions"], {"develop": revision})
            self.assertFalse(seed_update_state(state, repo_root=repo, channel="develop"))
        defaults = render_grub_defaults()
        self.assertIn('GRUB_DISTRIBUTOR="ZNERTIA"', defaults)
        self.assertIn("quiet splash", defaults)
        self.assertIn('GRUB_THEME="/boot/grub/themes/znertia/theme.txt"', defaults)
        self.assertIn('GRUB_COLOR_NORMAL="light-gray/black"', defaults)
        self.assertIn('GRUB_COLOR_HIGHLIGHT="black/light-gray"', defaults)
        self.assertNotIn("GRUB_ENABLE_CRYPTODISK", defaults)
        self.assertIn('desktop-color: "#000000"', GRUB_THEME)
        self.assertIn("item_color", GRUB_THEME)
        self.assertNotIn("blue", GRUB_THEME.lower())
        self.assertIn(
            "GRUB_ENABLE_CRYPTODISK=y",
            render_grub_defaults(enable_cryptodisk=True),
        )
        self.assertIn('XKBLAYOUT="de"', render_keyboard("de"))
        rendered = render_locale_gen("# en_US.UTF-8 UTF-8\n# de_DE.UTF-8 UTF-8\n", "en_US.UTF-8")
        self.assertIn("en_US.UTF-8 UTF-8\n", rendered)
        self.assertIn("# de_DE.UTF-8 UTF-8", rendered)
        self.assertNotIn("# en_US.UTF-8 UTF-8", rendered)

    def test_configure_target_system(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in (
                "etc/group",
                "usr/lib/systemd/system/greetd.service",
                "usr/lib/systemd/system/seatd.service",
                "usr/lib/systemd/system/NetworkManager.service",
                "usr/lib/systemd/system/bluetooth.service",
                "usr/lib/systemd/system/swayosd-libinput-backend.service",
                "etc/systemd/system/znertia-live-setup.service",
                "etc/systemd/system/graphical.target.wants/znertia-live-setup.service",
                "etc/systemd/system/basic.target.wants/live-config.service",
                "etc/greetd/config.toml",
                "usr/local/bin/znertia-live-setup",
                "usr/local/bin/znertia-installer-session",
                "etc/systemd/system/greetd.service.d/10-znertia-live-console.conf",
            ):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                if relative == "etc/group":
                    path.write_text(
                        "root:x:0:\nusers:x:100:\nsudo:x:27:\naudio:x:29:\n"
                        "video:x:44:\nplugdev:x:46:\nnetdev:x:108:\nbluetooth:x:111:\n",
                        encoding="utf-8",
                    )
                else:
                    path.write_text("x\n", encoding="utf-8")
            plan = make_plan()
            groups = configure_target_system(
                root, plan, root_uuid="root-uuid", esp_uuid="esp-uuid"
            )
            self.assertEqual(groups, ("sudo", "audio", "video", "plugdev", "netdev", "bluetooth"))
            self.assertIn("UUID=root-uuid / btrfs subvol=@,", (root / "etc/fstab").read_text())
            self.assertEqual((root / "etc/hostname").read_text().strip(), "znertia-test")
            self.assertIn("127.0.1.1\tznertia-test", (root / "etc/hosts").read_text())
            self.assertIn("nameserver 1.1.1.1", (root / "etc/resolv.conf").read_text())
            nm_conf = (root / "etc/NetworkManager/NetworkManager.conf").read_text()
            self.assertIn("plugins=keyfile", nm_conf)
            self.assertNotIn("ifupdown", nm_conf)
            self.assertIn("rc-manager=file", nm_conf)
            self.assertIn("dhcp=internal", nm_conf)
            self.assertIn("wifi.scan-rand-mac-address=no", nm_conf)
            interfaces = (root / "etc/network/interfaces").read_text()
            self.assertIn("auto lo", interfaces)
            self.assertNotIn("iface eth0", interfaces)
            zram = (root / "etc/systemd/zram-generator.conf.d/10-znertia.conf").read_text()
            self.assertIn("zram-size = ram * 2", zram)
            self.assertIn("compression-algorithm = zstd", zram)
            self.assertIn("swap-priority = 100", zram)
            self.assertFalse((root / "etc/crypttab").exists())
            self.assertEqual((root / "etc/default/keyboard").read_text().splitlines()[1], 'XKBLAYOUT="us"')
            self.assertIn("LANG=en_US.UTF-8", (root / "etc/default/locale").read_text())
            self.assertEqual(
                (root / GRUB_THEME_PATH).read_text(encoding="utf-8"), GRUB_THEME
            )
            self.assertIn(
                'GRUB_THEME="/boot/grub/themes/znertia/theme.txt"',
                (root / "etc/default/grub").read_text(encoding="utf-8"),
            )
            self.assertEqual(os.readlink(root / "etc/localtime"), "/usr/share/zoneinfo/Etc/UTC")
            self.assertEqual(
                os.readlink(root / "etc/systemd/system/default.target"),
                "/usr/lib/systemd/system/graphical.target",
            )
            self.assertEqual(
                os.readlink(root / "etc/systemd/system/display-manager.service"),
                "/usr/lib/systemd/system/greetd.service",
            )
            self.assertEqual(
                os.readlink(root / "etc/systemd/system/multi-user.target.wants/seatd.service"),
                "/usr/lib/systemd/system/seatd.service",
            )
            self.assertTrue((root / "etc/systemd/system/multi-user.target.wants/NetworkManager.service").is_symlink())
            self.assertTrue((root / "etc/systemd/system/multi-user.target.wants/bluetooth.service").is_symlink())
            self.assertEqual(
                os.readlink(
                    root
                    / "etc/systemd/system/graphical.target.wants/swayosd-libinput-backend.service"
                ),
                "/usr/lib/systemd/system/swayosd-libinput-backend.service",
            )
            self.assertFalse((root / "etc/systemd/system/znertia-live-setup.service").exists())
            self.assertFalse(
                (root / "etc/systemd/system/graphical.target.wants/znertia-live-setup.service").exists()
            )
            self.assertFalse((root / "usr/local/bin/znertia-installer-session").exists())
            self.assertFalse((root / "etc/systemd/system/basic.target.wants/live-config.service").exists())
            vt = (root / "etc/systemd/system/greetd.service.d/20-znertia-vt.conf").read_text()
            self.assertIn("Conflicts=getty@tty1.service", vt)
            self.assertTrue((root / "tmp").is_dir())
            self.assertTrue((root / "run").is_dir())
            self.assertTrue((root / "boot/efi").is_dir())

    def test_sanitize_live_user_removes_runtime_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "etc").mkdir()
            (root / "etc/passwd").write_text(
                "root:x:0:0:root:/root:/bin/bash\nznertia:x:1000:1000:ZNERTIA Live:/home/znertia:/bin/bash\nalice:x:1001:1001::/home/alice:/bin/bash\n",
                encoding="utf-8",
            )
            (root / "etc/shadow").write_text(
                "root:*:1:0:99999:7:::\nznertia:$6$livehash:1:0:99999:7:::\n",
                encoding="utf-8",
            )
            (root / "etc/group").write_text(
                "root:x:0:\nsudo:x:27:znertia\nznertia:x:1000:\nalice:x:1001:\n",
                encoding="utf-8",
            )
            (root / "etc/gshadow").write_text(
                "root:*::\nznertia:!::\nsudo:*::znertia\n",
                encoding="utf-8",
            )
            (root / "etc/subuid").write_text("znertia:100000:65536\n", encoding="utf-8")
            (root / "etc/subgid").write_text("znertia:100000:65536\n", encoding="utf-8")
            (root / "etc/sudoers.d").mkdir()
            (root / "etc/sudoers.d/live").write_text(
                "znertia ALL=(ALL) NOPASSWD: ALL\n", encoding="utf-8"
            )
            (root / "home/znertia").mkdir(parents=True)
            (root / "var/lib/live/config").mkdir(parents=True)
            groups = configure_target_system(
                root, make_plan(), root_uuid="root", esp_uuid="esp"
            )
            self.assertNotIn("znertia", (root / "etc/passwd").read_text())
            self.assertNotIn("znertia", (root / "etc/shadow").read_text())
            self.assertNotIn("znertia", (root / "etc/group").read_text())
            self.assertNotIn("znertia", (root / "etc/gshadow").read_text())
            self.assertNotIn("znertia", (root / "etc/subuid").read_text())
            self.assertFalse((root / "etc/sudoers.d/live").exists())
            self.assertFalse((root / "home/znertia").exists())
            self.assertFalse((root / "var/lib/live").exists())
            self.assertNotIn("znertia", groups)

    def test_configure_writes_selected_timezone_locale_and_keyboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = make_plan()
            custom = InstallPlan(
                disk_name=plan.disk_name,
                disk_path=plan.disk_path,
                disk_model=plan.disk_model,
                disk_size_bytes=plan.disk_size_bytes,
                confirmation=plan.confirmation,
                username=plan.username,
                full_name=plan.full_name,
                hostname="test-host",
                password=plan.password,
                root_password=plan.root_password,
                keyboard_layout="in",
                locale="hi_IN.UTF-8",
                timezone="Asia/Kolkata",
            )
            (root / "etc").mkdir()
            (root / "etc/locale.gen").write_text("# en_US.UTF-8 UTF-8\n", encoding="utf-8")
            configure_target_system(
                root, custom, root_uuid="root-uuid", esp_uuid="esp-uuid"
            )
            self.assertEqual((root / "etc/timezone").read_text().strip(), "Asia/Kolkata")
            self.assertEqual(os.readlink(root / "etc/localtime"), "/usr/share/zoneinfo/Asia/Kolkata")
            self.assertEqual((root / "etc/default/locale").read_text().strip(), "LANG=hi_IN.UTF-8")
            self.assertIn("hi_IN.UTF-8 UTF-8", (root / "etc/locale.gen").read_text())
            self.assertIn('XKBLAYOUT="in"', (root / "etc/default/keyboard").read_text())
            self.assertEqual((root / "etc/hostname").read_text().strip(), "test-host")

    def test_configure_writes_crypttab_and_grub_cryptodisk_for_luks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = InstallPlan(
                disk_name="sda",
                disk_path="/dev/sda",
                disk_model="Example SSD",
                disk_size_bytes=20 * 1024**3,
                confirmation="ERASE /dev/sda",
                username="alice",
                full_name="Alice Example",
                hostname="znertia-test",
                password="secret1",
                root_password="rootsecret1",
                encryption="luks",
                luks_passphrase="luks-secret-1",
            )
            configure_target_system(
                root,
                plan,
                root_uuid="root-uuid",
                esp_uuid="esp-uuid",
                luks_uuid="luks-uuid",
            )
            self.assertIn(
                "znertia_root UUID=luks-uuid none luks,discard",
                (root / "etc/crypttab").read_text(),
            )
            self.assertIn(
                "GRUB_ENABLE_CRYPTODISK=y",
                (root / "etc/default/grub").read_text(),
            )

    def test_missing_group_file_defaults_to_requested_groups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            groups = configure_target_system(
                root, make_plan(), root_uuid="root", esp_uuid="esp"
            )
            self.assertIn("sudo", groups)
            self.assertIn("video", groups)


if __name__ == "__main__":
    unittest.main()
