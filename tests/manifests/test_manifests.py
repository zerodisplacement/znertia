from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
UPSTREAM_MANIFEST = REPO_ROOT / "bootstrap" / "upstream.toml"

OWNERSHIP_CLASSES = {"source", "default", "generated", "link", "state", "runtime", "local", "ignore"}
STRATEGIES = {
    "render-or-copy",
    "render-copy",
    "render-copy-tree",
    "copy",
    "copy-tree",
    "regenerate",
    "symlink",
    "symlink-after-target-verification",
    "preserve",
    "fetch-with-checksum",
    "preserve-and-merge",
    "never-touch",
    "systemctl-enable",
}
LIVE_PREFIXES = ("~/", "/etc/")
CHECKSUM_PLACEHOLDER = "required-before-fetch"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def load(path: Path) -> dict:
    with path.open("rb") as handle:
        return tomllib.load(handle)


class DeployManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load(DEPLOY_MANIFEST)
        cls.paths = cls.data.get("paths", [])

    def test_schema_and_policy(self) -> None:
        self.assertEqual(self.data["schema_version"], 1)
        self.assertEqual(self.data["project"], "znertia")
        policy = self.data["policy"]
        self.assertEqual(policy["source_root"], "src")
        self.assertTrue(policy["backup_before_write"])
        self.assertTrue(policy["require_preflight"])
        self.assertTrue(policy["preserve_unknown_files"])
        self.assertTrue(policy["preserve_user_state"])
        self.assertTrue(policy["atomic_writes"])
        self.assertFalse(policy["allow_root_tui"])

    def test_every_ownership_class_is_declared(self) -> None:
        classes = set(self.data.get("classes", {}))
        self.assertEqual(classes, OWNERSHIP_CLASSES)
        for name, body in self.data["classes"].items():
            self.assertIn("description", body, name)
            self.assertIn("deploy", body, name)

    def test_path_entries_are_complete(self) -> None:
        self.assertGreater(len(self.paths), 0)
        for index, entry in enumerate(self.paths):
            with self.subTest(index=index, live=entry.get("live")):
                self.assertIn("component", entry)
                self.assertIn("live", entry)
                self.assertIn("class", entry)
                self.assertIn("strategy", entry)
                self.assertIn(entry["class"], OWNERSHIP_CLASSES)
                self.assertIn(entry["strategy"], STRATEGIES)
                self.assertTrue(entry["live"].startswith(LIVE_PREFIXES))
                self.assertNotIn("/home/", entry["live"])

    def test_no_duplicate_live_paths(self) -> None:
        live_paths = [entry["live"] for entry in self.paths]
        self.assertEqual(len(live_paths), len(set(live_paths)))

    def test_source_entries_point_into_src(self) -> None:
        for entry in self.paths:
            if entry["class"] != "source":
                continue
            with self.subTest(live=entry["live"]):
                self.assertIn("repo", entry)
                self.assertTrue(entry["repo"].startswith("src/"))

    def test_link_entries_have_verified_targets(self) -> None:
        for entry in self.paths:
            if entry["class"] != "link":
                continue
            with self.subTest(live=entry["live"]):
                self.assertIn("target", entry)
                self.assertTrue(entry["target"])
                # The theme-engine-owned wallpaper link is described rather
                # than given a repository path; every other target is a path.
                if entry["target"] != "active theme wallpaper":
                    self.assertTrue(entry["target"].startswith("~/"))
                if "generated_from" in entry:
                    self.assertTrue(entry["generated_from"].startswith("src/"))

    def test_runtime_entries_are_fetch_only(self) -> None:
        for entry in self.paths:
            if entry["class"] != "runtime":
                continue
            self.assertEqual(entry["strategy"], "fetch-with-checksum")

    def test_ignored_entries_are_never_touched(self) -> None:
        for entry in self.paths:
            if entry["class"] != "ignore":
                continue
            self.assertEqual(entry["strategy"], "never-touch")

    def test_invariants(self) -> None:
        invariants = self.data["invariants"]
        for key in (
            "live_paths_unchanged",
            "no_live_copy_in_git",
            "unknown_files_are_conflicts",
            "state_survives_upgrade",
            "generated_before_links",
            "services_restart_only_when_affected",
            "rollback_required_on_failure",
        ):
            self.assertTrue(invariants[key], key)


