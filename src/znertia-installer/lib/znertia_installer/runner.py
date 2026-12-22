"""Safe subprocess execution.

Every package operation goes through an argument vector. No shell strings,
no ``eval``, no interpolation of package names into commands.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass

from .cache import log


class RunnerError(Exception):
    pass


class CommandNotFound(RunnerError):
    pass


class CommandTimeout(RunnerError):
    pass


class CommandFailed(RunnerError):
    def __init__(self, argv: list[str], result: "CommandResult"):
        self.argv = argv
        self.result = result
        detail = (result.stderr or result.stdout or "").strip()
        first = detail.splitlines()[0] if detail else f"exit {result.returncode}"
        super().__init__(f"{' '.join(argv)}: {first}")


@dataclass
class CommandResult:
    argv: list[str]
    returncode: int
    stdout: str
    stderr: str


def which(command: str) -> str | None:
    return shutil.which(command)


def base_env(*, locale_c: bool = True, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    if locale_c:
        env.update({"LC_ALL": "C", "LANG": "C", "LANGUAGE": "C"})
    if extra:
        env.update(extra)
    return env


def run(
    argv: list[str],
    *,
    timeout: float = 60.0,
    check: bool = False,
    env_extra: dict[str, str] | None = None,
    input_text: str | None = None,
) -> CommandResult:
    """Run a command with captured output and C locale for stable parsing."""

    start = time.monotonic()
    try:
        proc = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            timeout=timeout,
            env=base_env(extra=env_extra),
            input=input_text,
            check=False,
        )
    except FileNotFoundError as exc:
        raise CommandNotFound(f"required command not found: {argv[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        log(f"timeout: {' '.join(argv)} after {timeout}s")
        raise CommandTimeout(f"command timed out: {' '.join(argv)}") from exc

    result = CommandResult(argv, proc.returncode, proc.stdout or "", proc.stderr or "")
    elapsed = time.monotonic() - start
    log(f"run {' '.join(argv)} -> {result.returncode} ({elapsed:.2f}s)")
    if result.stderr.strip():
        tail = "\n".join(result.stderr.strip().splitlines()[-8:])
        log(f"stderr[{argv[0]}]: {tail}")
    if check and result.returncode != 0:
        raise CommandFailed(argv, result)
    return result


def run_interactive(
    argv: list[str],
    *,
    sudo: bool = False,
    env_extra: dict[str, str] | None = None,
) -> int:
    """Run a command with inherited stdio so progress and auth prompts work."""

    command = list(argv)
    if sudo:
        if not which("sudo"):
            raise CommandNotFound("sudo is required for this operation")
        command = ["sudo", *command]

    log(f"interactive {' '.join(command)}")
    try:
        return subprocess.call(
            command,
            env=base_env(locale_c=False, extra=env_extra),
            stdin=None,
            stdout=None,
            stderr=None,
        )
    except FileNotFoundError as exc:
        raise CommandNotFound(f"required command not found: {command[0]}") from exc


def sudo_available() -> bool:
    return which("sudo") is not None


def first_error(output: str) -> str:
    """Pick the most useful error line from apt/flatpak output."""

    lines = [line.strip() for line in output.splitlines() if line.strip()]
    for line in lines:
        lowered = line.lower()
        if lowered.startswith(("e:", "error:", "err:")) or "unable to locate" in lowered:
            return line
    for line in lines:
        if line.startswith(("W:", "warning:")):
            return line
    return lines[-1] if lines else "unknown error"
