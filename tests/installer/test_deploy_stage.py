from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from deploy.plan import Action
from installer.lib.errors import (
    DeployConflictError,
    ExitCode,
    IntegrityError,
    ValidationError,
)
from installer.lib.log import Logger
from installer.lib.runner import Runner
from installer.stages.deploy import (
    default_local_profile,
    deploy_paths,
    plan_deploy,
    run_deploy,
)
from tests.deploy.helpers import make_fixture


def quiet_logger() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


def generated(live: Path, entry) -> None:  # noqa: ANN001
    live.mkdir(parents=True, exist_ok=True)
    (live / "style.css").write_text("generated\n", encoding="utf-8")


class PlanDeployTests(unittest.TestCase):
    def test_plan_reads_state_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, manifest = make_fixture(Path(tmp))
            state_dir = home / ".local/state/znertia"
            state_dir.mkdir(parents=True)
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("old managed copy\n", encoding="utf-8")

            plan, tokens = plan_deploy(
                repo_root=repo,
                home=home,
                state_dir=state_dir,
                env={"HOME": str(home), "LANG": "C.UTF-8"},
                local_path=home / "missing-local.toml",
            )
            self.assertEqual(tokens["KEYBOARD_LAYOUT"], "us")
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.CONFLICT)

            import json

            (state_dir / "deploy-state.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "files": {str(live): {"sha256": "x"}},
                        "links": {},
                    }
                ),
                encoding="utf-8",
            )
            plan, _ = plan_deploy(
                repo_root=repo,
                home=home,
                state_dir=state_dir,
                env={"HOME": str(home), "LANG": "C.UTF-8"},
                local_path=home / "missing-local.toml",
            )
            operation = next(op for op in plan.operations if op.live == live)
            self.assertIs(operation.action, Action.UPDATE)

    def test_local_profile_default_path_respects_xdg(self) -> None:
        home = Path("/home/tester")
        self.assertEqual(
            default_local_profile(home, {"XDG_CONFIG_HOME": "/tmp/config"}),
            Path("/tmp/config/znertia/local.toml"),
        )
        self.assertEqual(
            default_local_profile(home, {}),
            home / ".config/znertia/local.toml",
        )

    def test_malformed_local_profile_is_an_integrity_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            local = home / ".config/znertia/local.toml"
            local.parent.mkdir(parents=True)
            local.write_text('schema_version = 1\n[tokens]\nNOPE = "x"\n', encoding="utf-8")
            with self.assertRaises(IntegrityError) as raised:
                plan_deploy(
                    repo_root=repo,
                    home=home,
                    state_dir=home / ".local/state/znertia",
                    env={"HOME": str(home)},
                )
            self.assertEqual(raised.exception.exit_code, ExitCode.INTEGRITY_FAILURE)


class RunDeployTests(unittest.TestCase):
    def test_dry_run_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            state_dir = home / ".local/state/znertia"
            report = run_deploy(
                repo_root=repo,
                home=home,
                state_dir=state_dir,
                logger=quiet_logger(),
                runner=Runner(),
                env={"HOME": str(home), "LANG": "C.UTF-8"},
                local_path=home / "missing-local.toml",
                dry_run=True,
            )
            self.assertTrue(report.dry_run)
            self.assertGreater(report.changed, 0)
            self.assertFalse((home / ".config/app").exists())
            self.assertFalse(state_dir.exists())

    def test_apply_and_second_run_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            state_dir = home / ".local/state/znertia"
            common = dict(
                repo_root=repo,
                home=home,
                state_dir=state_dir,
                logger=quiet_logger(),
                runner=Runner(),
                env={"HOME": str(home), "LANG": "C.UTF-8"},
                local_path=home / "missing-local.toml",
            )
            first = run_deploy(generator=generated, **common)
            self.assertIsNotNone(first.result)
            self.assertTrue((home / ".config/app/plain.txt").is_file())
            self.assertTrue((state_dir / "deploy-state.json").is_file())

            second = run_deploy(generator=generated, **common)
            self.assertIsNotNone(second.result)
            self.assertEqual(second.result.changed, [])
            self.assertGreaterEqual(second.result.unchanged, 1)

    def test_conflict_raises_exit_50(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            live = home / ".config/app/plain.txt"
            live.parent.mkdir(parents=True)
            live.write_text("user content\n", encoding="utf-8")
            with self.assertRaises(DeployConflictError) as raised:
                run_deploy(
                    repo_root=repo,
                    home=home,
                    state_dir=home / ".local/state/znertia",
                    logger=quiet_logger(),
                    runner=Runner(),
                    env={"HOME": str(home)},
                    local_path=home / "missing-local.toml",
                    generator=generated,
                )
            self.assertEqual(raised.exception.exit_code, ExitCode.DEPLOY_CONFLICT)
            self.assertEqual(live.read_text(encoding="utf-8"), "user content\n")

    def test_missing_source_raises_exit_40(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            (repo / "src/config/plain.txt").unlink()
            with self.assertRaises(IntegrityError) as raised:
                run_deploy(
                    repo_root=repo,
                    home=home,
                    state_dir=home / ".local/state/znertia",
                    logger=quiet_logger(),
                    runner=Runner(),
                    env={"HOME": str(home)},
                    local_path=home / "missing-local.toml",
                    generator=generated,
                )
            self.assertEqual(raised.exception.exit_code, ExitCode.INTEGRITY_FAILURE)

    def test_generator_failure_maps_to_exit_70_and_rolls_back(self) -> None:
        def broken(live: Path, entry) -> None:  # noqa: ANN001
            raise RuntimeError("boom")

        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_fixture(Path(tmp))
            state_dir = home / ".local/state/znertia"
            with self.assertRaises(ValidationError) as raised:
                run_deploy(
                    repo_root=repo,
                    home=home,
                    state_dir=state_dir,
                    logger=quiet_logger(),
                    runner=Runner(),
                    env={"HOME": str(home)},
                    local_path=home / "missing-local.toml",
                    generator=broken,
                )
            self.assertEqual(raised.exception.exit_code, ExitCode.VALIDATION_FAILED)
            self.assertFalse((home / ".config/app/plain.txt").exists())
            self.assertFalse((state_dir / "deploy-state.json").exists())

    def test_state_and_backup_paths_are_under_state_dir(self) -> None:
        state_dir = Path("/home/x/.local/state/znertia")
        state, backups, lock = deploy_paths(state_dir)
        self.assertEqual(state, state_dir / "deploy-state.json")
        self.assertEqual(backups, state_dir / "backups")
        self.assertEqual(lock, state_dir / "deploy.lock")


if __name__ == "__main__":
    unittest.main()
