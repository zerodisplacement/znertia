"""ZNERTIA Plymouth boot splash (theme ``znertia``).

Installs Plymouth if required, deploys the ZNERTIA Plymouth theme to
``/usr/share/plymouth/themes/znertia``, selects it, and rebuilds initramfs
safely when something changed.

Safety:

* Runs only with an explicit, narrow ``sudo`` argument vector (no shell).
* Never touches GRUB. Existing boot configuration (``/etc/default/grub``,
  ``/boot/grub/grub.cfg``, kernel command line, existing Plymouth themes and
  ``plymouthd.conf`` values other than the selected theme name) is preserved.
  Nothing is blindly overwritten; the previously selected theme is captured
  and restored on failure.
* Every privileged step is best-effort: failures produce a warning in the
  report and never raise, so boot branding cannot break the installation or
  leave boot configuration half-written. No rebuild happens unless the theme
  was actually changed/installed; rebuild runs only when ``update-initramfs``
  is available; dry-run performs no writes and no rebuild.
* Theme files are staged from the repository source tree and installed
  atomically with ``install``; no generated state is committed.

This does not change installer architecture; it is a helper called from
Stage B (system preparation), which already owns package installation and
narrow sudo.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import InstallerError
from .log import Logger
from .privileges import Privileges
from .runner import CommandNotFound, CommandResult, Runner, RunnerError

PLYMOUTH_THEME_NAME = "znertia"
# Debian ships these tools in /usr/sbin, which is not on a non-root user's
# PATH. `sudo` itself resolves /usr/sbin, but read-only probes must not rely
# on that, and explicit paths are used when present (Debian 13 verified).
PLYMOUTH_TOOL = "plymouth-set-default-theme"
PLYMOUTH_TOOL_SBIN = "/usr/sbin/plymouth-set-default-theme"
UPDATE_INITRAMFS_TOOL = "update-initramfs"
UPDATE_INITRAMFS_TOOL_SBIN = "/usr/sbin/update-initramfs"
DEFAULT_THEMES_DIR = Path("/usr/share/plymouth/themes")
THEME_SOURCE_RELPATH = Path("src") / "branding" / "plymouth" / PLYMOUTH_THEME_NAME
PLYMOUTH_PACKAGES = ("plymouth", "plymouth-themes")
THEME_FILES = (
    "znertia.plymouth",
    "znertia.script",
    "znertia-wordmark.png",
    "bar-track.png",
    "bar-fill.png",
)
APT_OPTS = ("-o", "Dpkg::Use-Pty=0")
INSTALL_OPTS = ("-y", "--no-install-recommends")


@dataclass
class PlymouthReport:
    """Outcome of ZNERTIA Plymouth branding. Never fatal."""

    theme: str = PLYMOUTH_THEME_NAME
    attempted: bool = False
    applied: bool = False
    dry_run: bool = False
    plymouth_installed: bool = False
    plymouth_packages_installed: tuple[str, ...] = ()
    theme_deployed: bool = False
    theme_selected: bool = False
    initramfs_rebuilt: bool = False
    previous_theme: str | None = None
    theme_dir: str = ""
    warnings: list[str] = field(default_factory=list)
    grub_untouched: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "theme": self.theme,
            "attempted": self.attempted,
            "applied": self.applied,
            "dry_run": self.dry_run,
            "plymouth_installed": self.plymouth_installed,
            "plymouth_packages_installed": list(self.plymouth_packages_installed),
            "theme_deployed": self.theme_deployed,
            "theme_selected": self.theme_selected,
            "initramfs_rebuilt": self.initramfs_rebuilt,
            "previous_theme": self.previous_theme,
            "theme_dir": self.theme_dir,
            "warnings": list(self.warnings),
            "grub_untouched": self.grub_untouched,
        }


def _warn(report: PlymouthReport, logger: Logger, message: str) -> None:
    report.warnings.append(message)
    logger.warn(f"plymouth: {message}")


def _installed(runner: Runner, package: str) -> bool:
    try:
        result = runner.run(
            ["dpkg-query", "-W", "-f=${Status}\n", package], timeout=10.0
        )
    except (CommandNotFound, RunnerError, OSError):
        return False
    return result.ok and "install ok installed" in result.stdout


def _privileged(
    runner: Runner, privileges: Privileges, argv: list[str], *, timeout: float = 900.0
) -> CommandResult:
    command = ["sudo", *argv]
    try:
        if privileges.passwordless_sudo:
            return runner.run(command, timeout=timeout)
        returncode = runner.run_interactive(command)
        return CommandResult(
            argv=tuple(command), returncode=returncode, stdout="", stderr=""
        )
    except (CommandNotFound, RunnerError, OSError) as exc:
        return CommandResult(
            argv=tuple(command), returncode=127, stdout="", stderr=str(exc)
        )


def _runner_path(runner: Runner) -> str:
    env = getattr(runner, "env", None) or {}
    return env.get("PATH", os.environ.get("PATH", "")) or os.environ.get("PATH", "")


def _which_on_path(runner: Runner, name: str) -> str | None:
    try:
        found = shutil.which(name, path=_runner_path(runner))
    except OSError:
        found = None
    if found:
        return found
    try:
        if runner.which(name):
            return name
    except Exception:  # noqa: BLE001 - detection is best-effort
        return None
    return None


def _plymouth_tool(runner: Runner) -> str:
    """Resolve `plymouth-set-default-theme`, preferring Debian's /usr/sbin."""

    if _which_on_path(runner, PLYMOUTH_TOOL):
        return PLYMOUTH_TOOL
    if os.path.isfile(PLYMOUTH_TOOL_SBIN):
        return PLYMOUTH_TOOL_SBIN
    return PLYMOUTH_TOOL


