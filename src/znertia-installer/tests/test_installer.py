"""Offline tests for parsers and UI logic. No network or package operations."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

TEST_ROOT = tempfile.mkdtemp(prefix="znertia-tests-")
os.environ["XDG_CACHE_HOME"] = os.path.join(TEST_ROOT, "cache")
os.environ["XDG_STATE_HOME"] = os.path.join(TEST_ROOT, "state")

from znertia_installer import cache, theme  # noqa: E402
import znertia_installer.app as app_module  # noqa: E402
from znertia_installer.app import (  # noqa: E402
    SECTIONS,
    SEARCH_PREFIX,
    SECTION_DESCRIPTIONS,
    SECTION_TITLES,
    InstallerApp,
    clip,
    compute_layout,
    detail_rows,
    info_label_width,
    kind_label,
    package_info_rows,
    search_query_view,
    section_action_hints,
)
from znertia_installer.backends import apt as apt_module  # noqa: E402
from znertia_installer.backends.apt import (  # noqa: E402
    AptBackend,
    classify_package,
    is_app_candidate,
    is_catalogue_package,
    package_from_fields,
    package_role,
    parse_deb822,
    parse_transaction,
    parse_updates,
)
from znertia_installer.backends.flatpak import (  # noqa: E402
    choose_runtime_rows,
    clean_size,
    excluded_id,
    parse_remote_rows,
    parse_update_rows,
    runtime_from_row,
    runtime_ref,
)
from znertia_installer.backends.flatpak import parse_appstream  # noqa: E402
from znertia_installer.model import Package  # noqa: E402
from znertia_installer.runner import CommandResult  # noqa: E402


DEB822 = """\
Package: demo-app
Version: 1.2-3
Section: editors
Priority: optional
Installed-Size: 4242
Homepage: https://example.org
Maintainer: Example <dev@example.org>
Tag: interface::graphical, role::program
Description: A demo application
 Longer description here.

Package: libdemo-dev
Version: 1.2-3
Section: libdevel
Priority: optional
Description: development files

"""


class AptParserTests(unittest.TestCase):
    def test_parse_and_filter(self):
        paragraphs = parse_deb822(DEB822)
        self.assertEqual(len(paragraphs), 2)
        candidates = [p for p in paragraphs if is_app_candidate(p)]
        self.assertEqual([p["Package"] for p in candidates], ["demo-app"])
        self.assertEqual(classify_package(candidates[0]), "APP")

    def test_full_catalogue_never_filters(self):
        paragraphs = parse_deb822(DEB822)
        self.assertTrue(all(is_catalogue_package(p) for p in paragraphs))
        self.assertEqual([p["Package"] for p in paragraphs], ["demo-app", "libdemo-dev"])
        lib = package_from_fields(paragraphs[1])
        self.assertEqual(lib.role, "DEV")
        self.assertTrue(lib.is_low_level)
        self.assertFalse(package_from_fields(paragraphs[0]).is_low_level)
        self.assertEqual(package_role({"Package": "font-dejavu-core", "Section": "fonts"}), "FONT")

    def test_updates(self):
        text = "Inst demo-app [1.2-3] (1.3-1 trixie-updates [amd64])\nConf demo-app\n"
        known = {"demo-app": Package(backend="apt", id="demo-app", name="demo-app")}
        updates = parse_updates(text, known)
        self.assertEqual(len(updates), 1)
        self.assertEqual(updates[0].installed_version, "1.2-3")
        self.assertEqual(updates[0].version, "1.3-1")
        self.assertTrue(updates[0].is_update)

    def test_transaction(self):
        text = """\
Reading package lists... Done
The following NEW packages will be installed:
  demo-app extra-dep
