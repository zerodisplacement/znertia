"""Stage E: user service enablement.

The graphical session is not running while the installer executes in a TTY, so
this stage never starts units. It reloads the user manager, enables units that
declare ``[Install] WantedBy=...`` in the deployed unit files, and verifies the
result. Live-session activation belongs to the first login.
"""

from __future__ import annotations

import configparser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..lib.errors import ServiceError
from ..lib.log import Logger
from ..lib.runner import Runner


@dataclass
class LoginReport:
    enabled: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "login",
            "enabled": list(self.enabled),
            "planned": list(self.planned),
            "skipped": list(self.skipped),
        }


def _installable_units(unit_dir: Path) -> list[str]:
    units: list[str] = []
    if not unit_dir.is_dir():
        return units
    for unit in sorted(unit_dir.glob("*.service")):
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(unit, encoding="utf-8")
        except (configparser.Error, OSError):
            continue
        if parser.has_section("Install") and parser.has_option("Install", "WantedBy"):
            units.append(unit.name)
    return units


def run_login(
    *,
    home: Path,
    runner: Runner,
    logger: Logger,
    dry_run: bool = False,
) -> LoginReport:
    unit_dir = home / ".config" / "systemd" / "user"
    units = _installable_units(unit_dir)
    report = LoginReport()

    if not units:
        logger.warn("no user units with [Install] were found; nothing to enable")
        return report

    if runner.which("systemctl") is None:
        raise ServiceError("systemctl is not available; user services cannot be enabled")

    reload_result = runner.run(["systemctl", "--user", "daemon-reload"], timeout=60.0)
    if not reload_result.ok:
        raise ServiceError(
            "systemctl --user daemon-reload failed: " + reload_result.first_error_line,
            hint=(
                "the user systemd manager must be available in the installing "
                "session; log in on a TTY with a valid user bus"
            ),
        )

    for unit in units:
        if dry_run:
            report.planned.append(unit)
            continue
        enabled = runner.run(
            ["systemctl", "--user", "enable", unit],
            timeout=60.0,
        )
        if not enabled.ok:
            raise ServiceError(
                f"cannot enable {unit}: {enabled.first_error_line}"
            )
        check = runner.run(
            ["systemctl", "--user", "is-enabled", unit],
            timeout=30.0,
        )
        if not check.ok:
            raise ServiceError(
                f"{unit} was not enabled: {check.first_error_line}"
            )
        report.enabled.append(unit)

    if report.enabled:
        logger.ok(f"enabled {len(report.enabled)} user service(s)")
    return report


__all__ = ["LoginReport", "run_login"]