def _update_initramfs_tool(runner: Runner) -> str:
    """Resolve `update-initramfs`, preferring Debian's /usr/sbin."""

    if _which_on_path(runner, UPDATE_INITRAMFS_TOOL):
        return UPDATE_INITRAMFS_TOOL
    if os.path.isfile(UPDATE_INITRAMFS_TOOL_SBIN):
        return UPDATE_INITRAMFS_TOOL_SBIN
    return UPDATE_INITRAMFS_TOOL


def _current_theme(runner: Runner) -> str | None:
    tool = _plymouth_tool(runner)
    try:
        result = runner.run([tool], timeout=10.0)
    except (CommandNotFound, RunnerError, OSError):
        return None
    if not result.ok:
        return None
    name = result.stdout.strip().splitlines()[0].strip() if result.stdout.strip() else ""
    return name or None


def _same_file(staged: Path, destination: Path) -> bool:
    """True if destination exists and is byte-identical to staged."""

    try:
        if not destination.is_file():
            return False
        return destination.read_bytes() == staged.read_bytes()
    except OSError:
        return False


def _restore_theme(
    runner: Runner, privileges: Privileges, previous: str | None, logger: Logger
) -> None:
    if not previous:
        return
    result = _privileged(runner, privileges, [_plymouth_tool(runner), previous])
    if result.ok:
        logger.info(f"plymouth: restored previous theme '{previous}'")
    else:
        logger.warn(
            f"plymouth: could not restore previous theme '{previous}': "
            + result.first_error_line
        )


def _rebuild_initramfs(
    runner: Runner, privileges: Privileges, logger: Logger
) -> bool:
    """Rebuild initramfs safely. Never touches boot loader configuration."""

    result = _privileged(
        runner, privileges, [_update_initramfs_tool(runner), "-u", "-k", "all"], timeout=1200.0
    )
    if result.ok:
        return True
    logger.warn(
        "plymouth: update-initramfs -u failed: "
        + result.first_error_line
        + " (boot configuration left untouched; rebuild manually after review)"
    )
    return False


def _ensure_plymouth(
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    report: PlymouthReport,
    *,
    packages: tuple[str, ...],
    dry_run: bool,
) -> bool:
    missing = tuple(p for p in packages if not _installed(runner, p))
    report.plymouth_installed = _installed(runner, "plymouth")
    if not missing:
        report.plymouth_installed = True
        return True

    if dry_run:
        logger.info("plymouth: dry run: would install " + ", ".join(missing))
        # A dry run cannot verify installation; assume success for planning.
        return True

    # Best-effort metadata refresh; still attempt install if refresh fails.
    _privileged(runner, privileges, ["apt-get", *APT_OPTS, "update"], timeout=600.0)
    result = _privileged(
        runner, privileges, ["apt-get", *APT_OPTS, *INSTALL_OPTS, "install", *missing]
    )
    if not result.ok:
        _warn(report, logger, f"could not install {', '.join(missing)}: {result.first_error_line}")
        return _installed(runner, "plymouth")

    installed_now = tuple(p for p in missing if _installed(runner, p))
    report.plymouth_packages_installed = installed_now
    report.plymouth_installed = _installed(runner, "plymouth")
    return report.plymouth_installed


