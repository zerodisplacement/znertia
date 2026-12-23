from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from deploy.engine import ordered
from deploy.manifest import load_manifest
from deploy.plan import Action, Planner
from deploy.render import build_tokens

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"


class RepositoryManifestPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = load_manifest(MANIFEST)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        cls.home.mkdir()
        cls.tokens = build_tokens(
            cls.home,
            env={
                "HOME": str(cls.home),
                "XDG_CONFIG_HOME": str(cls.home / ".config"),
                "LANG": "C.UTF-8",
                "USER": "fixture",
            },
            root=cls.home,
        )
        cls.plan = Planner(
            cls.manifest,
            repo_root=REPO_ROOT,
            home=cls.home,
            tokens=cls.tokens,
        ).plan()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_every_source_exists_and_plan_is_unconflicted(self) -> None:
        self.assertFalse(self.plan.fatal)
        self.assertFalse(self.plan.conflicts)
        self.assertFalse(self.plan.missing_sources)
        self.assertGreater(len(self.plan.operations), 100)

    def test_all_declared_source_files_exist(self) -> None:
        for entry in self.manifest.paths:
            if entry.cls != "source":
                continue
            with self.subTest(live=entry.live):
                path = REPO_ROOT / str(entry.repo)
                self.assertTrue(path.exists(), path)

    def test_rendered_copies_have_no_unresolved_tokens(self) -> None:
        for operation in self.plan.operations:
            if operation.entry.strategy != "render-copy":
                continue
            with self.subTest(live=operation.live):
                self.assertIsNotNone(operation.content)
                text = (operation.content or b"").decode("utf-8")
                self.assertNotIn("{{", text)

    def test_excluded_artifacts_are_not_planned(self) -> None:
        for operation in self.plan.operations:
            if operation.entry.cls != "source":
                continue
            parts = operation.live.parts
            with self.subTest(live=operation.live):
                self.assertNotIn("__pycache__", parts)
                self.assertFalse(operation.live.name.endswith(".pyc"))
                self.assertFalse(operation.live.name.endswith(".so"))
                self.assertNotIn(operation.live.suffix, {".ttf", ".otf"})

    def test_systemd_wants_is_a_service_operation(self) -> None:
        operation = next(
            op
            for op in self.plan.operations
            if op.live == self.home / ".config/systemd/user/*.wants"
        )
        self.assertIs(operation.action, Action.SERVICE)

    def test_generated_operations_precede_links(self) -> None:
        ops = ordered(self.plan)
        generated = [op for op in ops if op.action is Action.GENERATE]
        links = [op for op in ops if op.entry.cls == "link"]
        self.assertTrue(generated)
        self.assertTrue(links)
        last_generated = max(ops.index(op) for op in generated)
        first_link = min(ops.index(op) for op in links)
        self.assertLess(last_generated, first_link)

    def test_theme_engine_and_wrappers_are_declared(self) -> None:
        lives = {str(op.live) for op in self.plan.operations}
        self.assertIn(str(self.home / ".local/share/znertia/theme-system/bin/theme-engine.py"), lives)
        self.assertIn(str(self.home / ".local/bin/nvim"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/bin/nvim"), lives)
        self.assertIn(str(self.home / ".local/bin/walker"), lives)
        self.assertIn(str(self.home / ".local/bin/elephant"), lives)
        self.assertIn(str(self.home / ".local/bin/satty"), lives)
        self.assertIn(str(self.home / ".local/bin/bluetui"), lives)
        self.assertIn(str(self.home / ".local/bin/nmrs-tui"), lives)
        self.assertIn(str(self.home / ".local/bin/localsend"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/bin/localsend"), lives)
        self.assertIn(
            str(self.home / ".local/share/applications/org.localsend.localsend_app.desktop"),
            lives,
        )
        self.assertIn(
            str(self.home / ".local/share/znertia/applications/imv.desktop"),
            lives,
        )
        self.assertIn(str(self.home / ".local/share/applications/imv.desktop"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/system-control/bin/open-launcher"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/system-control/bin/open-bluetui"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/system-control/bin/open-updates"), lives)
        self.assertIn(str(self.home / ".local/share/znertia/znertia-installer/bin/znertia-installer-window"), lives)
        self.assertIn(str(self.home / ".config/fastfetch/config.jsonc"), lives)
        self.assertIn(str(self.home / ".config/btop/btop.conf"), lives)
        self.assertIn(str(self.home / ".config/environment.d/10-editor.conf"), lives)

    def test_localsend_launcher_wrapper_and_desktop_entry_are_rendered(self) -> None:
        operations = {operation.live: operation for operation in self.plan.operations}
        wrapper = operations[self.home / ".local/share/znertia/bin/localsend"]
        self.assertIsNotNone(wrapper.content)
        wrapper_text = (wrapper.content or b"").decode("utf-8")
        self.assertIn("znertia-xdg-dirs", wrapper_text)
        self.assertIn(
            f'exec "{self.home}/.local/share/localsend/current/localsend_app" "$@"',
            wrapper_text,
        )
        self.assertEqual(wrapper.mode, 0o755)

        desktop = operations[
            self.home / ".local/share/znertia/applications/org.localsend.localsend_app.desktop"
        ]
        self.assertIsNotNone(desktop.content)
        desktop_text = (desktop.content or b"").decode("utf-8")
        self.assertIn("Name=LocalSend", desktop_text)
        self.assertIn(f"Exec={self.home}/.local/bin/localsend %U", desktop_text)
        self.assertIn(
            f"Icon={self.home}/.local/share/localsend/current/data/flutter_assets/assets/img/logo-256.png",
            desktop_text,
        )

    def test_imv_desktop_entry_is_hidden_and_covers_image_types(self) -> None:
        operations = {operation.live: operation for operation in self.plan.operations}
        desktop = operations[
            self.home / ".local/share/znertia/applications/imv.desktop"
        ]
        self.assertIsNotNone(desktop.content)
        text = (desktop.content or b"").decode("utf-8")
        self.assertIn("Name=imv", text)
        self.assertIn("Exec=/usr/libexec/imv/imv %F", text)
        self.assertIn("NoDisplay=true", text)
        for mime in (
            "image/avif",
            "image/bmp",
            "image/gif",
            "image/heif",
            "image/jpeg",
            "image/png",
            "image/svg+xml",
            "image/tiff",
            "image/webp",
        ):
            with self.subTest(mime=mime):
                self.assertIn(mime, text)
        link = operations[self.home / ".local/share/applications/imv.desktop"]
        self.assertTrue(link.target)
        for menu in sorted((REPO_ROOT / "src" / "elephant" / "menus").glob("*.toml")):
            self.assertNotIn("imv", menu.read_text(encoding="utf-8").lower())

    def test_runtime_entries_are_not_deployed_as_files(self) -> None:
        for operation in self.plan.operations:
            if operation.entry.cls != "runtime":
                continue
            self.assertIn(operation.action, {Action.RUNTIME, Action.UNCHANGED})


if __name__ == "__main__":
    unittest.main()
