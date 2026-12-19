from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from installer.cli import build_parser, main
from installer.lib.config import load_profile
from installer.lib.errors import IntegrityError, PackageError
from installer.lib.hardware import OsInfo
from installer.lib.log import Logger
from installer.lib.payload import inspect_payload
from installer.lib.privileges import Privileges
from installer.lib.runner import CommandResult
from installer.orchestrator import Context, run_install, run_preflight_only
from installer.stages import preflight as preflight_module
from installer.stages.deploy import DeployReport
from installer.stages.login import LoginReport
from installer.stages.preflight import (
    CheckStatus,
    PreflightFacts,
    PreflightReport,
    collect_facts,
    evaluate,
)
from installer.stages.runtime import RuntimeReport, run_runtime
from installer.stages.system import SystemReport, run_system
from installer.stages.validate import ValidationReport
from deploy.plan import Plan

from .fakes import FakeRunner, privileges, result

REPO_ROOT = Path(__file__).resolve().parents[2]


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def write_upstream(repo: Path, runtime: list[str], backports: list[str] | None = None, extra: str = "") -> None:
    lines = [
        "schema_version = 1",
        'manifest_version = "test"',
        'project = "znertia"',
        "",
        "[policy]",
        "require_checksums = true",
        "",
        "[apt]",
        "runtime = [" + ", ".join(f'"{p}"' for p in runtime) + "]",
        "",
        "[apt.optional]",
        "packages = []",
    ]
    if backports is not None:
        lines.extend(
            [
                "",
                "[apt.backports]",
                'suite = "trixie-backports"',
                "packages = [" + ", ".join(f'"{p}"' for p in backports) + "]",
            ]
        )
    lines.extend(
        [
            "",
            "[commands]",
            "required = []",
            "",
            "[commands.optional]",
            "names = []",
            "",
            "[warnings]",
            "items = []",
            "",
            extra,
        ]
    )
    (repo / "bootstrap").mkdir(parents=True, exist_ok=True)
    (repo / "bootstrap" / "upstream.toml").write_text("\n".join(lines), encoding="utf-8")


def write_payload(
    root: Path,
    *,
    packages: tuple[str, ...] = ("alpha", "beta"),
    runtime_files: dict[str, bytes] | None = None,
) -> Path:
    repo = root / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    entries = []
    for name in packages:
        entries.append(
            f"Package: {name}\n"
            "Version: 1.0-1\n"
            "Architecture: amd64\n"
            "Maintainer: Test <test@example.com>\n"
            "Description: test package\n"
        )
    (repo / "Packages").write_text("\n".join(entries), encoding="utf-8")
    (repo / "Release").write_text(
        "Origin: Test\nDate: Thu, 01 Jan 2026 00:00:00 +0000\nSHA256:\n"
        f" {'0' * 64} 1 Packages\n",
        encoding="utf-8",
    )
    runtime_dir = root / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    for name, data in (runtime_files or {}).items():
        (runtime_dir / name).write_bytes(data)
    return root


def make_tar(path: Path, member: str = "bin/tool", payload: bytes = b"#!/bin/sh\nexit 0\n") -> None:
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(payload)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(payload))


def runtime_manifest(entries: list[dict[str, str]]) -> str:
    blocks = []
    for entry in entries:
        lines = [
            "[[runtime]]",
            f'name = "{entry["name"]}"',
            'kind = "binary-release"',
            'version = "1.0.0"',
            'install_root = "~/.local/share/upstream/' + entry["name"] + '"',
            'current_link = "~/.local/share/upstream/' + entry["name"] + '/current"',
            f'command = "{entry["command"]}"',
            'source = "upstream-release"',
            'license = "MIT"',
            f'url = "{entry["url"]}"',
            f'sha256 = "{entry["sha256"]}"',
            f'checksum = "{entry["sha256"]}"',
            f'archive = "{entry["archive"]}"',
            "committed = false",
        ]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