0 upgraded, 2 newly installed, 0 to remove and 0 not upgraded.
Need to get 1,234 kB of archives.
After this operation, 4,242 kB of additional disk space will be used.
"""
        lines, new, upgrade, remove, not_upgraded, warning = parse_transaction(text)
        self.assertEqual((new, upgrade, remove, not_upgraded), (2, 0, 0, 0))
        self.assertIn("NEW     demo-app extra-dep", lines)
        self.assertEqual(len([line for line in lines if line.startswith("Need to get")]), 1)
        self.assertEqual(warning, "")

    def test_desktop_entry_marks_installed_app(self):
        backend = AptBackend()
        output = "desktop-app\t1.0\tii\tgraphics\tGUI app\t\texample\t100\n"
        result = CommandResult(["dpkg-query"], 0, output, "")
        original_run = apt_module.run
        apt_module.run = lambda *args, **kwargs: result
        backend._desktop_map = lambda: {"desktop-app"}  # type: ignore[method-assign]
        try:
            backend.refresh_installed()
        finally:
            apt_module.run = original_run
        package = next(pkg for pkg in backend.installed() if pkg.id == "desktop-app")
        self.assertEqual(package.kind, "APP")
        self.assertTrue(package.installed)


class FlatpakParserTests(unittest.TestCase):
    def test_remote_rows(self):
        row = parse_remote_rows("org.example.App\tExample\t1.0\tstable\t685.2 MB\t1.2 GB\n")[0]
        self.assertEqual(row["application"], "org.example.App")
        self.assertEqual(row["branch"], "stable")
        self.assertNotIn("\u00a0", row["download_size"])

    def test_size_locale(self):
        self.assertEqual(clean_size("15.6?MB"), "15.6 MB")
        self.assertEqual(clean_size("1.2?GB"), "1.2 GB")

    def test_filters(self):
        self.assertTrue(excluded_id("org.freedesktop.Platform.BaseApp"))
        self.assertTrue(excluded_id("org.freedesktop.GlxInfo"))
        self.assertFalse(excluded_id("org.example.App"))

    def test_runtime_dedupe_keeps_each_branch(self):
        rows = parse_remote_rows(
            "org.freedesktop.Platform\tPlatform\t1\t26.08\t1 MB\t2 MB\n"
            "org.freedesktop.Platform\tPlatform\t1\t25.08\t1 MB\t2 MB\n"
            "org.freedesktop.Platform\tPlatform\t1\t26.08\t1 MB\t2 MB\n"
        )
        chosen = choose_runtime_rows(rows)
        self.assertEqual(len(chosen), 2)
        self.assertIn(("org.freedesktop.Platform", "26.08"), chosen)
        self.assertIn(("org.freedesktop.Platform", "25.08"), chosen)

    def test_runtime_ref_and_key(self):
        runtime = runtime_from_row(
            {
                "application": "org.freedesktop.Platform",
                "name": "Platform",
                "version": "1",
                "branch": "26.08",
                "download_size": "",
                "installed_size": "",
            },
            "user",
            "flathub",
        )
        other_branch = Package(**{**runtime.__dict__, "branch": "25.08"})
        self.assertEqual(runtime_ref(runtime), "org.freedesktop.Platform//26.08")
        self.assertNotEqual(runtime.key, other_branch.key)
        self.assertTrue(runtime.is_runtime)

    def test_updates(self):
        rows = parse_update_rows("org.example.App\t2.0\tstable\n")
        self.assertEqual(rows["org.example.App"]["version"], "2.0")

    def test_appstream_localization(self):
        path = os.path.join(TEST_ROOT, "appstream.xml.gz")
        import gzip

        xml = """\
<components version="0.14">
  <component type="desktop-application">
    <id>org.example.App</id>
    <name>Example</name>
    <name xml:lang="fr">Exemple</name>
    <summary>A demo</summary>
    <project_license>MIT</project_license>
    <developer_name>Example Dev</developer_name>
    <url type="homepage">https://example.org</url>
    <categories><category>Utility</category></categories>
  </component>
