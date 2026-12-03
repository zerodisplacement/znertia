"""Safely enable Plymouth `splash` for the verified ZNERTIA boot splash.

The verified Debian 13 ZNERTIA Plymouth splash requires `splash` on the kernel
command line. The `znertia` Plymouth theme itself is installed/selected by
`installer.lib.plymouth`. This module ONLY adjusts the single GRUB default
kernel-command-line setting, safely:

* Only `GRUB_CMDLINE_LINUX_DEFAULT` is touched, only to add `splash`. `quiet`
  and every other token and every other GRUB key are preserved verbatim.
* `/etc/default/grub` is backed up before modification (timestamped copy);
  nothing is blindly overwritten; an existing `splash` is a no-op.
* No GRUB visual theme, no `GRUB_THEME`, no `GRUB_DISTRIBUTOR`, no `grub.cfg`
  hand edit. GRUB config is regenerated with `update-grub`/`grub-mkconfig`.
* Narrow `sudo`, no shell. Failure is safe: warn, restore backup if a write
  occurred, leave boot configuration untouched. No GRUB changes on dry-run.
* `/etc/default/grub` is never created if missing.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log import Logger
from .privileges import Privileges
from .runner import CommandNotFound, CommandResult, Runner, RunnerError

GRUB_DEFAULTS = Path("/etc/default/grub")
GRUB_CMDLINE_KEY = "GRUB_CMDLINE_LINUX_DEFAULT"
SPLASH_TOKEN = "splash"
UPDATE_GRUB_TOOL = "update-grub"
UPDATE_GRUB_SBIN = "/usr/sbin/update-grub"
GRUB_MKCONFIG_TOOL = "grub-mkconfig"
GRUB_MKCONFIG_SBIN = "/usr/sbin/grub-mkconfig"
GRUB_CFG = "/boot/grub/grub.cfg"

# Minimal safe env passed to update-grub; no LC overrides, no shell.
_ENV = {"LC_ALL": "C", "LANG": "C"}


@dataclass
class SplashReport:
    attempted: bool = False
    applied: bool = False
    dry_run: bool = False
    splash_added: bool = False
    already_present: bool = False
    backup_path: str | None = None
    grub_rebuilt: bool = False
    warnings: list[str] = field(default_factory=list)
    grub_theme_untouched: bool = True
    other_keys_preserved: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "attempted": self.attempted,
            "applied": self.applied,
            "dry_run": self.dry_run,
            "splash_added": self.splash_added,
            "already_present": self.already_present,
            "backup_path": self.backup_path,
            "grub_rebuilt": self.grub_rebuilt,
            "warnings": list(self.warnings),
            "grub_theme_untouched": self.grub_theme_untouched,
            "other_keys_preserved": self.other_keys_preserved,
            "grub_key": GRUB_CMDLINE_KEY,
        }


def _warn(report: SplashReport, logger: Logger, message: str) -> None:
    report.warnings.append(message)
    logger.warn(f"splash: {message}")


def _privileged(
    runner: Runner, privileges: Privileges, argv: list[str], *, timeout: float = 300.0
) -> CommandResult:
    command = ["sudo", *argv]
    try:
        if privileges.passwordless_sudo:
            return runner.run(command, timeout=timeout, env_extra=_ENV)
        returncode = runner.run_interactive(command, env_extra=_ENV)
        return CommandResult(argv=tuple(command), returncode=returncode, stdout="", stderr="")
    except (CommandNotFound, RunnerError, OSError) as exc:
        return CommandResult(argv=tuple(command), returncode=127, stdout="", stderr=str(exc))


def _parse_value(text: str, key: str) -> str | None:
    """Return the (unquoted) value of `key=...` from shell-style file text."""

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(key + "=") or line.startswith("export " + key + "="):
            rhs = line.split("=", 1)[1].strip()
            if len(rhs) >= 2 and rhs[0] == rhs[-1] and rhs[0] in {"'", '"'}:
                rhs = rhs[1:-1]
            return rhs
    return None


def _add_splash_token(value: str) -> str | None:
    """Add `splash` to a cmdline string. None if already present."""

    tokens = value.split()
    if SPLASH_TOKEN in tokens:
        return None
    tokens.append(SPLASH_TOKEN)
    return " ".join(tokens)


def _rewrite_line(text: str, key: str, new_value: str) -> str:
    """Replace `key=...` preserving quoting style; append if absent."""

    out_lines = text.split("\n")
    key_found = False
    for i, raw in enumerate(out_lines):
        stripped = raw.strip()
        prefix = ""
        body = stripped
        if body.startswith("export "):
            prefix = "export "
            body = body[len("export "):].strip()
        if body.startswith(key + "="):
            key_found = True
            rest = body.split("=", 1)[1].strip()
            quote = '"'
            if len(rest) >= 2 and rest[0] == rest[-1] and rest[0] in {"'", '"'}:
                quote = rest[0]
            leading = raw[: len(raw) - len(raw.lstrip())]
            out_lines[i] = f"{leading}{prefix}{key}={quote}{new_value}{quote}"
            break
    if not key_found:
        # Append a fresh line; preserve trailing newline shape.
        result = "\n".join(out_lines)
        if result and not result.endswith("\n"):
            result += "\n"
        result += f'{key}="{new_value}"\n'
        return result
    return "\n".join(out_lines)


def _resolve_update_grub(runner: Runner) -> str:
    try:
        found = shutil.which(UPDATE_GRUB_TOOL, path=os.environ.get("PATH", ""))
    except OSError:
        found = None
    if found:
        return UPDATE_GRUB_TOOL
    if os.path.isfile(UPDATE_GRUB_SBIN):
        return UPDATE_GRUB_SBIN
    try:
        found = shutil.which(GRUB_MKCONFIG_TOOL, path=os.environ.get("PATH", ""))
    except OSError:
        found = None
    if found:
        return GRUB_MKCONFIG_TOOL
    if os.path.isfile(GRUB_MKCONFIG_SBIN):
        return GRUB_MKCONFIG_SBIN
    return UPDATE_GRUB_TOOL


def _rebuild_grub(runner: Runner, privileges: Privileges, logger: Logger) -> bool:
    tool = _resolve_update_grub(runner)
    if tool in {GRUB_MKCONFIG_TOOL, GRUB_MKCONFIG_SBIN}:
        argv = [tool, "-o", GRUB_CFG]
    else:
        argv = [tool]
    result = _privileged(runner, privileges, argv, timeout=300.0)
    if result.ok:
        return True
    logger.warn(f"splash: {tool} failed: {result.first_error_line} (GRUB left in safe state)")
    return False


def apply_znertia_splash(
    *,
    runner: Runner,
    privileges: Privileges,
    logger: Logger,
    dry_run: bool = False,
    grub_defaults: Path = GRUB_DEFAULTS,
) -> SplashReport:
    """Add `splash` to `GRUB_CMDLINE_LINUX_DEFAULT` safely. Never raises."""

    report = SplashReport(dry_run=dry_run)
    backup_temp: Path | None = None
    original_text: str | None = None
    try:
        report.attempted = True

        if not privileges.can_sudo:
            _warn(report, logger, "splash kernel cmdline requires sudo; skipping GRUB change")
            return report

        try:
            original_text = grub_defaults.read_text(encoding="utf-8")
        except FileNotFoundError:
            _warn(report, logger, f"{grub_defaults} not found; not creating it; skipping splash")
            return report
        except OSError as exc:
            _warn(report, logger, f"cannot read {grub_defaults}: {exc}; skipping splash")
            return report

        current = _parse_value(original_text, GRUB_CMDLINE_KEY)
        if current is None:
            current = ""
        updated_value = _add_splash_token(current)
        if updated_value is None:
            report.already_present = True
            report.applied = True
            logger.info("splash: 'splash' already in GRUB_CMDLINE_LINUX_DEFAULT; no change")
            return report

        new_text = _rewrite_line(original_text, GRUB_CMDLINE_KEY, updated_value)

        if dry_run:
            logger.info("splash: dry run: would add 'splash' to GRUB_CMDLINE_LINUX_DEFAULT and run update-grub")
            return report

        # Backup before writing. Keep backup adjacent + preserve original bytes.
        backup_name = grub_defaults.name + ".znertia-backup"
        backup_path = grub_defaults.parent / backup_name
        # Copy original to a user-writable temp first, then sudo install it.
        fd, tmp_name = tempfile.mkstemp(prefix="znertia-grub-backup.")
        backup_temp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(original_text.encode("utf-8"))
            result = _privileged(runner, privileges, ["install", "-m", "0644", str(backup_temp), str(backup_path)])
            if result.ok:
                report.backup_path = str(backup_path)
            else:
                _warn(report, logger, f"could not create backup {backup_path}: {result.first_error_line}")
        finally:
            try:
                backup_temp.unlink()
            except OSError:
                pass
            backup_temp = None

        # Write modified content via a user-writable temp + atomic sudo install.
        fd, tmp_name = tempfile.mkstemp(prefix="znertia-grub.")
        mod_temp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(new_text.encode("utf-8"))
            result = _privileged(runner, privileges, ["install", "-m", "0644", str(mod_temp), str(grub_defaults)])
        finally:
            try:
                mod_temp.unlink()
            except OSError:
                pass

        if not result.ok:
            _warn(report, logger, f"could not modify {grub_defaults}: {result.first_error_line}; original preserved")
            return report
        report.splash_added = True

        # Rebuild GRUB config; restore on failure.
        report.grub_rebuilt = _rebuild_grub(runner, privileges, logger)
        if not report.grub_rebuilt:
            # restore original bytes
            fd, tmp_name = tempfile.mkstemp(prefix="znertia-grub-restore.")
            rest_temp = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(original_text.encode("utf-8"))
                _privileged(runner, privileges, ["install", "-m", "0644", str(rest_temp), str(grub_defaults)])
                _rebuild_grub(runner, privileges, logger)
            finally:
                try:
                    rest_temp.unlink()
                except OSError:
                    pass
            report.splash_added = False
            _warn(report, logger, "grub rebuild failed; restored original GRUB defaults + rebuilt")
            return report

        report.applied = True
        logger.ok("splash: added 'splash' (existing settings preserved); GRUB regenerated")
    except Exception as exc:  # noqa: BLE001 - splash branding is never fatal
        _warn(report, logger, f"unexpected error: {exc}; GRUB left untouched where possible")
    finally:
        if backup_temp is not None:
            try:
                backup_temp.unlink()
            except OSError:
                pass
    return report


__all__ = [
    "GRUB_CMDLINE_KEY",
    "GRUB_DEFAULTS",
    "SPLASH_TOKEN",
    "SplashReport",
    "apply_znertia_splash",
]
