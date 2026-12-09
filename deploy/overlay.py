"""First-party configuration overrides.

ZNERTIA ships *defaults* in ``src/`` and deploys them to managed live paths.
Users must be able to customise those files without their edits being replaced
by the next deployment. This module defines the ownership layers and the
format-aware composition rules used to build the *effective* file that is
actually deployed.

Layers
------
``default``
    Maintained by ZNERTIA, versioned in Git, deployed to the managed live path.
``override``
    Owned by the user, stored separately under ``~/.config/znertia/overrides``.
    Deployment never writes, deletes, or backs up the override tree.
``effective``
    The managed live file. It is the deterministic result of applying the
    override to the default with the strategy declared for that file.

Strategies are explicit and format-specific. There is no generic text merge:

``hyprland-append``
    The override is a Hyprland fragment appended after the default. Later
    directives win, so a fragment does not need to copy the whole module.
``json-merge``
    Structural merge of two JSON objects: nested objects merge recursively and
    any non-object value (including arrays) from the override replaces the
    default value.
``toml-replace``
    ``tomllib`` validates both documents, then the override is used whole.
    TOML has no include mechanism and a generic table merge would silently
    reorder arrays of tables, so replacement is the documented strategy.
``text-replace``
    The override is used whole after UTF-8/NUL validation. Suitable for plain
    text, JSONC, and files where composition would be ambiguous.
``none``
    The file is managed by ZNERTIA and is not user-overridable.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from ._system_control_core import (
    ConfigError,
    MergeStrategy,
    safe_relative_path as _safe_relative_path,
)

OVERRIDES_REL = PurePosixPath("znertia", "overrides")
MANAGED_CONFIG_PREFIX = PurePosixPath("znertia", "config")
OVERRIDE_HEADER = "# --- ZNERTIA user overrides begin ---"
OVERRIDE_FOOTER = "# --- ZNERTIA user overrides end ---"


class OverlayError(ValueError):
    """An override is malformed, unsafe, or cannot be composed."""


STRATEGIES = frozenset(strategy.value for strategy in MergeStrategy)


def parse_strategy(value: Any, *, origin: str) -> MergeStrategy:
    if not isinstance(value, str) or value not in STRATEGIES:
        raise OverlayError(
            f"{origin}: unsupported merge strategy {value!r}; "
            f"expected one of {', '.join(sorted(STRATEGIES))}"
        )
    return MergeStrategy(value)


def _relative(value: str | PurePosixPath, *, origin: str) -> PurePosixPath:
    """Validate and normalize a safe POSIX relative path (without remapping)."""

    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise OverlayError(f"{origin}: invalid path {value!r}") from exc
    if not isinstance(raw, str):
        raise OverlayError(f"{origin}: path must be a safe relative path: {value!r}")
    try:
        return _safe_relative_path(raw, where=origin)
    except (ConfigError, ValueError) as exc:
        raise OverlayError(
            f"{origin}: path must be a safe relative path: {value!r}"
        ) from exc


def override_relative(path: str | PurePosixPath) -> PurePosixPath:
    """Map a config-home-relative live path to its override-relative path.

    Paths in the canonical tree drop the ``znertia/config`` prefix so the
    override tree stays readable:

    ``znertia/config/hyprland/input.conf`` -> ``hyprland/input.conf``
    ``walker/config.toml``                 -> ``walker/config.toml``
    """

    relative = _relative(path, origin="override path")
    if relative.parts[: len(MANAGED_CONFIG_PREFIX.parts)] == MANAGED_CONFIG_PREFIX.parts:
        return PurePosixPath(*relative.parts[len(MANAGED_CONFIG_PREFIX.parts) :])
    return relative


def load_strategy_map(index_path: Path) -> dict[PurePosixPath, MergeStrategy]:
    """Read override policy from the canonical validated Setup index.

    Only indexed files can be customised. A file without a ``merge`` field (or
    with ``"none"``) is managed and not overridable. Full document, ID, path,
    duplicate, metadata, and strategy validation is shared with Setup. Source
    file existence is checked by the live Setup consumer, not by deployment's
    reading of the shipped source index.
    """

    from ._system_control_core import load_index

    try:
        index = load_index(index_path, Path.cwd(), check_files=False)
    except (ConfigError, OSError, ValueError) as exc:
        raise OverlayError(str(exc)) from exc

    strategies: dict[PurePosixPath, MergeStrategy] = {}
    for category in index.categories:
        for item in category.files:
            if item.merge is MergeStrategy.NONE:
                continue
            strategies[_relative(item.path, origin="configuration index path")] = (
                item.merge
            )
    return strategies


def validate_hyprland_fragment(text: str, *, origin: str) -> None:
    """Reject clearly broken fragments before they reach Hyprland.

    Hyprland uses ``{}`` blocks. A fragment with unbalanced braces would break
    the whole configuration after composition, so it is rejected here. Braces
    inside comments and quoted strings are ignored.
    """

    depth = 0
    in_quote = False
    escaped = False
    for line in text.splitlines():
        for char in line:
            if in_quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_quote = False
                continue
            if char == "#":
                break
            if char == '"':
                in_quote = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth < 0:
                    raise OverlayError(f"{origin}: unbalanced '}}' in Hyprland override")
    if in_quote:
        raise OverlayError(f"{origin}: unterminated string in Hyprland override")
    if depth:
        raise OverlayError(f"{origin}: unbalanced '{{' in Hyprland override")


def _decode(data: bytes, *, origin: str) -> str:
    if b"\x00" in data:
        raise OverlayError(f"{origin}: contains a NUL byte")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OverlayError(f"{origin}: not valid UTF-8: {exc}") from exc


def _with_final_newline(text: str) -> str:
    return text if text.endswith("\n") else text + "\n"


def _hyprland_has_directives(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return True
    return False


def compose_hyprland(default: bytes, override: bytes, *, origin: str) -> bytes:
    default_text = _decode(default, origin=f"{origin} default")
    override_text = _decode(override, origin=origin)
    validate_hyprland_fragment(override_text, origin=origin)
    if not _hyprland_has_directives(override_text):
        return default
    body = _with_final_newline(default_text)
    if not body.endswith("\n\n"):
        body += "\n"
    return (
        body
        + OVERRIDE_HEADER
        + "\n"
        + _with_final_newline(override_text)
        + OVERRIDE_FOOTER
        + "\n"
    ).encode("utf-8")


def _deep_merge(default: Any, override: Any) -> Any:
    if isinstance(default, dict) and isinstance(override, dict):
        merged = dict(default)
        for key, value in override.items():
            merged[key] = _deep_merge(merged[key], value) if key in merged else value
        return merged
    return override


def compose_json(default: bytes, override: bytes, *, origin: str) -> bytes:
    def parse(data: bytes, label: str) -> dict[str, Any]:
        try:
            value = json.loads(_decode(data, origin=label))
        except json.JSONDecodeError as exc:
            raise OverlayError(f"{label}: invalid JSON: {exc}") from exc
        if not isinstance(value, dict):
            raise OverlayError(f"{label}: JSON override target must be an object")
        return value

    merged = _deep_merge(
        parse(default, f"{origin} default"),
        parse(override, origin),
    )
    text = json.dumps(merged, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return text.encode("utf-8")


def compose_toml(default: bytes, override: bytes, *, origin: str) -> bytes:
    try:
        tomllib.loads(_decode(default, origin=f"{origin} default"))
    except (tomllib.TOMLDecodeError, OverlayError) as exc:
        raise OverlayError(f"{origin} default: invalid TOML: {exc}") from exc
    text = _decode(override, origin=origin)
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise OverlayError(f"{origin}: invalid TOML: {exc}") from exc
    if not text.strip():
        raise OverlayError(f"{origin}: refusing to replace configuration with an empty file")
    return _with_final_newline(text).encode("utf-8")


def compose_text(_default: bytes, override: bytes, *, origin: str) -> bytes:
    text = _decode(override, origin=origin)
    if not text.strip():
        raise OverlayError(f"{origin}: refusing to replace configuration with an empty file")
    return _with_final_newline(text).encode("utf-8")


def compose_bytes(
    strategy: MergeStrategy,
    default: bytes,
    override: bytes,
    *,
    origin: str,
) -> bytes:
    if strategy is MergeStrategy.HYPRLAND_APPEND:
        return compose_hyprland(default, override, origin=origin)
    if strategy is MergeStrategy.JSON_MERGE:
        return compose_json(default, override, origin=origin)
    if strategy is MergeStrategy.TOML_REPLACE:
        return compose_toml(default, override, origin=origin)
    if strategy is MergeStrategy.TEXT_REPLACE:
        return compose_text(default, override, origin=origin)
    return default


@dataclass(frozen=True)
class OverrideRecord:
    live: PurePosixPath
    override: Path
    strategy: MergeStrategy


@dataclass
class Overlay:
    """Compose user overrides for files under one config home."""

    config_home: Path
    overrides_root: Path
    strategies: Mapping[PurePosixPath, MergeStrategy]
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.config_home = self.config_home.expanduser()
        self.overrides_root = self.overrides_root.expanduser()
        self.strategies = {
            PurePosixPath(key): parse_strategy(
                value, origin=f"overlay:{PurePosixPath(key).as_posix()}"
            )
            for key, value in self.strategies.items()
        }

    def override_path(self, live_relative: PurePosixPath) -> Path:
        return self.overrides_root / override_relative(live_relative)

    def override_for(self, live: Path) -> Path | None:
        """Return the override path for ``live``, or ``None`` when managed."""

        match = self._strategy_for(live)
        if match is None:
            return None
        return self.override_path(match[0])

    def _strategy_for(self, live: Path) -> tuple[PurePosixPath, MergeStrategy] | None:
        try:
            relative = live.relative_to(self.config_home)
        except ValueError:
            return None
        key = PurePosixPath(*relative.parts)
        strategy = self.strategies.get(key)
        if strategy is None or strategy is MergeStrategy.NONE:
            return None
        return key, strategy

    def compose(self, live: Path, default: bytes) -> bytes:
        """Return the effective bytes for ``live`` (default + override)."""

        match = self._strategy_for(live)
        if match is None:
            return default
        relative, strategy = match
        overrides_root = Path(os.path.abspath(os.fspath(self.overrides_root)))
        override = overrides_root / override_relative(relative)
        from ._system_control_core import override_exists

        try:
            if not override_exists(overrides_root, override):
                return default
        except ConfigError as exc:
            raise OverlayError(str(exc)) from exc
        override_bytes = _read_override(override, overrides_root)
        origin = override_relative(relative).as_posix()
        return compose_bytes(strategy, default, override_bytes, origin=origin)

    def discover(self) -> list[OverrideRecord]:
        """Find overrides and report unknown ones without deleting them.

        Unknown files are preserved: they are user data. They are surfaced as
        warnings so a typo does not silently do nothing.
        """

        records: list[OverrideRecord] = []
        root = Path(os.path.abspath(os.fspath(self.overrides_root)))
        from ._system_control_core import check_override_root

        try:
            if not check_override_root(root):
                return records
        except ConfigError as exc:
            raise OverlayError(str(exc)) from exc

        known: dict[PurePosixPath, tuple[PurePosixPath, MergeStrategy]] = {}
        for relative, strategy in self.strategies.items():
            known[override_relative(relative)] = (relative, strategy)

        try:
            paths = sorted(root.rglob("*"))
        except OSError as exc:
            raise OverlayError(f"cannot scan override root {root}: {exc}") from exc

        for path in paths:
            if path.is_symlink():
                raise OverlayError(
                    f"override path component or target is a symlink; rejected: {path}"
                )
            if path.is_dir():
                continue
            relative = PurePosixPath(*path.relative_to(root).parts)
            if relative.parts and relative.parts[0].startswith("."):
                continue
            if relative not in known:
                self.warnings.append(
                    f"override has no matching configuration entry and is preserved: {path}"
                )
                continue
            live, strategy = known[relative]
            records.append(
                OverrideRecord(live=live, override=path, strategy=strategy)
            )
        return records

    def invalid_overrides(self) -> list[str]:
        """Validate every known override against its current default.

        This is used at plan time for diagnostics. Composition itself also
        validates, so a caller cannot bypass this by skipping the check.
        """

        problems: list[str] = []
        for record in self.discover():
            default = self.config_home / record.live
            if not default.is_file():
                problems.append(
                    f"override {record.override} has no deployed default at {default}"
                )
                continue
            try:
                compose_bytes(
                    record.strategy,
                    default.read_bytes(),
                    _read_override(record.override, self.overrides_root),
                    origin=override_relative(record.live).as_posix(),
                )
            except OverlayError as exc:
                problems.append(str(exc))
        return problems


def _read_override(path: Path, root: Path) -> bytes:
    """Read one contained regular override with no-follow directory checks."""

    from ._system_control_core import read_override_file

    try:
        return read_override_file(root, path)
    except (ConfigError, OSError) as exc:
        raise OverlayError(str(exc)) from exc


def validate_overrides(
    config_home: Path,
    overrides_root: Path,
    strategies: Mapping[PurePosixPath, MergeStrategy],
) -> list[str]:
    overlay = Overlay(
        config_home=config_home,
        overrides_root=overrides_root,
        strategies=strategies,
    )
    problems = overlay.invalid_overrides()
    problems.extend(overlay.warnings)
    return problems


__all__ = [
    "MergeStrategy",
    "Overlay",
    "OverlayError",
    "OverrideRecord",
    "STRATEGIES",
    "compose_bytes",
    "compose_hyprland",
    "compose_json",
    "compose_text",
    "compose_toml",
    "load_strategy_map",
    "override_relative",
    "parse_strategy",
    "validate_hyprland_fragment",
    "validate_overrides",
]