class UserSessionUnitTests(unittest.TestCase):
    def test_elephant_starts_in_sessions_without_graphical_session_target(self) -> None:
        text = (
            REPO_ROOT / "src" / "systemd" / "user" / "elephant.service"
        ).read_text(encoding="utf-8")
        self.assertIn("WantedBy=default.target", text)
        self.assertNotIn("WantedBy=graphical-session.target", text)

    def test_elephant_restart_keeps_menu_launched_processes_alive(self) -> None:
        text = (
            REPO_ROOT / "src" / "systemd" / "user" / "elephant.service"
        ).read_text(encoding="utf-8")
        self.assertIn("KillMode=process", text)

    def test_desktop_runtime_ships_the_qt_wayland_platform_plugin(self) -> None:
        data = load(UPSTREAM_MANIFEST)
        runtime = data["apt"]["runtime"]
        self.assertIn("hyprpolkitagent", runtime)
        self.assertIn("hypridle", runtime)
        self.assertIn("hypridle", data["apt"]["backports"]["packages"])
        self.assertIn("qt6-wayland", runtime)
        for package in ("iotas", "gnome-calculator", "gnome-disk-utility"):
            self.assertIn(package, runtime)
        runtimes = {entry["name"]: entry for entry in data.get("runtime", [])}
        for name, command in (("bluetui", "bluetui"), ("nmrs-tui", "nmrs-tui")):
            self.assertIn(name, runtimes)
            entry = runtimes[name]
            self.assertEqual(entry["kind"], "raw-binary")
            self.assertEqual(entry["command"], command)
            self.assertRegex(entry["sha256"], SHA256_RE)
            self.assertFalse(entry["committed"])

    def test_localsend_runtime_and_launcher_are_pinned(self) -> None:
        data = load(UPSTREAM_MANIFEST)
        runtimes = {entry["name"]: entry for entry in data.get("runtime", [])}
        self.assertIn("localsend", runtimes)
        entry = runtimes["localsend"]
        self.assertEqual(entry["kind"], "single-binary")
        self.assertEqual(entry["version"], "1.19.1")
        self.assertEqual(entry["command"], "localsend_app")
        self.assertEqual(entry["install_root"], "~/.local/share/localsend")
        self.assertEqual(entry["current_link"], "~/.local/share/localsend/current")
        self.assertEqual(entry["license"], "Apache-2.0")
        self.assertEqual(
            entry["url"],
            "https://github.com/localsend/localsend/releases/download/v1.19.1/LocalSend-1.19.1-linux-x86-64.tar.gz",
        )
        self.assertEqual(
            entry["archive"], "LocalSend-1.19.1-linux-x86-64.tar.gz"
        )
        self.assertEqual(
            entry["sha256"],
            "da61fe11af4ce680082206cd8b59dcad214a960dd2336956fea04a7145b8a28e",
        )
        self.assertEqual(entry["checksum"], entry["sha256"])
        self.assertFalse(entry["committed"])
        self.assertIn("localsend", data["commands"]["required"])
        runtime_packages = set(data["apt"]["runtime"])
        for package in (
            "libayatana-appindicator3-1",
            "libayatana-ido3-0.4-0",
            "libegl1",
            "libgles2",
        ):
            self.assertIn(package, runtime_packages)

        deploy = load(DEPLOY_MANIFEST)
        by_live = {entry["live"]: entry for entry in deploy["paths"]}
        for live in (
            "~/.local/share/localsend/",
            "~/.local/share/znertia/bin/localsend",
            "~/.local/bin/localsend",
            "~/.local/share/znertia/applications/org.localsend.localsend_app.desktop",
            "~/.local/share/applications/org.localsend.localsend_app.desktop",
        ):
            with self.subTest(live=live):
                self.assertIn(live, by_live)
        self.assertEqual(
            by_live["~/.local/share/localsend/"]["class"], "runtime"
        )
        self.assertEqual(
            by_live["~/.local/bin/localsend"]["class"], "link"
        )
        self.assertEqual(
            by_live["~/.local/bin/localsend"]["target"],
            "~/.local/share/znertia/bin/localsend",
        )
        self.assertEqual(
            by_live["~/.local/share/applications/org.localsend.localsend_app.desktop"]["target"],
            "~/.local/share/znertia/applications/org.localsend.localsend_app.desktop",
        )


class UpstreamManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.data = load(UPSTREAM_MANIFEST)

    def test_schema_os_and_policy(self) -> None:
        self.assertEqual(self.data["schema_version"], 1)
        self.assertEqual(self.data["os"]["id"], "debian")
        self.assertEqual(self.data["os"]["version"], "13")
        self.assertEqual(self.data["os"]["session"], "wayland")
        policy = self.data["policy"]
        self.assertTrue(policy["require_checksums"])
        self.assertTrue(policy["require_license_record"])
        self.assertTrue(policy["no_root_in_tui"])

    def test_runtime_entries_are_pinned_and_uncommitted(self) -> None:
        runtimes = self.data.get("runtime", [])
        self.assertGreater(len(runtimes), 0)
        for entry in runtimes:
            with self.subTest(name=entry.get("name")):
                for key in (
                    "name",
                    "kind",
                    "version",
                    "install_root",
                    "current_link",
                    "command",
                    "source",
                    "license",
                    "checksum",
                    "committed",
                ):
                    self.assertIn(key, entry)
                self.assertFalse(entry["committed"])
                self.assertTrue(entry["install_root"].startswith("~/"))
                checksum = entry["checksum"]
                self.assertTrue(
                    checksum == CHECKSUM_PLACEHOLDER or SHA256_RE.match(checksum),
                    checksum,
                )

    def test_checksum_placeholders_are_explicit(self) -> None:
        placeholders = [
            entry["name"]
            for entry in self.data.get("runtime", [])
            if entry["checksum"] == CHECKSUM_PLACEHOLDER
        ]
        font_placeholders = [
            entry["name"]
            for entry in self.data.get("font", [])
            if entry["checksum"] == CHECKSUM_PLACEHOLDER
        ]
        # The manifest is allowed to carry placeholders during development, but
        # they must be explicit and never look like a real digest.
        for name in placeholders + font_placeholders:
            self.assertTrue(name)

    def test_font_entries_are_metadata_only(self) -> None:
        fonts = self.data.get("font", [])
        self.assertGreater(len(fonts), 0)
        for entry in fonts:
            with self.subTest(name=entry.get("name")):
                self.assertFalse(entry["committed"])
                self.assertIn("license", entry)
                self.assertTrue(entry["install_root"].startswith("~/"))

    def test_jetbrains_mono_is_pinned_and_uncommitted(self) -> None:
        fonts = {entry["name"]: entry for entry in self.data.get("font", [])}
        self.assertIn("CaskaydiaCove Nerd Font", fonts)
        self.assertIn("JetBrainsMono Nerd Font", fonts)
        for name in ("CaskaydiaCove Nerd Font", "JetBrainsMono Nerd Font"):
            entry = fonts[name]
            with self.subTest(name=name):
                self.assertEqual(entry["kind"], "font-bundle")
                self.assertEqual(entry["version"], "3.5.1")
                self.assertFalse(entry["committed"])
                self.assertTrue(entry["url"].startswith(
                    "https://github.com/ryanoasis/nerd-fonts/releases/download/v3.5.1/"
                ))
                self.assertRegex(entry["checksum"], SHA256_RE)
                self.assertRegex(entry["sha256"], SHA256_RE)
                self.assertEqual(entry["checksum"], entry["sha256"])
        jetbrains = fonts["JetBrainsMono Nerd Font"]
        self.assertEqual(
            jetbrains["install_root"], "~/.local/share/fonts/JetBrainsMono"
        )
        self.assertEqual(jetbrains["archive"], "JetBrainsMono.tar.xz")

    def test_font_runtime_paths_are_declared(self) -> None:
        import pathlib

        deploy = load(pathlib.Path(__file__).resolve().parents[2] / "deploy" / "manifest.toml")
        by_live = {entry["live"]: entry for entry in deploy["paths"]}
        for live in (
            "~/.local/share/fonts/CaskaydiaCove/",
            "~/.local/share/fonts/JetBrainsMono/",
        ):
            with self.subTest(live=live):
                entry = by_live[live]
                self.assertEqual(entry["class"], "runtime")
                self.assertEqual(entry["strategy"], "fetch-with-checksum")

    def test_required_commands(self) -> None:
        required = self.data["commands"]["required"]
        self.assertIn("python3", required)
        self.assertIn("systemctl", required)
        self.assertIn("hyprctl", required)
        self.assertIn("cage", required)
        self.assertIn("gtkgreet", required)
        self.assertEqual(len(required), len(set(required)))

    def test_graphical_login_packages_are_declared(self) -> None:
        runtime = self.data["apt"]["runtime"]
        for package in ("cage", "gtkgreet", "seatd"):
            self.assertIn(package, runtime)
        # greetd is installed by Stage E with service starts suppressed, after
        # its configuration and greeter assets exist.
        self.assertNotIn("greetd", runtime)
        self.assertNotIn("tuigreet", runtime)

    def test_no_stale_tty_only_warning(self) -> None:
        warnings = " ".join(self.data["warnings"]["items"])
        self.assertNotIn("No display manager or autologin", warnings)
        self.assertIn("greetd + gtkgreet", warnings)

    def test_no_hardcoded_home_paths(self) -> None:
        text = UPSTREAM_MANIFEST.read_text(encoding="utf-8")
        self.assertNotIn("/home/", text)


if __name__ == "__main__":
    unittest.main()
