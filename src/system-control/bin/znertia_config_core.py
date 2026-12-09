"""Shared, validated ZNERTIA configuration primitives.

This module is intentionally standalone: the deployed ``znertia-config`` script
and the repository deployment package both import it.  It owns the authoritative
configuration-home resolution and the single configuration-index parser.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

SCHEMA_VERSION = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
ICON_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*$")
MANAGED_CONFIG_PREFIX = ("znertia", "config")

# Indexed files are editable user configuration. Derived output and rollback
# state are deliberately excluded even if an index is hand-edited.
DISALLOWED_PREFIXES = (
    ("theme-system", "generated"),
    ("theme-system", "backups"),
    ("theme-system", "state"),
    ("znertia", "backups"),
    ("znertia", "generated"),
    ("znertia", "state"),
)


class ConfigError(ValueError):
    """A configuration index, ID, or configuration path is invalid."""


class ConfigPathError(ConfigError):
    """A configuration-home or override path cannot be used safely."""


class MergeStrategy(StrEnum):
    NONE = "none"
    HYPRLAND_APPEND = "hyprland-append"
    JSON_MERGE = "json-merge"
    TOML_REPLACE = "toml-replace"
    TEXT_REPLACE = "text-replace"


MERGE_STRATEGIES = frozenset(strategy.value for strategy in MergeStrategy)
STRATEGIES = MERGE_STRATEGIES


@dataclass(frozen=True)
class ConfigFile:
    id: str
    label: str
    subtext: str
    path: str
    icon: str
    keywords: tuple[str, ...]
    live_path: Path
    merge: MergeStrategy = MergeStrategy.NONE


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
    """Return the user's home directory without inspecting configuration."""

    active = os.environ if env is None else env
    home = active.get("HOME")
    candidate = Path(home) if home else Path.home()
    candidate = candidate.expanduser()
    return _absolute_lexical(candidate, where="HOME")


def config_home_dir(
    env: Mapping[str, str] | None = None, home: Path | None = None
) -> Path:
    """Resolve the one authoritative XDG configuration home.

    Contract
    --------
    * ``XDG_CONFIG_HOME`` unset or ``""`` selects ``<home>/.config``.
    * A set, non-empty value must be an absolute, NUL-free path.  Relative and
      otherwise invalid values are rejected; they are neither relocated nor
      silently replaced with the default.
    * No ``~`` expansion, symlink resolution, directory creation, migration, or
      fallback to a legacy location is performed.
    * An explicitly supplied ``home`` replaces ``$HOME``; it does not replace
      an explicitly configured ``XDG_CONFIG_HOME``.

    Both Setup and deployment call this resolver.  Existing overrides are read
    only at the resolved location; nothing is moved or copied.
    """

    active = os.environ if env is None else env
    base_home = home if home is not None else home_dir(active)
    base_home = _absolute_lexical(
        Path(os.fspath(base_home)).expanduser(), where="HOME"
    )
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
    return config_home / "znertia" / "config" / "index.json"


def overrides_home_dir(config_home: Path) -> Path:
    """Return the single user-owned override root for this config home."""

    return config_home / "znertia" / "overrides"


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


def _require_merge(value: Any, where: str) -> MergeStrategy:
    strategy = _require_string(value, where)
    if strategy not in MERGE_STRATEGIES:
        allowed = ", ".join(sorted(MERGE_STRATEGIES))
        raise ConfigError(
            f"{where}: unsupported merge strategy {strategy!r}; "
            f"expected one of {allowed}"
        )
    return MergeStrategy(strategy)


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


def safe_relative_path(value: str | PurePosixPath, *, where: str) -> PurePosixPath:
    """Return a strictly contained relative POSIX path in normalized form."""

    raw = value.as_posix() if isinstance(value, PurePosixPath) else value
    if not isinstance(raw, str):
        raise ConfigError(f"{where}: expected a string path")
    return PurePosixPath(*_path_parts(raw, where))