class PayloadInspectionTests(unittest.TestCase):
    def test_ready_payload_and_missing_pieces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "checkout"
            write_upstream(repo, ["alpha", "beta"], backports=["alpha"])
            payload = write_payload(root / "payload")
            status = inspect_payload(payload, repo)
            self.assertTrue(status.ready, status.summary())
            self.assertEqual(status.package_count, 2)
            self.assertEqual(status.required_packages, ("alpha", "beta"))

            (payload / "repo" / "Packages").write_text(
                "Package: alpha\nVersion: 1\n", encoding="utf-8"
            )
            incomplete = inspect_payload(payload, repo)
            self.assertFalse(incomplete.ready)
            self.assertEqual(incomplete.missing_packages, ("beta",))
            self.assertIn("missing repo package", incomplete.summary())


class OfflinePreflightTests(unittest.TestCase):
    def facts(self, home: Path, payload_status, **overrides):
        base = PreflightFacts(
            privileges=privileges(home=home),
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
            network_ok=False,
            disk_free_gib=50.0,
            memory_mib=8192,
            conflicts=(),
            hyprland_sessions=(),
            existing_install=None,
            backlights=(),
            gpu_vendors=("intel",),
            batteries=(),
            root=Path("/"),
            offline=True,
            payload=payload_status,
        )
        return dataclasses.replace(base, **overrides)

    def test_offline_ready_payload_skips_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            repo = Path(tmp) / "checkout"
            write_upstream(repo, ["alpha", "beta"], backports=["alpha"])
            payload_root = write_payload(Path(tmp) / "payload")
            status = inspect_payload(payload_root, repo)
            report = evaluate(self.facts(home, status), load_profile())
            by_id = {check.check_id: check for check in report.checks}
            self.assertFalse(report.fatal, report.to_dict())
            self.assertEqual(by_id["network"].status, CheckStatus.SKIP)
            self.assertEqual(by_id["offline-payload"].status, CheckStatus.OK)
            self.assertTrue(report.facts.offline)
            decoded = json.loads(json.dumps(report.to_dict()))
            self.assertTrue(decoded["facts"]["offline"])
            self.assertTrue(decoded["facts"]["offline_payload"]["ready"])

    def test_offline_missing_payload_fails_preflight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            repo = Path(tmp) / "checkout"
            write_upstream(repo, ["alpha", "beta"])
            payload_root = write_payload(Path(tmp) / "payload", packages=("alpha",))
            status = inspect_payload(payload_root, repo)
            report = evaluate(self.facts(home, status), load_profile())
            self.assertTrue(report.fatal)
            by_id = {check.check_id: check for check in report.checks}
            self.assertEqual(by_id["offline-payload"].status, CheckStatus.FAIL)
            self.assertIn("missing repo package", by_id["offline-payload"].summary)

    def test_offline_low_disk_is_advisory_not_fatal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            repo = Path(tmp) / "checkout"
            write_upstream(repo, ["alpha", "beta"])
            payload_root = write_payload(Path(tmp) / "payload")
            status = inspect_payload(payload_root, repo)
            report = evaluate(
                self.facts(home, status, disk_free_gib=1.0), load_profile()
            )
            self.assertFalse(report.fatal, report.to_dict())
            by_id = {check.check_id: check for check in report.checks}
            self.assertEqual(by_id["disk"].status, CheckStatus.WARN)
            self.assertIn("no target-disk install stage", by_id["disk"].summary)

    def test_collect_facts_offline_does_not_probe_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / "home"
            home.mkdir()
            repo = root / "checkout"
            write_upstream(repo, ["alpha", "beta"])
            payload_root = write_payload(root / "payload")
            os_info = OsInfo(
                id="debian",
                version_id="13",
                codename="trixie",
                pretty_name="Debian GNU/Linux 13 (trixie)",
            )

            def forbidden(*args, **kwargs):
                raise AssertionError("network probe must not run in offline mode")

            runner = FakeRunner(lambda argv: result(argv))
            with mock.patch.object(
                preflight_module.hardware, "existing_install_journal", return_value=None
            ), mock.patch.object(
                preflight_module.hardware, "detect_os", return_value=os_info
            ), mock.patch.object(
                preflight_module.hardware, "detect_arch", return_value="amd64"
            ), mock.patch.object(
                preflight_module.hardware, "detect_package_activity", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "detect_held_package_locks", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "free_disk_gib", return_value=50.0
            ), mock.patch.object(
                preflight_module.hardware, "read_mem_total_mib", return_value=8192
            ), mock.patch.object(
                preflight_module.hardware, "detect_conflicting_desktops", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "detect_hyprland_sessions", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "detect_backlights", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "detect_gpu_vendors", return_value=()
            ), mock.patch.object(
                preflight_module.hardware, "detect_batteries", return_value=()
            ):
                facts = collect_facts(
                    privileges=privileges(home=str(home)),
                    runner=runner,  # type: ignore[arg-type]
                    profile=load_profile(),
                    state_dir=root / "state",
                    offline=True,
                    payload_path=payload_root,
                    repo_root=repo,
                    network_probe=forbidden,
                )
            self.assertTrue(facts.offline)
            self.assertFalse(facts.network_ok)
            self.assertIsNotNone(facts.payload)
            self.assertTrue(facts.payload.ready)
            self.assertNotIn(("apt-get",), [cmd[:1] for cmd in runner.commands])


