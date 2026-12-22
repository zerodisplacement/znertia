"""Enable deployed user systemd units without requiring a running user bus.

Used by the target-system deployment helper inside the installed chroot,
where no user systemd manager exists yet. Creates the same
``default.target.wants`` symlinks that ``systemctl --user enable`` creates for
units declaring ``WantedBy=default.target``.
"""

from __future__ import annotations

import configparser
import os
from pathlib import Path


def enable_user_units(home: Path) -> list[str]:
    unit_dir = Path(home) / ".config" / "systemd" / "user"
    wants_dir = unit_dir / "default.target.wants"
    enabled: list[str] = []
    if not unit_dir.is_dir():
        return enabled
    for unit in sorted(unit_dir.glob("*.service")):
        # systemd permits repeated list-valued keys such as multiple
        # Environment= lines; configparser's strict mode rejects them, which
        # silently skipped znertia-first-login.service during target setup.
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(unit, encoding="utf-8")
        except (configparser.Error, OSError):
            continue
        if not parser.has_section("Install"):
            continue
        wanted_by = parser.get("Install", "WantedBy", fallback="").split()
        if "default.target" not in wanted_by:
            continue
        wants_dir.mkdir(parents=True, exist_ok=True)
        link = wants_dir / unit.name
        target = unit.resolve()
        if link.is_symlink():
            if Path(os.readlink(link)) == target:
                enabled.append(unit.name)
                continue
            link.unlink()
        elif link.exists():
            raise RuntimeError(f"unexpected non-symlink user unit entry: {link}")
        link.symlink_to(target)
        enabled.append(unit.name)
    return enabled


__all__ = ["enable_user_units"]
