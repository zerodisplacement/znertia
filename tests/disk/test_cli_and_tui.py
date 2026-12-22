from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from installer.disk import cli
from installer.disk.devices import DiskInfo
from installer.disk.plan import InstallPlan, confirmation_phrase
from installer.tui import (
    InstallerUI,
    collect_checks,
    filter_picker_options,
    load_keyboard_options,
    load_locale_options,
    load_timezone_options,
    load_wordmark,
)


def write_minimal_upstream(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        """schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = ["alpha"]

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []
""",
        encoding="utf-8",
    )


def payload_fixture(root: Path) -> tuple[Path, Path]:
    repo = root / "repo"
    write_minimal_upstream(repo / "bootstrap" / "upstream.toml")
    payload = root / "payload"
    (payload / "repo").mkdir(parents=True)
    (payload / "repo" / "Packages").write_text("Package: alpha\nVersion: 1\n", encoding="utf-8")
    (payload / "repo" / "Release").write_text("Suite: trixie\n", encoding="utf-8")
    (payload / "runtime").mkdir()
    return repo, payload


class BackendCliTests(unittest.TestCase):
    def plan_payload(self) -> dict:
        disk = DiskInfo(
            name="sda",
            path="/dev/sda",
            model="Example SSD",
            vendor="ACME",
            size_bytes=20 * 1024 ** 3,
            removable=False,
            read_only=False,
        )
        plan = InstallPlan(
            disk_name=disk.name,
            disk_path=disk.path,
            disk_model=disk.model,
            disk_size_bytes=disk.size_bytes,
            confirmation=confirmation_phrase(disk),
            username="alice",
            full_name="Alice Example",
            hostname="znertia-test",
            password="secret-pass-1",
            root_password="root-secret-pass-1",
        )
        return plan.backend_payload()

    def test_list_disks_json_shape(self) -> None:
        output = io.StringIO()
        with mock.patch.object(cli, "discover_disks", return_value=[]):
            with mock.patch("sys.stdout", output):
                code = cli.main(["list-disks", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue()), [])

    def test_install_requires_root(self) -> None:
        output = io.StringIO()
        with mock.patch.object(cli.os, "geteuid", return_value=1000):
            with mock.patch("sys.stderr", output):
                code = cli.main(["install", "--plan", "-"])
        self.assertEqual(code, 1)
        self.assertIn("must run as root", output.getvalue())

    def test_install_reads_secret_from_stdin_and_never_prints_it(self) -> None:
        payload = self.plan_payload()
        output = io.StringIO()
        seen = {}

        def fake_install(plan, *, executor, progress):
            seen["plan"] = plan
            progress.step("partition", "fixture")
            progress.done("partition")
            return DiskInfo(
                name=plan.disk_name,
                path=plan.disk_path,
                model=plan.disk_model,
                vendor="ACME",
                size_bytes=plan.disk_size_bytes,
                removable=False,
                read_only=False,
            )

        with mock.patch.object(cli.os, "geteuid", return_value=0), mock.patch.object(
            cli, "run_disk_install", side_effect=fake_install
        ), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), mock.patch(
            "sys.stdout", output
        ):
            code = cli.main(["install", "--plan", "-", "--expected-disk", "/dev/sda"])
        self.assertEqual(code, 0)
        self.assertEqual(seen["plan"].username, "alice")
        self.assertEqual(seen["plan"].password, "secret-pass-1")
        self.assertEqual(seen["plan"].root_password, "root-secret-pass-1")
        text = output.getvalue()
        self.assertIn("STEP|partition|fixture", text)
        self.assertIn("RESULT|success", text)
        self.assertNotIn("secret-pass-1", text)
        self.assertNotIn("root-secret-pass-1", text)

    def test_install_mismatched_expected_disk_is_rejected(self) -> None:
        payload = self.plan_payload()
        output = io.StringIO()
        with mock.patch.object(cli.os, "geteuid", return_value=0), mock.patch(
            "sys.stdin", io.StringIO(json.dumps(payload))
        ), mock.patch("sys.stdout", output):
            code = cli.main(["install", "--plan", "-", "--expected-disk", "/dev/sdb"])
        self.assertEqual(code, 1)
        self.assertIn("does not match", output.getvalue())
        self.assertNotIn("secret-pass-1", output.getvalue())

    def test_install_failure_emits_error_without_secret(self) -> None:
        payload = self.plan_payload()
        output = io.StringIO()
        with mock.patch.object(cli.os, "geteuid", return_value=0), mock.patch.object(
            cli,
            "run_disk_install",
            side_effect=cli.DiskInstallError("disk write failed"),
        ), mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), mock.patch(
            "sys.stdout", output
        ):
            code = cli.main(["install", "--plan", "-"])
        self.assertEqual(code, 1)
        self.assertIn("ERROR|disk write failed", output.getvalue())
        self.assertNotIn("secret-pass-1", output.getvalue())


