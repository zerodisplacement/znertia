"""Privileged command execution wrapper for the disk installer.

All commands use explicit argument vectors. Secrets must be passed through
``input_text`` (stdin), never in argv, and are never written to logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from ..lib.runner import CommandResult, Runner


class DiskInstallError(RuntimeError):
    """A disk installation step failed."""


@dataclass
class Progress:
    """Structured progress sink used by the root backend and the TUI."""

    emit: Callable[[str], None] | None = None
    steps: list[str] = field(default_factory=list)

    def _write(self, line: str) -> None:
        if self.emit is not None:
            self.emit(line)

    def step(self, step_id: str, label: str) -> None:
        self.steps.append(step_id)
        self._write(f"STEP|{step_id}|{label}")

    def done(self, step_id: str) -> None:
        self._write(f"DONE|{step_id}")

    def info(self, message: str) -> None:
        self._write(f"INFO|{message}")

    def warning(self, message: str) -> None:
        self._write(f"WARN|{message}")

    def result(self, success: bool, message: str = "") -> None:
        if success:
            self._write(f"RESULT|success|{message}")
        else:
            self._write(f"RESULT|failed|{message}")


@dataclass
class Executor:
    """Thin checked-command layer over the existing installer Runner."""

    runner: Runner | None = None

    def __post_init__(self) -> None:
        if self.runner is None:
            self.runner = Runner()

    def run(
        self,
        argv: Sequence[str],
        *,
        input_text: str | None = None,
        env_extra: Mapping[str, str] | None = None,
        timeout: float | None = None,
        allow_failure: bool = False,
        action: str | None = None,
    ) -> CommandResult:
        command = tuple(str(item) for item in argv)
        if not command:
            raise DiskInstallError("empty command")
        try:
            result = self.runner.run(
                command,
                input_text=input_text,
                env_extra=env_extra,
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 - normalize runner failures
            raise DiskInstallError(
                f"{action or command[0]} failed to execute: {exc}"
            ) from exc
        if not result.ok and not allow_failure:
            detail = result.first_error_line
            # Never include input_text in an error message.
            raise DiskInstallError(
                f"{action or ' '.join(command[:2])} failed "
                f"(exit {result.returncode}): {detail}"
            )
        return result


__all__ = ["DiskInstallError", "Executor", "Progress"]
