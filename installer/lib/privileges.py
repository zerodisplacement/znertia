"""Privilege and target-user detection.

The installer orchestration runs as the invoking desktop user. Root operations
are explicit, narrow ``sudo`` calls added later. This module never reads,
prompts for, or stores a password.
"""

from __future__ import annotations

import os
import pwd
from dataclasses import dataclass
from pathlib import Path

from .errors import UsageError
from .runner import Runner


@dataclass(frozen=True)
class Privileges:
    euid: int
    is_root: bool
    target_user: str
    target_uid: int
    target_home: Path
    can_sudo: bool
    passwordless_sudo: bool | None
    warnings: tuple[str, ...] = ()


def _passwd_entry(name: str) -> pwd.struct_passwd | None:
    try:
        return pwd.getpwnam(name)
    except KeyError:
        return None


def detect_privileges(
    runner: Runner,
    *,
    env: dict[str, str] | None = None,
    euid: int | None = None,
) -> Privileges:
    """Resolve the invoking user and whether sudo is usable.

    Running as root is only accepted when ``SUDO_USER`` identifies a normal
    target account. This prevents a root shell from accidentally owning user
    configuration files.
    """

    active_env = env if env is not None else dict(os.environ)
    active_euid = os.geteuid() if euid is None else euid
    warnings: list[str] = []

    if active_euid == 0:
        invoking = active_env.get("SUDO_USER", "")
        if not invoking:
            raise UsageError(
                "installer was started as root without SUDO_USER",
                hint=(
                    "run install.sh as your desktop user; the installer will "
                    "request sudo for the specific system steps that need it"
                ),
            )
        entry = _passwd_entry(invoking)
        if entry is None:
            raise UsageError(f"SUDO_USER '{invoking}' does not exist")
        if entry.pw_uid == 0:
            raise UsageError(
                f"SUDO_USER '{invoking}' resolves to uid 0",
                hint="use a normal non-root account as the target user",
            )
        target = entry
        can_sudo = True
        passwordless = True
        warnings.append(
            "installer was invoked through sudo; user files will be owned by "
            f"{entry.pw_name} (uid {entry.pw_uid})"
        )
    else:
        try:
            target = pwd.getpwuid(active_euid)
        except KeyError as exc:
            raise UsageError(f"cannot resolve the current uid {active_euid}") from exc
        can_sudo = runner.which("sudo") is not None
        passwordless = None
        if can_sudo:
            probe = runner.run(["sudo", "-n", "true"], timeout=5.0)
            passwordless = probe.ok
            if not probe.ok:
                warnings.append(
                    "sudo is installed but passwordless mode is unavailable; "
                    "system preparation will prompt once for your password"
                )
        else:
            warnings.append("sudo is not installed; system preparation will be unavailable")

    return Privileges(
        euid=active_euid,
        is_root=active_euid == 0,
        target_user=target.pw_name,
        target_uid=target.pw_uid,
        target_home=Path(target.pw_dir),
        can_sudo=can_sudo,
        passwordless_sudo=passwordless,
        warnings=tuple(warnings),
    )