class TuiPureFunctionTests(unittest.TestCase):
    def test_wordmark_fits_width_and_falls_back(self) -> None:
        lines = load_wordmark(120)
        self.assertTrue(lines)
        self.assertLessEqual(max(len(line) for line in lines), 120)
        self.assertEqual(
            len({len(line) for line in lines}),
            1,
            "all wordmark rows must have equal cell width so centering stays aligned",
        )
        narrow = load_wordmark(5)
        self.assertEqual(narrow, ["ZNERTIA"])

    def test_collect_checks_reports_ready_and_fatal_conditions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo, payload = payload_fixture(root)
            efi = root / "efi"
            efi.mkdir()
            meminfo = root / "meminfo"
            meminfo.write_text("MemTotal:       8388608 kB\n", encoding="utf-8")
            disk = DiskInfo(
                name="sda",
                path="/dev/sda",
                model="Example",
                vendor="ACME",
                size_bytes=20 * 1024 ** 3,
                removable=False,
                read_only=False,
            )
            checks = collect_checks(
                repo_root=repo,
                payload_root=payload,
                disks=[disk],
                root_probe=lambda: True,
                efi_root=efi,
                meminfo=meminfo,
                arch="x86_64",
            )
            statuses = {check.key: check for check in checks}
            self.assertEqual(statuses["payload"].status, "OK")
            self.assertEqual(statuses["root"].status, "OK")
            self.assertEqual(statuses["disks"].status, "OK")
            self.assertEqual(statuses["uefi"].status, "OK")
            self.assertEqual(statuses["arch"].status, "OK")
            self.assertFalse(any(check.fatal for check in checks))

            incomplete = root / "incomplete"
            (incomplete / "repo").mkdir(parents=True)
            checks_bad = collect_checks(
                repo_root=repo,
                payload_root=incomplete,
                disks=[],
                root_probe=lambda: False,
                efi_root=root / "no-efi",
                meminfo=meminfo,
                arch="aarch64",
            )
            failed = {check.key for check in checks_bad if check.fatal}
            self.assertEqual(failed, {"arch", "root", "payload", "disks"})


class TuiPickerAndFormTests(unittest.TestCase):
    def test_timezone_keyboard_and_locale_options_and_filtering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tab = root / "zone1970.tab"
            tab.write_text(
                "# fixture\n"
                "IN\t+2232+08822\tAsia/Kolkata\tIndia\n"
                "US\t+404251-0740023\tAmerica/New_York\tUS\n",
                encoding="utf-8",
            )
            timezones = load_timezone_options(tab)
            values = [value for value, _ in timezones]
            self.assertEqual(values[0], "Etc/UTC")
            self.assertIn("Asia/Kolkata", values)
            self.assertIn("America/New_York", values)
            filtered = filter_picker_options(timezones, "kolkata")
            self.assertEqual([value for value, _ in filtered], ["Asia/Kolkata"])
            filtered = filter_picker_options(timezones, "new york")
            self.assertEqual([value for value, _ in filtered], ["America/New_York"])
            self.assertEqual(filter_picker_options(timezones, ""), timezones)

            rules = root / "base.lst"
            rules.write_text(
                "! layout\n"
                "  us              English (US)\n"
                "  in              Indian\n"
                "! variant\n"
                "  nodeadkeys      German\n",
                encoding="utf-8",
            )
            keymaps = load_keyboard_options(rules)
            self.assertEqual([value for value, _ in keymaps], ["us", "in"])
            self.assertIn("us", [value for value, _ in load_keyboard_options(root / "missing")])
            locales = load_locale_options()
            self.assertIn("en_US.UTF-8", [value for value, _ in locales])
            self.assertIn("hi_IN.UTF-8", [value for value, _ in locales])

    def test_tui_collects_timezone_hostname_and_root_password(self) -> None:
        ui = InstallerUI()
        ui.form.update(
            {
                "full_name": "Alice Example",
                "username": "alice",
                "hostname": "anton-box",
                "timezone": "Asia/Kolkata",
                "keyboard_layout": "in",
                "locale": "hi_IN.UTF-8",
            }
        )
        target = DiskInfo(
            name="sda",
            path="/dev/sda",
            model="Example SSD",
            vendor="ACME",
            size_bytes=20 * 1024 ** 3,
            removable=False,
            read_only=False,
        )
        ui.selected_disk = target
        ui._submit_system_settings()
        self.assertEqual(ui.screen, "passwords")
        ui.password = "secret1"
        ui.password_confirm = "mismatch"
        ui.root_password = "rootsecret"
        ui.root_password_confirm = "rootsecret"
        ui._submit_passwords()
        self.assertEqual(ui.screen, "passwords")
        self.assertIn("do not match", ui.form_error)
        ui.password_confirm = "secret1"
        ui._submit_passwords()
        self.assertEqual(ui.screen, "features")
        ui._submit_features()
        self.assertEqual(ui.screen, "confirm")
        ui.confirm_text = confirmation_phrase(target)
        plan = ui._build_plan()
        self.assertEqual(plan.hostname, "anton-box")
        self.assertEqual(plan.timezone, "Asia/Kolkata")
        self.assertEqual(plan.locale, "hi_IN.UTF-8")
        self.assertEqual(plan.keyboard_layout, "in")
        self.assertEqual(plan.root_password, "rootsecret")
        self.assertNotIn("rootsecret", repr(plan))
        self.assertNotIn("root_password", plan.to_dict())

    def test_tui_rejects_unknown_timezone_and_supports_picker(self) -> None:
        ui = InstallerUI()
        ui.form["timezone"] = "Mars/Olympus"
        ui._submit_system_settings()
        self.assertEqual(ui.screen, "welcome")
        self.assertIn("unknown timezone", ui.form_error)
        ui.field_index = 3
        ui._open_picker("timezone")
        self.assertEqual(ui.screen, "picker")
        self.assertTrue(ui.picker_filtered)
        ui.picker_filter = "kolkata"
        ui._refresh_picker()
        if ui.picker_filtered:
            ui._accept_picker()
            self.assertEqual(ui.screen, "account")
            self.assertEqual(ui.form["timezone"], "Asia/Kolkata")


if __name__ == "__main__":
    unittest.main()
