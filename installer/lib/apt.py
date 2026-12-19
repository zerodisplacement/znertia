"""APT command plans and package-candidate validation.

Debian publishes backports archives with ``NotAutomatic: yes``. APT assigns
those archives priority 100, below the stable archive's priority 500. A
backports package can still be installed when it is named explicitly, but APT
will not select a *newer* backports version solely to satisfy a versioned
dependency while an older stable candidate exists. The solver then reports a
conflict such as::

    hyprland Depends libxkbcommon0 (>= 1.12.3)
    libxkbcommon0 1.13.1-1~bpo13+1 is not selected for install

Debian's documented way to install a backports package and its backports
dependencies is to make that suite the target release for the operation::

    apt-get -t trixie-backports install hyprland

This module keeps the simulation and the real installation on exactly the same
argument vector so a dry run cannot diverge from what is actually executed. It
also validates candidates against the package lists before installation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Sequence

from .errors import PackageError
from .runner import Runner

APT_OPTS = ("-o", "Dpkg::Use-Pty=0")
INSTALL_OPTS = ("-y", "--no-install-recommends")

# apt-cache policy indents a version line by five spaces and its origin lines
# by eight. Package names are printed at column zero.
_POLICY_ORIGIN_RE = re.compile(r"^\s{8,}\d+\s+(.+)$")


@dataclass(frozen=True)
class PolicyEntry:
    """Parsed subset of ``apt-cache policy`` for one package."""

    package: str
    installed: str
    candidate: str
    origins: tuple[str, ...]

    @property
    def has_candidate(self) -> bool:
        return self.candidate not in {"", "(none)"}

    def has_origin(self, suite: str) -> bool:
        return any(suite in origin for origin in self.origins)


def apt_update_argv(*, apt_options: Sequence[str] = ()) -> list[str]:
    return ["apt-get", *APT_OPTS, *apt_options, "update"]


def apt_install_argv(
    packages: Sequence[str],
    *,
    simulate: bool = False,
    target_release: str | None = None,
    apt_options: Sequence[str] = (),
) -> list[str]:
    """Build the one APT install plan used for both simulation and install.

    ``simulate`` only adds ``-s``. Every other option, including the optional
    ``-t <suite>`` target release, isolated environment options, and the
    package list, is identical.
    """

    argv = ["apt-get"]
    if simulate:
        argv.append("-s")
    if target_release:
        argv.extend(("-t", target_release))
    argv.extend(APT_OPTS)
    argv.extend(apt_options)
    argv.extend(INSTALL_OPTS)
    argv.append("install")
    argv.extend(str(package) for package in packages)
    return argv


def apt_policy_argv(
    packages: Sequence[str], *, apt_options: Sequence[str] = ()
) -> list[str]:
    return ["apt-cache", *apt_options, "policy", *(str(package) for package in packages)]


def parse_policy(text: str) -> dict[str, PolicyEntry]:
    """Parse ``apt-cache policy`` output into package entries.

    The parser is deliberately narrow: it only consumes the fields the
    installer validates. Unknown lines are ignored so future APT output does
    not make candidate validation brittle.
    """

    entries: dict[str, PolicyEntry] = {}
    package: str | None = None
    installed = ""
    candidate = ""
    origins: list[str] = []

    def flush() -> None:
        if package is not None:
            entries[package] = PolicyEntry(
                package=package,
                installed=installed,
                candidate=candidate,
                origins=tuple(origins),
            )

    for line in text.splitlines():
        if line and not line[0].isspace() and line.rstrip().endswith(":"):
            flush()
            package = line.rstrip()[:-1]
            installed = ""
            candidate = ""
            origins = []
            continue
        if package is None:
            continue
        stripped = line.strip()
        if stripped.startswith("Installed:"):
            installed = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Candidate:"):
            candidate = stripped.split(":", 1)[1].strip()
        else:
            match = _POLICY_ORIGIN_RE.match(line)
            if match:
                origins.append(match.group(1).strip())
    flush()
    return entries


def validate_candidates(
    *,
    runner: Runner,
    packages: Sequence[str],
    backports_packages: Iterable[str] = (),
    backports_suite: str = "",
    apt_options: Sequence[str] = (),
    require_backports_origin: bool = True,
) -> dict[str, PolicyEntry]:
    """Fail before simulation when a required package has no candidate.

    Backports packages additionally must have a candidate originating from the
    declared backports suite when installing from Debian archives. An isolated
    offline flat repository has no suite origin distinction, so offline callers
    set ``require_backports_origin=False`` after confirming the package exists
    in the local payload repository. This catches a missing/stale backports
    index or a manifest that declares a package in the wrong suite.
    """

    requested = tuple(dict.fromkeys(str(package) for package in packages))
    if not requested:
        return {}
    if runner.which("apt-cache") is None:
        raise PackageError(
            "apt-cache is required to validate Debian package candidates",
            hint="install the Debian 'apt' package and retry",
        )

    result = runner.run(
        apt_policy_argv(requested, apt_options=apt_options), timeout=120.0
    )
    if not result.ok:
        raise PackageError(
            "apt-cache policy failed with exit "
            f"{result.returncode}: {result.first_error_line}",
            hint="verify that APT package lists are readable and not locked",
        )

    entries = parse_policy(result.stdout)
    missing = [
        package
        for package in requested
        if package not in entries or not entries[package].has_candidate
    ]
    if missing:
        raise PackageError(
            "no APT install candidate for: " + ", ".join(missing),
            hint=(
                "run 'sudo apt-get update' and verify Debian repository "
                "reachability before installing"
            ),
        )

    backports = set(backports_packages)
    if backports and require_backports_origin:
        if not backports_suite:
            raise PackageError(
                "backports packages are declared without a suite",
                hint="add suite = \"<codename>-backports\" to [apt.backports]",
            )
        unavailable = [
            package
            for package in requested
            if package in backports and not entries[package].has_origin(backports_suite)
        ]
        if unavailable:
            raise PackageError(
                f"backports suite {backports_suite} provides no candidate for: "
                + ", ".join(unavailable),
                hint=(
                    f"verify the {backports_suite} source is enabled and that "
                    "its package index was refreshed successfully"
                ),
            )
    return entries


__all__ = [
    "APT_OPTS",
    "INSTALL_OPTS",
    "PolicyEntry",
    "apt_install_argv",
    "apt_policy_argv",
    "apt_update_argv",
    "parse_policy",
    "validate_candidates",
]
