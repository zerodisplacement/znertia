from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from deploy.engine import DeployEngine, DeployError, _FileLock
from deploy.plan import Action, PlanConflict

from .helpers import make_fixture, mode, plan_fixture, read_state, write_manifest


def generator(live: Path, entry) -> None:
    live.mkdir(parents=True, exist_ok=True)
    (live / "style.css").write_text("generated\n", encoding="utf-8")
    (live / "marker").write_text(entry.component + "\n", encoding="utf-8")


def make_engine(
    repo: Path,
    home: Path,
    *,
    generator_fn=generator,
    lock: bool = True,
) -> DeployEngine:
    return DeployEngine(
        repo_root=repo,
        home=home,
        state_path=home / ".local/state/znertia/deploy-state.json",
        backup_root=home / ".local/state/znertia/backups",
        generator=generator_fn,
        lock_path=home / ".local/state/znertia/deploy.lock" if lock else None,
    )


def owned_from_state(state: dict) -> tuple[dict[str, str], dict[str, str]]:
    return dict(state.get("files", {})), dict(state.get("links", {}))


class EngineApplyTests(unittest.TestCase):
    def test_apply_creates_files_links_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            engine = make_engine(repo, home)
            result = engine.apply(plan)

            self.assertIn(str(home / ".config/app/app.conf"), result.changed)
            self.assertIn(str(home / ".config/app/style.css"), result.changed)
            self.assertEqual(result.generated, 1)
            self.assertTrue((home / ".config/app/app.conf").is_file())
            self.assertIn(
                "layout=us",
                (home / ".config/app/app.conf").read_text(encoding="utf-8"),
            )
            self.assertEqual(mode(home / ".config/app/plain.txt"), 0o644)
            self.assertEqual(mode(home / ".config/app/tree/nested/run.sh"), 0o755)
            link = home / ".config/app/style.css"
            self.assertTrue(link.is_symlink())
            self.assertEqual(
                os.path.realpath(link),
                os.path.realpath(home / ".config/generated/style.css"),
            )
            self.assertFalse(list(home.rglob("*.znertia-new")))

            state_path = home / ".local/state/znertia/deploy-state.json"
            state = read_state(state_path)
            self.assertEqual(state["schema_version"], 1)
            self.assertEqual(state["manifest_version"], "test-1")
            self.assertEqual(state["status"], "deployed")
            self.assertIn(str(link), state["links"])
            self.assertIn(str(home / ".config/app/plain.txt"), state["files"])
            self.assertEqual(len(state["created"]), 5)
            self.assertEqual(mode(state_path), 0o600)

    def test_pristine_default_refreshes_and_user_edit_is_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            manifest = __import__("deploy.manifest", fromlist=["load_manifest"]).load_manifest(
                write_manifest(
                    repo,
                    """
[[paths]]
component = "config"
live = "~/.config/app/default.conf"
repo = "src/config/default.conf.template"
class = "default"
strategy = "render-copy"
""",
                )
            )
            source = repo / "src" / "config" / "default.conf.template"
            source.write_text("shipped v1 {{HOME}}\n", encoding="utf-8")
            live = home / ".config/app/default.conf"
            engine = make_engine(repo, home)
            engine.apply(plan_fixture(repo, home, manifest))
            self.assertEqual(live.read_text(encoding="utf-8"), f"shipped v1 {home}\n")
            state = read_state(home / ".local/state/znertia/deploy-state.json")
            owned_files, owned_links = owned_from_state(state)
            self.assertEqual(state["files"][str(live)]["class"], "default")

            # Unmodified seeded defaults follow the shipped default on update.
            source.write_text("shipped v2 {{HOME}}\n", encoding="utf-8")
            plan = plan_fixture(
                repo, home, manifest,
                owned_files=owned_files, owned_links=owned_links,
            )
            op = next(
                item for item in plan.operations
                if item.entry.cls == "default" and item.live == live
            )
            self.assertIs(op.action, Action.UPDATE)
            engine2 = make_engine(repo, home)
            engine2.apply(plan)
            self.assertEqual(live.read_text(encoding="utf-8"), f"shipped v2 {home}\n")

            # A user edit is never overwritten, even when the default changes.
            state = read_state(home / ".local/state/znertia/deploy-state.json")
            owned_files, owned_links = owned_from_state(state)
            live.write_text("my custom config\n", encoding="utf-8")
            source.write_text("shipped v3 {{HOME}}\n", encoding="utf-8")
            plan = plan_fixture(
                repo, home, manifest,
                owned_files=owned_files, owned_links=owned_links,
            )
            op = next(
                item for item in plan.operations
                if item.entry.cls == "default" and item.live == live
            )
            self.assertIs(op.action, Action.SKIP)
            engine3 = make_engine(repo, home)
            engine3.apply(plan)
            self.assertEqual(live.read_text(encoding="utf-8"), "my custom config\n")

    def test_second_apply_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            first = make_engine(repo, home)
            first.apply(plan_fixture(repo, home, manifest))

            state = read_state(home / ".local/state/znertia/deploy-state.json")
            owned_files, owned_links = owned_from_state(state)
            second_plan = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=owned_files,
                owned_links=owned_links,
            )
            self.assertFalse(second_plan.conflicts)
            source_ops = [
                op
                for op in second_plan.operations
                if op.entry.cls in {"source", "link"}
            ]
            self.assertTrue(
                all(op.action is Action.UNCHANGED for op in source_ops)
            )

            second = make_engine(repo, home)
            result = second.apply(second_plan)
            self.assertEqual(result.changed, [])
            self.assertEqual(result.generated, 1)

    def test_conflicting_plan_is_not_applied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("user content\n", encoding="utf-8")
            plan = plan_fixture(repo, home, manifest)
            with self.assertRaises(PlanConflict):
                make_engine(repo, home).apply(plan)
            self.assertEqual(live.read_text(encoding="utf-8"), "user content\n")
            self.assertFalse(
                (home / ".local/state/znertia/deploy-state.json").exists()
            )

    def test_missing_source_plan_is_not_applied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            (repo / "src/config/plain.txt").unlink()
            plan = plan_fixture(repo, home, manifest)
            with self.assertRaises(DeployError):
                make_engine(repo, home).apply(plan)
            self.assertFalse((home / ".config/app").exists())

    def test_deploy_lock_rejects_a_second_writer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            lock_path = home / ".local/state/znertia/deploy.lock"
            with _FileLock(lock_path):
                with self.assertRaises(DeployError):
                    make_engine(repo, home).apply(plan)


