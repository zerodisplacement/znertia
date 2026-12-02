"""Installer stage registry.

Only Stage A is implemented in this build. Later stages are listed so the CLI
can show the real plan without pretending the work exists.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StageSpec:
    key: str
    title: str
    implemented: bool


STAGES: tuple[StageSpec, ...] = (
    StageSpec("preflight", "Stage A - Preflight", True),
    StageSpec("system", "Stage B - System preparation", False),
    StageSpec("runtime", "Stage C - Runtime installation", False),
    StageSpec("deploy", "Stage D - ZNERTIA deployment", False),
    StageSpec("login", "Stage E - First-login preparation", False),
    StageSpec("validate", "Stage F - Validation and completion", False),
)
