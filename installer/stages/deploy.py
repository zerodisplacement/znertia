"""Stage D: manifest-driven ZNERTIA deployment.

The deployment engine owns every write. This stage only resolves machine
tokens, loads previous ownership state, plans against the live home, invokes
the generator for derived output, and maps failures onto the installer's stable
exit-code contract.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from deploy._system_control_core import ConfigError
from deploy.engine import (
    ApplyResult,
    DeployEngine,
    DeployError as EngineDeployError,
    RollbackError as EngineRollbackError,
    load_state,
    owned_mappings,
)
from deploy.local import LocalProfileError, load_local_tokens
from deploy.manifest import ManifestError, PathEntry, load_manifest
from deploy.overlay import Overlay, OverlayError, load_strategy_map
from deploy.plan import Plan, PlanConflict, Planner
from deploy.render import TokenError, build_tokens

from ..lib.errors import (
    DeployConflictError,
    ExitCode,
    IntegrityError,
    RollbackError,
    ValidationError,
)
from ..lib.log import Logger
from ..lib.privileges import Privileges
from ..lib.runner import Runner


@dataclass
class DeployReport:
    plan: Plan
    result: ApplyResult | None = None
    dry_run: bool = False

    @property
    def changed(self) -> int:
        return len(self.plan.changes())

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "deploy",
            "result": "planned" if self.dry_run else "deployed",
            "manifest_version": self.plan.manifest_version,
            "changes": self.changed,
            "conflicts": len(self.plan.conflicts),
            "missing_sources": list(self.plan.missing_sources),
            "warnings": list(self.plan.warnings),
            "applied": None if self.result is None else self.result.to_dict(),
        }


class ThemeEngineGenerator:
    """Run the deployed theme engine headlessly during Stage D."""

    def __init__(
        self,
        *,
        runner: Runner,
        repo_root: Path,
        home: Path,
        tokens: Mapping[str, str],
        theme: str,
        logger: Logger | None = None,
    ) -> None:
        self.runner = runner
        self.repo_root = repo_root
        self.home = home
        self.tokens = dict(tokens)
        self.theme = theme
        self.logger = logger

    def __call__(self, live: Path, entry: PathEntry) -> None:
        engine = self.repo_root / "src" / "theme-system" / "bin" / "theme-engine.py"
        if not engine.is_file():
            raise EngineDeployError(f"theme engine is missing: {engine}")

        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": self.tokens["CONFIG_HOME"],
            "XDG_DATA_HOME": self.tokens["DATA_HOME"],
            "XDG_STATE_HOME": self.tokens["STATE_HOME"],
            "XDG_CACHE_HOME": self.tokens["CACHE_HOME"],
            "XDG_RUNTIME_DIR": self.tokens["RUNTIME_DIR"],
            "USER": self.tokens["USER"],
            "LOGNAME": self.tokens["USER"],
            "LANG": self.tokens.get("LOCALE", "C.UTF-8"),
            "LC_ALL": self.tokens.get("LOCALE", "C.UTF-8"),
        }
        result = self.runner.run(
            [sys.executable, str(engine), "prepare", self.theme],
            env_extra=env,
            timeout=180.0,
        )
        if not result.ok:
            detail = result.first_error_line
            raise EngineDeployError(
                f"theme-engine prepare failed for {entry.component}: {detail}"
            )
        if not live.exists():
            raise EngineDeployError(
                f"theme-engine prepare returned success but produced no output: {live}"
            )
        if self.logger is not None:
            self.logger.info(f"generated {entry.component} output at {live}")


def deploy_paths(state_dir: Path) -> tuple[Path, Path, Path]:
    return (
        state_dir / "deploy-state.json",
        state_dir / "backups",
        state_dir / "deploy.lock",
    )


def local_profile_path(home: Path, tokens: Mapping[str, str]) -> Path:
    return Path(tokens["CONFIG_HOME"]) / "znertia" / "local.toml"


def default_local_profile(home: Path, env: Mapping[str, str] | None = None) -> Path:
    active = env if env is not None else dict(os.environ)
    config_home = _config_home(active, home)
    return config_home / "znertia" / "local.toml"


def _config_home(env: Mapping[str, str], home: Path) -> Path:
    from deploy._system_control_core import config_home_dir

    return config_home_dir(env, home=home)


def _tokens(
    *,
    home: Path,
    env: Mapping[str, str] | None,
    session_id: str,
    local_path: Path | None,
) -> dict[str, str]:
    active = env if env is not None else dict(os.environ)
    path = local_path if local_path is not None else default_local_profile(home, active)
    try:
        overrides = load_local_tokens(path)
        return build_tokens(
            home,
            env=active,
            local=overrides,
            session_id=session_id,
        )
    except (LocalProfileError, TokenError, ConfigError, OSError, ValueError) as exc:
        raise IntegrityError(str(exc)) from exc


def build_overlay(
    *,
    repo_root: Path,
    home: Path,
    config_home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Overlay:
    """Build the user-override composer for the deployed config tree.

    The policy comes from the versioned Setup index in the release, not from
    the live copy, so an upgrade can never be steered by stale live metadata.
    ``config_home`` defaults to the shared XDG resolver; no legacy ``~/.config``
    location is checked or migrated.  Explicitly supplied ``config_home`` and
    ``env`` are honoured without reading the process environment.
    """

    if config_home is None:
        active = dict(os.environ) if env is None else env
        config_home = _config_home(active, home)
    index_path = repo_root / "src" / "znertia" / "config" / "index.json"
    if not index_path.is_file():
        # Releases that predate the Setup index have no overridable files.
        # Treating a missing index as an empty policy keeps upgrades from
        # older releases working while the index is still the single source
        # of truth whenever it is present.
        strategies = {}
    else:
        try:
            strategies = load_strategy_map(index_path)
        except OverlayError as exc:
            raise IntegrityError(str(exc)) from exc
    return Overlay(
        config_home=config_home,
        overrides_root=config_home / "znertia" / "overrides",
        strategies=strategies,
    )


def plan_deploy(
    *,
    repo_root: Path,
    home: Path,
    state_dir: Path,
    session_id: str = "znertia",
    env: Mapping[str, str] | None = None,
    local_path: Path | None = None,
    force: bool = False,
) -> tuple[Plan, dict[str, str]]:
    manifest_path = repo_root / "deploy" / "manifest.toml"
    try:
        manifest = load_manifest(manifest_path)
    except ManifestError as exc:
        raise IntegrityError(str(exc)) from exc

    active = env if env is not None else dict(os.environ)
    tokens = _tokens(
        home=home,
        env=active,
        session_id=session_id,
        local_path=local_path,
    )

    state_path, _, _ = deploy_paths(state_dir)
    try:
        state = load_state(state_path)
        owned_files, owned_links = owned_mappings(state)
    except EngineDeployError as exc:
        raise ValidationError(str(exc)) from exc

    planner = Planner(
        manifest,
        repo_root=repo_root,
        home=home,
        tokens=tokens,
        owned_files=owned_files,
        owned_links=owned_links,
        force=force,
        overlay=build_overlay(
            repo_root=repo_root,
            home=home,
            config_home=Path(tokens["CONFIG_HOME"]),
        ),
    )
    return planner.plan(), tokens


def run_deploy(
    *,
    repo_root: Path,
    home: Path,
    state_dir: Path,
    logger: Logger,
    runner: Runner,
    session_id: str = "znertia",
    theme: str = "nord",
    env: Mapping[str, str] | None = None,
    local_path: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    generator: Callable[[Path, PathEntry], None] | None = None,
) -> DeployReport:
    plan, tokens = plan_deploy(
        repo_root=repo_root,
        home=home,
        state_dir=state_dir,
        session_id=session_id,
        env=env,
        local_path=local_path,
        force=force,
    )

    for warning in plan.warnings:
        logger.warn(warning)

    if plan.conflicts:
        raise DeployConflictError(str(PlanConflict(plan.conflicts)))
    if plan.missing_sources:
        raise IntegrityError(
            "cannot deploy; missing or unrenderable source(s): "
            + "; ".join(plan.missing_sources)
        )
    if plan.override_errors:
        raise IntegrityError(
            "cannot deploy; invalid override(s): " + "; ".join(plan.override_errors)
        )

    if dry_run:
        return DeployReport(plan=plan, dry_run=True)

    state_path, backup_root, lock_path = deploy_paths(state_dir)
    if generator is None:
        generator = ThemeEngineGenerator(
            runner=runner,
            repo_root=repo_root,
            home=home,
            tokens=tokens,
            theme=theme,
            logger=logger,
        )

    engine = DeployEngine(
        repo_root=repo_root,
        home=home,
        state_path=state_path,
        backup_root=backup_root,
        generator=generator,
        logger=logger,
        lock_path=lock_path,
    )
    try:
        result = engine.apply(plan)
    except EngineRollbackError as exc:
        raise RollbackError(str(exc)) from exc
    except PlanConflict as exc:
        raise DeployConflictError(str(exc)) from exc
    except EngineDeployError as exc:
        raise ValidationError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - generator failures must map to exit 70
        raise ValidationError(f"deployment failed and was rolled back: {exc}") from exc

    return DeployReport(plan=plan, result=result)


def deploy_exit_code(report: DeployReport) -> int:
    return int(ExitCode.SUCCESS)


__all__ = [
    "DeployReport",
    "ThemeEngineGenerator",
    "build_overlay",
    "deploy_exit_code",
    "deploy_paths",
    "local_profile_path",
    "plan_deploy",
    "run_deploy",
]
