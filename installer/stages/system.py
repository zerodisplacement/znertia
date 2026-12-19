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

from ..lib.apt import (
    apt_install_argv,
    apt_policy_argv,
    apt_update_argv,
    validate_candidates,
)
from ..lib.errors import PackageError
from ..lib.log import Logger
from ..lib.offline_apt import create_offline_apt_environment
from ..lib.payload import DEFAULT_PAYLOAD_ROOT, inspect_payload
from ..lib.privileges import Privileges
from ..lib.runner import CommandResult, Runner
from ..lib.upstream import AptPolicy, UpstreamError, UpstreamManifest, load_upstream

DEFAULT_BACKPORTS_PATH = Path("/etc/apt/sources.list.d/znertia-backports.list")
DEFAULT_BACKPORTS_URI = "http://deb.debian.org/debian"


@dataclass
class SystemReport:
    packages: tuple[str, ...]
    already_installed: tuple[str, ...]
    simulated: bool = False
    updated: bool = False
    backports_enabled: bool = False
    candidates_validated: bool = False
    target_release: str | None = None
    offline: bool = False
    offline_repo: str | None = None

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
            "candidates_validated": self.candidates_validated,
            "target_release": self.target_release,
            "offline": self.offline,
            "offline_repo": self.offline_repo,
        }


def _result_error(
    action: str,
    result: CommandResult,
    *,
    hint: str | None = None,
) -> PackageError:
    return PackageError(
        f"{action} failed with exit {result.returncode}: {result.first_error_line}",
        hint=hint,
    )


