from __future__ import annotations

import dataclasses
import json
import tempfile
import unittest
from pathlib import Path

from installer.lib.config import load_profile
from installer.lib.hardware import DesktopSession, OsInfo
from installer.lib.privileges import Privileges
from installer.lib.runner import Runner
from installer.stages.preflight import (
    CheckStatus,
    PreflightFacts,
    collect_facts,
    evaluate,
)


def make_privileges(home: Path, *, can_sudo: bool = True) -> Privileges:
    return Privileges(
        euid=1000,
        is_root=False,
        target_user="alice",
        target_uid=1000,
        target_home=home,
        can_sudo=can_sudo,
        passwordless_sudo=True,
    )


def make_facts(home: Path, **overrides: object) -> PreflightFacts:
    session = DesktopSession(
        path=Path("/usr/share/wayland-sessions/hyprland.desktop"),
        name="Hyprland",
        desktop_names=("Hyprland",),
        exec_line="/usr/bin/start-hyprland",
        provider=None,
    )
    base = PreflightFacts(
        privileges=make_privileges(home),
        os=OsInfo(
            id="debian",
            version_id="13",
            codename="trixie",
            pretty_name="Debian GNU/Linux 13 (trixie)",
        ),
        arch="amd64",
        user_home_exists=True,
        dpkg_audit=True,
        package_activity=(),
        held_locks=(),
        network_ok=True,
        disk_free_gib=50.0,
        memory_mib=8192,
        conflicts=(),
        hyprland_sessions=(session,),
        existing_install=None,
        backlights=("acpi_video0",),
        gpu_vendors=("intel",),
        batteries=(),
        root=Path("/"),
    )
    return dataclasses.replace(base, **overrides)


def statuses(report) -> dict[str, str]:
    return {check.check_id: check.status.value for check in report.checks}


class EvaluateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.profile = load_profile()
        self._temp = tempfile.TemporaryDirectory()
        self.home = Path(self._temp.name) / "home"
        self.home.mkdir()

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_healthy_system_passes(self) -> None:
        report = evaluate(make_facts(self.home), self.profile)
        self.assertFalse(report.fatal)
        self.assertEqual(statuses(report)["os"], "ok")
        self.assertEqual(statuses(report)["architecture"], "ok")
        self.assertEqual(statuses(report)["network"], "ok")
        self.assertEqual(statuses(report)["disk"], "ok")
        self.assertEqual(statuses(report)["desktop-conflict"], "ok")
        self.assertEqual(statuses(report)["existing-install"], "ok")

    def test_wrong_os_fails(self) -> None:
        facts = make_facts(
            self.home,
            os=OsInfo(id="ubuntu", version_id="24.04", codename="noble", pretty_name="Ubuntu"),
        )
        report = evaluate(facts, self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["os"], "fail")

    def test_wrong_architecture_fails(self) -> None:
        report = evaluate(make_facts(self.home, arch="arm64"), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["architecture"], "fail")

    def test_low_disk_fails(self) -> None:
        report = evaluate(make_facts(self.home, disk_free_gib=1.0), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["disk"], "fail")

    def test_low_memory_fails(self) -> None:
        report = evaluate(make_facts(self.home, memory_mib=512), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["memory"], "fail")

    def test_network_failure_fails(self) -> None:
        report = evaluate(make_facts(self.home, network_ok=False), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["network"], "fail")

    def test_foreign_desktop_fails(self) -> None:
        conflict = DesktopSession(
            path=Path("/usr/share/wayland-sessions/gnome.desktop"),
            name="GNOME",
            desktop_names=("GNOME",),
            exec_line="gnome-session",
            provider="GNOME",
        )
        report = evaluate(make_facts(self.home, conflicts=(conflict,)), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["desktop-conflict"], "fail")

    def test_no_sudo_fails(self) -> None:
        facts = make_facts(
            self.home,
            privileges=make_privileges(self.home, can_sudo=False),
        )
        report = evaluate(facts, self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["privileges"], "fail")

    def test_broken_dpkg_fails(self) -> None:
        report = evaluate(make_facts(self.home, dpkg_audit=False), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["dpkg-audit"], "fail")

    def test_running_package_manager_fails(self) -> None:
        from installer.lib.hardware import PackageActivity

        report = evaluate(
            make_facts(self.home, package_activity=(PackageActivity(123, "apt-get"),)),
            self.profile,
        )
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["package-activity"], "fail")

    def test_existing_install_warns(self) -> None:
        report = evaluate(
            make_facts(self.home, existing_install="/home/example/.local/state/znertia/install-state.json"),
            self.profile,
        )
        self.assertFalse(report.fatal)
        self.assertEqual(statuses(report)["existing-install"], "warn")

    def test_missing_hyprland_session_warns(self) -> None:
        report = evaluate(make_facts(self.home, hyprland_sessions=()), self.profile)
        self.assertFalse(report.fatal)
        self.assertEqual(statuses(report)["hyprland-session"], "warn")

    def test_missing_home_fails(self) -> None:
        report = evaluate(make_facts(self.home, user_home_exists=False), self.profile)
        self.assertTrue(report.fatal)
        self.assertEqual(statuses(report)["user-home"], "fail")

    def test_report_json_is_serialisable(self) -> None:
        report = evaluate(make_facts(self.home), self.profile)
        payload = json.dumps(report.to_dict())
        decoded = json.loads(payload)
        self.assertEqual(decoded["stage"], "preflight")
        self.assertEqual(decoded["result"], "pass")