</components>
"""
        with gzip.open(path, "wb") as handle:
            handle.write(xml.encode())
        data = parse_appstream(__import__("pathlib").Path(path))
        self.assertEqual(data["org.example.App"]["name"], "Example")
        self.assertEqual(data["org.example.App"]["developer"], "Example Dev")
        self.assertEqual(data["org.example.App"]["license"], "MIT")


class CacheTests(unittest.TestCase):
    def test_roundtrip(self):
        cache.save_json("probe.json", {"value": 42})
        self.assertEqual(cache.load_json("probe.json"), {"value": 42})
        self.assertIsNotNone(cache.cache_age("probe.json"))

    def test_full_cache_validity_checks_nested_role(self):
        import time

        data = {
            "built_at": time.time(),
            "packages": [{"id": "libfoo", "extra": {"role": "LIBRARY"}}],
        }
        self.assertTrue(AptBackend._cache_valid(data, "role", in_extra=True))
        self.assertFalse(AptBackend._cache_valid(data, "role"))


class UILogicTests(unittest.TestCase):
    def setUp(self):
        self.app = InstallerApp(None)
        self.app.discover = [
            Package(backend="apt", id="demo-app", name="Demo", kind="APP"),
            Package(backend="flatpak", id="org.demo.App", name="Demo", kind="APP"),
            Package(backend="apt", id="demo-tool", name="Demo Tool", kind="TOOL"),
        ]
        self.app.all_packages = [
            Package(backend="apt", id="libfoo-dev", name="libfoo-dev", kind="PKG", extra={"role": "DEV", "low_level": True}),
            *self.app.discover,
        ]
        self.app.runtimes = [
            Package(
                backend="flatpak",
                id="org.freedesktop.Platform",
                name="Freedesktop Platform",
                branch="26.08",
                kind="RUNTIME",
                extra={"runtime": True, "role": "RUNTIME", "low_level": True},
            )
        ]
        self.app.installed = [self.app.discover[0]]
        self.app.updates = []
        self.app._data_version += 1

    def test_type_filter_cycles(self):
        self.app.cycle_type_filter()
        self.assertEqual(self.app.type_filter, "app")
        self.assertEqual(len(self.app.filtered()), 2)
        self.app.cycle_type_filter()
        self.assertEqual(self.app.type_filter, "tool")
        self.assertEqual(len(self.app.filtered()), 1)
        self.app.cycle_type_filter()
        self.assertEqual(self.app.type_filter, "all")
        self.assertEqual(len(self.app.filtered()), 3)

    def test_search(self):
        self.app.query = "tool"
        self.assertEqual([p.id for p in self.app.filtered()], ["demo-tool"])

    def test_view_switching_and_counts(self):
        self.assertEqual(len(self.app.section_packages()), 3)
        self.app.change_section(1)
        self.assertEqual(self.app.section, "all")
        self.assertEqual(len(self.app.section_packages()), 4)
        self.app.change_section(1)
        self.assertEqual(self.app.section, "runtimes")
        self.assertEqual(len(self.app.section_packages()), 1)
        status = self.app.ready_status(width=160)
        self.assertIn("ALL PACKAGES 4", status)
        self.assertIn("RUNTIMES 1", status)
        self.assertIn("DISCOVER 3", status)

    def test_all_packages_search_and_kind_filter(self):
        self.app.section = "all"
        self.app.query = "libfoo"
        self.assertEqual([p.id for p in self.app.filtered()], ["libfoo-dev"])
        self.app.query = ""
        self.app.type_filter = "app"
        self.assertEqual(
            [p.id for p in self.app.filtered()],
            ["demo-app", "org.demo.App"],
        )
        self.app.type_filter = "all"

    def test_key_normalization(self):
        self.app.search_focus = True
        self.app.handle_key("\n")
        self.assertFalse(self.app.search_focus)
        self.app.modal = {"type": "help", "scroll": 0}
        self.app.handle_key("\x1b")
        self.assertIsNone(self.app.modal)

    def test_helpers(self):
        self.assertEqual(clip("abcdef", 4), "abc…")
        self.assertEqual(kind_label("TOOL"), "command-line tool")

    def test_long_search_query_keeps_the_newest_text_visible(self):
        query = "libmono-system-runtime-serialization-formatters-soap4.0-cil"
        shown = search_query_view(query, 20)
        self.assertEqual(len(shown), 20)
        self.assertTrue(shown.startswith("…"))
        self.assertTrue(query.endswith(shown[1:]))
        self.assertEqual(search_query_view("firefox", 20), "firefox")
        self.assertEqual(search_query_view(query, 1), "l")


class PresentationTests(unittest.TestCase):
    def test_detail_rows_use_only_available_metadata(self):
        apt = Package(
            backend="apt",
            id="demo",
            name="Demo",
            version="1.0",
            section="utils",
            origin="Debian",
            extra={"depends": "libc6 (>= 2.39)", "recommends": "demo-data"},
        )
        labels = {label for label, _, _ in detail_rows(apt, 70)}
        self.assertIn("REPOSITORY", labels)
        self.assertIn("SECTION", labels)
        self.assertIn("DEPENDS", labels)
        self.assertIn("RECOMMENDS", labels)
        self.assertNotIn("ARCHITECTURE", labels)

        flatpak = Package(
            backend="flatpak",
            id="org.demo.App",
            name="Demo",
            section="Utility;Development",
            origin="flathub",
            branch="stable",
        )
        labels = {label for label, _, _ in detail_rows(flatpak, 70)}
        self.assertIn("CATEGORIES", labels)
        self.assertIn("BRANCH", labels)
        self.assertNotIn("DEPENDS", labels)
        self.assertNotIn("SECTION", labels)

    def test_low_level_warning_and_role(self):
        library = Package(
            backend="apt",
            id="libfoo",
            name="libfoo",
            section="libs",
            kind="PKG",
            extra={"role": "LIBRARY", "low_level": True},
        )
        labels = {label for label, _, _ in detail_rows(library, 70)}
        self.assertIn("ROLE", labels)
        self.assertIn("WARNING", labels)

    def test_info_scroll_and_selection_reset(self):
        app = InstallerApp(None)
        app.discover = [
            Package(
                backend="apt",
                id="long",
                name="Long",
                extra={"depends": "dependency "*40},
            ),
            Package(backend="flatpak", id="org.demo.App", name="Demo"),
        ]
        app._data_version += 1
        app._preview_scroll = 7
        app.handle_key("j")
        self.assertEqual(app._preview_scroll, 0)
        app.handle_key("]")
        self.assertEqual(app._preview_scroll, 5)

    def test_key_hints_follow_state(self):
        app = InstallerApp(None)
        self.assertIn("SEARCH", app.key_hints(100))
        app.search_focus = True
        self.assertIn("ACCEPT", app.key_hints(100))
        app.search_focus = False
        app.modal = {"type": "confirm"}
        self.assertIn("CONFIRM", app.key_hints(100))

    def test_action_hints_come_from_one_source(self):
        self.assertEqual(section_action_hints("discover"), "I INSTALL  X REMOVE  U UPDATE")
        self.assertEqual(section_action_hints("runtimes", compact=True), "I/X")
        self.assertEqual(section_action_hints("updates", compact=True), "U")
        self.assertEqual(SEARCH_PREFIX, "› ")

    def test_key_hints_fit_width_and_keep_section_actions(self):
        app = InstallerApp(None)
        for section in SECTIONS:
            app.section = section
            for width in (70, 92, 118, 140, 160):
                self.assertLessEqual(len(app.key_hints(width)), width)
            self.assertIn(section_action_hints(section, compact=True), app.key_hints(100))
            self.assertIn(section_action_hints(section), app.key_hints(160))

    def test_layout_is_well_formed_at_supported_sizes(self):
        for height, width in ((34, 120), (31, 112), (24, 80), (20, 70)):
            layout = compute_layout(height, width)
            self.assertEqual(layout.height, height)
            self.assertEqual(layout.width, width)
            self.assertGreater(layout.sidebar_width, 0)
            self.assertLess(layout.divider_x, layout.content_x)
            self.assertGreater(layout.content_width, 0)
            self.assertGreaterEqual(layout.list_bottom, layout.list_top)
            self.assertLess(layout.list_bottom, layout.info_top)
            self.assertEqual(layout.info_bottom, layout.body_bottom)
            self.assertEqual(layout.footer_y, height - 2)
            self.assertLessEqual(layout.info_bottom, layout.footer_rule)
        wide = compute_layout(34, 120)
        narrow = compute_layout(20, 70)
        self.assertTrue(wide.sidebar_labels)
        self.assertFalse(narrow.sidebar_labels)
        self.assertFalse(wide.compact)
        self.assertTrue(narrow.compact)

    def test_views_have_titles_and_descriptions(self):
        self.assertEqual(set(SECTION_TITLES), set(SECTIONS))
        self.assertEqual(set(SECTION_DESCRIPTIONS), set(SECTIONS))
        for text in (*SECTION_TITLES.values(), *SECTION_DESCRIPTIONS.values()):
            self.assertTrue(text)
            self.assertNotEqual(text, text.upper())

    def test_info_label_gutter_fits_primary_labels(self):
        for width in (55, 64, 76, 110):
            self.assertGreaterEqual(info_label_width(width), len("Description"))

    def test_package_info_rows_use_title_case_and_available_data(self):
        package = Package(
            backend="apt",
            id="demo",
            name="Demo",
            version="1.0",
            section="utils",
            origin="Debian",
            summary="A demo",
            installed_size="4.2 MB",
            extra={"depends": "libc6 (>= 2.39)"},
        )
        labels = [label for label, _, _ in package_info_rows(package, 76) if label]
        self.assertIn("Description", labels)
        self.assertIn("Repository", labels)
        self.assertIn("Version", labels)
        self.assertIn("Depends", labels)
        self.assertNotIn("License", labels)
        self.assertNotIn("ARCHITECTURE", labels)

    def test_update_info_row_shows_version_transition(self):
        package = Package(
            backend="apt",
            id="demo",
            name="Demo",
            version="2.0",
            installed_version="1.0",
            installed=True,
            status="update",
        )
        rows = package_info_rows(package, 76)
        version = next(value for label, value, _ in rows if label == "Version")
        self.assertIn("1.0", version)
        self.assertIn("2.0", version)
        self.assertIn("→", version)

    def test_invalid_action_surfaces_a_footer_notice(self):
        app = InstallerApp(None)
        app.section = "installed"
        app.handle_key("i")
        self.assertTrue(app.notice)
        app.handle_key("j")
        self.assertEqual(app.notice, "")

    def test_source_failure_has_an_error_state(self):
        app = InstallerApp(None)
        app.warnings = ["Flatpak: remote unavailable"]
        app.loading = False
        app.query = ""
        app.section = "discover"
        app.discover = []
        rendered: list[str] = []
        layout = compute_layout(34, 120)
        app.put_centered = (  # type: ignore[method-assign]
            lambda _y, _x, _width, text, _attributes: rendered.append(text)
        )
        app.put = lambda *_args, **_kwargs: None  # type: ignore[method-assign]
        with (
            patch.object(app_module, "attr", lambda _name: 0),
            patch.object(app_module, "bold", lambda _name: 0),
        ):
            app.draw_list_state(layout, app.discover)
        body = "\n".join(rendered)
        self.assertIn("Couldn’t load packages", body)
        self.assertIn("r to retry", body)


class FakeThemeEngine:
    ALLOWED_THEMES = ("nord", "everforest")

    def __init__(self, active: str):
        self.active = active

    def read_theme_id(self) -> str:
        return self.active

    def load_palette(self, theme_id: str) -> dict:
        repo = Path(__file__).resolve().parents[3]
        path = repo / "src" / "theme-system" / "themes" / theme_id / "colors.toml"
        return tomllib.loads(path.read_text(encoding="utf-8"))


class ThemeSyncTests(unittest.TestCase):
    def setUp(self):
        self.original_engine = theme._engine_cache

    def tearDown(self):
        theme._engine_cache = self.original_engine

    def test_nord_active_palette(self):
        theme._engine_cache = FakeThemeEngine("nord")
        signature, roles, name, source = theme._snapshot()
        self.assertEqual(source, "theme-system")
        self.assertEqual(name, "Nord")
        self.assertEqual(roles["bg"], "#2E3440")
        self.assertEqual(roles["fg"], "#D8DEE9")
        self.assertEqual(roles["surface"], "#3B4252")
        self.assertEqual(roles["selection_bg"], "#434C5E")
        self.assertEqual(roles["accent"], "#88C0D0")
        self.assertEqual(roles["muted"], "#4C566A")
        self.assertEqual(roles["border"], "#4C566A")
        self.assertEqual(signature[1], "nord")

    def test_everforest_active_palette(self):
        theme._engine_cache = FakeThemeEngine("everforest")
        signature, roles, name, source = theme._snapshot()
        self.assertEqual(source, "theme-system")
        self.assertEqual(name, "Everforest")
        self.assertEqual(roles["bg"], "#2D353B")
        self.assertEqual(roles["fg"], "#D3C6AA")
        self.assertEqual(roles["surface"], "#343F44")
        self.assertEqual(roles["selection_bg"], "#3D484D")
        self.assertEqual(roles["accent"], "#7FBBB3")
        self.assertEqual(roles["muted"], "#9DA9A0")
        self.assertEqual(roles["border"], "#475258")
        self.assertEqual(signature[1], "everforest")

    def test_window_pairs_keep_terminal_background(self):
        self.assertEqual(theme.PAIR_ROLES["window"], ("fg", "transparent"))
        self.assertEqual(theme.PAIR_ROLES["window_accent"], ("accent", "transparent"))
        self.assertEqual(theme.PAIR_ROLES["window_active"], ("border_active", "transparent"))
        theme._engine_cache = FakeThemeEngine("nord")
        self.assertEqual(theme._snapshot()[1]["transparent"], -1)

    def test_theme_change_signature(self):
        theme._engine_cache = FakeThemeEngine("nord")
        first = theme._snapshot()[0]
        theme._engine_cache = FakeThemeEngine("everforest")
        second = theme._snapshot()[0]
        self.assertNotEqual(first, second)

    def test_engine_unavailable_fallback(self):
        theme._engine_cache = theme._ENGINE_MISSING
        signature, roles, name, source = theme._snapshot()
        self.assertEqual(source, "fallback")
        self.assertEqual(name, "terminal-default")
        self.assertEqual(signature, ("unavailable",))
        self.assertTrue(all(isinstance(value, int) for value in roles.values()))

    def test_pair_roles_are_covered(self):
        theme._engine_cache = FakeThemeEngine("everforest")
        roles = theme._snapshot()[1]
        for foreground, background in theme.PAIR_ROLES.values():
            self.assertIn(foreground, roles)
            self.assertIn(background, roles)

    def test_rgb_to_256(self):
        color = theme.rgb_to_256("#2E3440")
        self.assertIsInstance(color, int)
        self.assertTrue(16 <= color <= 255)
        self.assertEqual(color, theme.rgb_to_256("#2E3440"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