def _log_apt_failure(
    *,
    runner: Runner,
    logger: Logger,
    simulation: CommandResult,
    packages: tuple[str, ...],
    apt_options: tuple[str, ...] = (),
) -> None:
    """Record enough read-only context to diagnose a failed solver run."""

    if simulation.stdout.strip():
        tail = "\n".join(simulation.stdout.strip().splitlines()[-40:])
        logger.debug("apt-get simulation stdout:\n" + tail)
    if simulation.stderr.strip():
        tail = "\n".join(simulation.stderr.strip().splitlines()[-40:])
        logger.debug("apt-get simulation stderr:\n" + tail)

    try:
        policy = runner.run(
            apt_policy_argv(packages, apt_options=apt_options), timeout=120.0
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics must not mask the solver error
        logger.debug(f"apt-cache policy diagnostics unavailable: {exc}")
        return
    if policy.ok and policy.stdout.strip():
        tail = "\n".join(policy.stdout.strip().splitlines()[-120:])
        logger.debug("apt-cache policy at failure:\n" + tail)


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


def _run_offline(
    *,
    repo_root: Path,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    upstream: UpstreamManifest,
    pending: tuple[str, ...],
    report: SystemReport,
    dry_run: bool,
    payload_path: Path | None,
) -> SystemReport:
    status = inspect_payload(payload_path or DEFAULT_PAYLOAD_ROOT, repo_root)
    report.offline = True
    report.offline_repo = str(status.repo_dir)
    if not status.ready:
        raise PackageError(
            status.summary(),
            hint=(
                "build a complete ISO offline payload or pass --payload-path "
                "pointing at a valid payload directory"
            ),
        )

    declared_backports = set(upstream.apt.backports)
    backports_pending = tuple(
        package for package in pending if package in declared_backports
    )
    # A flat offline repository carries no suite origin, so -t <suite> cannot
    # be applied. Package selection is already limited to the pinned set.
    report.target_release = None
    if backports_pending:
        logger.info(
            "offline payload repository has no suite; skipping backports target release"
        )

    with create_offline_apt_environment(status.repo_dir) as env:
        apt_options = env.options

        def validate_offline_candidates() -> None:
            entries = validate_candidates(
                runner=runner,
                packages=pending,
                backports_packages=backports_pending,
                backports_suite=upstream.apt.backports_suite,
                apt_options=apt_options,
                require_backports_origin=False,
            )
            report.candidates_validated = True
            logger.ok(
                f"validated offline package candidates for {len(entries)} package(s)"
            )

        if dry_run:
            # Never sudo in dry-run. APT writes only inside the temporary
            # isolated lists directory owned by the invoking user.
            try:
                update_result = runner.run(
                    apt_update_argv(apt_options=apt_options), timeout=300.0
                )
            except Exception as exc:  # noqa: BLE001 - dry-run must stay read-only
                logger.debug(f"dry run: offline apt-get update unavailable: {exc}")
                update_result = None
            if update_result is not None and update_result.ok:
                report.updated = True
            else:
                if update_result is not None:
                    logger.debug(
                        "dry run: offline metadata refresh failed: "
                        + update_result.first_error_line
                    )
                logger.warn(
                    "dry run: offline package metadata could not be refreshed "
                    "in the temporary environment"
                )
            try:
                validate_offline_candidates()
            except PackageError as exc:
                logger.warn(
                    f"dry run: package candidates not validated: {exc.message}"
                )
            try:
                simulation = runner.run(
                    apt_install_argv(
                        pending,
                        simulate=True,
                        target_release=report.target_release,
                        apt_options=apt_options,
                    ),
                    timeout=300.0,
                )
            except Exception:  # noqa: BLE001 - dry-run must stay read-only
                simulation = None
            if simulation is not None and simulation.ok:
                report.simulated = True
            else:
                if simulation is not None:
                    _log_apt_failure(
                        runner=runner,
                        logger=logger,
                        simulation=simulation,
                        packages=pending,
                        apt_options=apt_options,
                    )
                logger.warn(
                    "dry run: package installation was not simulated because "
                    "the offline payload index does not satisfy the request"
                )
            return report

        logger.info(
            f"Refreshing offline payload metadata from {status.repo_dir}"
        )
        update_result = _privileged(
            runner, privileges, apt_update_argv(apt_options=apt_options)
        )
        if not update_result.ok:
            raise _result_error(
                "apt-get update using the offline payload",
                update_result,
                hint="verify the ISO offline payload repository is intact",
            )
        report.updated = True

        logger.info("Validating offline Debian package candidates")
        validate_offline_candidates()

        logger.info("Simulating offline Debian package installation")
        simulation = runner.run(
            apt_install_argv(
                pending,
                simulate=True,
                target_release=report.target_release,
                apt_options=apt_options,
            ),
            timeout=300.0,
        )
        if not simulation.ok:
            _log_apt_failure(
                runner=runner,
                logger=logger,
                simulation=simulation,
                packages=pending,
                apt_options=apt_options,
            )
            raise _result_error(
                "offline package installation simulation",
                simulation,
                hint=(
                    "APT could not resolve the package plan from the offline "
                    "payload; no packages were changed."
                ),
            )
        report.simulated = True

        logger.info(
            "Installing Debian packages from the offline payload: "
            + " ".join(pending)
        )
        install_result = _privileged(
            runner,
            privileges,
            apt_install_argv(
                pending,
                target_release=report.target_release,
                apt_options=apt_options,
            ),
        )
        if not install_result.ok:
            raise _result_error(
                "apt-get install",
                install_result,
                hint="no further package changes were attempted after this failure",
            )

        missing = [package for package in pending if not _installed(runner, package)]
        if missing:
            raise PackageError(
                "apt-get reported success but these packages are not installed: "
                + ", ".join(missing)
            )

        logger.ok(f"installed {len(pending)} Debian package(s) from the offline payload")
        return report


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
    offline: bool = False,
    payload_path: Path | None = None,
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

    if offline:
        return _run_offline(
            repo_root=repo_root,
            runner=runner,
            privileges=privileges,
            logger=logger,
            upstream=upstream,
            pending=pending,
            report=report,
            dry_run=dry_run,
            payload_path=payload_path,
        )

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

    # APT treats backports archives as NotAutomatic (priority 100). Without an
    # explicit target release, a newer backports package is not selected just
    # to satisfy a versioned dependency of another backports package. Limit the
    # target release to plans that actually install a declared backports
    # package so unrelated reruns keep the stable archive as their default.
    declared_backports = set(upstream.apt.backports)
    backports_pending = tuple(
        package for package in pending if package in declared_backports
    )
    target_release = upstream.apt.backports_suite if backports_pending else None
    report.target_release = target_release

    def validate_plan_candidates() -> None:
        entries = validate_candidates(
            runner=runner,
            packages=pending,
            backports_packages=backports_pending,
            backports_suite=upstream.apt.backports_suite,
        )
        report.candidates_validated = True
        logger.ok(
            f"validated package candidates for {len(entries)} package(s)"
        )

    if dry_run:
        # A dry run stays read-only. It can still validate and simulate when
        # the package index is already current; otherwise it reports a warning
        # instead of mutating the machine.
        try:
            validate_plan_candidates()
        except PackageError as exc:
            logger.warn(f"dry run: package candidates not validated: {exc.message}")
        try:
            simulation = runner.run(
                apt_install_argv(
                    pending,
                    simulate=True,
                    target_release=target_release,
                ),
                timeout=300.0,
            )
        except Exception:  # noqa: BLE001 - dry-run must stay read-only
            simulation = None
        if simulation is not None and simulation.ok:
            report.simulated = True
        else:
            if simulation is not None:
                _log_apt_failure(
                    runner=runner,
                    logger=logger,
                    simulation=simulation,
                    packages=pending,
                )
            logger.warn(
                "dry run: package installation was not simulated because the "
                "package index does not yet satisfy the request"
            )
        return report

    if update or report.backports_enabled:
        logger.info("Updating Debian package metadata")
        update_result = _privileged(runner, privileges, apt_update_argv())
        if not update_result.ok:
            raise _result_error("apt-get update", update_result)
        report.updated = True

    logger.info("Validating Debian package candidates")
    validate_plan_candidates()
    if target_release:
        logger.info(
            f"targeting {target_release} so declared backports dependencies resolve"
        )

    logger.info("Simulating Debian package installation")
    simulation = runner.run(
        apt_install_argv(
            pending,
            simulate=True,
            target_release=target_release,
        ),
        timeout=300.0,
    )
    if not simulation.ok:
        _log_apt_failure(
            runner=runner,
            logger=logger,
            simulation=simulation,
            packages=pending,
        )
        hint = "APT could not resolve the package plan; no packages were changed."
        if target_release:
            hint += (
                f" The plan targets {target_release} for declared backports "
                "packages; verify that suite is enabled and current."
            )
        raise _result_error(
            "package installation simulation",
            simulation,
            hint=hint,
        )
    report.simulated = True

    logger.info("Installing Debian packages: " + " ".join(pending))
    install_result = _privileged(
        runner,
        privileges,
        apt_install_argv(pending, target_release=target_release),
    )
    if not install_result.ok:
        raise _result_error(
            "apt-get install",
            install_result,
            hint="no further package changes were attempted after this failure",
        )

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
