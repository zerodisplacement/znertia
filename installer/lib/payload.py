"""Offline payload discovery and validation.

The ZNERTIA ISO carries an offline payload outside the installer source tree::

    /opt/znertia/payload/
        repo/       flat APT repository built from the live image packages
        runtime/    verified upstream runtime/font archives

This module inspects that payload without modifying it. It never claims an
incomplete payload is usable: missing repository metadata, packages, or
verified runtime archives are reported explicitly for preflight and system
stage callers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .upstream import FontSpec, RuntimeSpec, UpstreamError, load_upstream

DEFAULT_PAYLOAD_ROOT = Path("/opt/znertia/payload")
REPO_DIRNAME = "repo"
RUNTIME_DIRNAME = "runtime"
PACKAGES_FILENAME = "Packages"
RELEASE_FILENAME = "Release"

_PACKAGE_RE = re.compile(r"^Package:\s*(\S+)\s*$", re.MULTILINE)


def archive_name(spec: RuntimeSpec | FontSpec) -> str:
    """Return the declared archive file name for a runtime/font entry."""

    if spec.archive:
        return spec.archive
    url = spec.url or ""
    return url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]


def parse_repo_packages(path: Path) -> tuple[str, ...]:
    """Read package names from an APT ``Packages`` index."""

    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    names: list[str] = []
    seen: set[str] = set()
    for name in _PACKAGE_RE.findall(text):
        if name not in seen:
            seen.add(name)
            names.append(name)
    return tuple(names)


@dataclass(frozen=True)
class PayloadStatus:
    root: Path
    repo_dir: Path
    runtime_dir: Path
    repo_files_present: bool
    package_count: int
    required_packages: tuple[str, ...]
    missing_packages: tuple[str, ...]
    runtime_archives: tuple[str, ...]
    missing_runtime: tuple[str, ...]
    errors: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return (
            not self.errors
            and self.repo_files_present
            and not self.missing_packages
            and not self.missing_runtime
        )

    def summary(self) -> str:
        if self.ready:
            return (
                f"offline payload ready at {self.root}: "
                f"{self.package_count} repo package(s), "
                f"{len(self.runtime_archives)} runtime archive(s)"
            )
        problems: list[str] = []
        problems.extend(self.errors)
        if not self.repo_files_present:
            problems.append(
                f"missing {PACKAGES_FILENAME} or {RELEASE_FILENAME} in {self.repo_dir}"
            )
        if self.missing_packages:
            problems.append(
                "missing repo package(s): " + ", ".join(self.missing_packages[:12])
                + (" ..." if len(self.missing_packages) > 12 else "")
            )
        if self.missing_runtime:
            problems.append(
                "missing runtime archive(s): " + ", ".join(self.missing_runtime)
            )
        return "offline payload incomplete: " + "; ".join(problems)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "repo_dir": str(self.repo_dir),
            "runtime_dir": str(self.runtime_dir),
            "ready": self.ready,
            "repo_files_present": self.repo_files_present,
            "package_count": self.package_count,
            "required_packages": list(self.required_packages),
            "missing_packages": list(self.missing_packages),
            "runtime_archives": list(self.runtime_archives),
            "missing_runtime": list(self.missing_runtime),
            "errors": list(self.errors),
        }


def inspect_payload(payload_root: Path, repo_root: Path) -> PayloadStatus:
    """Inspect the offline payload read-only against the upstream manifest."""

    root = Path(payload_root)
    repo_dir = root / REPO_DIRNAME
    runtime_dir = root / RUNTIME_DIRNAME
    errors: list[str] = []
    if not root.is_dir():
        errors.append(f"offline payload directory does not exist: {root}")

    manifest_path = Path(repo_root) / "bootstrap" / "upstream.toml"
    try:
        upstream = load_upstream(manifest_path)
    except UpstreamError as exc:
        return PayloadStatus(
            root=root,
            repo_dir=repo_dir,
            runtime_dir=runtime_dir,
            repo_files_present=False,
            package_count=0,
            required_packages=(),
            missing_packages=(),
            runtime_archives=(),
            missing_runtime=(),
            errors=tuple(errors + [str(exc)]),
        )

    required_packages = tuple(
        dict.fromkeys((*upstream.apt.runtime, *upstream.apt.backports))
    )
    runtime_archives: list[str] = []
    for spec in (*upstream.runtimes, *upstream.fonts):
        name = archive_name(spec)
        if not name or "/" in name or "\\" in name or name in {".", ".."}:
            errors.append(f"invalid archive name for {spec.name}: {name!r}")
            continue
        runtime_archives.append(name)

    packages_path = repo_dir / PACKAGES_FILENAME
    release_path = repo_dir / RELEASE_FILENAME
    repo_files_present = (
        packages_path.is_file()
        and packages_path.stat().st_size > 0
        and release_path.is_file()
        and release_path.stat().st_size > 0
    )
    repo_packages = parse_repo_packages(packages_path)
    missing_packages = tuple(
        package for package in required_packages if package not in set(repo_packages)
    )

    missing_runtime = tuple(
        name
        for name in runtime_archives
        if not (runtime_dir / name).is_file()
        or (runtime_dir / name).stat().st_size <= 0
    )

    return PayloadStatus(
        root=root,
        repo_dir=repo_dir,
        runtime_dir=runtime_dir,
        repo_files_present=repo_files_present,
        package_count=len(repo_packages),
        required_packages=required_packages,
        missing_packages=missing_packages,
        runtime_archives=tuple(runtime_archives),
        missing_runtime=missing_runtime,
        errors=tuple(errors),
    )


__all__ = [
    "DEFAULT_PAYLOAD_ROOT",
    "PACKAGES_FILENAME",
    "PayloadStatus",
    "RELEASE_FILENAME",
    "REPO_DIRNAME",
    "RUNTIME_DIRNAME",
    "archive_name",
    "inspect_payload",
    "parse_repo_packages",
]