class OfflineSystemStageTests(unittest.TestCase):
    POLICY = """\
alpha:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     1.0-1 500
        500 file:/opt/znertia/payload/repo ./ Packages
beta:
  Installed: (none)
  Candidate: 1.0-1
  Version table:
     1.0-1 500
        500 file:/opt/znertia/payload/repo ./ Packages
"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.repo = self.root / "checkout"
        write_upstream(self.repo, ["alpha", "beta"], backports=["alpha"])
        self.payload = write_payload(self.root / "payload")

    def _isolated_option_roots(self, runner: FakeRunner) -> set[Path]:
        roots: set[Path] = set()
        for command in runner.commands:
            for index, item in enumerate(command):
                if item == "-o" and index + 1 < len(command):
                    value = command[index + 1]
                    if value.startswith("Dir::Etc::sourcelist="):
                        source = Path(value.split("=", 1)[1])
                        # <root>/etc/apt/sources.list
                        roots.add(source.parents[2])
        return roots

    def test_offline_install_uses_isolated_flat_repo_and_cleans_up(self) -> None:
        state = {"installed": False}

        def handler(argv):
            if argv[0] == "dpkg-query":
                if state["installed"]:
                    return result(argv, stdout="install ok installed\n")
                return result(argv, returncode=1)
            if argv[0] == "apt-cache":
                return result(argv, stdout=self.POLICY)
            if argv[:2] == ("apt-get", "-s"):
                return result(argv)
            if argv[0] == "sudo":
                inner = argv[1:]
                if inner[0] == "apt-get" and "update" in inner:
                    return result(argv)
                if inner[0] == "apt-get" and "install" in inner:
                    state["installed"] = True
                    return result(argv)
            raise AssertionError(f"unexpected command {argv}")

        runner = FakeRunner(handler)
        report = run_system(
            repo_root=self.repo,
            runner=runner,  # type: ignore[arg-type]
            privileges=privileges(),
            logger=quiet(),
            offline=True,
            payload_path=self.payload,
        )
        self.assertTrue(report.offline)
        self.assertEqual(report.offline_repo, str(self.payload / "repo"))
        self.assertIsNone(report.target_release)
        self.assertTrue(report.updated)
        self.assertTrue(report.simulated)
        self.assertTrue(report.candidates_validated)
        self.assertEqual(report.install_order, ("alpha", "beta"))
        sudo_commands = [cmd for cmd in runner.commands if cmd[0] == "sudo"]
        self.assertTrue(sudo_commands)
        self.assertTrue(all(cmd[1] == "apt-get" for cmd in sudo_commands))
        self.assertFalse(
            any("-t" in cmd for cmd in runner.commands),
            "flat repo has no suite; -t must not be passed",
        )
        apt_commands = [
            cmd[1:] if cmd[0] == "sudo" else cmd
            for cmd in runner.commands
            if (cmd[0] == "apt-get" or (cmd[0] == "sudo" and cmd[1] == "apt-get")
                or cmd[0] == "apt-cache")
        ]
        self.assertTrue(apt_commands)
        for command in apt_commands:
            self.assertIn(
                "-o",
                command,
                f"APT command is not using isolated options: {command}",
            )
            self.assertTrue(
                any(item.startswith("Dir::Etc::sourcelist=") for item in command),
                command,
            )
        roots = self._isolated_option_roots(runner)
        self.assertEqual(len(roots), 1)
        for temp_root in roots:
            self.assertFalse(temp_root.exists(), f"temporary APT env leaked: {temp_root}")
            self.assertIn("znertia-offline-apt.", temp_root.name)
        # No source file under /etc/apt/sources.list.d was written by this stage.
        self.assertFalse(any("znertia-backports.list" in " ".join(c) for c in runner.commands))

    def test_offline_dry_run_never_sudo(self) -> None:
        def handler(argv):
            if argv[0] == "dpkg-query":
                return result(argv, returncode=1)
            if argv[0] == "apt-cache":
                return result(argv, stdout=self.POLICY)
            if argv[0] == "apt-get" and (
                "update" in argv
                or (len(argv) > 1 and argv[1] == "-s")
            ):
                return result(argv)
            raise AssertionError(f"unexpected command {argv}")

        runner = FakeRunner(handler)
        report = run_system(
            repo_root=self.repo,
            runner=runner,  # type: ignore[arg-type]
            privileges=privileges(),
            logger=quiet(),
            offline=True,
            payload_path=self.payload,
            dry_run=True,
        )
        self.assertTrue(report.offline)
        self.assertTrue(report.simulated)
        self.assertTrue(report.candidates_validated)
        self.assertIsNone(report.target_release)
        self.assertFalse(any(cmd[0] == "sudo" for cmd in runner.commands))
        roots = self._isolated_option_roots(runner)
        for temp_root in roots:
            self.assertFalse(temp_root.exists())
        self.assertFalse(
            any("sudo" in cmd for cmd in runner.commands)
        )

    def test_offline_incomplete_payload_fails_before_apt(self) -> None:
        write_payload(self.root / "broken", packages=("alpha",))
        runner = FakeRunner(
            lambda argv: result(argv, returncode=1)
            if argv[0] == "dpkg-query"
            else result(argv)
        )
        with self.assertRaises(PackageError) as raised:
            run_system(
                repo_root=self.repo,
                runner=runner,  # type: ignore[arg-type]
                privileges=privileges(),
                logger=quiet(),
                offline=True,
                payload_path=self.root / "broken",
            )
        self.assertIn("missing repo package", raised.exception.message)
        self.assertFalse(any("apt-get" in " ".join(cmd) for cmd in runner.commands))
        self.assertFalse(any("apt-cache" in " ".join(cmd) for cmd in runner.commands))


class OfflineRuntimeStageTests(unittest.TestCase):
    def _manifest_repo(self, root: Path, archive: Path, digest: str, name: str = "tool") -> Path:
        repo = root / "checkout"
        (repo / "bootstrap").mkdir(parents=True, exist_ok=True)
        header = """\
schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = []

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []
"""
        entry = runtime_manifest(
            [
                {
                    "name": name,
                    "command": "tool",
                    "url": archive.as_uri(),
                    "sha256": digest,
                    "archive": "tool.tar.gz",
                }
            ]
        )
        (repo / "bootstrap" / "upstream.toml").write_text(
            header + "\n" + entry, encoding="utf-8"
        )
        return repo

    def test_offline_runtime_installs_verified_local_archive_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.tar.gz"
            make_tar(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            # Use a nonexistent URL to prove offline mode never needs the network.
            repo = root / "checkout"
            (repo / "bootstrap").mkdir(parents=True)
            header = """\
schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = []

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []
"""
            (repo / "bootstrap" / "upstream.toml").write_text(
                header
                + "\n"
                + runtime_manifest(
                    [
                        {
                            "name": "tool",
                            "command": "tool",
                            "url": "http://127.0.0.1:9/never-fetched.tar.gz",
                            "sha256": digest,
                            "archive": "tool.tar.gz",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            payload = write_payload(
                root / "payload",
                packages=(),
                runtime_files={"tool.tar.gz": archive.read_bytes()},
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(
                repo_root=repo,
                home=home,
                logger=quiet(),
                offline=True,
                payload_path=payload,
            )
            self.assertEqual(report.installed, ["tool"])
            version = home / ".local/share/upstream/tool/1.0.0"
            self.assertTrue((version / "bin/tool").is_file())
            self.assertFalse((home / ".local/share/znertia/downloads").exists())

    def test_offline_runtime_missing_archive_fails_before_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.tar.gz"
            make_tar(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = self._manifest_repo(root, archive, digest)
            payload = write_payload(root / "payload", packages=(), runtime_files={})
            home = root / "home"
            home.mkdir()
            with self.assertRaises(IntegrityError) as raised:
                run_runtime(
                    repo_root=repo,
                    home=home,
                    logger=quiet(),
                    offline=True,
                    payload_path=payload,
                )
            self.assertIn("missing", str(raised.exception))
            self.assertFalse((home / ".local/share/upstream").exists())

    def test_offline_runtime_checksum_mismatch_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.tar.gz"
            make_tar(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = self._manifest_repo(root, archive, digest)
            payload = write_payload(
                root / "payload",
                packages=(),
                runtime_files={"tool.tar.gz": b"tampered"},
            )
            home = root / "home"
            home.mkdir()
            with self.assertRaises(IntegrityError) as raised:
                run_runtime(
                    repo_root=repo,
                    home=home,
                    logger=quiet(),
                    offline=True,
                    payload_path=payload,
                )
            self.assertIn("checksum mismatch", str(raised.exception))
            self.assertFalse((home / ".local/share/upstream").exists())

    def test_offline_runtime_verifies_all_pending_archives_up_front(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good = root / "good.tar.gz"
            make_tar(good)
            good_digest = hashlib.sha256(good.read_bytes()).hexdigest()
            bad = root / "bad.tar.gz"
            make_tar(bad)
            bad_digest = "0" * 64
            repo = root / "checkout"
            (repo / "bootstrap").mkdir(parents=True)
            header = (REPO_ROOT / "bootstrap" / "upstream.toml").read_text(encoding="utf-8")
            # Build a minimal two-entry manifest using the helper's format.
            minimal = """\
