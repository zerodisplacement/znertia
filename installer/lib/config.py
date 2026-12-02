"""Installer profile parsing.

Profiles are committed policy, not machine facts. Machine facts are detected at
runtime and written to an ignored local profile.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import UsageError

DEFAULT_PROFILE = Path(__file__).resolve().parent.parent / "profiles" / "default.toml"


@dataclass(frozen=True)
class ReleasePolicy:
    default_channel: str
    channels: tuple[str, ...]


@dataclass(frozen=True)
class SystemPolicy:
    supported_debian_versions: tuple[str, ...]
    supported_architectures: tuple[str, ...]
    min_free_gib: float
    min_memory_mib: int
    reject_foreign_desktop: bool


@dataclass(frozen=True)
class UserPolicy:
    require_existing_user: bool


@dataclass(frozen=True)
class NetworkPolicy:
    probe_host: str
    probe_port: int
    probe_timeout_seconds: float


@dataclass(frozen=True)
class DesktopPolicy:
    default_theme: str
    default_font: str
    session_id: str


@dataclass(frozen=True)
class Profile:
    path: Path
    schema_version: int
    release: ReleasePolicy
    system: SystemPolicy
    user: UserPolicy
    network: NetworkPolicy
    desktop: DesktopPolicy


def _section(data: dict[str, Any], name: str) -> dict[str, Any]:
    value = data.get(name)
    if not isinstance(value, dict):
        raise UsageError(f"profile is missing the [{name}] section")
    return value


def _strings(section: dict[str, Any], key: str) -> tuple[str, ...]:
    value = section.get(key)
    if not isinstance(value, list) or not value or not all(
        isinstance(item, str) and item for item in value
    ):
        raise UsageError(f"profile key '{key}' must be a non-empty list of strings")
    return tuple(value)


def load_profile(path: Path = DEFAULT_PROFILE) -> Profile:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise UsageError(f"cannot read installer profile {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise UsageError(f"invalid installer profile {path}: {exc}") from exc

    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise UsageError(f"unsupported profile schema_version: {schema_version!r}")

    release = _section(data, "release")
    system = _section(data, "system")
    user = _section(data, "user")
    network = _section(data, "network")
    desktop = _section(data, "desktop")

    channels = _strings(release, "channels")
    default_channel = release.get("default_channel")
    if default_channel not in channels:
        raise UsageError("release.default_channel must be one of release.channels")

    try:
        return Profile(
            path=path,
            schema_version=schema_version,
            release=ReleasePolicy(
                default_channel=str(default_channel),
                channels=channels,
            ),
            system=SystemPolicy(
                supported_debian_versions=_strings(system, "supported_debian_versions"),
                supported_architectures=_strings(system, "supported_architectures"),
                min_free_gib=float(system["min_free_gib"]),
                min_memory_mib=int(system["min_memory_mib"]),
                reject_foreign_desktop=bool(system["reject_foreign_desktop"]),
            ),
            user=UserPolicy(
                require_existing_user=bool(user["require_existing_user"]),
            ),
            network=NetworkPolicy(
                probe_host=str(network["probe_host"]),
                probe_port=int(network["probe_port"]),
                probe_timeout_seconds=float(network["probe_timeout_seconds"]),
            ),
            desktop=DesktopPolicy(
                default_theme=str(desktop["default_theme"]),
                default_font=str(desktop["default_font"]),
                session_id=str(desktop["session_id"]),
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise UsageError(f"invalid installer profile {path}: {exc}") from exc
