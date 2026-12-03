"""Installer stage registry.

The stages are listed in execution order. ``implemented`` is a factual flag:
the CLI must never present an unimplemented stage as ready.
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
    StageSpec("system", "Stage B - System preparation", True),
    StageSpec("runtime", "Stage C - Runtime installation", True),
    StageSpec("deploy", "Stage D - ZNERTIA deployment", True),
    StageSpec("login", "Stage E - First-login preparation", True),
    StageSpec("validate", "Stage F - Validation and completion", True),
)
