from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from deploy.engine import DeployEngine
from deploy.update import (
    SCHEMA_VERSION,
    UpdateConflict,
    UpdateEngine,
    UpdateError,
    _atomic_write_json,
    _checkout,
    _snapshot_paths,
)
from tests.deploy.helpers import MANIFEST_HEADER

REPO_ROOT = Path(__file__).resolve().parents[1]

MANAGED_PATHS = r"""
[[paths]]
component = "test"
live = "~/.config/znertia-update-test/app.txt"
repo = "src/app.txt"
class = "source"
strategy = "copy"

[[paths]]
component = "test"
live = "~/.config/znertia-update-test/other.txt"
repo = "src/other.txt"
class = "source"
strategy = "copy"
"""


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        text=True,
        capture_output=True,
        env={
            **os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_AUTHOR_NAME": "ZNERTIA Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "ZNERTIA Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        },
    )
    return result.stdout.strip()


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD").lower()


def _successful_validation(**_kwargs: Any) -> list[str]:
    return ["validation ok"]


class UpdateEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="znertia-update-test-")
        self.root = Path(self.temp.name)
        self.remote = self.root / "remote"
        self.remote.mkdir()
        _git(self.remote, "init", "-b", "develop")
        _git(self.remote, "config", "user.name", "ZNERTIA Test")
        _git(self.remote, "config", "user.email", "test@example.com")
        _write(self.remote / "deploy" / "manifest.toml", MANIFEST_HEADER + MANAGED_PATHS)
        _write(self.remote / "src" / "app.txt", "original app\n")
        _write(self.remote / "src" / "other.txt", "original other\n")
        self.base_revision = _commit(self.remote, "base")
        _git(self.remote, "branch", "main")

        self.home = self.root / "home"
        self.home.mkdir()
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()
        self.live_root = self.home / ".config" / "znertia-update-test"
        self.app = self.live_root / "app.txt"
        self.other = self.live_root / "other.txt"
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_RUNTIME_DIR": str(self.root / "runtime"),
            "USER": "test",
            "LOGNAME": "test",
            "PATH": os.environ.get("PATH", ""),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def engine(
        self,
        *,
        validator=_successful_validation,
        repo_url: str | None = None,
        remote_ref: str | None = "develop",
        repo_root: Path | None = None,
    ) -> UpdateEngine:
        return UpdateEngine(
            repo_root=repo_root or self.remote,
            home=self.home,
            state_dir=self.state_dir,
            repo_url=repo_url or str(self.remote),
            remote_ref=remote_ref,
            session_id="znertia",
            env=self.env,
            validator=validator,
            allow_local_remote=True,
        )

    def write_installed_revision(self, revision: str) -> None:
        _atomic_write_json(
            self.state_dir / "update-state.json",
            {"schema_version": SCHEMA_VERSION, "installed_revision": revision},
        )

    def render_revision(self, revision: str, engine: UpdateEngine | None = None) -> None:
        active = engine or self.engine()
        with _checkout(str(self.remote), "develop", revision) as checkout:
            plan, _tokens = active._plan(checkout)
            DeployEngine(
                repo_root=checkout,
                home=self.home,
                state_path=self.state_dir / "deploy-state.json",
                backup_root=self.state_dir / "backups",
                logger=None,
                install_id="render-base",
            ).apply(plan)

    def advance_remote_app(self, text: str = "updated app\n") -> str:
        _write(self.remote / "src" / "app.txt", text)
        return _commit(self.remote, "change app")

    def test_unreadable_install_marker_still_enables_helper_mode(self) -> None:
        # /var/lib/znertia is root-owned 0700 on installed systems, so an
        # unprivileged updater gets PermissionError instead of False when it
        # probes install.json. That must select the privileged helper, not
        # crash inside Path.is_file() or fall into local mode.
        with mock.patch(
            "deploy.update.helper_available", return_value=True
        ), mock.patch.object(
            Path, "is_file", side_effect=PermissionError(13, "Permission denied")
        ):
            engine = UpdateEngine(
                repo_root=self.remote,
                home=self.home,
                state_dir=self.state_dir,
                repo_url="https://github.com/zerodisplacement/znertia.git",
                remote_ref="develop",
                env=self.env,
            )
        self.assertTrue(engine.use_helper)
        self.assertIsNotNone(engine.privileged)

    def test_unreadable_install_marker_without_helper_reports_repair(self) -> None:
        with mock.patch(
            "deploy.update.helper_available", return_value=False
        ), mock.patch.object(
            Path, "is_file", side_effect=PermissionError(13, "Permission denied")
        ):
            with self.assertRaises(UpdateError) as raised:
                UpdateEngine(
                    repo_root=self.remote,
                    home=self.home,
                    state_dir=self.state_dir,
                    repo_url="https://github.com/zerodisplacement/znertia.git",
                    remote_ref="develop",
                    env=self.env,
                )
        self.assertIn("helper", str(raised.exception).lower())

    # -- check ---------------------------------------------------------------

    def test_no_updates_available(self) -> None:
        self.write_installed_revision(self.base_revision)
        result = self.engine().check()
        self.assertEqual(result.status, "up_to_date")
        self.assertEqual(result.installed_revision, self.base_revision)
        self.assertEqual(result.available_revision, self.base_revision)
        self.assertEqual(result.changed_files, [])
        self.assertFalse(result.can_apply)
        self.assertEqual(result.channel, "develop")
        self.assertEqual(result.repo_name, "zerodisplacement/znertia")
        saved = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["last_result"], "up_to_date")
        self.assertEqual(saved["installed_revision"], self.base_revision)

    def test_new_revision_available_and_changed_unchanged_files(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        target = self.advance_remote_app()

        checked = engine.check()
        self.assertEqual(checked.status, "update_available")
        self.assertEqual(checked.available_revision, target)
        self.assertTrue(checked.can_apply)
        self.assertIn("~/.config/znertia-update-test/app.txt", checked.changed_files)
        self.assertNotIn("~/.config/znertia-update-test/other.txt (regenerate)", checked.changed_files)
        self.assertGreaterEqual(checked.unchanged_count, 1)
        self.assertTrue(any("change app" in line for line in checked.changelog))
        self.assertTrue(any("app.txt" in item for item in checked.changed_files))
        self.assertNotIn("~/.config/znertia-update-test/other.txt", checked.changed_files)

    def test_invalid_remote(self) -> None:
        engine = self.engine(repo_url=str(self.root / "does-not-exist"))
        result = engine.check()
        self.assertEqual(result.status, "remote_unavailable")
        self.assertFalse(result.can_apply)
        self.assertIn("remote", result.error.lower())
        self.assertTrue(result.recovery)
        self.assertNotEqual(result.status, "up_to_date")

    def test_invalid_channel_is_rejected_but_main_and_develop_are_supported(self) -> None:
        with self.assertRaises(UpdateError) as raised:
            self.engine(remote_ref="nightly")
        self.assertIn("nightly", str(raised.exception))
        self.assertIn("main", str(raised.exception))
        self.assertIn("develop", str(raised.exception))
        self.assertEqual(self.engine(remote_ref="main").channel, "main")
        self.assertEqual(self.engine(remote_ref="develop").channel, "develop")

    def test_current_theme_reads_new_state_path_with_legacy_fallback(self) -> None:
        state_theme = self.state_dir / "theme" / "state" / "current-theme"
        _write(state_theme, "everforest\n")
        self.assertEqual(self.engine().theme, "everforest")
        state_theme.unlink()
        legacy = self.home / ".config" / "theme-system" / "state" / "current-theme"
        _write(legacy, "everforest\n")
        self.assertEqual(self.engine().theme, "everforest")
        _write(legacy, "unknown\n")
        self.assertEqual(self.engine().theme, "nord")

    def test_main_is_the_default_channel_for_fresh_state(self) -> None:
        engine = self.engine(remote_ref=None)
        self.assertEqual(engine.channel, "main")
        result = engine.check()
        self.assertEqual(result.channel, "main")
        self.assertEqual(result.available_revision, self.base_revision)
        saved = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["channel"], "main")

    def test_single_recorded_channel_is_used_when_state_channel_is_missing(self) -> None:
        _atomic_write_json(
            self.state_dir / "update-state.json",
            {
                "schema_version": SCHEMA_VERSION,
                "installed_revisions": {"develop": "a" * 40},
            },
        )
        engine = self.engine(remote_ref=None)
        self.assertEqual(engine.channel, "develop")
        self.assertEqual(engine.installed_revision(), "a" * 40)

    def test_channel_selection_persists_and_switching_back_restores_develop_tracking(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        original_app = self.app.read_bytes()

        self.assertEqual(engine.set_channel("main"), "main")
        self.assertEqual(self.app.read_bytes(), original_app)
        relaunched = self.engine(remote_ref=None)
        self.assertEqual(relaunched.channel, "main")
        # Legacy revision state was tracked from develop, never attributed to main.
        self.assertEqual(relaunched.installed_revision(), "")

        self.assertEqual(relaunched.set_channel("develop"), "develop")
        self.assertEqual(self.app.read_bytes(), original_app)
        relaunched_again = self.engine(remote_ref=None)
        self.assertEqual(relaunched_again.channel, "develop")
        self.assertEqual(relaunched_again.installed_revision(), self.base_revision)

        with self.assertRaises(UpdateError):
            relaunched_again.set_channel("nightly")
        self.assertEqual(relaunched_again.channel, "develop")

    def test_switching_channel_changes_update_source_and_apply_uses_it(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        _atomic_write_json(
            self.state_dir / "update-state.json",
            {
                "schema_version": SCHEMA_VERSION,
                "channel": "develop",
                "installed_revision": self.base_revision,
                "installed_revisions": {
                    "main": self.base_revision,
                    "develop": self.base_revision,
                },
            },
        )
        develop_target = self.advance_remote_app("develop app\n")
        _git(self.remote, "checkout", "main")
        _write(self.remote / "src" / "app.txt", "stable app\n")
        main_target = _commit(self.remote, "stable change")

        develop_checked = engine.check()
        self.assertEqual(develop_checked.channel, "develop")
        self.assertEqual(develop_checked.available_revision, develop_target)

        engine.set_channel("main")
        self.assertEqual(engine.installed_revision(), self.base_revision)
        main_checked = engine.check()
        self.assertEqual(main_checked.channel, "main")
        self.assertEqual(main_checked.available_revision, main_target)
        self.assertNotEqual(main_checked.available_revision, develop_target)

        applied = engine.apply(target_revision=main_target, confirmed=True)
        self.assertEqual(applied.status, "updated")
        self.assertEqual(self.app.read_text(encoding="utf-8"), "stable app\n")
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revisions"]["main"], main_target)
        self.assertEqual(state["installed_revisions"]["develop"], self.base_revision)

        engine.set_channel("develop")
        self.assertEqual(engine.installed_revision(), self.base_revision)
        develop_again = engine.check()
        self.assertEqual(develop_again.available_revision, develop_target)

    def test_remote_without_develop_is_not_mistaken_for_up_to_date(self) -> None:
        bare = self.root / "no-develop"
        bare.mkdir()
        _git(bare, "init", "-b", "main")
        _write(bare / "x", "x")
        _commit(bare, "main only")
        result = self.engine(repo_url=str(bare)).check()
        self.assertEqual(result.status, "remote_unavailable")
        self.assertIn("not found", result.error)
        self.assertNotEqual(result.available_revision, result.installed_revision)

    def test_untrusted_repository_is_rejected(self) -> None:
        with self.assertRaises(UpdateError):
            UpdateEngine(
                home=self.home,
                state_dir=self.state_dir,
                repo_url="https://github.com/not-znertia/not-znertia.git",
                remote_ref="develop",
            )

    # -- apply ---------------------------------------------------------------

    def test_apply_changed_unchanged_user_files_and_repeated_update(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        target = self.advance_remote_app()
        unrelated = self.home / ".config" / "znertia-update-test-unrelated.txt"
        _write(unrelated, "keep me\n")
        override = self.home / ".config" / "hypr" / "input.conf"
        _write(override, "# user override\n")
        override_snapshot = override.read_bytes()

        checked = engine.check()
        applied = engine.apply(target_revision=checked.available_revision, confirmed=True)

        self.assertTrue(applied.ok)
        self.assertEqual(applied.status, "updated")
        self.assertEqual(applied.previous_revision, self.base_revision)
        self.assertEqual(applied.installed_revision, target)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "updated app\n")
        self.assertEqual(self.other.read_text(encoding="utf-8"), "original other\n")
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep me\n")
        self.assertEqual(override.read_bytes(), override_snapshot)
        self.assertTrue(any(str(self.app) in item for item in applied.changed))
        self.assertFalse(any(str(self.other) in item for item in applied.changed))
        self.assertGreaterEqual(applied.unchanged, 1)
        self.assertTrue(applied.backup_dir)
        self.assertTrue(applied.validation)
        self.assertFalse(any("original app" in item for item in applied.validation))

        repeated = engine.apply(target_revision=target, confirmed=True)
        self.assertTrue(repeated.ok)
        self.assertEqual(repeated.status, "up_to_date")
        self.assertEqual(repeated.changed, [])
        checked_again = engine.check()
        self.assertEqual(checked_again.status, "up_to_date")

        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["schema_version"], SCHEMA_VERSION)
        self.assertEqual(state["installed_revision"], target)
        self.assertEqual(state["phase"], "idle")
        self.assertTrue(state["last_successful_update"])
        successes = [item for item in state["history"] if item.get("status") in {"updated", "revision-only"}]
        self.assertEqual(len(successes), 1)
        self.assertEqual(successes[0]["revision"], target)
        self.assertEqual(successes[0]["previous_revision"], self.base_revision)
        self.assertEqual(state["history"][-1]["status"], "updated") if len(state["history"]) == 1 else None

    def test_revision_only_change_does_not_redeploy_or_record_file_changes(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        _write(self.remote / "docs" / "only-docs.md", "docs\n")
        target = _commit(self.remote, "documentation only")
        app_before = self.app.read_bytes()
        other_before = self.other.read_bytes()
        deploy_before = (self.state_dir / "deploy-state.json").read_bytes()

        result = engine.apply(confirmed=True)
        self.assertEqual(result.status, "revision-only")
        self.assertEqual(result.changed, [])
        self.assertEqual(self.app.read_bytes(), app_before)
        self.assertEqual(self.other.read_bytes(), other_before)
        self.assertEqual((self.state_dir / "deploy-state.json").read_bytes(), deploy_before)
        self.assertEqual(result.installed_revision, target)

    def test_deployment_conflicts_are_refused_without_touching_user_files(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        target = self.advance_remote_app()
        # Convert a managed-owned path into a user-owned conflicting file.
        self.app.write_text("local user edit\n", encoding="utf-8")
        deploy_state = json.loads((self.state_dir / "deploy-state.json").read_text(encoding="utf-8"))
        deploy_state["files"].pop(str(self.app))
        _atomic_write_json(self.state_dir / "deploy-state.json", deploy_state)
        unrelated = self.root / "unrelated"
        _write(unrelated, "safe\n")

        checked = engine.check()
        self.assertEqual(checked.status, "conflict")
        self.assertFalse(checked.can_apply)
        self.assertTrue(checked.conflicts)
        self.assertIn(str(self.app), checked.conflicts[0])
        with self.assertRaises(UpdateConflict):
            engine.apply(target_revision=target, confirmed=True)
        self.assertEqual(self.app.read_text(encoding="utf-8"), "local user edit\n")
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "safe\n")
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertNotEqual(state.get("installed_revision"), target)
        self.assertFalse((self.state_dir / "update-transaction.json").exists())

    def test_failed_deployment_rolls_back_and_does_not_record_success(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        original_deploy_state = (self.state_dir / "deploy-state.json").read_bytes()
        original_app = self.app.read_bytes()
        target = self.advance_remote_app()
        unrelated = self.home / ".config" / "unrelated-user-file"
        _write(unrelated, "untouched\n")

        def failed_validation(**_kwargs: Any) -> None:
            raise RuntimeError("validator says no")

        failed_engine = UpdateEngine(
            repo_root=self.remote,
            home=self.home,
            state_dir=self.state_dir,
            repo_url=str(self.remote),
            remote_ref="develop",
            env=self.env,
            validator=failed_validation,
            allow_local_remote=True,
        )
        with self.assertRaises(UpdateError) as raised:
            failed_engine.apply(target_revision=target, confirmed=True)
        self.assertIn("original files restored", str(raised.exception))
        self.assertEqual(self.app.read_bytes(), original_app)
        self.assertEqual((self.state_dir / "deploy-state.json").read_bytes(), original_deploy_state)
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "untouched\n")
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], self.base_revision)
        self.assertEqual(state["last_result"], "failed")
        self.assertFalse(state.get("last_successful_update"))
        successes = [item for item in state.get("history", []) if item.get("status") in {"updated", "revision-only"}]
        self.assertEqual(successes, [])

    def test_interrupted_deployment_recovers_original_snapshot(self) -> None:
        engine = self.engine()
        live = self.root / "interrupted.txt"
        _write(live, "original\n")
        deploy_state = self.state_dir / "deploy-state.json"
        _write(deploy_state, '{"original": true}\n')
        snapshot_dir = self.state_dir / "backups" / "interrupted-test"
        snapshot = _snapshot_paths([live, deploy_state], snapshot_dir)
        _atomic_write_json(
            self.state_dir / "update-transaction.json",
            {
                "schema_version": SCHEMA_VERSION,
                "id": "interrupted-test",
                "phase": "applying",
                "snapshot": [item.to_dict() for item in snapshot],
                "snapshot_dir": str(snapshot_dir),
            },
        )
        live.write_text("partially applied\n", encoding="utf-8")
        deploy_state.write_text('{"partial": true}\n', encoding="utf-8")
        _write(self.root / "unrelated-new-file", "keep\n")

        recovered = engine.recover_interrupted()
        self.assertTrue(recovered)
        self.assertEqual(live.read_text(encoding="utf-8"), "original\n")
        self.assertEqual(deploy_state.read_text(encoding="utf-8"), '{"original": true}\n')
        self.assertTrue((self.root / "unrelated-new-file").exists())
        self.assertFalse((self.state_dir / "update-transaction.json").exists())
        update_state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(update_state["last_result"], "recovered_interrupted")
        self.assertNotEqual(update_state.get("last_result"), "updated")

    def test_rollback_last_restores_original_files_deployment_state_and_revision(self) -> None:
        engine = self.engine()
        self.render_revision(self.base_revision, engine)
        self.write_installed_revision(self.base_revision)
        original_app = self.app.read_bytes()
        original_other = self.other.read_bytes()
        original_deploy_state = (self.state_dir / "deploy-state.json").read_bytes()
        target = self.advance_remote_app()

        applied = engine.apply(confirmed=True)
        self.assertTrue(applied.ok)
        rolled_back = engine.rollback_last()
        self.assertTrue(rolled_back.ok)
        self.assertEqual(self.app.read_bytes(), original_app)
        self.assertEqual(self.other.read_bytes(), original_other)
        self.assertEqual((self.state_dir / "deploy-state.json").read_bytes(), original_deploy_state)
        self.assertEqual(rolled_back.installed_revision, self.base_revision)
        state = json.loads((self.state_dir / "update-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["installed_revision"], self.base_revision)
        self.assertEqual(state["last_result"], "rolled_back")
        self.assertTrue(any(item.get("status") == "rolled_back" for item in state["history"]))

    def test_confirmation_and_remote_revision_verification(self) -> None:
        engine = self.engine()
        self.write_installed_revision(self.base_revision)
        target = self.advance_remote_app()
        with self.assertRaises(UpdateError):
            engine.apply(target_revision=target, confirmed=False)
        with self.assertRaises(UpdateError) as wrong:
            engine.apply(target_revision=self.base_revision, confirmed=True)
        self.assertIn("mismatch", str(wrong.exception))
        self.assertNotEqual(self._installed(engine), target)

    def test_existing_user_checkout_is_not_reset_cleaned_or_modified(self) -> None:
        checkout = self.root / "user-checkout"
        checkout.mkdir()
        _git(checkout, "init", "-b", "develop")
        _write(checkout / "scratch", "original\n")
        _commit(checkout, "scratch")
        _write(checkout / "scratch", "uncommitted user work\n")
        _write(checkout / "untracked-user-file", "keep\n")
        head = _git(checkout, "rev-parse", "HEAD")
        engine = self.engine(repo_root=checkout)
        _ = engine.installed_revision()
        self.assertEqual(_git(checkout, "rev-parse", "HEAD"), head)
        self.assertEqual((checkout / "scratch").read_text(encoding="utf-8"), "uncommitted user work\n")
        self.assertEqual((checkout / "untracked-user-file").read_text(encoding="utf-8"), "keep\n")

    def _installed(self, engine: UpdateEngine) -> str:
        return engine.installed_revision()


if __name__ == "__main__":
    unittest.main()
