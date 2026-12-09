"""Stage F: read-only validation and completion checks."""

from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from deploy.engine import DeployEngine
from deploy.plan import Plan

from ..lib.errors import (
    DeployConflictError,
    IntegrityError,
    ServiceError,
    ValidationError,
)
from ..lib.log import Logger
from ..lib.runner import Runner
from ..lib.upstream import UpstreamError, load_upstream
from .deploy import deploy_paths, plan_deploy, run_deploy


@dataclass
class ValidationReport:
    checks: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "validate",
            "result": "pass" if self.ok else "fail",
            "checks": list(self.checks),
            "warnings": list(self.warnings),
            "problems": list(self.problems),
        }


def _target_env(home: Path, env: Mapping[str, str] | None) -> dict[str, str]:
    active = dict(env if env is not None else os.environ)
    parts = [
        str(home / ".local" / "bin"),
        active.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
    ]
    active["HOME"] = str(home)
    active["PATH"] = ":".join(parts)
    active.setdefault("USER", home.name)
    return active


def run_validation(
    *,
    repo_root: Path,
    home: Path,
    state_dir: Path,
    runner: Runner,
    logger: Logger,
    session_id: str = "znertia",
    env: Mapping[str, str] | None = None,
    local_path: Path | None = None,
) -> ValidationReport:
    active = _target_env(home, env)
    report = ValidationReport()

    try:
        upstream = load_upstream(repo_root / "bootstrap" / "upstream.toml")
    except UpstreamError as exc:
        raise IntegrityError(str(exc)) from exc

    for command in upstream.required_commands:
        resolved = shutil.which(command, path=active["PATH"])
        if resolved is None:
            report.problems.append(f"required command is missing: {command}")
        else:
            report.checks.append(f"command {command} -> {resolved}")
    for command in upstream.optional_commands:
        if shutil.which(command, path=active["PATH"]) is None:
            report.warnings.append(f"optional command is missing: {command}")

    try:
        plan, tokens = plan_deploy(
            repo_root=repo_root,
            home=home,
            state_dir=state_dir,
            session_id=session_id,
            env=active,
            local_path=local_path,
        )
    except DeployConflictError:
        raise
    if plan.conflicts:
        from deploy.plan import PlanConflict

        raise DeployConflictError(str(PlanConflict(plan.conflicts)))
    if plan.missing_sources:
        raise IntegrityError(
            "validation found missing or unrenderable source(s): "
            + "; ".join(plan.missing_sources)
        )
    if plan.override_errors:
        raise IntegrityError(
            "validation found invalid override(s): "
            + "; ".join(plan.override_errors)
        )

    engine = DeployEngine(
        repo_root=repo_root,
        home=home,
        state_path=deploy_paths(state_dir)[0],
        backup_root=deploy_paths(state_dir)[1],
        generator=None,
    )
    drift = engine.verify(plan)
    report.problems.extend(drift)
    if not drift:
        report.checks.append("deployed files and symlinks match the manifest")

    engine_script = repo_root / "src" / "theme-system" / "bin" / "theme-engine.py"
    if not engine_script.is_file():
        raise IntegrityError(f"theme engine is missing: {engine_script}")
    theme_env = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": tokens["CONFIG_HOME"],
        "XDG_DATA_HOME": tokens["DATA_HOME"],
        "XDG_STATE_HOME": tokens["STATE_HOME"],
        "XDG_CACHE_HOME": tokens["CACHE_HOME"],
        "XDG_RUNTIME_DIR": tokens["RUNTIME_DIR"],
        "USER": tokens["USER"],
        "LANG": tokens.get("LOCALE", active.get("LANG", "C.UTF-8")),
        "LC_ALL": tokens.get("LOCALE", active.get("LC_ALL", "C.UTF-8")),
        "PATH": active["PATH"],
    }
    theme_result = runner.run(
        [sys.executable, str(engine_script), "validate"],
        env_extra=theme_env,
        timeout=180.0,
    )
    if not theme_result.ok:
        report.problems.append(
            "theme-engine validate failed: " + theme_result.first_error_line
        )
    else:
        report.checks.append("theme-engine validate succeeded")

    if not report.ok:
        raise ValidationError(
            "validation failed: " + "; ".join(report.problems),
            hint="inspect the deployment state and install log before retrying",
        )
    return report


__all__ = ["ValidationReport", "run_validation"]
