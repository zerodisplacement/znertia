from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from installer.lib.errors import ValidationError
from installer.lib.log import Logger
from installer.stages.deploy import run_deploy
from installer.stages.validate import run_validation
from tests.deploy.helpers import make_fixture

from .fakes import FakeRunner, result


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


UPSTREAM = """\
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


def generated(live: Path, entry) -> None:  # noqa: ANN001
    live.mkdir(parents=True, exist_ok=True)
    (live / "style.css").write_text("generated\n", encoding="utf-8")


def make_repo(tmp: Path, upstream: str = UPSTREAM):
    repo, home, manifest = make_fixture(tmp)
    (repo / "bootstrap").mkdir(parents=True)
    (repo / "bootstrap" / "upstream.toml").write_text(upstream, encoding="utf-8")
    engine = repo / "src/theme-system/bin/theme-engine.py"
    engine.parent.mkdir(parents=True)
    engine.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    return repo, home, manifest


def deploy_fixture(repo: Path, home: Path, state_dir: Path) -> None:
    run_deploy(
        repo_root=repo,
        home=home,
        state_dir=state_dir,
        logger=quiet(),
        runner=FakeRunner(lambda argv: result(argv)),  # type: ignore[arg-type]
        env={"HOME": str(home), "LANG": "C.UTF-8"},
        local_path=home / "missing-local.toml",
        generator=generated,
    )


class ValidateStageTests(unittest.TestCase):
    def test_clean_deploy_validates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_repo(Path(tmp))
            state_dir = home / ".local/state/znertia"
            deploy_fixture(repo, home, state_dir)
            runner = FakeRunner(
                lambda argv: result(argv, stdout="validate ok\n")
            )
            report = run_validation(
                repo_root=repo,
                home=home,
                state_dir=state_dir,
                runner=runner,  # type: ignore[arg-type]
                logger=quiet(),
                env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                local_path=home / "missing-local.toml",
            )
            self.assertTrue(report.ok)
            self.assertIn("theme-engine validate succeeded", report.checks)

    def test_content_drift_is_a_validation_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_repo(Path(tmp))
            state_dir = home / ".local/state/znertia"
            deploy_fixture(repo, home, state_dir)
            (home / ".config/app/plain.txt").write_text(
                "user changed this\n", encoding="utf-8"
            )
            runner = FakeRunner(lambda argv: result(argv))
            with self.assertRaises(ValidationError) as raised:
                run_validation(
                    repo_root=repo,
                    home=home,
                    state_dir=state_dir,
                    runner=runner,  # type: ignore[arg-type]
                    logger=quiet(),
                    env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                    local_path=home / "missing-local.toml",
                )
            self.assertIn("content drift", str(raised.exception))

    def test_missing_required_command_is_a_validation_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_repo(
                Path(tmp),
                UPSTREAM.replace(
                    "required = []",
                    'required = ["definitely-not-a-znertia-command"]',
                ),
            )
            state_dir = home / ".local/state/znertia"
            deploy_fixture(repo, home, state_dir)
            runner = FakeRunner(lambda argv: result(argv))
            with self.assertRaises(ValidationError) as raised:
                run_validation(
                    repo_root=repo,
                    home=home,
                    state_dir=state_dir,
                    runner=runner,  # type: ignore[arg-type]
                    logger=quiet(),
                    env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                    local_path=home / "missing-local.toml",
                )
            self.assertIn("required command is missing", str(raised.exception))

    def test_theme_engine_failure_is_a_validation_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, home, _ = make_repo(Path(tmp))
            state_dir = home / ".local/state/znertia"
            deploy_fixture(repo, home, state_dir)

            def handler(argv):
                if "validate" in argv:
                    return result(argv, returncode=1, stderr="bad palette")
                return result(argv)

            runner = FakeRunner(handler)
            with self.assertRaises(ValidationError) as raised:
                run_validation(
                    repo_root=repo,
                    home=home,
                    state_dir=state_dir,
                    runner=runner,  # type: ignore[arg-type]
                    logger=quiet(),
                    env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                    local_path=home / "missing-local.toml",
                )
            self.assertIn("theme-engine validate failed", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
