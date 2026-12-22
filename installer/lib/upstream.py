"""Loading and validation for ``bootstrap/upstream.toml``.

The upstream manifest separates Debian packages from user-local runtime
artifacts. Runtime entries with placeholder checksums are intentionally valid
to load and invalid to fetch: Stage C fails closed before downloading anything
that cannot be verified.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
PLACEHOLDER_PREFIX = "required-"

RUNTIME_KINDS = frozenset(
    {
        "binary-release",
        "single-binary",
        "raw-binary",
        "provider",
    }
)
FONT_KINDS = frozenset({"font-bundle"})


class UpstreamError(ValueError):
    """The upstream manifest is missing, malformed, or inconsistent."""


@dataclass(frozen=True)
class AptPolicy:
    runtime: tuple[str, ...]
    optional: tuple[str, ...]
    backports: tuple[str, ...] = ()
    backports_suite: str = ""


@dataclass(frozen=True)
class RuntimeSpec:
    name: str
    kind: str
    version: str
    install_root: str
    current_link: str
    command: str
    source: str
    license: str
    checksum: str
    committed: bool
    url: str | None = None
    sha256: str | None = None
    archive: str | None = None
    binary: str | None = None
    strip_components: int = 0
    notes: str | None = None

    @property
    def verifiable(self) -> bool:
        checksum = (self.sha256 or "").lower()
        return bool(self.url) and bool(SHA256_RE.match(checksum))


@dataclass(frozen=True)
class FontSpec:
    name: str
    kind: str
    version: str
    install_root: str
    source: str
    license: str
    checksum: str
    committed: bool
    url: str | None = None
    sha256: str | None = None
    archive: str | None = None
    notes: str | None = None

    @property
    def verifiable(self) -> bool:
        checksum = (self.sha256 or "").lower()
        return bool(self.url) and bool(SHA256_RE.match(checksum))


@dataclass(frozen=True)
class UpstreamManifest:
    path: Path
    schema_version: int
    manifest_version: str
    project: str
    apt: AptPolicy
    runtimes: tuple[RuntimeSpec, ...] = ()
    fonts: tuple[FontSpec, ...] = ()
    required_commands: tuple[str, ...] = ()
    optional_commands: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    policy: dict[str, Any] = field(default_factory=dict)

    def unresolved(self) -> tuple[str, ...]:
        names: list[str] = []
        for spec in (*self.runtimes, *self.fonts):
            if not spec.verifiable:
                names.append(f"{spec.name} {spec.version}")
        return tuple(names)


def _strings(data: dict[str, Any], key: str, *, section: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise UpstreamError(f"upstream section [{section}] key '{key}' must be a string list")
    return tuple(value)


def _optional_str(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value:
        raise UpstreamError(f"upstream key '{key}' must be a non-empty string")
    return value


def _digest(data: dict[str, Any]) -> tuple[str, str | None]:
    checksum = str(data["checksum"])
    sha256 = _optional_str(data, "sha256")
    if sha256 is None and HEX_RE.match(checksum):
        sha256 = checksum.lower()
    return checksum, sha256


def _runtime(data: dict[str, Any], index: int) -> RuntimeSpec:
    if not isinstance(data, dict):
        raise UpstreamError(f"runtime entry {index} must be a table")
    try:
        checksum, sha256 = _digest(data)
        kind = str(data["kind"])
        if kind not in RUNTIME_KINDS:
            raise UpstreamError(
                f"runtime '{data.get('name')}' has unsupported kind {kind!r}"
            )
        return RuntimeSpec(
            name=str(data["name"]),
            kind=kind,
            version=str(data["version"]),
            install_root=str(data["install_root"]),
            current_link=str(data["current_link"]),
            command=str(data["command"]),
            source=str(data["source"]),
            license=str(data["license"]),
            checksum=checksum,
            committed=bool(data["committed"]),
            url=_optional_str(data, "url"),
            sha256=sha256,
            archive=_optional_str(data, "archive"),
            binary=_optional_str(data, "binary"),
            strip_components=int(data.get("strip_components", 0)),
            notes=_optional_str(data, "notes"),
        )
    except UpstreamError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamError(f"malformed runtime entry {index}: {exc}") from exc


def _font(data: dict[str, Any], index: int) -> FontSpec:
    if not isinstance(data, dict):
        raise UpstreamError(f"font entry {index} must be a table")
    try:
        checksum, sha256 = _digest(data)
        kind = str(data["kind"])
        if kind not in FONT_KINDS:
            raise UpstreamError(
                f"font '{data.get('name')}' has unsupported kind {kind!r}"
            )
        return FontSpec(
            name=str(data["name"]),
            kind=kind,
            version=str(data["version"]),
            install_root=str(data["install_root"]),
            source=str(data["source"]),
            license=str(data["license"]),
            checksum=checksum,
            committed=bool(data["committed"]),
            url=_optional_str(data, "url"),
            sha256=sha256,
            archive=_optional_str(data, "archive"),
            notes=_optional_str(data, "notes"),
        )
    except UpstreamError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise UpstreamError(f"malformed font entry {index}: {exc}") from exc


def load_upstream(path: Path) -> UpstreamManifest:
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise UpstreamError(f"cannot read upstream manifest {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise UpstreamError(f"invalid upstream manifest {path}: {exc}") from exc

    schema_version = data.get("schema_version")
    if schema_version != 1:
        raise UpstreamError(
            f"unsupported upstream manifest schema_version: {schema_version!r}"
        )

    apt = data.get("apt")
    if not isinstance(apt, dict):
        raise UpstreamError("upstream manifest is missing the [apt] section")
    runtime_packages = _strings(apt, "runtime", section="apt")
    optional = apt.get("optional")
    optional_packages: tuple[str, ...] = ()
    if optional is not None:
        if not isinstance(optional, dict):
            raise UpstreamError("[apt.optional] must be a table")
        optional_packages = _strings(optional, "packages", section="apt.optional")

    backports = apt.get("backports")
    backports_packages: tuple[str, ...] = ()
    backports_suite = ""
    if backports is not None:
        if not isinstance(backports, dict):
            raise UpstreamError("[apt.backports] must be a table")
        backports_packages = _strings(backports, "packages", section="apt.backports")
        backports_suite = _optional_str(backports, "suite") or ""
        if backports_packages and not backports_suite:
            raise UpstreamError("[apt.backports] requires a suite when packages are listed")
        missing_runtime = [
            package for package in backports_packages if package not in runtime_packages
        ]
        if missing_runtime:
            raise UpstreamError(
                "[apt.backports].packages must also be listed in [apt].runtime: "
                + ", ".join(missing_runtime)
            )

    commands = data.get("commands", {})
    if not isinstance(commands, dict):
        raise UpstreamError("[commands] must be a table")
    optional_commands = commands.get("optional")
    optional_names: tuple[str, ...] = ()
    if optional_commands is not None:
        if not isinstance(optional_commands, dict):
            raise UpstreamError("[commands.optional] must be a table")
        optional_names = _strings(optional_commands, "names", section="commands.optional")

    warnings_section = data.get("warnings", {})
    warnings: tuple[str, ...] = ()
    if isinstance(warnings_section, dict):
        warnings = _strings(warnings_section, "items", section="warnings")

    raw_runtimes = data.get("runtime", [])
    raw_fonts = data.get("font", [])
    if not isinstance(raw_runtimes, list) or not isinstance(raw_fonts, list):
        raise UpstreamError("[[runtime]] and [[font]] must be arrays of tables")

    policy = data.get("policy", {})
    if not isinstance(policy, dict):
        raise UpstreamError("[policy] must be a table")

    return UpstreamManifest(
        path=path,
        schema_version=schema_version,
        manifest_version=str(data.get("manifest_version", "")),
        project=str(data.get("project", "")),
        apt=AptPolicy(
            runtime=runtime_packages,
            optional=optional_packages,
            backports=backports_packages,
            backports_suite=backports_suite,
        ),
        runtimes=tuple(_runtime(item, index) for index, item in enumerate(raw_runtimes)),
        fonts=tuple(_font(item, index) for index, item in enumerate(raw_fonts)),
        required_commands=_strings(commands, "required", section="commands"),
        optional_commands=optional_names,
        warnings=warnings,
        policy=dict(policy),
    )


__all__ = [
    "AptPolicy",
    "FontSpec",
    "RuntimeSpec",
    "UpstreamError",
    "UpstreamManifest",
    "load_upstream",
]
