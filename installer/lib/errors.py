"""Typed installer failures and stable exit codes.

Exit codes are part of the installer contract. Once published they may be
relied upon by wrappers and recovery tooling, so values must not be renumbered.
"""

from __future__ import annotations

from enum import IntEnum


class ExitCode(IntEnum):
    """Stable process exit codes."""

    SUCCESS = 0
    USAGE = 2
    UNSUPPORTED_SYSTEM = 10
    PREFLIGHT_FAILED = 20
    PACKAGE_FAILURE = 30
    INTEGRITY_FAILURE = 40
    DEPLOY_CONFLICT = 50
    SERVICE_FAILURE = 60
    VALIDATION_FAILED = 70
    INTERRUPTED = 80
    ROLLBACK_FAILED = 90


class InstallerError(Exception):
    """Base class for expected installer failures."""

    exit_code = ExitCode.PREFLIGHT_FAILED

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint


class UsageError(InstallerError):
    exit_code = ExitCode.USAGE


class UnsupportedSystemError(InstallerError):
    exit_code = ExitCode.UNSUPPORTED_SYSTEM


class PreflightError(InstallerError):
    exit_code = ExitCode.PREFLIGHT_FAILED


class PackageError(InstallerError):
    exit_code = ExitCode.PACKAGE_FAILURE


class IntegrityError(InstallerError):
    exit_code = ExitCode.INTEGRITY_FAILURE


class DeployConflictError(InstallerError):
    exit_code = ExitCode.DEPLOY_CONFLICT


class ServiceError(InstallerError):
    exit_code = ExitCode.SERVICE_FAILURE


class ValidationError(InstallerError):
    exit_code = ExitCode.VALIDATION_FAILED


class InterruptedInstallError(InstallerError):
    exit_code = ExitCode.INTERRUPTED


class RollbackError(InstallerError):
    exit_code = ExitCode.ROLLBACK_FAILED


class LockBusyError(InterruptedInstallError):
    """Another installer instance owns the install lock."""
