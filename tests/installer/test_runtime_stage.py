from __future__ import annotations

import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import IntegrityError
from installer.lib.log import Logger
from installer.stages.runtime import (
    download_verified,
    extract_archive,
    run_runtime,
)

from .fakes import FakeRunner, result

HEADER = """\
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


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def runtime_entry(
    *,
    name: str = "tool",
    version: str = "1.0.0",
    url: str | None = None,
    sha256: str | None = None,
    checksum: str = "required-before-fetch",
    archive: str | None = None,
    kind: str = "binary-release",
    install_root: str = "~/.local/share/upstream/tool",
    current_link: str = "~/.local/share/upstream/tool/current",
    command: str = "tool",
    binary: str | None = None,
    strip_components: int = 0,
) -> str:
    lines = [
        "[[runtime]]",
        f'name = "{name}"',
        f'kind = "{kind}"',
        f'version = "{version}"',
        f'install_root = "{install_root}"',
        f'current_link = "{current_link}"',
        f'command = "{command}"',
        'source = "upstream-release"',
        'license = "MIT"',
        f'checksum = "{checksum}"',
        "committed = false",
        f"strip_components = {strip_components}",
    ]
    if url is not None:
        lines.append(f'url = "{url}"')
    if sha256 is not None:
        lines.append(f'sha256 = "{sha256}"')
    if archive is not None:
        lines.append(f'archive = "{archive}"')
    if binary is not None:
        lines.append(f'binary = "{binary}"')
    return "\n".join(lines) + "\n"


def font_entry(
    *,
    name: str = "Fixture Font",
    version: str = "1.0.0",
    url: str | None = None,
    sha256: str | None = None,
    archive: str | None = None,
    install_root: str = "~/.local/share/fonts/Fixture",
) -> str:
    lines = [
        "[[font]]",
        f'name = "{name}"',
        'kind = "font-bundle"',
        f'version = "{version}"',
        f'install_root = "{install_root}"',
        'source = "upstream-release"',
        'license = "OFL-1.1"',
        f'checksum = "{sha256 or "required-before-fetch"}"',
        "committed = false",
    ]
    if url is not None:
        lines.append(f'url = "{url}"')
    if sha256 is not None:
        lines.append(f'sha256 = "{sha256}"')
    if archive is not None:
        lines.append(f'archive = "{archive}"')
    return "\n".join(lines) + "\n"


def make_repo(root: Path, runtime: str = "") -> Path:
    (root / "bootstrap").mkdir(parents=True)
    (root / "bootstrap" / "upstream.toml").write_text(
        HEADER + "\n" + runtime, encoding="utf-8"
    )
    return root


def make_archive(
    path: Path,
    *,
    member: str = "bin/tool",
    mode: int = 0o755,
    payload: bytes = b"#!/bin/sh\nexit 0\n",
) -> None:
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo(member)
        info.size = len(payload)
        info.mode = mode
        tar.addfile(info, io.BytesIO(payload))


class DownloadTests(unittest.TestCase):
    def test_verified_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.bin"
            source.write_bytes(b"payload")
            digest = hashlib.sha256(b"payload").hexdigest()
            destination = root / "cache" / "source.bin"
            path = download_verified(source.as_uri(), digest, destination)
            self.assertEqual(path.read_bytes(), b"payload")
            self.assertFalse(destination.with_name("source.bin.part").exists())

    def test_checksum_mismatch_is_rejected_and_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.bin"
            source.write_bytes(b"payload")
            destination = root / "cache" / "source.bin"
            with self.assertRaises(IntegrityError):
                download_verified(source.as_uri(), "0" * 64, destination)
            self.assertFalse(destination.exists())
            self.assertFalse(destination.with_name("source.bin.part").exists())

    def test_bad_digest_is_rejected_before_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(IntegrityError):
                download_verified(
                    (root / "missing").as_uri(), "not-a-digest", root / "out"
                )


class ExtractTests(unittest.TestCase):
    def test_rejects_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "evil.tar.gz"
            make_archive(archive, member="../escape")
            with self.assertRaises(IntegrityError):
                extract_archive(archive, root / "out", kind="tar")
            self.assertFalse((root / "escape").exists())

    def test_strip_components(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "tool.tar.gz"
            make_archive(archive, member="tool-1.0.0/bin/tool")
            destination = root / "out"
            extract_archive(
                archive, destination, kind="tar", strip_components=1
            )
            self.assertTrue((destination / "bin" / "tool").is_file())


class RunRuntimeTests(unittest.TestCase):
    def test_unresolved_runtime_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = make_repo(root / "repo", runtime_entry())
            home = root / "home"
            home.mkdir()
            with self.assertRaises(IntegrityError) as raised:
                run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertIn("tool 1.0.0", str(raised.exception))
            self.assertFalse((home / ".local/share/znertia/downloads").exists())

    def test_verified_binary_release_is_extracted_and_linked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "tool.tar.gz"
            make_archive(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="tool.tar.gz",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(report.installed, ["tool"])
            version = home / ".local/share/upstream/tool/1.0.0"
            self.assertTrue((version / "bin" / "tool").is_file())
            current = home / ".local/share/upstream/tool/current"
            self.assertTrue(current.is_symlink())
            self.assertEqual(current.resolve(), version.resolve())

            second = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(second.skipped, ["tool"])

    def test_dry_run_plans_without_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "tool.tar.gz"
            make_archive(archive)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="tool.tar.gz",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(
                repo_root=repo, home=home, logger=quiet(), dry_run=True
            )
            self.assertEqual(report.planned, ["tool 1.0.0"])
            self.assertFalse((home / ".local/share/upstream/tool").exists())

    def test_bad_checksum_aborts_before_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "tool.tar.gz"
            make_archive(archive)
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    url=archive.as_uri(),
                    sha256="0" * 64,
                    archive="tool.tar.gz",
                ),
            )
            home = root / "home"
            home.mkdir()
            with self.assertRaises(IntegrityError):
                run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertFalse((home / ".local/share/upstream/tool").exists())

    def test_single_binary_is_renamed_and_versioned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "elephant.tar.gz"
            make_archive(
                archive,
                member="elephant-linux-amd64",
                payload=b"\x7fELF-elephant",
            )
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    name="elephant",
                    kind="single-binary",
                    version="2.2.1",
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="elephant.tar.gz",
                    install_root="~/.local/share/elephant",
                    current_link="~/.local/share/elephant/current",
                    command="elephant",
                    binary="elephant-linux-amd64",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(report.installed, ["elephant"])
            version = home / ".local/share/elephant/2.2.1"
            self.assertEqual(
                (version / "elephant").read_bytes(), b"\x7fELF-elephant"
            )
            self.assertEqual(
                oct((version / "elephant").stat().st_mode & 0o777), "0o755"
            )
            current = home / ".local/share/elephant/current"
            self.assertTrue(current.is_symlink())
            self.assertEqual(current.resolve(), version.resolve())
            second = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(second.skipped, ["elephant"])

    def test_raw_binary_runtime_is_installed_versioned_without_archive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / "bluetui-x86_64-linux-musl"
            binary.write_bytes(b"\x7fELF-bluetui")
            digest = hashlib.sha256(binary.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    name="bluetui",
                    kind="raw-binary",
                    version="0.8.3",
                    url=binary.as_uri(),
                    sha256=digest,
                    archive="bluetui-x86_64-linux-musl",
                    install_root="~/.local/share/bluetui",
                    current_link="~/.local/share/bluetui/current",
                    command="bluetui",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(report.installed, ["bluetui"])
            version = home / ".local/share/bluetui/0.8.3"
            installed = version / "bluetui"
            self.assertEqual(installed.read_bytes(), b"\x7fELF-bluetui")
            self.assertEqual(oct(installed.stat().st_mode & 0o777), "0o755")
            current = home / ".local/share/bluetui/current"
            self.assertTrue(current.is_symlink())
            self.assertEqual(current.resolve(), version.resolve())
            second = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(second.skipped, ["bluetui"])

    def test_single_binary_bundle_preserves_sibling_assets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "LocalSend.tar.gz"
            members = {
                "localsend_app": (b"\x7fELF-localsend", 0o755),
                "data/flutter_assets/assets/img/logo-256.png": (b"png", 0o644),
                "lib/libapp.so": (b"\x7fELF-lib", 0o644),
            }
            with tarfile.open(archive, "w:gz") as tar:
                for name, (payload, mode) in members.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    info.mode = mode
                    tar.addfile(info, io.BytesIO(payload))
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    name="localsend",
                    kind="single-binary",
                    version="1.19.1",
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="LocalSend.tar.gz",
                    install_root="~/.local/share/localsend",
                    current_link="~/.local/share/localsend/current",
                    command="localsend_app",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(report.installed, ["localsend"])
            version = home / ".local/share/localsend/1.19.1"
            self.assertEqual(
                (version / "localsend_app").read_bytes(), b"\x7fELF-localsend"
            )
            self.assertEqual(
                (version / "data/flutter_assets/assets/img/logo-256.png").read_bytes(),
                b"png",
            )
            self.assertEqual((version / "lib/libapp.so").read_bytes(), b"\x7fELF-lib")
            current = home / ".local/share/localsend/current"
            self.assertTrue(current.is_symlink())
            self.assertEqual(current.resolve(), version.resolve())
            second = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(second.skipped, ["localsend"])

    def test_provider_is_installed_to_its_target_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "menus.tar.gz"
            make_archive(
                archive,
                member="menus-linux-amd64.so",
                mode=0o644,
                payload=b"\x7fELF-provider",
            )
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                runtime_entry(
                    name="elephant-menus",
                    kind="provider",
                    version="2.22.1",
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="menus.tar.gz",
                    install_root="~/.config/elephant/providers",
                    current_link="~/.config/elephant/providers/menus.so",
                    command="menus.so",
                    binary="menus-linux-amd64.so",
                ),
            )
            home = root / "home"
            home.mkdir()
            report = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(report.installed, ["elephant-menus"])
            target = home / ".config/elephant/providers/menus.so"
            self.assertEqual(target.read_bytes(), b"\x7fELF-provider")
            self.assertEqual(oct(target.stat().st_mode & 0o777), "0o644")
            second = run_runtime(repo_root=repo, home=home, logger=quiet())
            self.assertEqual(second.skipped, ["elephant-menus"])

    def test_font_bundle_is_extracted_and_font_cache_refreshed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "font.tar.xz"
            payload = b"fake-ttf"
            with tarfile.open(archive, "w:xz") as tar:
                info = tarfile.TarInfo("Fixture.ttf")
                info.size = len(payload)
                tar.addfile(info, io.BytesIO(payload))
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            repo = make_repo(
                root / "repo",
                font_entry(
                    url=archive.as_uri(),
                    sha256=digest,
                    archive="font.tar.xz",
                ),
            )
            home = root / "home"
            home.mkdir()
            runner = FakeRunner(lambda argv: result(argv))
            report = run_runtime(
                repo_root=repo, home=home, logger=quiet(), runner=runner
            )
            self.assertEqual(report.installed, ["Fixture Font"])
            self.assertTrue(
                (home / ".local/share/fonts/Fixture/Fixture.ttf").is_file()
            )
            self.assertTrue(
                any(command[:2] == ("fc-cache", "-f") for command in runner.commands)
            )

    def test_unresolved_font_fails_closed_before_download(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = make_repo(root / "repo", font_entry())
            home = root / "home"
            home.mkdir()
            runner = FakeRunner(lambda argv: result(argv))
            with self.assertRaises(IntegrityError) as raised:
                run_runtime(
                    repo_root=repo, home=home, logger=quiet(), runner=runner
                )
            self.assertIn("Fixture Font", str(raised.exception))
            self.assertFalse(
                (home / ".local/share/znertia/downloads").exists()
            )


if __name__ == "__main__":
    unittest.main()
