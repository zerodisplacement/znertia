"""Safe argument-vector subprocess execution.

There is no shell string, no ``eval``, and no interpolation of untrusted values
into a command. Callers pass an explicit argument list.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Mapping, Sequence

from .log import Logger


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def first_error_line(self) -> str:
        for source in (self.stderr, self.stdout):
            for line in source.splitlines():
                stripped = line.strip()
                if stripped:
                    return stripped
        return f"exit {self.returncode}"


class RunnerError(Exception):
    pass


class CommandNotFound(RunnerError):
    pass


class CommandTimeout(RunnerError):
    pass


@dataclass
class Runner:
    """Run commands with a controlled environment and captured output."""

    logger: Logger | None = None
    env: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    timeout: float = 60.0

    def __post_init__(self) -> None:
        self.env.setdefault("LC_ALL", "C")
        self.env.setdefault("LANG", "C")

    def which(self, command: str) -> str | None:
        return shutil.which(command, path=self.env.get("PATH"))

    def run(
        self,
        argv: Sequence[str],
        *,
        timeout: float | None = None,
        check: bool = False,
        env_extra: Mapping[str, str] | None = None,
        input_text: str | None = None,
    ) -> CommandResult:
        command = tuple(str(item) for item in argv)
        if not command:
            raise ValueError("empty command")

        env = dict(self.env)
        if env_extra:
            env.update({str(key): str(value) for key, value in env_extra.items()})

        effective_timeout = self.timeout if timeout is None else timeout
        started = time.monotonic()
        if self.logger is not None:
            self.logger.debug("run " + " ".join(command))

        try:
            proc = subprocess.run(
                command,
                text=True,
                capture_output=True,
                timeout=effective_timeout,
                env=env,
                input=input_text,
                check=False,
            )
        except FileNotFoundError as exc:
            raise CommandNotFound(f"required command not found: {command[0]}") from exc
        except subprocess.TimeoutExpired as exc:
            raise CommandTimeout(
                f"command timed out after {effective_timeout}s: {command[0]}"
            ) from exc

        duration = time.monotonic() - started
        result = CommandResult(
            argv=command,
            returncode=proc.returncode,
            stdout=proc.stdout or "",
            stderr=proc.stderr or "",
            duration=duration,
        )

        if self.logger is not None:
            self.logger.debug(
                f"exit {result.returncode} ({duration:.2f}s): {' '.join(command)}"
            )
            if result.stderr.strip():
                tail = "\n".join(result.stderr.strip().splitlines()[-8:])
                self.logger.debug(f"stderr[{command[0]}]: {tail}")

        if check and result.returncode != 0:
            raise RunnerError(
                f"{command[0]} failed with exit {result.returncode}: "
                f"{result.first_error_line}"
            )
        return result

    def run_interactive(
        self,
        argv: Sequence[str],
        *,
        env_extra: Mapping[str, str] | None = None,
    ) -> int:
        """Run with inherited stdio, for explicit sudo prompts and progress."""

        command = [str(item) for item in argv]
        env = dict(self.env)
        env.pop("LC_ALL", None)
        env.pop("LANG", None)
        if env_extra:
            env.update({str(key): str(value) for key, value in env_extra.items()})

        if self.logger is not None:
            self.logger.debug("interactive " + " ".join(command))

        try:
            return subprocess.call(
                command,
                env=env,
                stdin=None,
                stdout=None,
                stderr=None,
            )
        except FileNotFoundError as exc:
            raise CommandNotFound(f"required command not found: {command[0]}") from exc
