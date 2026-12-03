"""Stage B: Debian package preparation.

Only the declarative package list from ``bootstrap/upstream.toml`` is installed.
The whole installer never runs as root; package operations use a narrow,
explicit ``sudo`` argument vector after a read-only simulation. When the
manifest declares backports-only packages, a single backports source file is
installed idempotently before the package metadata is refreshed.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..lib.errors import PackageError
from ..lib.log import Logger
from ..lib.privileges import Privileges
from ..lib.runner import CommandResult, Runner
from ..lib.upstream import AptPolicy, UpstreamError, load_upstream

APT_OPTS = ("-o", "Dpkg::Use-Pty=0")
INSTALL_OPTS = ("-y", "--no-install-recommends")
DEFAULT_BACKPORTS_PATH = Path("/etc/apt/sources.list.d/znertia-backports.list")
DEFAULT_BACKPORTS_URI = "http://deb.debian.org/debian"


@dataclass
class SystemReport:
    packages: tuple[str, ...]
    already_installed: tuple[str, ...]
    simulated: bool = False
    updated: bool = False
    backports_enabled: bool = False

    @property
    def install_order(self) -> tuple[str, ...]:
        installed = set(self.already_installed)
        return tuple(name for name in self.packages if name not in installed)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "system",
            "packages": list(self.packages),
            "already_installed": list(self.already_installed),
            "install_order": list(self.install_order),
            "simulated": self.simulated,
            "updated": self.updated,
            "backports_enabled": self.backports_enabled,
        }


def _result_error(action: str, result: CommandResult) -> PackageError:
    return PackageError(f"{action} failed with exit {result.returncode}: {result.first_error_line}")


def _installed(runner: Runner, package: str) -> bool:
    result = runner.run(
        ["dpkg-query", "-W", "-f=${Status}\n", package],
        timeout=10.0,
    )
    return result.ok and "install ok installed" in result.stdout


def _privileged(
    runner: Runner,
    privileges: Privileges,
    argv: list[str],
) -> CommandResult:
    """Run an allowlisted sudo command, prompting only when necessary."""

    command = ["sudo", *argv]
    if privileges.passwordless_sudo:
        return runner.run(command, timeout=900.0)
    returncode = runner.run_interactive(command)
    return CommandResult(
        argv=tuple(command),
        returncode=returncode,
        stdout="",
        stderr="",
    )


def _suite_enabled(text: str, suite: str) -> bool:
    """True if a non-commented apt source line references ``suite``."""

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if suite in stripped.split():
            return True
    return False


def _backports_line(suite: str, uri: str) -> str:
    return f"deb {uri} {suite} main\n"


def _prepare_backports(
    *,
    runner: Runner,
    privileges: Privileges,
    apt: AptPolicy,
    path: Path,
    uri: str,
    logger: Logger,
    dry_run: bool,
) -> bool:
    """Ensure the declared backports suite is configured. Returns True if added."""

    if not apt.backports:
        return False
    if not apt.backports_suite:
        raise PackageError("backports packages are declared without a suite")

    expected = _backports_line(apt.backports_suite, uri)
    if path.exists():
        try:
            current = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise PackageError(f"cannot read {path}: {exc}") from exc
        if not _suite_enabled(current, apt.backports_suite):
            raise PackageError(
                f"{path} exists but does not enable {apt.backports_suite}",
                hint="review the existing apt source file; the installer will not rewrite it",
            )
        logger.info(f"backports already configured: {apt.backports_suite}")
        return False

    if dry_run:
        logger.info(f"dry run: would enable {apt.backports_suite} at {path}")
        return True

    if not privileges.can_sudo:
        raise PackageError(
            "enabling Debian backports requires sudo",
            hint="grant the target user administrative access or enable backports first",
        )

    fd, temp_name = tempfile.mkstemp(prefix="znertia-backports.", suffix=".list")
    temp = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(expected)
        result = _privileged(
            runner,
            privileges,
            ["install", "-m", "0644", str(temp), str(path)],
        )
        if not result.ok:
            raise _result_error("installing the backports apt source", result)
    finally:
        try:
            temp.unlink()
        except OSError:
            pass

    logger.ok(f"enabled Debian backports: {apt.backports_suite}")
    return True


def run_system(
    *,
    repo_root: Path,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    dry_run: bool = False,
    update: bool = True,
    packages: tuple[str, ...] | None = None,
    backports_path: Path | None = None,
    backports_uri: str = DEFAULT_BACKPORTS_URI,
) -> SystemReport:
    try:
        upstream = load_upstream(repo_root / "bootstrap" / "upstream.toml")
    except UpstreamError as exc:
        raise PackageError(str(exc)) from exc

    selected = tuple(packages if packages is not None else upstream.apt.runtime)
    if not selected:
        return SystemReport(packages=(), already_installed=())

    if not privileges.can_sudo:
        raise PackageError(
            "system preparation requires sudo",
            hint="install sudo and grant the target user administrative access",
        )
    if runner.which("apt-get") is None:
        raise PackageError("apt-get is not available on this system")
    if runner.which("dpkg-query") is None:
        raise PackageError("dpkg-query is not available on this system")

    already = tuple(package for package in selected if _installed(runner, package))
    report = SystemReport(packages=selected, already_installed=already)
    pending = report.install_order
    if not pending:
        logger.ok("all declared Debian packages are already installed")
        return report

    source_path = backports_path or DEFAULT_BACKPORTS_PATH
    report.backports_enabled = _prepare_backports(
        runner=runner,
        privileges=privileges,
        apt=upstream.apt,
        path=source_path,
        uri=backports_uri,
        logger=logger,
        dry_run=dry_run,
    )

    if dry_run:
        try:
            simulation = runner.run(
                ["apt-get", "-s", *APT_OPTS, *INSTALL_OPTS, "install", *pending],
                timeout=300.0,
            )
        except Exception:  # noqa: BLE001 - dry-run must stay read-only
            simulation = None
        if simulation is not None and simulation.ok:
            report.simulated = True
        else:
            logger.warn(
                "dry run: package installation was not simulated because the "
                "package index does not yet satisfy the request"
            )
        return report

    if update or report.backports_enabled:
        logger.info("Updating Debian package metadata")
        update_result = _privileged(runner, privileges, ["apt-get", *APT_OPTS, "update"])
        if not update_result.ok:
            raise _result_error("apt-get update", update_result)
        report.updated = True

    logger.info("Simulating Debian package installation")
    simulation = runner.run(
        ["apt-get", "-s", *APT_OPTS, *INSTALL_OPTS, "install", *pending],
        timeout=300.0,
    )
    if not simulation.ok:
        raise _result_error("package installation simulation", simulation)
    report.simulated = True

    logger.info("Installing Debian packages: " + " ".join(pending))
    install_result = _privileged(
        runner,
        privileges,
        ["apt-get", *APT_OPTS, *INSTALL_OPTS, "install", *pending],
    )
    if not install_result.ok:
        raise _result_error("apt-get install", install_result)

    missing = [package for package in pending if not _installed(runner, package)]
    if missing:
        raise PackageError(
            "apt-get reported success but these packages are not installed: "
            + ", ".join(missing)
        )

    logger.ok(f"installed {len(pending)} Debian package(s)")
    return report


__all__ = [
    "DEFAULT_BACKPORTS_PATH",
    "DEFAULT_BACKPORTS_URI",
    "SystemReport",
    "run_system",
]
