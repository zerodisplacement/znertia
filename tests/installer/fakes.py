from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Mapping, Sequence

from installer.lib.privileges import Privileges
from installer.lib.runner import CommandResult


@dataclass
class FakeRunner:
    handler: Callable[[Sequence[str]], CommandResult]
    commands: list[tuple[str, ...]] = field(default_factory=list)
    which_map: dict[str, str | None] = field(default_factory=dict)
    interactive: list[tuple[str, ...]] = field(default_factory=list)

    def which(self, command: str) -> str | None:
        if command in self.which_map:
            return self.which_map[command]
        return f"/usr/bin/{command}"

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
        self.commands.append(command)
        return self.handler(command)

    def run_interactive(
        self,
        argv: Sequence[str],
        *,
        env_extra: Mapping[str, str] | None = None,
    ) -> int:
        command = tuple(str(item) for item in argv)
        self.interactive.append(command)
        self.commands.append(command)
        return self.handler(command).returncode


def result(
    argv: Sequence[str],
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> CommandResult:
    return CommandResult(
        argv=tuple(str(item) for item in argv),
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def privileges(
    *,
    can_sudo: bool = True,
    passwordless_sudo: bool = True,
    home: str = "/home/fixture",
) -> Privileges:
    return Privileges(
        euid=1000,
        is_root=False,
        target_user="fixture",
        target_uid=1000,
        target_home=__import__("pathlib").Path(home),
        can_sudo=can_sudo,
        passwordless_sudo=passwordless_sudo,
        warnings=(),
    )