def _deploy_theme(
    runner: Runner,
    privileges: Privileges,
    source_dir: Path,
    target_dir: Path,
    logger: Logger,
    report: PlymouthReport,
    *,
    dry_run: bool,
) -> tuple[bool, bool]:
    """Copy theme source files to the system Plymouth directory atomically.

    Returns (deployed, changed). ``changed`` is True if any target file was
    created or its contents differed, which informs safe initramfs rebuilds.
    """

    missing_sources = [name for name in THEME_FILES if not (source_dir / name).is_file()]
    if missing_sources:
        _warn(report, logger, "theme source missing: " + ", ".join(missing_sources))
        return False, False

    if dry_run:
        logger.info(f"plymouth: dry run: would deploy theme to {target_dir}")
        return True, True

    # Stage into a temp directory we own, then install into place.
    staging = Path(tempfile.mkdtemp(prefix="znertia-plymouth."))
    try:
        for name in THEME_FILES:
            shutil.copy2(source_dir / name, staging / name)

        mkdir = _privileged(runner, privileges, ["mkdir", "-p", str(target_dir)])
        if not mkdir.ok:
            _warn(report, logger, f"could not create {target_dir}: {mkdir.first_error_line}")
            return False, False

        changed = False
        for name in THEME_FILES:
            destination = target_dir / name
            staged = staging / name
            if not _same_file(staged, destination):
                changed = True
            # install writes the file atomically; never clobbers other themes.
            result = _privileged(
                runner,
                privileges,
                [
                    "install",
                    "-m",
                    "0644",
                    str(staged),
                    str(destination),
                ],
            )
            if not result.ok:
                _warn(report, logger, f"could not install {name}: {result.first_error_line}")
                return False, changed
        return True, changed
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def apply_znertia_plymouth(
    *,
    repo_root: Path,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    dry_run: bool = False,
    themes_dir: Path = DEFAULT_THEMES_DIR,
    packages: tuple[str, ...] = PLYMOUTH_PACKAGES,
) -> PlymouthReport:
    """Install Plymouth, deploy + select the ``znertia`` theme, rebuild initramfs.

    Never raises. Any problem is recorded in ``PlymouthReport.warnings``.
    """

    report = PlymouthReport(dry_run=dry_run, theme_dir=str(themes_dir / PLYMOUTH_THEME_NAME))
    source_dir = repo_root / THEME_SOURCE_RELPATH
    target_dir = themes_dir / PLYMOUTH_THEME_NAME

    try:
        report.attempted = True

        if not source_dir.is_dir():
            _warn(report, logger, f"theme source directory missing: {source_dir}")
            return report

        if not privileges.can_sudo:
            _warn(report, logger, "Plymouth branding requires sudo; skipping system changes")
            return report

        # 1. Install Plymouth if required.
        if not _ensure_plymouth(
            runner, privileges, logger, report, packages=packages, dry_run=dry_run
        ):
            _warn(report, logger, "Plymouth is not available; cannot apply boot splash")
            return report

        previous = _current_theme(runner)
        report.previous_theme = previous

        # 2. Deploy theme.
        deployed, theme_changed = _deploy_theme(
            runner, privileges, source_dir, target_dir, logger, report, dry_run=dry_run
        )
        if not deployed:
            return report
        report.theme_deployed = not dry_run

        if dry_run:
            logger.info(
                f"plymouth: dry run: would select theme '{PLYMOUTH_THEME_NAME}' "
                "and rebuild initramfs"
            )
            return report

        # 3. Select the ZNERTIA theme (uses Plymouth's own tool; does not edit GRUB).
        select = _privileged(
            runner, privileges, [_plymouth_tool(runner), PLYMOUTH_THEME_NAME]
        )
        if not select.ok:
            _warn(report, logger, f"could not select theme: {select.first_error_line}")
            _restore_theme(runner, privileges, previous, logger)
            return report
        report.theme_selected = True

        # Verify selection read-back; restore on mismatch.
        active = _current_theme(runner)
        if active is not None and active != PLYMOUTH_THEME_NAME:
            _warn(report, logger, f"theme selection verification failed: active='{active}'")
            _restore_theme(runner, privileges, previous, logger)
            report.theme_selected = False
            return report

        # 4. Rebuild initramfs safely when necessary. Never touches GRUB.
        #    Rebuild only if the theme/Plymouth state actually changed.
        needs_rebuild = (
            theme_changed
            or previous != PLYMOUTH_THEME_NAME
            or bool(report.plymouth_packages_installed)
        )
        if not needs_rebuild:
            logger.info("plymouth: no change; skipping initramfs rebuild")
            report.initramfs_rebuilt = True  # nothing to rebuild; already current
            report.applied = True
            logger.ok(f"Plymouth theme '{PLYMOUTH_THEME_NAME}' active")
            return report
        report.initramfs_rebuilt = _rebuild_initramfs(runner, privileges, logger)
        if not report.initramfs_rebuilt:
            # Theme is selected but initramfs was not rebuilt; safe state, warn.
            _restore_theme(runner, privileges, previous, logger)
            report.theme_selected = False
            _warn(
                report,
                logger,
                "initramfs rebuild failed; previous theme restored where possible",
            )
            return report

        report.applied = True
        logger.ok(f"Plymouth theme '{PLYMOUTH_THEME_NAME}' active; initramfs rebuilt")
    except (InstallerError, RunnerError, OSError, ValueError) as exc:
        _warn(report, logger, f"unexpected error: {exc}; boot configuration left untouched")
    except Exception as exc:  # noqa: BLE001 - branding must never break install
        _warn(report, logger, f"unexpected error: {exc}; boot configuration left untouched")
    return report


__all__ = [
    "DEFAULT_THEMES_DIR",
    "PLYMOUTH_PACKAGES",
    "PLYMOUTH_THEME_NAME",
    "PlymouthReport",
    "THEME_FILES",
    "THEME_SOURCE_RELPATH",
    "apply_znertia_plymouth",
]
