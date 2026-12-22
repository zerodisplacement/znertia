from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from deploy.engine import ordered
from deploy.plan import Action, PlanConflict, Planner
from deploy.render import build_tokens

from .helpers import make_fixture, plan_fixture, tokens_for, write_manifest


class PlannerTests(unittest.TestCase):
    def test_new_home_plan_is_complete_and_unconflicted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            self.assertFalse(plan.fatal)
            self.assertFalse(plan.conflicts)
            self.assertFalse(plan.missing_sources)
            self.assertEqual(plan.manifest_version, "test-1")
            actions = {(str(op.live.relative_to(home)), op.action) for op in plan.operations}
            self.assertIn((".config/app/app.conf", Action.CREATE), actions)
            self.assertIn((".config/app/plain.txt", Action.CREATE), actions)
            self.assertIn((".config/app/tree/a.txt", Action.CREATE), actions)
            self.assertIn((".config/app/tree/nested/run.sh", Action.CREATE), actions)
            self.assertIn((".config/generated", Action.GENERATE), actions)
            self.assertIn((".config/app/style.css", Action.CREATE), actions)
            self.assertIn((".config/systemd/user/*.wants", Action.SERVICE), actions)
            self.assertIn((".local/share/upstream", Action.RUNTIME), actions)

    def test_rendered_source_has_no_placeholders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            operation = next(
                op
                for op in plan.operations
                if op.live == home / ".config/app/app.conf"
            )
            self.assertIsNotNone(operation.content)
            text = (operation.content or b"").decode("utf-8")
            self.assertNotIn("{{", text)
            self.assertIn(str(home), text)
            self.assertIn("layout=us", text)

    def test_copy_tree_excludes_caches_and_preserves_script_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            paths = {op.live for op in plan.operations}
            self.assertNotIn(home / ".config/app/tree/__pycache__/ignored.pyc", paths)
            script = next(
                op
                for op in plan.operations
                if op.live == home / ".config/app/tree/nested/run.sh"
            )
            self.assertEqual(script.mode, 0o755)

    def test_generated_output_is_ordered_before_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            ordered_ops = ordered(plan)
            generated = next(op for op in ordered_ops if op.action is Action.GENERATE)
            link = next(op for op in ordered_ops if op.entry.cls == "link")
            self.assertLess(
                ordered_ops.index(generated), ordered_ops.index(link)
            )

    def test_unowned_file_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("user content\n", encoding="utf-8")
            plan = plan_fixture(repo, home, manifest)
            self.assertTrue(plan.fatal)
            conflict = next(op for op in plan.conflicts if op.live == live)
            self.assertIn("unowned", conflict.reason)

    def test_owned_file_is_updated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("old managed copy\n", encoding="utf-8")
            plan = plan_fixture(
                repo, home, manifest, owned_files={str(live): "old"}
            )
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)
            self.assertFalse(plan.fatal)

    def test_matching_file_is_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("plain managed copy\n", encoding="utf-8")
            plan = plan_fixture(repo, home, manifest)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UNCHANGED)

    def test_force_only_overrides_files_not_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("user content\n", encoding="utf-8")
            forced = plan_fixture(repo, home, manifest, force=True)
            operation = next(op for op in forced.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)

            link_live = home / ".config/app/style.css"
            link_live.mkdir()
            directory_plan = plan_fixture(repo, home, manifest, force=True)
            link = next(op for op in directory_plan.operations if op.live == link_live)
            self.assertIs(link.action, Action.SKIP)
            self.assertIn("user-owned directory preserved", link.reason)

    def test_unowned_user_symlink_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            target = home / ".config/elsewhere"
            target.parent.mkdir(parents=True)
            target.write_text("x", encoding="utf-8")
            live = home / ".config/app/style.css"
            live.parent.mkdir(parents=True)
            live.symlink_to(target)
            plan = plan_fixture(repo, home, manifest)
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.SKIP)
            self.assertIn("user-owned symlink preserved", operation.reason)
            self.assertFalse(plan.fatal)

    def test_owned_symlink_is_repaired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            target = home / ".config/generated/style.css"
            target.parent.mkdir(parents=True)
            target.write_text("stale", encoding="utf-8")
            live = home / ".config/app/style.css"
            live.parent.mkdir(parents=True)
            live.symlink_to(home / ".config/elsewhere")
            plan = plan_fixture(
                repo, home, manifest, owned_links={str(live): str(target)}
            )
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)
            self.assertEqual(operation.target, target)

    def test_missing_source_is_a_fatal_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            (repo / "src/config/plain.txt").unlink()
            plan = plan_fixture(repo, home, manifest)
            self.assertTrue(plan.fatal)
            self.assertTrue(any("plain.txt" in item for item in plan.missing_sources))

    def test_unknown_token_is_a_fatal_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            (repo / "src/config/app.conf.template").write_text(
                "{{NOT_A_TOKEN}}\n", encoding="utf-8"
            )
            plan = plan_fixture(repo, home, manifest)
            self.assertTrue(plan.fatal)
            self.assertTrue(
                any("NOT_A_TOKEN" in item for item in plan.missing_sources)
            )

    def test_non_generated_missing_link_target_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            home = Path(tmp) / "home"
            home.mkdir()
            (repo / "src").mkdir(parents=True)
            (repo / "src/config").write_text("x", encoding="utf-8")
            manifest_path = write_manifest(
                repo,
                """
[[paths]]
component = "config"
live = "~/.config/app/style.css"
class = "link"
strategy = "symlink"
target = "~/.local/share/missing.css"
""",
            )
            from deploy.manifest import load_manifest

            manifest = load_manifest(manifest_path)
            plan = Planner(
                manifest,
                repo_root=repo,
                home=home,
                tokens=tokens_for(home),
            ).plan()
            self.assertTrue(plan.fatal)
            self.assertEqual(len(plan.conflicts), 1)
            self.assertIn("target does not exist", plan.conflicts[0].reason)

    def test_plan_to_dict_is_serialisable(self) -> None:
        import json

        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            json.dumps(plan.to_dict())


if __name__ == "__main__":
    unittest.main()