schema_version = 1
manifest_version = "test"
project = "znertia"

[policy]
require_checksums = true

[apt]
runtime = []

[apt.optional]
packages = []

[commands]
required = []

[commands.optional]
names = []

[warnings]
items = []
"""
            (repo / "bootstrap" / "upstream.toml").write_text(
                minimal
                + "\n"
                + runtime_manifest(
                    [
                        {
                            "name": "first",
                            "command": "first",
                            "url": good.as_uri(),
                            "sha256": good_digest,
                            "archive": "first.tar.gz",
                        },
                        {
                            "name": "second",
                            "command": "second",
                            "url": bad.as_uri(),
                            "sha256": bad_digest,
                            "archive": "second.tar.gz",
                        },
                    ]
                ),
                encoding="utf-8",
            )
            payload = write_payload(
                root / "payload",
                packages=(),
                runtime_files={
                    "first.tar.gz": good.read_bytes(),
                    "second.tar.gz": bad.read_bytes(),
                },
            )
            home = root / "home"
            home.mkdir()
            with self.assertRaises(IntegrityError):
                run_runtime(
                    repo_root=repo,
                    home=home,
                    logger=quiet(),
                    offline=True,
                    payload_path=payload,
                )
            self.assertFalse((home / ".local/share/upstream/first").exists())

    def test_offline_runtime_dry_run_verifies_local_archive_and_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "source.tar.gz"
            make_tar(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = self._manifest_repo(root, archive, digest)
            payload = write_payload(
                root / "payload",
                packages=(),
                runtime_files={"tool.tar.gz": archive.read_bytes()},
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(
                repo_root=repo,
                home=home,
                logger=quiet(),
                offline=True,
                payload_path=payload,
                dry_run=True,
            )
            self.assertEqual(report.planned, ["tool 1.0.0"])
            self.assertEqual(report.installed, [])
            self.assertFalse((home / ".local/share").exists())

            write_payload(
                root / "bad-payload",
                packages=(),
                runtime_files={"tool.tar.gz": b"tampered"},
            )
            with self.assertRaises(IntegrityError):
                run_runtime(
                    repo_root=repo,
                    home=home,
                    logger=quiet(),
                    offline=True,
                    payload_path=root / "bad-payload",
                    dry_run=True,
                )


class OfflineCliAndOrchestratorTests(unittest.TestCase):
    def test_parser_accepts_offline_and_payload_path(self) -> None:
        args = build_parser().parse_args(
            ["--offline", "--payload-path", "/tmp/payload"]
        )
        self.assertTrue(args.offline)
        self.assertEqual(args.payload_path, Path("/tmp/payload"))

    def test_payload_path_without_offline_is_usage_error(self) -> None:
        output = io.StringIO()
        with redirect_stderr(output):
            code = main(["--payload-path", "/tmp/payload"])
        self.assertEqual(code, 2)
        self.assertIn("--payload-path requires --offline", output.getvalue())

    def context(self, state_dir: Path, *, offline: bool, payload_path: Path | None) -> Context:
        return Context(
            repo_root=Path("/nonexistent-repo"),
            profile=load_profile(),
            channel="stable",
            logger=quiet(),
            runner=mock.Mock(),
            privileges=Privileges(
                euid=1000,
                is_root=False,
                target_user="fixture",
                target_uid=1000,
                target_home=Path("/home/fixture"),
                can_sudo=True,
                passwordless_sudo=True,
            ),
            state_dir=state_dir,
            offline=offline,
            payload_path=payload_path,
        )

    def test_run_preflight_only_forwards_offline_options(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = Path(tmp) / "payload"
            ctx = self.context(Path(tmp), offline=True, payload_path=payload)
            seen = {}

            def fake_preflight(**kwargs):
                seen.update(kwargs)
                return PreflightReport()

            with mock.patch(
                "installer.orchestrator.run_preflight", side_effect=fake_preflight
            ):
                code = run_preflight_only(ctx)
            self.assertEqual(code, 0)
            self.assertTrue(seen["offline"])
            self.assertEqual(seen["payload_path"], payload)
            self.assertEqual(seen["repo_root"], ctx.repo_root)

    def test_install_forwards_offline_options_to_all_network_stages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            payload = Path(tmp) / "payload"
            ctx = self.context(state_dir, offline=True, payload_path=payload)
            calls: list[tuple[str, dict]] = []

            def stage(name, value):
                def inner(**kwargs):
                    calls.append((name, kwargs))
                    return value

                return inner

            stack = [
                mock.patch(
                    "installer.orchestrator.run_preflight",
                    side_effect=stage("preflight", PreflightReport()),
                ),
                mock.patch(
                    "installer.orchestrator.run_system",
                    side_effect=stage(
                        "system", SystemReport(packages=(), already_installed=())
                    ),
                ),
                mock.patch(
                    "installer.orchestrator.run_runtime",
                    side_effect=stage("runtime", RuntimeReport()),
                ),
                mock.patch(
                    "installer.orchestrator.run_deploy",
                    side_effect=stage("deploy", DeployReport(plan=Plan())),
                ),
                mock.patch(
                    "installer.orchestrator.run_login",
                    side_effect=stage("login", LoginReport()),
                ),
            ]
            for patcher in stack:
                patcher.start()
                self.addCleanup(patcher.stop)

            code = run_install(ctx, dry_run=True)
            self.assertEqual(code, 0)
            by_name = dict(calls)
            for name in ("preflight", "system", "runtime"):
                self.assertTrue(by_name[name]["offline"], name)
                self.assertEqual(by_name[name]["payload_path"], payload, name)


if __name__ == "__main__":
    unittest.main()
