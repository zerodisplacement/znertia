"""Stage orchestration.

This build runs Stage A only. The orchestration boundary is established so
later stages can be added without growing a monolithic script.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .lib.config import Profile
from .lib.errors import ExitCode, UsageError
from .lib.hardware import network_probe
from .lib.log import Logger
from .lib.privileges import Privileges
from .lib.runner import Runner
from .stages import STAGES, StageSpec
from .stages.preflight import PreflightReport, run_preflight


@dataclass
class Context:
    repo_root: Path
    profile: Profile
    channel: str
    logger: Logger
    runner: Runner
    privileges: Privileges
    state_dir: Path
    json_output: bool = False


def planned_stages() -> tuple[StageSpec, ...]:
    return STAGES


def unimplemented_stages() -> tuple[StageSpec, ...]:
    return tuple(stage for stage in STAGES if not stage.implemented)


def run_preflight_only(
    ctx: Context,
    *,
    prober: Callable[[str, int, float], bool] = network_probe,
) -> int:
    """Run Stage A and return a stable exit code."""

    if ctx.json_output:
        ctx.logger.info(
            "Build status: Stage A only; stages B-F are not implemented."
        )
    else:
        ctx.logger.info(
            "Build status: Stage A only; this run is read-only. "
            "Stages B-F are not implemented."
        )

    report: PreflightReport = run_preflight(
        privileges=ctx.privileges,
        runner=ctx.runner,
        profile=ctx.profile,
        state_dir=ctx.state_dir,
        logger=ctx.logger,
        network_probe=prober,
    )

    if ctx.json_output:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        missing = ", ".join(stage.title for stage in unimplemented_stages())
        ctx.logger.info(f"Not implemented in this build: {missing}")

    return report.exit_code()


def run(ctx: Context, *, install: bool) -> int:
    if install:
        raise UsageError(
            "installation stages are not implemented in this build",
            hint=(
                "run with --preflight-only; Stage A is the only implemented "
                "stage in this milestone"
            ),
        )
    return run_preflight_only(ctx)


def summarise_plan() -> list[str]:
    return [
        f"{stage.title}: {'implemented' if stage.implemented else 'not implemented'}"
        for stage in STAGES
    ]


__all__ = [
    "Context",
    "ExitCode",
    "run",
    "run_preflight_only",
    "planned_stages",
    "unimplemented_stages",
    "summarise_plan",
]