class CollectFactsTests(unittest.TestCase):
    def test_collects_fixture_root(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            home = root / "home/alice"
            home.mkdir(parents=True)
            (root / "etc").mkdir()
            (root / "etc/os-release").write_text(
                'ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n'
                'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\n',
                encoding="utf-8",
            )
            (root / "proc").mkdir()
            (root / "proc/meminfo").write_text(
                "MemTotal:       16384000 kB\n", encoding="utf-8"
            )
            sessions = root / "usr/share/wayland-sessions"
            sessions.mkdir(parents=True)
            (sessions / "hyprland.desktop").write_text(
                "[Desktop Entry]\nName=Hyprland\nExec=/usr/bin/start-hyprland\n",
                encoding="utf-8",
            )
            (root / "sys/class/backlight/acpi_video0").mkdir(parents=True)
            (root / "sys/class/drm/card0/device").mkdir(parents=True)
            (root / "sys/class/drm/card0/device/vendor").write_text(
                "0x8086\n", encoding="utf-8"
            )

            bin_dir = root / "bin"
            bin_dir.mkdir()
            dpkg = bin_dir / "dpkg"
            dpkg.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                "  --print-architecture) echo amd64 ;;\n"
                "  --audit) exit 0 ;;\n"
                "  *) exit 0 ;;\n"
                "esac\n",
                encoding="utf-8",
            )
            dpkg.chmod(0o755)

            runner = Runner(env={"PATH": str(bin_dir)})
            profile = load_profile()
            # Temporary directories may report less free space than the real
            # install policy requires; this test exercises detection, not the
            # calibrated disk threshold.
            profile = dataclasses.replace(
                profile,
                system=dataclasses.replace(profile.system, min_free_gib=0.0),
            )
            facts = collect_facts(
                privileges=make_privileges(home),
                runner=runner,
                profile=profile,
                state_dir=root / "state",
                root=root,
                network_probe=lambda host, port, timeout: True,
                disk_path=home,
            )

            self.assertEqual(facts.os.id, "debian")
            self.assertEqual(facts.arch, "amd64")
            self.assertEqual(facts.memory_mib, 16000)
            self.assertTrue(facts.network_ok)
            self.assertTrue(facts.dpkg_audit)
            self.assertEqual(facts.gpu_vendors, ("intel",))
            self.assertEqual(facts.backlights, ("acpi_video0",))
            self.assertEqual(len(facts.hyprland_sessions), 1)

            report = evaluate(facts, profile)
            self.assertFalse(report.fatal, msg=json.dumps(report.to_dict(), indent=2))


if __name__ == "__main__":
    unittest.main()
