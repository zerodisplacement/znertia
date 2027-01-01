from __future__ import annotations

import tempfile
import tomllib
import unittest
from pathlib import Path

from deploy.system_layer import load_manifest, plan_system

REPO_ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = REPO_ROOT / "bootstrap" / "upstream.toml"
SYSTEM_MANIFEST = REPO_ROOT / "deploy" / "system-manifest.toml"
FLATHUB_REPO = REPO_ROOT / "system" / "flatpak" / "flathub.flatpakrepo"
BUILD = REPO_ROOT / "iso" / "scripts" / "build.sh"
VERIFY = REPO_ROOT / "iso" / "scripts" / "verify-iso.py"
LIVE_REMOTE = "/etc/flatpak/remotes.d/flathub.flatpakrepo"


class FlatpakIntegrationTests(unittest.TestCase):
    def test_flatpak_is_an_installed_package_and_required_command(self) -> None:
        upstream = tomllib.loads(UPSTREAM.read_text(encoding="utf-8"))
        self.assertIn("flatpak", upstream["apt"]["runtime"])
        self.assertIn("flatpak", upstream["commands"]["required"])

    def test_vendored_flathub_repo_defines_official_remote(self) -> None:
        text = FLATHUB_REPO.read_text(encoding="utf-8")
        self.assertIn("[Flatpak Repo]", text)
        self.assertIn("Url=https://dl.flathub.org/repo/", text)
        self.assertIn("GPGKey=", text)
        self.assertNotIn("Url=https://flathub.org\n", text)

    def test_system_manifest_installs_flathub_remote(self) -> None:
        manifest = tomllib.loads(SYSTEM_MANIFEST.read_text(encoding="utf-8"))
        entry = next(
            (item for item in manifest["files"] if item["live"] == LIVE_REMOTE),
            None,
        )
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry["source"], "system/flatpak/flathub.flatpakrepo")
        self.assertEqual(entry["strategy"], "override")
        self.assertEqual(entry["mode"], "0644")

        _, entries = load_manifest(REPO_ROOT)
        loaded = next(item for item in entries if item.live == LIVE_REMOTE)
        self.assertEqual(loaded.source, "system/flatpak/flathub.flatpakrepo")
        self.assertEqual(loaded.mode, 0o644)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = plan_system(
                REPO_ROOT,
                live_root=root,
                state_path=root / "state.json",
                timestamp="20270101T000000Z",
                entries=[loaded],
            )
            change = next(item for item in plan.changes if item.live == LIVE_REMOTE)
            self.assertEqual(change.action, "create")
            self.assertEqual(change.content, FLATHUB_REPO.read_bytes())

    def test_iso_build_and_verification_include_flathub_remote(self) -> None:
        build = BUILD.read_text(encoding="utf-8")
        self.assertIn("system/flatpak/flathub.flatpakrepo", build)
        self.assertIn(
            "config/includes.chroot/etc/flatpak/remotes.d/flathub.flatpakrepo",
            build,
        )
        verify = VERIFY.read_text(encoding="utf-8")
        self.assertIn("usr/share/znertia/system/flatpak/flathub.flatpakrepo", verify)
        self.assertIn("etc/flatpak/remotes.d/flathub.flatpakrepo", verify)


if __name__ == "__main__":
    unittest.main()