def _lexical_live_path(
    parts: tuple[str, ...], config_home: Path, where: str
) -> Path:
    root = _absolute_lexical(config_home, where="config home")
    candidate = root.joinpath(*parts)
    try:
        candidate.relative_to(root)
    except ValueError as exc:  # defensive: _path_parts has already rejected '..'
        raise ConfigError(f"{where}: path escapes the config home: {candidate}") from exc
    relative_parts = parts
    for prefix in DISALLOWED_PREFIXES:
        if relative_parts[: len(prefix)] == prefix:
            raise ConfigError(
                f"{where}: generated, state, or backup files cannot be indexed: "
                f"{candidate}"
            )
    return candidate


def _resolve_live_path(
    parts: tuple[str, ...], config_home: Path, where: str
) -> Path:
    """Validate a safe relative path and require a contained regular file."""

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

    relative_parts = relative.parts
    for prefix in DISALLOWED_PREFIXES:
        if relative_parts[: len(prefix)] == prefix:
            raise ConfigError(
                f"{where}: generated, state, or backup files cannot be indexed: "
                f"{resolved}"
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
    """Validate an index and return the canonical normalized representation.

    ``check_files=True`` (Setup/validation) additionally requires every indexed
    file to exist as a contained regular file.  ``check_files=False`` validates
    the shipped document and safe destinations without consulting a live
    desktop; deployment uses this form to read its source index.
    """

    if not isinstance(doc, dict):
        raise ConfigError(f"{source}: expected a JSON object")
    schema = doc.get("schema")
    if (
        not isinstance(schema, int)
        or isinstance(schema, bool)
        or schema != SCHEMA_VERSION
    ):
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
            raise ConfigError(
                f"{where}.id: duplicate category id {category_id!r}"
            )
        category_ids.add(category_id)

        label = _require_string(raw_category.get("label"), f"{where}.label")
        description = _require_string(
            raw_category.get("description", ""), f"{where}.description"
        )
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
                raise ConfigError(
                    f"{file_where}.id: duplicate file id {file_id!r}"
                )
            file_label = _require_string(raw_file.get("label"), f"{file_where}.label")
            subtext = _require_optional_string(
                raw_file.get("subtext", ""), f"{file_where}.subtext"
            )
            raw_path = _require_string(raw_file.get("path"), f"{file_where}.path")
            icon_id = _require_string(raw_file.get("icon"), f"{file_where}.icon")
            if not ICON_RE.fullmatch(icon_id):
                raise ConfigError(
                    f"{file_where}.icon: invalid icon id {icon_id!r}"
                )
            file_keywords = _require_keywords(
                raw_file.get("keywords"), f"{file_where}.keywords"
            )
            merge = _require_merge(
                raw_file.get("merge", MergeStrategy.NONE.value),
                f"{file_where}.merge",
            )
            parts = _path_parts(raw_path, f"{file_where}.path")
            if check_files:
                live_path = _resolve_live_path(
                    parts, config_home, f"{file_where}.path"
                )
                path_key = live_path.resolve()
            else:
                live_path = _lexical_live_path(
                    parts, config_home, f"{file_where}.path"
                )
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
                merge=merge,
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
    """Read, validate, and normalize one configuration index."""

    try:
        with path.open("r", encoding="utf-8") as handle:
            doc = json.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read index {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"invalid JSON in {path}: {exc}") from exc
    return validate_index(
        doc,
        config_home,
        check_files=check_files,
        source=str(path),
    )


def resolve_file(index: ConfigIndex, file_id: str) -> ConfigFile:
    if not isinstance(file_id, str) or not ID_RE.fullmatch(file_id):
        raise ConfigError(f"invalid configuration id {file_id!r}")
    try:
        return index.files_by_id[file_id]
    except KeyError as exc:
        raise ConfigError(f"unknown configuration id {file_id!r}") from exc


def override_relative(value: str | PurePosixPath) -> PurePosixPath:
    """Map a safe config-home-relative live path to its override-relative path."""

    if isinstance(value, PurePosixPath):
        raw = value.as_posix()
    elif isinstance(value, str):
        raw = value
    else:
        raise ConfigError(f"override path: expected a string path: {value!r}")
    if raw == "" or raw.startswith("/") or raw.startswith("~") or "\\" in raw:
        raise ConfigError(f"override path: path must be a safe relative path: {raw!r}")
    if "\x00" in raw:
        raise ConfigError("override path: path contains a NUL byte")
    raw_parts = raw.split("/")
    if any(part in ("", ".", "..") for part in raw_parts):
        raise ConfigError(f"override path: path must be a safe relative path: {raw!r}")
    parts = tuple(raw_parts)
    managed = MANAGED_CONFIG_PREFIX
    if parts[: len(managed)] == managed:
        parts = parts[len(managed) :]
        if not parts:
            raise ConfigError("override path: no file remains after removing prefix")
    return PurePosixPath(*parts)


def override_relative_path(config_file: ConfigFile) -> Path:
    """Return the validated target-relative path for an overridable file."""

    if config_file.merge == MergeStrategy.NONE:
        raise ConfigError(
            f"configuration file {config_file.id!r} is managed and not overridable"
        )
    relative = override_relative(config_file.path)
    return Path(*relative.parts)


# -- Safe no-follow directory operations -----------------------------------


def _directory_flags() -> int:
    flags = os.O_RDONLY
    flags |= getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    return flags


def _component_error_at(
    parent_fd: int, part: str, current: Path, exc: OSError
) -> ConfigError:
    try:
        info = os.stat(part, dir_fd=parent_fd, follow_symlinks=False)
    except OSError:
        info = None
    if info is not None and stat.S_ISLNK(info.st_mode):
        return ConfigPathError(
            f"override path component is a symlink: {current}; "
            "remove the symlink manually or choose another override root"
        )
    if info is not None and not stat.S_ISDIR(info.st_mode):
        return ConfigPathError(
            f"override path component is not a directory: {current}"
        )
    return ConfigPathError(
        f"cannot safely open override directory {current}: {exc}; "
        "reject symlinks, non-directories, and inaccessible components"
    )


def _open_directory_chain(abs_directory: Path, *, create_missing: bool) -> int:
    """Open ``abs_directory`` one component at a time with ``O_NOFOLLOW``.

    No component, including ancestors and the override root, may be a symlink.
    When requested, missing components are created relative to an already-open
    safe parent directory.  ``FileNotFoundError`` is propagated only for a
    missing component when ``create_missing`` is false.
    """

    directory = _absolute_lexical(abs_directory, where="override directory")
    anchor = directory.anchor or os.sep
    try:
        fd = os.open(anchor, _directory_flags())
    except OSError as exc:
        raise ConfigPathError(f"cannot open filesystem root {anchor}: {exc}") from exc

    current = Path(anchor)
    try:
        for part in directory.parts[1:]:
            current = current / part
            try:
                info = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                info = None
            except OSError as exc:
                raise ConfigPathError(
                    f"cannot inspect override directory component {current}: {exc}"
                ) from exc

            if info is not None and stat.S_ISLNK(info.st_mode):
                raise ConfigPathError(
                    f"override path component is a symlink: {current}; "
                    "remove the symlink manually or choose another override root"
                )
            if info is not None and not stat.S_ISDIR(info.st_mode):
                raise ConfigPathError(
                    f"override path component is not a directory: {current}"
                )

            if info is None:
                if not create_missing:
                    raise FileNotFoundError(
                        f"override directory component is missing: {current}"
                    )
                try:
                    os.mkdir(part, mode=0o755, dir_fd=fd)
                except FileExistsError:
                    # Another creator won.  The no-follow open below decides
                    # whether what appeared is a safe directory or rejects it.
                    pass
                except OSError as exc:
                    raise ConfigPathError(
                        f"cannot create override directory {current}: {exc}"
                    ) from exc

            try:
                next_fd = os.open(part, _directory_flags(), dir_fd=fd)
            except FileNotFoundError:
                if not create_missing:
                    raise
                raise ConfigPathError(
                    f"override directory disappeared during creation: {current}"
                ) from None
            except OSError as exc:
                raise _component_error_at(fd, part, current, exc) from exc

            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _check_target_component(parent_fd: int, name: str, target: Path) -> bool:
    """Check a target without following it; return whether it already exists."""

    try:
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise ConfigPathError(f"cannot inspect override target {target}: {exc}") from exc
    if stat.S_ISLNK(info.st_mode):
        raise ConfigPathError(
            f"override must be a regular file, not a symlink: {target}; "
            "remove the symlink manually; it will not be replaced"
        )
    if not stat.S_ISREG(info.st_mode):
        raise ConfigPathError(
            f"override target exists but is not a regular file: {target}; "
            "move it aside manually or choose another configuration file"
        )
    return True


def override_exists(root: Path, target: Path) -> bool:
    """Return whether a safe regular override exists; reject unsafe components."""

    root_abs = _absolute_lexical(root, where="override root")
    target_abs = _absolute_lexical(target, where="override target")
    try:
        target_abs.relative_to(root_abs)
    except ValueError as exc:
        raise ConfigPathError(
            f"override target escapes the override root: {target_abs}"
        ) from exc
    try:
        fd = _open_directory_chain(target_abs.parent, create_missing=False)
    except FileNotFoundError:
        return False
    try:
        return _check_target_component(fd, target_abs.name, target_abs)
    finally:
        os.close(fd)


def check_override_root(root: Path) -> bool:
    """Return ``False`` only when root is truly missing; reject unsafe roots."""

    root_abs = _absolute_lexical(root, where="override root")
    try:
        fd = _open_directory_chain(root_abs, create_missing=False)
    except FileNotFoundError:
        return False
    os.close(fd)
    return True


def check_override_tree(root: Path) -> bool:
    """Check root and every existing nested component, rejecting all symlinks.

    Unknown regular files are preserved.  ``False`` means the root is truly
    missing; every dangling symlink, symlinked directory, non-directory nested
    where a directory is expected, or inaccessible component is rejected.
    """

    root_abs = _absolute_lexical(root, where="override root")
    if not check_override_root(root_abs):
        return False
    try:
        for current, directory_names, file_names in os.walk(
            root_abs, topdown=True, followlinks=False
        ):
            current_path = Path(current)
            kept_directories: list[str] = []
            for name in sorted(directory_names):
                path = current_path / name
                if path.is_symlink():
                    raise ConfigPathError(
                        f"override nested symlink is rejected: {path}"
                    )
                if not path.is_dir():
                    raise ConfigPathError(
                        f"override nested component is not a directory: {path}"
                    )
                kept_directories.append(name)
            directory_names[:] = kept_directories
            for name in sorted(file_names):
                path = current_path / name
                if path.is_symlink():
                    raise ConfigPathError(
                        f"override nested symlink is rejected: {path}"
                    )
    except OSError as exc:
        raise ConfigPathError(f"cannot scan override root {root_abs}: {exc}") from exc
    return True


def read_override_file(root: Path, target: Path) -> bytes:
    """Read a contained regular override without ever following a symlink."""

    root_abs = _absolute_lexical(root, where="override root")
    target_abs = _absolute_lexical(target, where="override target")
    try:
        relative = target_abs.relative_to(root_abs)
    except ValueError as exc:
        raise ConfigPathError(
            f"override target escapes the override root: {target_abs}"
        ) from exc
    if not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise ConfigPathError(f"unsafe override target: {target_abs}")

    try:
        parent_fd = _open_directory_chain(target_abs.parent, create_missing=False)
    except FileNotFoundError as exc:
        raise ConfigPathError(f"override target is missing: {target_abs}") from exc
    try:
        _check_target_component(parent_fd, target_abs.name, target_abs)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        flags |= getattr(os, "O_CLOEXEC", 0)
        try:
            file_fd = os.open(target_abs.name, flags, dir_fd=parent_fd)
        except OSError as exc:
            raise ConfigPathError(
                f"cannot safely read override {target_abs}: {exc}; "
                "symlinks and non-regular files are rejected"
            ) from exc
        try:
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode):
                raise ConfigPathError(
                    f"override must be a regular file, not a symlink or special file: "
                    f"{target_abs}"
                )
            with os.fdopen(file_fd, "rb", closefd=True) as handle:
                file_fd = -1
                return handle.read()
        finally:
            if file_fd >= 0:
                os.close(file_fd)
    finally:
        os.close(parent_fd)
