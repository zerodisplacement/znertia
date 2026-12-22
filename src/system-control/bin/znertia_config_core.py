"""Shared, validated ZNERTIA configuration index primitives.

The index lives in the ZNERTIA core tree (``~/.local/share/znertia/config/index.json``)
and describes user-owned files under the XDG configuration home (``~/.config``).
It contains no override or merge machinery: the files in ``~/.config`` are the
user's files.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ICON_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*$")

# Derived output and rollback state are deliberately excluded even if an
# index is hand-edited.
DISALLOWED_PREFIXES = (
    ("theme-system", "generated"),
    ("theme-system", "state"),
    ("theme-system", "backups"),
    ("znertia", "backups"),
    ("znertia", "generated"),
    ("znertia", "state"),
)


class ConfigError(ValueError):
    """A configuration index, ID, or configuration path is invalid."""


class ConfigPathError(ConfigError):
    """A configuration-home or path cannot be used safely."""


@dataclass(frozen=True)
class ConfigFile:
    id: str
    label: str
    subtext: str
    path: str
    icon: str
    keywords: tuple[str, ...]
    live_path: Path


@dataclass(frozen=True)
class Category:
    id: str
    label: str
    description: str
    icon: str
    keywords: tuple[str, ...]
    files: tuple[ConfigFile, ...]


@dataclass(frozen=True)
class ConfigIndex:
    categories: tuple[Category, ...]
    files_by_id: dict[str, ConfigFile]


def _absolute_lexical(path: Path | str, *, where: str = "path") -> Path:
    """Return a normalized absolute path without resolving any symlinks."""

    try:
        raw = os.fspath(path)
    except TypeError as exc:
        raise ConfigPathError(f"{where}: expected a filesystem path: {path!r}") from exc
    if isinstance(raw, bytes):
        raise ConfigPathError(f"{where}: byte paths are not supported")
    if "\x00" in raw:
        raise ConfigPathError(f"{where}: path contains a NUL byte")
    try:
        expanded = os.path.abspath(os.path.normpath(raw))
    except (OSError, RuntimeError, ValueError) as exc:
        raise ConfigPathError(f"{where}: invalid path {raw!r}: {exc}") from exc
    return Path(expanded)


def home_dir(env: Mapping[str, str] | None = None) -> Path:
    active = os.environ if env is None else env
    home = active.get("HOME")
    candidate = Path(home) if home else Path.home()
    candidate = candidate.expanduser()
    return _absolute_lexical(candidate, where="HOME")


def config_home_dir(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    """Resolve the one authoritative XDG configuration home.

    Unset or empty ``XDG_CONFIG_HOME`` selects ``<home>/.config``. A set,
    non-empty value must be an absolute, NUL-free path.
    """

    active = os.environ if env is None else env
    base_home = home if home is not None else home_dir(active)
    base_home = _absolute_lexical(Path(os.fspath(base_home)).expanduser(), where="HOME")
    value = active.get("XDG_CONFIG_HOME")
    if value is None or value == "":
        return _absolute_lexical(base_home / ".config", where="XDG_CONFIG_HOME")
    if not isinstance(value, str):
        raise ConfigPathError(
            f"XDG_CONFIG_HOME: expected an absolute path string, got {value!r}"
        )
    if "\x00" in value:
        raise ConfigPathError("XDG_CONFIG_HOME: path contains a NUL byte")
    if value.startswith("~"):
        raise ConfigPathError(
            f"XDG_CONFIG_HOME: invalid relative path {value!r}; "
            "use an absolute path or leave it empty"
        )
    if not os.path.isabs(value):
        raise ConfigPathError(
            f"XDG_CONFIG_HOME: relative path {value!r} is invalid; "
            "use an absolute path or leave it empty"
        )
    return _absolute_lexical(value, where="XDG_CONFIG_HOME")


def default_index_path(config_home: Path) -> Path:
    """Return the core index path outside the user's config home."""
    home = config_home.parent if config_home.name == ".config" else config_home
    data_home = Path(os.environ.get("XDG_DATA_HOME") or (home / ".local" / "share"))
    return data_home / "znertia" / "config" / "index.json"