class EngineRollbackTests(unittest.TestCase):
    def test_rollback_restores_previous_managed_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            engine = make_engine(repo, home)
            engine.apply(plan_fixture(repo, home, manifest))
            live = home / ".config/app/plain.txt"
            self.assertEqual(live.read_text(encoding="utf-8"), "plain managed copy\n")

            state = read_state(home / ".local/state/znertia/deploy-state.json")
            owned_files, owned_links = owned_from_state(state)
            (repo / "src/config/plain.txt").write_text(
                "updated managed copy\n", encoding="utf-8"
            )
            update_plan = plan_fixture(
                repo,
                home,
                manifest,
                owned_files=owned_files,
                owned_links=owned_links,
            )
            make_engine(repo, home).apply(update_plan)
            self.assertEqual(
                live.read_text(encoding="utf-8"), "updated managed copy\n"
            )

            state = read_state(home / ".local/state/znertia/deploy-state.json")
            backup = next(
                info
                for path, info in state["backups"].items()
                if path == str(live)
            )
            self.assertEqual(backup["kind"], "file")
            backup_path = Path(backup["path"])
            self.assertEqual(
                backup_path.read_text(encoding="utf-8"), "plain managed copy\n"
            )

            restored = make_engine(repo, home).rollback()
            self.assertIn(str(live), restored)
            self.assertEqual(
                live.read_text(encoding="utf-8"), "plain managed copy\n"
            )
            self.assertFalse(
                (home / ".local/state/znertia/deploy-state.json").exists()
            )
            self.assertTrue((home / ".config/app/app.conf").is_file())

    def test_generator_failure_rolls_back_this_run(self) -> None:
        def broken(live: Path, entry) -> None:
            raise RuntimeError("generator exploded")

        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            with self.assertRaises(RuntimeError):
                make_engine(repo, home, generator_fn=broken).apply(plan)
            self.assertFalse((home / ".config/app/app.conf").exists())
            self.assertFalse((home / ".config/app/plain.txt").exists())
            self.assertFalse((home / ".config/app/style.css").exists())
            self.assertFalse(
                (home / ".local/state/znertia/deploy-state.json").exists()
            )
            self.assertFalse(list(home.rglob("*.znertia-new")))

    def test_verification_failure_rolls_back_this_run(self) -> None:
        class FailingVerify(DeployEngine):
            def verify(self, plan):  # noqa: ANN001
                return ["forced verification failure"]

        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            plan = plan_fixture(repo, home, manifest)
            engine = FailingVerify(
                repo_root=repo,
                home=home,
                state_path=home / ".local/state/znertia/deploy-state.json",
                backup_root=home / ".local/state/znertia/backups",
                generator=generator,
                lock_path=home / ".local/state/znertia/deploy.lock",
            )
            with self.assertRaises(DeployError) as raised:
                engine.apply(plan)
            self.assertIn("forced verification failure", str(raised.exception))
            self.assertFalse((home / ".config/app/app.conf").exists())
            self.assertFalse(
                (home / ".local/state/znertia/deploy-state.json").exists()
            )

    def test_rollback_without_state_is_a_noop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            self.assertEqual(make_engine(repo, home).rollback(), [])


if __name__ == "__main__":
    unittest.main()
