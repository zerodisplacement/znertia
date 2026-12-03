"""ZNERTIA deployment engine.

The engine consumes ``deploy/manifest.toml`` and performs a validated,
reversible source-to-live deployment. It never fetches runtime artifacts and
never runs any part of the installation as root.
"""

from __future__ import annotations

from .engine import (
    ApplyResult,
    DeployEngine,
    DeployError,
    RollbackError,
    load_state,
    owned_mappings,
)
from .local import LocalProfileError, load_local_tokens, merge_tokens
from .manifest import Manifest, ManifestError, PathEntry, load_manifest
from .plan import Action, Operation, Plan, Planner, PlanConflict
from .render import TokenError, build_tokens, render_text

__all__ = [
    "Action",
    "ApplyResult",
    "DeployEngine",
    "DeployError",
    "LocalProfileError",
    "Manifest",
    "ManifestError",
    "Operation",
    "PathEntry",
    "Plan",
    "PlanConflict",
    "Planner",
    "RollbackError",
    "TokenError",
    "build_tokens",
    "load_local_tokens",
    "load_manifest",
    "load_state",
    "merge_tokens",
    "owned_mappings",
    "render_text",
]
