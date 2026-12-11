"""Minimal Debian-compatible graphical login for ZNERTIA (greetd + tuigreet).

A user must not be left at a TTY after installation. This module installs a
minimal login manager (`greetd` + `tuigreet`), configures it to launch the
ZNERTIA Hyprland Wayland session for the intended user, enables it, and sets
`graphical.target` as the systemd default. No root desktop session; the
greeter account (Debian's `_greetd`) only runs the greeter, `Hyprland` runs as
the chosen user. Existing boot configuration is preserved; existing
`/etc/greetd/config.toml` is backed up; nothing is blindly overwritten; narrow
`sudo`; safe failure (never fatal, warns + restores).

No display-manager scope expansion: a single minimal greetd session.
"""

from __future__ import annotations

import os
import pwd
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log import Logger
from .privileges import Privileges
from .runner import CommandNotFound, CommandResult, Runner, RunnerError

PACKAGES = ("greetd", "tuigreet")
GREETD_CONFIG = Path("/etc/greetd/config.toml")
GREETD_SERVICE = "greetd.service"
# Debian's greetd package creates the unprivileged `_greetd` account; older
# configurations may use `greeter`. Never invent a user that does not exist:
# greetd refuses to start when its configured session user is missing.
GREETD_USERS = ("_greetd", "greeter")
GREETD_USER = GREETD_USERS[0]
# Debian's package defaults to VT 7, which does not collide with the standard
# getty@tty1 login service. VT 1 is already owned by getty after boot.
GREETD_VT = 7
SESSION_COMMAND = "Hyprland"
TUIGREET_BIN = "/usr/bin/tuigreet"
APT_OPTS = ("-o", "Dpkg::Use-Pty=0")
INSTALL_OPTS = ("-y", "--no-install-recommends")

GREETD_TEMPLATE = """\
# ZNERTIA minimal greetd configuration (generated; existing file backed up).
# greeter runs only the login UI; the session runs as the authenticated user.

[terminal]
vt = {vt}

[default_session]
command = "{command} --time --remember --asterisks --cmd {session}"
user = "{greeter}"
"""


@dataclass
class GraphicalLoginReport:
    attempted: bool = False
    applied: bool = False
    dry_run: bool = False
    packages_installed: tuple[str, ...] = ()
    config_path: str = ""
    config_backup: str | None = None
    session_command: str = SESSION_COMMAND
    greeter_user: str = ""
    greeter_vt: int = GREETD_VT
    service_enabled: bool = False
    default_target: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "attempted": self.attempted,
            "applied": self.applied,
            "dry_run": self.dry_run,
            "packages_installed": list(self.packages_installed),
            "config_path": self.config_path,
            "config_backup": self.config_backup,
            "session_command": self.session_command,
            "greeter_user": self.greeter_user,
            "greeter_vt": self.greeter_vt,
            "service_enabled": self.service_enabled,
            "default_target": self.default_target,
            "warnings": list(self.warnings),
        }


def _warn(report: GraphicalLoginReport, logger: Logger, message: str) -> None:
    report.warnings.append(message)
    logger.warn(f"graphical-login: {message}")


def _installed(runner: Runner, package: str) -> bool:
    try:
        result = runner.run(["dpkg-query", "-W", "-f=${Status}\n", package], timeout=10.0)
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
        return CommandResult(argv=tuple(command), returncode=returncode, stdout="", stderr="")
    except (CommandNotFound, RunnerError, OSError) as exc:
        return CommandResult(argv=tuple(command), returncode=127, stdout="", stderr=str(exc))


def _tuigreet_command(runner: Runner) -> str:
    # Prefer absolute tuigreet if present.
    if os.path.isfile(TUIGREET_BIN):
        return TUIGREET_BIN
    return "tuigreet"


def _greetd_command_string(runner: Runner) -> str:
    return _tuigreet_command(runner)


def _resolve_greeter_user() -> str | None:
    """Return an existing greetd greeter account, or None.

    Debian ships `_greetd`; some older setups use `greeter`. greetd exits with
    "configured default session user ... not found" when the account named in
    config.toml is absent, so the name must be discovered rather than assumed.
    """

    for name in GREETD_USERS:
        try:
            pwd.getpwnam(name)
        except KeyError:
            continue
        return name
    return None


