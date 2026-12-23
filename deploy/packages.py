"""Declarative Debian package policy for ZNERTIA updates.

Policy (approved):

* only packages declared in the target revision's ``bootstrap/upstream.toml``
  ``[apt] runtime`` and ``[apt.backports]`` lists are installed;
* optional packages are never installed automatically;
* user-installed packages are never removed (no autoremove, no dist-upgrade,
  no ``--no-remove`` omitted);
* packages are never downgraded when switching channels (no
  ``--allow-downgrades``; APT refuses downgrades by default);
* APT conffile prompts keep the existing configuration (``--force-confold``);
* security/updates are always refreshed via ``apt-get update`` + ``upgrade``.

APT is not atomic. Interrupted operations are reconciled explicitly with
``dpkg --configure -a`` before retrying, and package-version rollback requires
the Btrfs root snapshot boot flow.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

CONFFILE_OPTIONS = (
    "-o",
    "Dpkg::Options::=--force-confdef",
    "-o",
    "Dpkg::Options::=--force-confold",
)
SAFETY_OPTIONS = (
    "--no-remove",
    "-o",
    "APT::Get::Remove=false",
    "-o",
    "APT::Get::allow-downgrades=false",
)
NONINTERACTIVE_ENV = {
    "DEBIAN_FRONTEND": "noninteractive",
    "APT_LISTCHANGES_FRONTEND": "none",
    "NEEDRESTART_MODE": "a",
}


class PackageError(RuntimeError):
    """A package plan or APT/dpkg command failed."""

    def __init__(self, message: str, *, step: str = "", argv: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.message = message
        self.step = step
        self.argv = tuple(argv)


@dataclass(frozen=True)
class CommandResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: str = ""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


CommandRunner = Callable[[list[str], Mapping[str, str] | None, float], CommandResult]


@dataclass(frozen=True)
class DeclaredPackages:
    runtime: tuple[str, ...] = ()
    backports: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    backports_suite: str = "trixie-backports"

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.runtime, *self.backports)))

    def to_dict(self) -> dict[str, object]:
        return {
            "runtime": list(self.runtime),
            "backports": list(self.backports),
            "optional": list(self.optional),
            "backports_suite": self.backports_suite,
        }


def load_declared(repo_root: Path) -> DeclaredPackages:
    path = Path(repo_root) / "bootstrap" / "upstream.toml"
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError as exc:
        raise PackageError(f"target manifest missing: {path}") from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise PackageError(f"cannot read target manifest {path}: {exc}") from exc
    apt = data.get("apt")
    if not isinstance(apt, dict):
        raise PackageError(f"target manifest {path} has no [apt] table")
    runtime = apt.get("runtime", [])
    optional_table = apt.get("optional", {})
    optional = optional_table.get("packages", []) if isinstance(optional_table, dict) else []
    backports_table = apt.get("backports", {})
    if isinstance(backports_table, dict):
        backports = backports_table.get("packages", [])
        suite = str(backports_table.get("suite", "trixie-backports") or "trixie-backports")
    else:
        backports, suite = [], "trixie-backports"
    for label, values in (
        ("runtime", runtime),
        ("optional.packages", optional),
        ("backports.packages", backports),
    ):
        if not isinstance(values, list) or not all(isinstance(item, str) and item for item in values):
            raise PackageError(f"[apt] {label} must be a list of non-empty package names")
    if not suite or any(ch.isspace() for ch in suite):
        raise PackageError("invalid backports suite name")
    return DeclaredPackages(
        runtime=tuple(dict.fromkeys(runtime)),
        backports=tuple(dict.fromkeys(backports)),
        optional=tuple(dict.fromkeys(optional)),
        backports_suite=suite,
    )


def parse_dpkg_query(output: str) -> dict[str, str]:
    """Return ``{package: status}`` from ``dpkg-query -W -f`` output."""

    installed: dict[str, str] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        if "\t" in line:
            name, status = line.split("\t", 1)
        elif " " in line:
            name, status = line.split(" ", 1)
        else:
            continue
        name = name.strip()
        if name:
            installed[name] = status.strip()
    return installed


@dataclass(frozen=True)
class PackagePlan:
    refresh: bool = True
    configure_first: bool = False
    install: tuple[str, ...] = ()
    backports_install: tuple[str, ...] = ()
    upgrade: bool = True
    backports_suite: str = "trixie-backports"
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "refresh": self.refresh,
            "configure_first": self.configure_first,
            "install": list(self.install),
            "backports_install": list(self.backports_install),
            "upgrade": self.upgrade,
            "backports_suite": self.backports_suite,
            "reasons": list(self.reasons),
        }


def build_plan(
    declared: DeclaredPackages,
    installed: Mapping[str, str],
    *,
    dpkg_audit_pending: bool = False,
    refresh: bool = True,
    upgrade: bool = True,
) -> PackagePlan:
    """Compute the package phase for the target revision.

    Only packages whose dpkg status is not ``install ok installed`` are added.
    Optional packages are ignored. No package is ever scheduled for removal.
    """

    backports = set(declared.backports)
    missing = [
        name
        for name in declared.required
        if "install ok installed" not in str(installed.get(name, ""))
    ]
    backports_missing = tuple(sorted(name for name in missing if name in backports))
    normal_missing = tuple(sorted(name for name in missing if name not in backports))
    reasons: list[str] = []
    if normal_missing:
        reasons.append(f"install declared packages: {', '.join(normal_missing)}")
    if backports_missing:
        reasons.append(
            f"install declared backports from {declared.backports_suite}: {', '.join(backports_missing)}"
        )
    if upgrade:
        reasons.append("refresh security/stable package upgrades without removals or downgrades")
    if dpkg_audit_pending:
        reasons.append("configure interrupted dpkg operations first")
    return PackagePlan(
        refresh=refresh,
        configure_first=dpkg_audit_pending,
        install=normal_missing,
        backports_install=backports_missing,
        upgrade=upgrade,
        backports_suite=declared.backports_suite,
        reasons=tuple(reasons),
    )


def install_options() -> list[str]:
    return [
        "install",
        "-y",
        "--no-install-recommends",
        *SAFETY_OPTIONS,
        *CONFFILE_OPTIONS,
    ]


def upgrade_options() -> list[str]:
    return ["upgrade", "-y", *SAFETY_OPTIONS, *CONFFILE_OPTIONS]


def package_commands(plan: PackagePlan) -> list[tuple[str, list[str]]]:
    """Return ordered ``(step, argv)`` commands. Never includes removal verbs."""

    commands: list[tuple[str, list[str]]] = []
    if plan.configure_first:
        commands.append(("configure", ["dpkg", "--configure", "-a"]))
    if plan.refresh:
        commands.append(("refresh", ["apt-get", "update"]))
    if plan.install:
        commands.append(
            ("install", ["apt-get", *install_options(), *plan.install])
        )
    if plan.backports_install:
        commands.append(
            (
                "install-backports",
                [
                    "apt-get",
                    *install_options(),
                    "-t",
                    plan.backports_suite,
                    *plan.backports_install,
                ],
            )
        )
    if plan.upgrade:
        commands.append(("upgrade", ["apt-get", *upgrade_options()]))
    return commands


def _stream_command(
    argv: Sequence[str],
    env: Mapping[str, str] | None,
    timeout: float,
    on_line: Callable[[str], None],
) -> CommandResult:
    """Run a package command with live line streaming.

    The full output is still returned for journals and diagnostics, while the
    update UI receives readable lines as APT/dpkg emits them (including bare
    carriage-return progress updates split into lines).
    """

    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        process = subprocess.Popen(
            list(argv),
            env=merged,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            bufsize=0,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        return CommandResult(argv=tuple(argv), returncode=127, stderr=str(exc))

    stdout_chunks: list[bytes] = []
    stderr_chunks: list[bytes] = []

    def forward(raw: str) -> None:
        for piece in re.split(r"[\r\n]+", raw):
            clean = piece.strip()
            if clean:
                try:
                    on_line(clean)
                except Exception:  # pragma: no cover - UI callback must not kill apt
                    pass

    def pump(stream: Any, sink: list[bytes]) -> None:
        buffer = ""
        try:
            fd = stream.fileno()
            while True:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                sink.append(chunk)
                buffer += chunk.decode("utf-8", errors="replace")
                parts = re.split(r"[\r\n]+", buffer)
                buffer = parts.pop()
                for piece in parts:
                    clean = piece.strip()
                    if clean:
                        try:
                            on_line(clean[:400])
                        except Exception:  # pragma: no cover
                            pass
            if buffer.strip():
                try:
                    on_line(buffer.strip()[:400])
                except Exception:  # pragma: no cover
                    pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    out_thread = threading.Thread(
        target=pump, args=(process.stdout, stdout_chunks), daemon=True
    )
    err_thread = threading.Thread(
        target=pump, args=(process.stderr, stderr_chunks), daemon=True
    )
    out_thread.start()
    err_thread.start()
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            process.kill()
        process.wait()
        returncode = 124
        stderr_chunks.append(b"command timed out\n")
    out_thread.join(timeout=2.0)
    err_thread.join(timeout=2.0)
    return CommandResult(
        argv=tuple(argv),
        returncode=returncode,
        stdout=b"".join(stdout_chunks).decode("utf-8", errors="replace"),
        stderr=b"".join(stderr_chunks).decode("utf-8", errors="replace"),
    )


def _default_runner(
    argv: list[str], env: Mapping[str, str] | None, timeout: float
) -> CommandResult:
    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        completed = subprocess.run(
            argv,
            env=merged,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            argv=tuple(argv),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
    except FileNotFoundError as exc:
        return CommandResult(argv=tuple(argv), returncode=127, stderr=str(exc))
    except subprocess.TimeoutExpired:
        return CommandResult(argv=tuple(argv), returncode=124, stderr="command timed out")


def query_installed(
    run: CommandRunner | None = None,
) -> dict[str, str]:
    runner = run or _default_runner
    result = runner(
        ["dpkg-query", "-W", "-f=${Package}\t${Status}\n"],
        None,
        60.0,
    )
    if not result.ok:
        raise PackageError(
            f"cannot query installed packages: {result.stderr.strip() or f'exit {result.returncode}'}",
            step="query",
            argv=result.argv,
        )
    return parse_dpkg_query(result.stdout)


def query_installed_versions(
    run: CommandRunner | None = None,
) -> dict[str, str]:
    """Return installed package versions for accurate update summaries."""

    runner = run or _default_runner
    result = runner(
        ["dpkg-query", "-W", "-f=${Package}\t${Version}\t${Status}\n"],
        None,
        60.0,
    )
    if not result.ok:
        raise PackageError(
            "cannot query installed package versions: "
            + (result.stderr.strip() or f"exit {result.returncode}"),
            step="query-versions",
            argv=result.argv,
        )
    installed: dict[str, str] = {}
    for line in result.stdout.splitlines():
        fields = line.split("\t", 2)
        if len(fields) != 3:
            continue
        name, version, status = (item.strip() for item in fields)
        if name and version and "install ok installed" in status:
            installed[name] = version
    return installed


def dpkg_audit_pending(run: CommandRunner | None = None) -> bool:
    runner = run or _default_runner
    result = runner(["dpkg", "--audit"], None, 60.0)
    if not result.ok:
        raise PackageError(
            f"dpkg --audit failed: {result.stderr.strip() or f'exit {result.returncode}'}",
            step="audit",
            argv=result.argv,
        )
    return bool(result.stdout.strip())


def apply_package_plan(
    plan: PackagePlan,
    *,
    run: CommandRunner | None = None,
    on_progress: Callable[[str], None] | None = None,
    stream: bool = False,
) -> list[dict[str, object]]:
    runner = run or _default_runner
    progress = on_progress or (lambda _message: None)
    records: list[dict[str, object]] = []
    for step, argv in package_commands(plan):
        progress(f"Package phase: {step}")
        if stream and on_progress is not None:
            result = _stream_command(
                argv,
                NONINTERACTIVE_ENV,
                3600.0,
                lambda line, step=step: progress(f"{step}: {line}"),
            )
        else:
            result = runner(argv, NONINTERACTIVE_ENV, 3600.0)
        records.append(
            {
                "step": step,
                "argv": list(argv),
                "returncode": result.returncode,
                "stdout": result.stdout[-2000:],
                "stderr": result.stderr[-2000:],
            }
        )
        if not result.ok:
            detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
            message = detail[-1] if detail else f"exit {result.returncode}"
            raise PackageError(f"{step} failed: {message[:400]}", step=step, argv=argv)
    return records


def reconcile_interrupted(
    *,
    run: CommandRunner | None = None,
    on_progress: Callable[[str], None] | None = None,
) -> dict[str, object]:
    """Bring dpkg to a consistent state after an interrupted package phase.

    Installed package versions are left as-is (APT is not atomic); only
    interrupted configuration is completed and missing dependencies of
    installed packages are repaired without removing anything.
    """

    runner = run or _default_runner
    progress = on_progress or (lambda _message: None)
    steps: list[dict[str, object]] = []
    progress("Reconciling interrupted package operations (dpkg --configure -a)")
    for step, argv in (
        ("configure", ["dpkg", "--configure", "-a"]),
        (
            "repair",
            [
                "apt-get",
                "-f",
                "install",
                "-y",
                "--no-install-recommends",
                *SAFETY_OPTIONS,
                *CONFFILE_OPTIONS,
            ],
        ),
    ):
        result = runner(argv, NONINTERACTIVE_ENV, 1800.0)
        steps.append({"step": step, "argv": argv, "returncode": result.returncode})
        if not result.ok and step == "configure":
            # A failed configure is reported, then the repair command is still
            # given a chance to resolve unmet dependencies.
            progress("dpkg reported problems; attempting safe dependency repair")
    if dpkg_audit_pending(runner):
        raise PackageError(
            "dpkg remains inconsistent after reconciliation; manual inspection is required",
            step="reconcile",
        )
    return {"reconciled": True, "steps": steps}


__all__ = [
    "CommandResult",
    "CommandRunner",
    "DeclaredPackages",
    "NONINTERACTIVE_ENV",
    "PackageError",
    "PackagePlan",
    "apply_package_plan",
    "build_plan",
    "dpkg_audit_pending",
    "load_declared",
    "package_commands",
    "parse_dpkg_query",
    "query_installed_versions",
    "query_installed",
    "reconcile_interrupted",
]