def _require_string(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{where}: expected a non-empty string")
    if "\x00" in value or "\n" in value or "\r" in value:
        raise ConfigError(f"{where}: contains a control character")
    return value.strip()


def _require_optional_string(value: Any, where: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigError(f"{where}: expected a string")
    if "\x00" in value or "\n" in value or "\r" in value:
        raise ConfigError(f"{where}: contains a control character")
    return value.strip()


def _require_id(value: Any, where: str) -> str:
    identifier = _require_string(value, where)
    if not ID_RE.fullmatch(identifier):
        raise ConfigError(f"{where}: invalid id {identifier!r}")
    return identifier


def _require_keywords(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ConfigError(f"{where}: keywords must be a list")
    keywords: list[str] = []
    for index, item in enumerate(value):
        keyword = _require_string(item, f"{where}[{index}]")
        if keyword not in keywords:
            keywords.append(keyword)
    return tuple(keywords)


def _path_parts(raw: str, where: str) -> tuple[str, ...]:
    if raw.startswith("~") or raw.startswith("/") or "\\" in raw:
        raise ConfigError(f"{where}: path must be relative to the config home")
    if "\x00" in raw:
        raise ConfigError(f"{where}: path contains a NUL byte")
    parts = tuple(raw.split("/"))
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise ConfigError(f"{where}: path contains an unsafe component")
    if any(part.startswith(".") for part in parts):
        raise ConfigError(f"{where}: hidden paths are not indexed")
    return parts


def _lexical_live_path(parts: tuple[str, ...], config_home: Path, where: str) -> Path:
    root = _absolute_lexical(config_home, where="config home")
    candidate = root.joinpath(*parts)
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ConfigError(f"{where}: path escapes the config home: {candidate}") from exc
    for prefix in DISALLOWED_PREFIXES:
        if parts[: len(prefix)] == prefix:
            raise ConfigError(
                f"{where}: generated, state, or backup files cannot be indexed: {candidate}"
            )
    return candidate


def _resolve_live_path(parts: tuple[str, ...], config_home: Path, where: str) -> Path:
    candidate = _lexical_live_path(parts, config_home, where)
    root_abs = _absolute_lexical(config_home, where="config home")
    try:
        root = root_abs.resolve(strict=True)
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ConfigError(f"{where}: missing indexed file {candidate}: {exc}") from exc
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise ConfigError(f"{where}: path escapes the config home: {candidate}") from exc
    for prefix in DISALLOWED_PREFIXES:
        if relative.parts[: len(prefix)] == prefix:
            raise ConfigError(
                f"{where}: generated, state, or backup files cannot be indexed: {resolved}"
            )
    if not resolved.is_file():
        raise ConfigError(f"{where}: indexed path is not a regular file: {resolved}")
    return candidate


def validate_index(
    doc: Any,
    config_home: Path,
    *,
    check_files: bool = True,
    source: str = "index",
) -> ConfigIndex:
    """Validate an index and return the canonical normalized representation."""

    if not isinstance(doc, dict):
        raise ConfigError(f"{source}: expected a JSON object")
    schema = doc.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema != SCHEMA_VERSION:
        raise ConfigError(
            f"{source}: unsupported schema {schema!r}; expected {SCHEMA_VERSION}"
        )
    raw_categories = doc.get("categories")
    if not isinstance(raw_categories, list) or not raw_categories:
        raise ConfigError(f"{source}: categories must be a non-empty list")

    categories: list[Category] = []
    files_by_id: dict[str, ConfigFile] = {}
    files_by_path: dict[Path, str] = {}
    category_ids: set[str] = set()

    for category_index, raw_category in enumerate(raw_categories):
        where = f"{source}.categories[{category_index}]"
        if not isinstance(raw_category, dict):
            raise ConfigError(f"{where}: expected an object")
        category_id = _require_id(raw_category.get("id"), f"{where}.id")
        if category_id in category_ids:
            raise ConfigError(f"{where}.id: duplicate category id {category_id!r}")
        category_ids.add(category_id)

        label = _require_string(raw_category.get("label"), f"{where}.label")
        description = _require_string(raw_category.get("description", ""), f"{where}.description")
        icon = _require_string(raw_category.get("icon"), f"{where}.icon")
        if not ICON_RE.fullmatch(icon):
            raise ConfigError(f"{where}.icon: invalid icon id {icon!r}")
        keywords = _require_keywords(raw_category.get("keywords"), f"{where}.keywords")

        raw_files = raw_category.get("files")
        if not isinstance(raw_files, list) or not raw_files:
            raise ConfigError(f"{where}.files must be a non-empty list")

        files: list[ConfigFile] = []
        for file_index, raw_file in enumerate(raw_files):
            file_where = f"{where}.files[{file_index}]"
            if not isinstance(raw_file, dict):
                raise ConfigError(f"{file_where}: expected an object")
            file_id = _require_id(raw_file.get("id"), f"{file_where}.id")
            if file_id in files_by_id:
                raise ConfigError(f"{file_where}.id: duplicate file id {file_id!r}")
            file_label = _require_string(raw_file.get("label"), f"{file_where}.label")
            subtext = _require_optional_string(raw_file.get("subtext", ""), f"{file_where}.subtext")
            raw_path = _require_string(raw_file.get("path"), f"{file_where}.path")
            icon_id = _require_string(raw_file.get("icon"), f"{file_where}.icon")
            if not ICON_RE.fullmatch(icon_id):
                raise ConfigError(f"{file_where}.icon: invalid icon id {icon_id!r}")
            file_keywords = _require_keywords(raw_file.get("keywords"), f"{file_where}.keywords")
            parts = _path_parts(raw_path, f"{file_where}.path")
            if check_files:
                live_path = _resolve_live_path(parts, config_home, f"{file_where}.path")
                path_key = live_path.resolve()
            else:
                live_path = _lexical_live_path(parts, config_home, f"{file_where}.path")
                path_key = live_path
            if path_key in files_by_path:
                raise ConfigError(
                    f"{file_where}.path: duplicate file path {raw_path!r}; "
                    f"already used by {files_by_path[path_key]!r}"
                )
            files_by_path[path_key] = file_id
            config_file = ConfigFile(
                id=file_id,
                label=file_label,
                subtext=subtext,
                path="/".join(parts),
                icon=icon_id,
                keywords=file_keywords,
                live_path=live_path,
            )
            files.append(config_file)
            files_by_id[file_id] = config_file

        categories.append(
            Category(
                id=category_id,
                label=label,
                description=description,
                icon=icon,
                keywords=keywords,
                files=tuple(files),
            )
        )

    return ConfigIndex(categories=tuple(categories), files_by_id=files_by_id)


def load_index(
    path: Path,
    config_home: Path,
    *,
    check_files: bool = True,
) -> ConfigIndex:
    try:
        with path.open("r", encoding="utf-8") as handle:
            doc = json.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read index {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON in {path}: {exc}") from exc
    return validate_index(doc, config_home, check_files=check_files, source=str(path))


def resolve_file(index: ConfigIndex, file_id: str) -> ConfigFile:
    if not isinstance(file_id, str) or not ID_RE.fullmatch(file_id):
        raise ConfigError(f"invalid configuration id {file_id!r}")
    try:
        return index.files_by_id[file_id]
    except KeyError as exc:
        raise ConfigError(f"unknown configuration id {file_id!r}") from exc