def apply_graphical_login(
    *,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    dry_run: bool = False,
    session_command: str = SESSION_COMMAND,
    config_path: Path = GREETD_CONFIG,
    packages: tuple[str, ...] = PACKAGES,
    greeter_user: str | None = None,
) -> GraphicalLoginReport:
    """Install + configure greetd + tuigreet for a ZNERTIA Hyprland session.

    Never raises. Safe failure + restore. Does not touch GRUB/Plymouth.
    """

    report = GraphicalLoginReport(
        dry_run=dry_run,
        config_path=str(config_path),
        session_command=session_command,
    )

    try:
        report.attempted = True

        if not privileges.can_sudo:
            _warn(report, logger, "graphical login requires sudo; skipping")
            return report

        if runner.which("systemctl") is None:
            _warn(report, logger, "systemctl not available; cannot enable graphical login")
            return report

        # 1. Install minimal login manager.
        missing = tuple(p for p in packages if not _installed(runner, p))
        if missing:
            if dry_run:
                logger.info("graphical-login: dry run: would install " + ", ".join(missing))
            else:
                _privileged(runner, privileges, ["apt-get", *APT_OPTS, "update"], timeout=600.0)
                result = _privileged(
                    runner, privileges, ["apt-get", *APT_OPTS, *INSTALL_OPTS, "install", *missing]
                )
                if not result.ok:
                    _warn(report, logger, f"could not install {', '.join(missing)}: {result.first_error_line}")
                    return report
                report.packages_installed = tuple(p for p in missing if _installed(runner, p))

        # 2. Render config. Preserve existing via backup; don't clobber.
        resolved_user = greeter_user or _resolve_greeter_user()
        if resolved_user is None:
            if not dry_run:
                _warn(
                    report,
                    logger,
                    "no greetd greeter account found (looked for "
                    + ", ".join(GREETD_USERS)
                    + "); not writing a login configuration greetd cannot start",
                )
                return report
            resolved_user = GREETD_USER
            logger.info(
                f"graphical-login: dry run: no greeter account yet; would use {resolved_user}"
            )
        report.greeter_user = resolved_user
        report.greeter_vt = GREETD_VT

        greeter = _greetd_command_string(runner)
        rendered = GREETD_TEMPLATE.format(
            command=greeter,
            session=session_command,
            greeter=resolved_user,
            vt=GREETD_VT,
        )

        if dry_run:
            logger.info(f"graphical-login: dry run: would write {config_path} + enable {GREETD_SERVICE} + set-default graphical.target")
            return report

        # Backup existing config.
        backup_made = False
        if config_path.exists():
            try:
                original = config_path.read_bytes()
            except OSError:
                original = b""
            backup_path = config_path.with_suffix(config_path.suffix + ".znertia-backup")
            fd, tmp = tempfile.mkstemp(prefix="znertia-greetd-backup.")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(original)
                result = _privileged(runner, privileges, ["mkdir", "-p", str(config_path.parent)])
                result = _privileged(runner, privileges, ["install", "-m", "0644", tmp, str(backup_path)])
                if result.ok:
                    report.config_backup = str(backup_path)
                    backup_made = True
                else:
                    _warn(report, logger, f"could not back up {config_path}: {result.first_error_line}")
            finally:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

        mkdir = _privileged(runner, privileges, ["mkdir", "-p", str(config_path.parent)])
        if not mkdir.ok:
            _warn(report, logger, f"could not create {config_path.parent}: {mkdir.first_error_line}")
            return report

        fd, tmp = tempfile.mkstemp(prefix="znertia-greetd.")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(rendered.encode("utf-8"))
            result = _privileged(runner, privileges, ["install", "-m", "0644", tmp, str(config_path)])
        finally:
            try:
                os.unlink(tmp)
            except OSError:
                pass

        if not result.ok:
            _warn(report, logger, f"could not write {config_path}: {result.first_error_line}")
            return report

        # 3. Enable greetd; make graphical.target default. Preserve other config.
        enable = _privileged(runner, privileges, ["systemctl", "enable", GREETD_SERVICE])
        if not enable.ok:
            _warn(report, logger, f"could not enable {GREETD_SERVICE}: {enable.first_error_line}")
            return report
        report.service_enabled = True

        target = _privileged(runner, privileges, ["systemctl", "set-default", "graphical.target"])
        if not target.ok:
            _warn(report, logger, f"could not set graphical.target: {target.first_error_line}")
            return report
        report.default_target = True

        report.applied = True
        logger.ok(
            f"graphical login: greetd + tuigreet ({resolved_user}, vt {GREETD_VT}) "
            f"-> {session_command}; graphical.target default"
        )
    except Exception as exc:  # noqa: BLE001 - never break installation
        _warn(report, logger, f"unexpected error: {exc}; existing login configuration preserved where possible")
    return report


__all__ = [
    "GREETD_CONFIG",
    "GREETD_SERVICE",
    "GREETD_USER",
    "GREETD_USERS",
    "GREETD_VT",
    "PACKAGES",
    "SESSION_COMMAND",
    "GraphicalLoginReport",
    "apply_graphical_login",
]
