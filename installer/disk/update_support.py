"""Install privileged update support files into the target system.

The update helper, Polkit policy, rollback verification unit, APT sources and
system policy are declared in ``deploy/system-manifest.toml``. This installer
hook applies that manifest into the mounted target root using the same
declarative system-layer code the updater uses, then seeds the installed
baseline hashes so the first update can distinguish a user edit from an
upstream change.

Only paths below ``target_root`` are touched; no live system path is modified.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path
from typing import Any


class UpdateSupportError(RuntimeError):
    """Installing update support assets into the target failed."""


def _load_system_layer(repo_root: Path):
    try:
        from deploy import system_layer  # type: ignore[import-not-found]
    except Exception:  # noqa: BLE001 - fall back to the staged repository
        root = str(Path(repo_root).resolve())
        if root not in sys.path:
            sys.path.insert(0, root)
        from deploy import system_layer  # type: ignore[import-not-found]
    return system_layer


def install_update_support(
    target_root: Path,
    *,
    repo_root: Path | None = None,
    timestamp: str = "",
) -> dict[str, Any]:
    """Apply the system-layer manifest to ``target_root`` and seed state."""

    target_root = Path(target_root)
    repo = Path(repo_root) if repo_root is not None else Path("/usr/share/znertia")
    if not (repo / "deploy" / "system-manifest.toml").is_file():
        raise UpdateSupportError(
            f"update system manifest is missing from the installation source: {repo}"
        )
    system_layer = _load_system_layer(repo)
    stamp = timestamp or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    state_dir = target_root / "var" / "lib" / "znertia"
    try:
        plan = system_layer.plan_system(
            repo,
            live_root=target_root,
            state_path=state_dir / "system-state.json",
            timestamp=stamp,
        )
        if plan.conflicts:
            raise UpdateSupportError(
                "update system-layer conflicts during installation: "
                + ", ".join(change.live for change in plan.conflicts[:8])
            )
        applied = system_layer.apply_system(
            plan,
            live_root=target_root,
            state_path=state_dir / "system-state.json",
            timestamp=stamp,
        )
        seeded = system_layer.seed_system_state(
            repo,
            live_root=target_root,
            state_path=state_dir / "system-state.json",
            timestamp=stamp,
        )
        try:
            os.chmod(state_dir, 0o700)
        except OSError:
            pass
    except UpdateSupportError:
        raise
    except Exception as exc:  # noqa: BLE001 - convert to installer error type
        raise UpdateSupportError(f"cannot install update support: {exc}") from exc
    return {
        "changed": list(applied.get("changed", [])),
        "unchanged": int(applied.get("unchanged", 0)),
        "seeded_files": len(seeded.get("files", {})),
        "state_path": str(state_dir / "system-state.json"),
    }


__all__ = ["UpdateSupportError", "install_update_support"]
