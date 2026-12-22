"""ZRAM-only swap configuration shared by the installer and target setup."""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log import Logger
from .privileges import Privileges
from .runner import CommandNotFound, CommandResult, Runner, RunnerError

ZRAM_CONFIG_RELATIVE = "etc/systemd/zram-generator.conf.d/10-znertia.conf"
ZRAM_CONFIG_PATH = Path("/") / ZRAM_CONFIG_RELATIVE


def render_zram_config() -> str:
    """Render the ZRAM-only swap config: twice physical RAM, zstd, priority 100.

    systemd-zram-generator evaluates ``ram * 2`` at boot from MemTotal, so
    an 8 GiB machine gets 16 GiB and a 16 GiB machine gets 32 GiB of zram swap.
    """
    return (
        "# ZNERTIA ZRAM swap: twice physical RAM, zstd, priority 100.\n"
        "[zram0]\n"
        "zram-size = ram * 2\n"
        "compression-algorithm = zstd\n"
        "swap-priority = 100\n"
    )


@dataclass
class ZramReport:
    applied: bool = False
    dry_run: bool = False
    already_configured: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "applied": self.applied,
            "dry_run": self.dry_run,
            "already_configured": self.already_configured,
            "warnings": list(self.warnings),
        }


def _privileged(
    runner: Runner,
    privileges: Privileges,
    argv: list[str],
    *,
    timeout: float = 60.0,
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


def apply_zram_config(
    *,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    dry_run: bool = False,
    path: Path = ZRAM_CONFIG_PATH,
) -> ZramReport:
    """Install the ZNERTIA ZRAM drop-in on a host bootstrap install."""

    report = ZramReport(dry_run=dry_run)
    content = render_zram_config()
    try:
        current = path.read_text(encoding="utf-8")
    except OSError:
        current = ""
    if current == content:
        report.already_configured = True
        report.applied = True
        logger.info(f"zram: {path} already matches the ZNERTIA config")
        return report
    if dry_run:
        logger.info(f"zram: would write {path} (zram-size = ram * 2)")
        return report
    if not privileges.can_sudo:
        message = "zram config requires sudo; skipping"
        report.warnings.append(message)
        logger.warn(f"zram: {message}")
        return report

    mkdir_result = _privileged(
        runner, privileges, ["mkdir", "-p", str(path.parent)]
    )
    if not mkdir_result.ok:
        message = f"could not create {path.parent}: {mkdir_result.first_error_line}"
        report.warnings.append(message)
        logger.warn(f"zram: {message}")
        return report

    fd, temporary_name = tempfile.mkstemp(prefix=f"znertia-{path.name}.")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        result = _privileged(
            runner, privileges, ["install", "-m", "0644", str(temporary), str(path)]
        )
    finally:
        try:
            temporary.unlink()
        except OSError:
            pass
    if not result.ok:
        message = f"could not write {path}: {result.first_error_line}"
        report.warnings.append(message)
        logger.warn(f"zram: {message}")
        return report
    report.applied = True
    logger.ok(f"zram: configured 2x RAM zstd swap at {path}")
    return report


__all__ = [
    "ZRAM_CONFIG_PATH",
    "ZRAM_CONFIG_RELATIVE",
    "ZramReport",
    "apply_zram_config",
    "render_zram_config",
]
