from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from deploy.manifest import ManifestError, expand_path, load_manifest

from .helpers import make_fixture, write_manifest


class ManifestTests(unittest.TestCase):
    def test_fixture_manifest_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, manifest = make_fixture(Path(tmp))
            self.assertEqual(manifest.schema_version, 1)
            self.assertEqual(manifest.manifest_version, "test-1")
            self.assertTrue(manifest.policy.atomic_writes)
            self.assertEqual(len(manifest.paths), 10)
            self.assertEqual(manifest.paths[0].component, "config")

    def test_expand_path_only_expands_home(self) -> None:
        home = Path("/home/test")
        self.assertEqual(expand_path("~/a", home), home / "a")
        self.assertEqual(expand_path("~", home), home)
        self.assertEqual(expand_path("/etc/fstab", home), Path("/etc/fstab"))

    def test_duplicate_live_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            write_manifest(
                repo,
                """
[[paths]]
component = "a"
live = "~/.config/a"
repo = "src/a"
class = "source"
strategy = "copy"

[[paths]]
component = "b"
live = "~/.config/a"
repo = "src/b"
class = "source"
strategy = "copy"
""",
            )
            with self.assertRaises(ManifestError):
                load_manifest(repo / "deploy" / "manifest.toml")

    def test_hardcoded_home_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            write_manifest(
                repo,
                """
[[paths]]
component = "a"
live = "/home/rayllith/.config/a"
repo = "src/a"
class = "source"
strategy = "copy"
""",
            )
            with self.assertRaises(ManifestError):
                load_manifest(repo / "deploy" / "manifest.toml")

    def test_unknown_class_and_strategy_are_rejected(self) -> None:
        cases = (
            'class = "made-up"\nstrategy = "copy"',
            'class = "source"\nstrategy = "made-up"',
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            for index, body in enumerate(cases):
                with self.subTest(index=index):
                    write_manifest(
                        repo,
                        f"""
[[paths]]
component = "a"
live = "~/.config/a{index}"
repo = "src/a"
{body}
""",
                    )
                    with self.assertRaises(ManifestError):
                        load_manifest(repo / "deploy" / "manifest.toml")

    def test_source_without_repo_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            write_manifest(
                repo,
                """
[[paths]]
component = "a"
live = "~/.config/a"
class = "source"
strategy = "copy"
""",
            )
            with self.assertRaises(ManifestError):
                load_manifest(repo / "deploy" / "manifest.toml")

    def test_runtime_must_fetch_with_checksum(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            write_manifest(
                repo,
                """
[[paths]]
component = "runtime"
live = "~/.local/share/upstream/"
class = "runtime"
strategy = "copy"
""",
            )
            with self.assertRaises(ManifestError):
                load_manifest(repo / "deploy" / "manifest.toml")

    def test_state_must_be_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            write_manifest(
                repo,
                """
[[paths]]
component = "state"
live = "~/.local/state/app/"
class = "state"
strategy = "copy-tree"
""",
            )
            with self.assertRaises(ManifestError):
                load_manifest(repo / "deploy" / "manifest.toml")

    def test_missing_policy_section_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.toml"
            path.write_text("schema_version = 1\n", encoding="utf-8")
            with self.assertRaises(ManifestError):
                load_manifest(path)


if __name__ == "__main__":
    unittest.main()
