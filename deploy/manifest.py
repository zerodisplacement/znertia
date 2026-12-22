"""Loading and validation for ``deploy/manifest.toml``.

The manifest is the deployment contract. Validation is strict and happens
before any planning or filesystem change so a broken manifest cannot partially
deploy a desktop.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

LIVE_PREFIXES = ("~/", "/etc/")
OWNERSHIP_CLASSES = {
    "source",
    "default",
    "generated",
    "link",
    "state",
    "runtime",
    "local",
    "ignore",
}
STRATEGIES = {
    "render-or-copy",
    "render-copy",
    "render-copy-tree",
    "copy",
    "copy-tree",
    "regenerate",
    "symlink",
    "symlink-after-target-verification",
    "preserve",
    "fetch-with-checksum",
    "preserve-and-merge",
    "never-touch",
    "systemctl-enable",
}


class ManifestError(ValueError):
    """The deployment manifest is missing, malformed, or inconsistent."""


@dataclass(frozen=True)
class Policy:
    source_root: str
    generated_root: str
    state_root: str
    runtime_root: str
    backup_before_write: bool
    require_preflight: bool
    preserve_unknown_files: bool
    preserve_user_state: bool
    atomic_writes: bool
    allow_root_tui: bool


@dataclass(frozen=True)
class PathEntry:
    index: int
    component: str
    live: str
    cls: str
    strategy: str
    repo: str | None = None
    target: str | None = None
    generated_from: str | None = None
    generated_by: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class Manifest:
    path: Path
    schema_version: int
    manifest_version: str
    project: str
    description: str
    policy: Policy
    classes: dict[str, dict[str, Any]] = field(default_factory=dict)
    paths: tuple[PathEntry, ...] = ()
    invariants: dict[str, bool] = field(default_factory=dict)


def expand_path(value: str, home: Path, config_home: Path | None = None) -> Path:
    """Expand home/config-home prefixes without touching any other shell syntax.

    ``~/.config`` refers to the shared resolved XDG configuration home, not an
    independently hardcoded ``$HOME/.config``.  Other ``~/`` paths remain
    relative to the user's home.  No symlink resolution is performed here.
    """

    base_config = home / ".config" if config_home is None else config_home
    if value == "~/.config":
        return base_config
    if value.startswith("~/.config/"):
        suffix = value[len("~/.config/") :]
        # Copy-tree manifest entries traditionally end in ``/``.  Strip one
        # trailing separator; reject actual traversal before joining a trusted
        # base.  Manifest entries are versioned but expansion stays fail-closed.
        if suffix.endswith("/") and suffix != "/":
            suffix = suffix[:-1]
        if suffix == "":
            return base_config
        suffix_parts = suffix.split("/")
        if any(part in ("", ".", "..") for part in suffix_parts):
            raise ManifestError(f"unsafe config-home path: {value!r}")
        return base_config.joinpath(*suffix_parts)
    if value == "~":
        return home
    if value.startswith("~/"):
        return home / value[2:]
    return Path(value)


def _require(data: dict[str, Any], key: str, *, section: str) -> Any:
    if key not in data:
        raise ManifestError(f"manifest section [{section}] is missing '{key}'")
    return data[key]


def _require_bool(section: dict[str, Any], key: str, name: str) -> bool:
    value = _require(section, key, section=name)
    if not isinstance(value, bool):
        raise ManifestError(f"manifest [{name}].{key} must be a boolean")
    return value


def load_manifest(path: Path) -> Manifest:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise ManifestError(f"cannot read deployment manifest {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ManifestError(f"invalid deployment manifest {path}: {exc}") from exc

    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise ManifestError(
            f"unsupported deployment manifest schema_version: {schema_version!r}"
        )

    policy_data = data.get("policy")
    if not isinstance(policy_data, dict):
        raise ManifestError("manifest is missing the [policy] section")
    policy = Policy(
        source_root=str(_require(policy_data, "source_root", section="policy")),
        generated_root=str(_require(policy_data, "generated_root", section="policy")),
        state_root=str(_require(policy_data, "state_root", section="policy")),
        runtime_root=str(_require(policy_data, "runtime_root", section="policy")),
        backup_before_write=_require_bool(policy_data, "backup_before_write", "policy"),
        require_preflight=_require_bool(policy_data, "require_preflight", "policy"),
        preserve_unknown_files=_require_bool(
            policy_data, "preserve_unknown_files", "policy"
        ),
        preserve_user_state=_require_bool(policy_data, "preserve_user_state", "policy"),
        atomic_writes=_require_bool(policy_data, "atomic_writes", "policy"),
        allow_root_tui=_require_bool(policy_data, "allow_root_tui", "policy"),
    )

    classes = data.get("classes")
    if not isinstance(classes, dict):
        raise ManifestError("manifest is missing the [classes] section")
    missing_classes = OWNERSHIP_CLASSES.difference(classes)
    if missing_classes:
        raise ManifestError(
            "manifest is missing ownership class(es): "
            + ", ".join(sorted(missing_classes))
        )

    raw_paths = data.get("paths")
    if not isinstance(raw_paths, list) or not raw_paths:
        raise ManifestError("manifest must declare at least one [[paths]] entry")

    entries: list[PathEntry] = []
    seen_live: set[str] = set()
    for index, raw in enumerate(raw_paths):
        if not isinstance(raw, dict):
            raise ManifestError(f"paths entry {index} must be a table")
        entry = _parse_entry(index, raw)
        if entry.live in seen_live:
            raise ManifestError(f"duplicate live path in manifest: {entry.live}")
        seen_live.add(entry.live)
        entries.append(entry)

    invariants = data.get("invariants")
    if not isinstance(invariants, dict):
        raise ManifestError("manifest is missing the [invariants] section")
    for key, value in invariants.items():
        if not isinstance(value, bool):
            raise ManifestError(f"invariant '{key}' must be a boolean")

    return Manifest(
        path=path,
        schema_version=schema_version,
        manifest_version=str(data.get("manifest_version", "")),
        project=str(data.get("project", "")),
        description=str(data.get("description", "")),
        policy=policy,
        classes={name: dict(body) for name, body in classes.items()},
        paths=tuple(entries),
        invariants=dict(invariants),
    )


def _parse_entry(index: int, raw: dict[str, Any]) -> PathEntry:
    for key in ("component", "live", "class", "strategy"):
        value = raw.get(key)
        if not isinstance(value, str) or not value:
            raise ManifestError(f"paths entry {index} is missing '{key}'")

    entry = PathEntry(
        index=index,
        component=str(raw["component"]),
        live=str(raw["live"]),
        cls=str(raw["class"]),
        strategy=str(raw["strategy"]),
        repo=_optional_str(raw, "repo", index),
        target=_optional_str(raw, "target", index),
        generated_from=_optional_str(raw, "generated_from", index),
        generated_by=_optional_str(raw, "generated_by", index),
        notes=_optional_str(raw, "notes", index),
    )

    if entry.cls not in OWNERSHIP_CLASSES:
        raise ManifestError(
            f"paths entry {index} ({entry.live}) has unknown class '{entry.cls}'"
        )
    if entry.strategy not in STRATEGIES:
        raise ManifestError(
            f"paths entry {index} ({entry.live}) has unknown strategy "
            f"'{entry.strategy}'"
        )
    if not entry.live.startswith(LIVE_PREFIXES):
        raise ManifestError(
            f"paths entry {index} live path must start with ~/ or /etc/: {entry.live}"
        )
    if "/home/" in entry.live:
        raise ManifestError(
            f"paths entry {index} contains a hard-coded home path: {entry.live}"
        )

    if entry.cls == "source":
        if not entry.repo:
            raise ManifestError(f"source entry {entry.live} is missing 'repo'")
        if not entry.repo.startswith("src/"):
            raise ManifestError(
                f"source entry {entry.live} repo path must start with src/: "
                f"{entry.repo}"
            )
        if entry.strategy not in {
            "copy",
            "copy-tree",
            "render-copy",
            "render-copy-tree",
        }:
            raise ManifestError(
                f"source entry {entry.live} has unsupported strategy "
                f"'{entry.strategy}'"
            )
    if entry.cls == "default":
        if not entry.repo:
            raise ManifestError(f"default entry {entry.live} is missing 'repo'")
        if not entry.repo.startswith("src/"):
            raise ManifestError(
                f"default entry {entry.live} repo path must start with src/: "
                f"{entry.repo}"
            )
        if entry.strategy not in {
            "copy",
            "copy-tree",
            "render-copy",
            "render-copy-tree",
        }:
            raise ManifestError(
                f"default entry {entry.live} has unsupported strategy "
                f"'{entry.strategy}'"
            )
    if entry.cls == "generated":
        if entry.strategy not in {"regenerate", "systemctl-enable"}:
            raise ManifestError(
                f"generated entry {entry.live} has unsupported strategy "
                f"'{entry.strategy}'"
            )
    if entry.cls == "state" and entry.strategy != "preserve":
        raise ManifestError(f"state entry {entry.live} must use preserve")
    if entry.cls == "local" and entry.strategy != "preserve-and-merge":
        raise ManifestError(
            f"local entry {entry.live} must use preserve-and-merge"
        )
    if entry.cls == "link":
        if entry.strategy not in {
            "symlink",
            "symlink-after-target-verification",
        }:
            raise ManifestError(
                f"link entry {entry.live} has unsupported strategy "
                f"'{entry.strategy}'"
            )
        if not entry.target:
            raise ManifestError(f"link entry {entry.live} is missing 'target'")
        if entry.target != "active theme wallpaper" and not entry.target.startswith(
            LIVE_PREFIXES
        ):
            raise ManifestError(
                f"link entry {entry.live} target must be absolute or ~/: "
                f"{entry.target}"
            )
        if entry.generated_from and not entry.generated_from.startswith("src/"):
            raise ManifestError(
                f"link entry {entry.live} generated_from must start with src/: "
                f"{entry.generated_from}"
            )
    if entry.cls == "runtime" and entry.strategy != "fetch-with-checksum":
        raise ManifestError(
            f"runtime entry {entry.live} must use fetch-with-checksum"
        )
    if entry.cls == "ignore" and entry.strategy != "never-touch":
        raise ManifestError(f"ignore entry {entry.live} must use never-touch")

    return entry


def _optional_str(raw: dict[str, Any], key: str, index: int) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise ManifestError(f"paths entry {index} key '{key}' must be a string")
    return value
