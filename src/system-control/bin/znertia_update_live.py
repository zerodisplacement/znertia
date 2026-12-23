"""Terminal-native live renderer for ZNERTIA updates.

The update itself is a phased, verified transaction. This module only renders
it: prompts for confirmation after a reconnaissance check, streams live helper
and package output line by line, tracks the active phase, and writes a plain
log that can be inspected afterwards.

All colours come from the active theme-system ``colors.toml`` via the shared
``znertia_update_theme`` palette binding. Nothing here hardcodes a palette.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import socket
import sys
import textwrap
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO

PROGRAM = "ZNERTIA // UPDATE"
PHASES: tuple[tuple[str, str, str], ...] = (
    ("verify", "VERIFY", "remote revision + signature policy"),
    ("snapshot", "SNAPSHOT", "pre-update restore point"),
    ("packages", "PACKAGES", "Debian package updates"),
    ("system", "SYSTEM", "root helper + system files"),
    ("runtime", "RUNTIME", "verified user runtimes"),
    ("user", "USERSPACE", "desktop config + preserved edits"),
    ("migrations", "MIGRATIONS", "idempotent state migrations"),
    ("validation", "VALIDATION", "system + desktop checks"),
    ("services", "SERVICES", "affected unit restarts"),
    ("finalize", "FINALIZE", "final journal + installed revision"),
)
PHASE_LABELS = {key: label for key, label, _desc in PHASES}
PHASE_ORDER = {key: index for index, (key, _label, _desc) in enumerate(PHASES, start=1)}


def _short(revision: str | None, length: int = 12) -> str:
    value = (revision or "").strip()
    return value[:length] if value else "unknown"


def _hostname() -> str:
    try:
        name = socket.gethostname()
    except OSError:
        name = "localhost"
    return name.split(".", 1)[0] or "localhost"


def _default_log_path() -> Path:
    home = Path(os.environ.get("HOME", str(Path.home())))
    state = Path(
        os.environ.get("XDG_STATE_HOME", str(home / ".local" / "state"))
    )
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return state / "znertia" / "logs" / f"update-{stamp}.log"


def phase_for_message(message: str) -> str:
    """Best-effort mapping of engine/helper progress text to a phase key."""

    value = message.strip().lower()
    checks: tuple[tuple[tuple[str, ...], str], ...] = (
        (("checking github", "checking remote", "fetching verified", "comparing managed",
          "building incremental deployment", "verifying target", "reading installed"),
         "verify"),
        (("requesting authorization", "pre-update snapshot", "snapshot ready",
          "btrfs snapshot", "snapshot:"), "snapshot"),
        (("debian packages", "package phase", "packages:", "packages "), "packages"),
        (("system layer", "system files:", "applying system"), "system"),
        (("runtime artifact", "runtime", "user runtime"), "runtime"),
        (("changed item", "user files:", "applying 0", "applying "), "user"),
        (("migration",), "migrations"),
        (("validating", "validation:"), "validation"),
        (("restarting affected", "services:", "restarting "), "services"),
        (("update complete", "everything is up to date", "finalize"), "finalize"),
    )
    for needles, phase in checks:
        if any(needle in value for needle in needles):
            return phase
    return ""


@dataclass
class LiveConsole:
    """Themed, logged terminal renderer. No update policy lives here."""

    stream: TextIO | None = None
    input_stream: TextIO | None = None
    theme: Any = None
    use_color: bool | None = None
    log_path: Path | None = None
    _log: TextIO | None = field(init=False, default=None)
    roles: dict[str, str] = field(init=False, default_factory=dict)
    current_phase: str = field(init=False, default="")
    completed_phases: list[str] = field(init=False, default_factory=list)
    failed_phase: str = field(init=False, default="")
    started_at: float = field(init=False, default_factory=time.monotonic)
    width: int = field(init=False, default=78)
    _in_frame: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        self.stream = self.stream or sys.stdout
        self.input_stream = self.input_stream or sys.stdin
        try:
            columns = shutil.get_terminal_size((88, 30)).columns
        except OSError:
            columns = 88
        self.width = max(64, min(88, columns - 4))
        if self.theme is not None:
            getter = getattr(self.theme, "role_hexes", None)
            if callable(getter):
                try:
                    self.roles = {
                        str(role): str(value)
                        for role, value in getter().items()
                        if isinstance(value, str) and value.startswith("#")
                    }
                except Exception:  # noqa: BLE001 - decorative only
                    self.roles = {}
        if self.use_color is None:
            self.use_color = bool(
                getattr(self.stream, "isatty", lambda: False)()
                and self.roles
                and not os.environ.get("NO_COLOR")
                and os.environ.get("TERM", "") not in {"dumb", ""}
            )
        if self.log_path is None:
            self.log_path = _default_log_path()
        if self.log_path is not None:
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                os.chmod(self.log_path.parent, 0o700)
                fd = os.open(self.log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                self._log = os.fdopen(fd, "a", encoding="utf-8")
            except OSError:
                self._log = None

    # -- low-level styled output ------------------------------------------

    def _ansi(self, role: str, *, bold: bool = False) -> str:
        if not self.use_color:
            return ""
        value = self.roles.get(role)
        if not value:
            return ""
        text = value.lstrip("#")
        if len(text) != 6:
            return ""
        try:
            red, green, blue = (int(text[index:index + 2], 16) for index in (0, 2, 4))
        except ValueError:
            return ""
        code = f"\x1b[38;2;{red};{green};{blue}m"
        if bold:
            code += "\x1b[1m"
        return code

    def _write(self, text: str, *, role: str = "soft", bold: bool = False) -> None:
        assert self.stream is not None
        code = self._ansi(role, bold=bold)
        reset = "\x1b[0m" if code else ""
        print(f"{code}{text}{reset}" if code else text, file=self.stream, flush=True)

    def plain(self, text: str = "", *, role: str = "soft", bold: bool = False,
              log: bool = True) -> None:
        assert self.stream is not None
        self._write(text, role=role, bold=bold)
        if log and self._log is not None:
            stamp = dt.datetime.now().astimezone().strftime("%H:%M:%S")
            try:
                self._log.write(f"[{stamp}] {text}\n")
                self._log.flush()
            except OSError:
                pass

    def close(self) -> None:
        if self._log is not None:
            try:
                self._log.close()
            finally:
                self._log = None

    def log_location(self) -> str:
        return str(self.log_path) if self._log is not None and self.log_path else "(log unavailable)"

    # -- presentation blocks ----------------------------------------------

    def _frame_row(self, text: str, *, role: str = "soft", bold: bool = False) -> None:
        content = self._clip(text, self.width - 2).ljust(self.width - 2)
        self.plain(f"  │ {content} │", role=role, bold=bold)

    def _frame_top(self, title: str, *, double: bool = False) -> None:
        left, horiz, right = ("╔", "═", "╗") if double else ("┌", "─", "┐")
        label = f"{horiz} {title} "
        fill = horiz * max(0, self.width - len(label))
        self.plain(f"  {left}{label}{fill}{right}", role="border")
        self._in_frame = True

    def _frame_bottom(self, *, double: bool = False) -> None:
        left, horiz, right = ("╚", "═", "╝") if double else ("└", "─", "┘")
        self.plain(f"  {left}{horiz * self.width}{right}", role="border")
        self._in_frame = False

    def _clip(self, text: str, width: int) -> str:
        if width <= 0:
            return ""
        value = str(text)
        if len(value) <= width:
            return value
        if width == 1:
            return "…"
        return value[: width - 1] + "…"

    def _pair_row(self, left: str, right: str, *, role: str = "soft") -> None:
        inner = self.width
        gap = max(1, inner - len(left) - len(right) - 2)
        text = f" {left}{' ' * gap}{right} "
        content = self._clip(text, inner).ljust(inner)
        self.plain(f"  ║{content}║", role=role)

    def banner(self, *, channel: str, installed: str) -> None:
        channel_label = (channel or "main").upper()
        self.plain("")
        self._frame_top("ZNERTIA // SYSTEM UPDATE", double=True)
        self._pair_row(
            "LIVE LINK ▸ 0101 1100 1011 0010 1110 0101 0110 1100",
            f"CHANNEL {channel_label}",
            role="info",
        )
        self._pair_row(
            f"NODE {_hostname().upper()}  ·  LOCAL {_short(installed)}",
            "STATUS ONLINE",
            role="soft",
        )
        self._frame_bottom(double=True)
        self.plain(f"  ├─ TRANSCRIPT  {self.log_location()}", role="subtle")
        self.plain("")

    def section(self, title: str) -> None:
        label = f" {title} "
        self.plain(
            f"  ━━{label}" + "━" * max(4, self.width - len(label) - 2),
            role="accent",
            bold=True,
        )

    def kv(self, key: str, value: str, *, role: str = "soft", bold: bool = False) -> None:
        line = f"{key:<12} {value}"
        if self._in_frame:
            self._frame_row(line, role=role, bold=bold)
        else:
            self.plain(f"  │ {line}", role=role, bold=bold)

    def note(self, message: str) -> None:
        for line in textwrap.wrap(f"▸ {message}", width=max(12, self.width - 4)) or [""]:
            self.plain(f"  {line}", role="muted")

    def progress(self, message: str) -> None:
        text = message.strip()
        if not text:
            return
        phase = phase_for_message(text)
        if phase:
            self.enter_phase(phase)
        role = "soft"
        lower = text.lower()
        if "failed" in lower or "mismatch" in lower or "conflict" in lower:
            role = "error"
        elif "warning" in lower or "skipped" in lower:
            role = "warn"
        elif text.startswith(("Packages:", "System layer:", "System files:", "User files:",
                              "Migrations:", "Validation:", "Services:", "Snapshot ready:")):
            role = "info"
        for line in textwrap.wrap(text, width=max(12, self.width - 8)) or [text]:
            self.plain(f"       │ {line}", role=role)

    def enter_phase(self, phase: str) -> None:
        if phase == self.current_phase:
            return
        if self.current_phase:
            self._finish_current()
        self.current_phase = phase
        index = PHASE_ORDER.get(phase, 0)
        desc = next((d for key, _l, d in PHASES if key == phase), "")
        head = f"{index:02d}/{len(PHASES):02d}  {PHASE_LABELS.get(phase, phase.upper())}  ▸ {desc}"
        self.plain("")
        self.plain(
            f"  ━━ {head} " + "━" * max(0, self.width - len(head) - 4),
            role="accent",
            bold=True,
        )

    def _finish_current(self, failed: bool = False) -> None:
        if not self.current_phase:
            return
        label = PHASE_LABELS.get(self.current_phase, self.current_phase.upper())
        if failed:
            self.failed_phase = self.current_phase
            self.plain(f"  └─ ✖ {label} :: interrupted", role="error", bold=True)
        else:
            if self.current_phase not in self.completed_phases:
                self.completed_phases.append(self.current_phase)
            self.plain(f"  └─ ✔ {label} :: online", role="success")
        self.current_phase = ""

    def begin_apply(self) -> None:
        self.current_phase = ""
        self.completed_phases = []
        self.failed_phase = ""
        self.started_at = time.monotonic()
        self.plain("")
        self.section("LIVE UPDATE STREAM")
        self.enter_phase("verify")
        self.plain("       │ Target verified during reconnaissance; opening transaction", role="info")

    # -- check summary and confirmation -----------------------------------

    def show_check(self, check: Any) -> None:
        self.plain("")
        self._frame_top("RECONNAISSANCE")
        self.kv("STATUS", str(getattr(check, "status", "unknown")).upper(), role="accent", bold=True)
        self.kv("CHANNEL", str(getattr(check, "channel", "") or "main"), role="info")
        self.kv("LOCAL", _short(getattr(check, "installed_revision", "")))
        target = str(getattr(check, "available_revision", "") or "")
        if target:
            self.kv("REMOTE", _short(target), role="info")
        if getattr(check, "last_successful_update", ""):
            self.kv("LAST GOOD", str(check.last_successful_update), role="muted")
        status = str(getattr(check, "status", "") or "")
        if status == "update_available":
            files = list(getattr(check, "changed_files", []) or [])
            components = list(getattr(check, "changed_components", []) or [])
            self.kv("DESKTOP", f"{len(files)} file(s) · {len(components)} component(s)", role="soft")
            if components:
                self.kv("COMPONENTS", ", ".join(str(item) for item in components[:8]), role="soft")
            for item in files[:10]:
                self._frame_row(f"  · {item}", role="muted")
            if len(files) > 10:
                self._frame_row(f"  … and {len(files) - 10} more", role="muted")
            changelog = list(getattr(check, "changelog", []) or [])
            if changelog:
                self.kv("CHANGELOG", str(changelog[0])[:80], role="subtle")
        elif status == "up_to_date":
            self.kv("SOURCE", "matches remote — Debian packages will still be refreshed", role="soft")
        conflicts = list(getattr(check, "conflicts", []) or [])
        for conflict in conflicts[:8]:
            self._frame_row(f"! {conflict}", role="error")
        warnings = list(getattr(check, "warnings", []) or [])
        for warning in warnings[:6]:
            self._frame_row(f"! {warning}", role="warn")
        if getattr(check, "error", ""):
            self._frame_row(f"! {check.error}", role="error")
        if getattr(check, "recovery", ""):
            self._frame_row(f"› {check.recovery}", role="warn")
        self._frame_bottom()
        self.plain("")

    def ask(self, prompt: str, *, default: bool = True) -> bool:
        suffix = "[Y/n]" if default else "[y/N]"
        assert self.stream is not None and self.input_stream is not None
        code = self._ansi("accent", bold=True)
        reset = "\x1b[0m" if code else ""
        prompt_text = f"  ▶ {prompt} {suffix} › "
        self.stream.write(f"{code}{prompt_text}{reset}")
        self.stream.flush()
        try:
            answer = self.input_stream.readline()
        except OSError:
            answer = ""
        if not getattr(self.stream, "isatty", lambda: False)():
            self.stream.write("\n")
            self.stream.flush()
        answer = answer.strip().lower()
        if self._log is not None:
            try:
                self._log.write(f"[prompt] {prompt} {suffix} -> {answer or 'default'}\n")
            except OSError:
                pass
        if not answer:
            return default
        return answer in {"y", "yes"}

    def wait_enter(self) -> None:
        if not getattr(self.stream, "isatty", lambda: False)():
            return
        assert self.stream is not None and self.input_stream is not None
        code = self._ansi("accent", bold=True)
        reset = "\x1b[0m" if code else ""
        self.plain("")
        self.stream.write(f"{code}  ▶ PRESS ENTER TO CLOSE › {reset}")
        self.stream.flush()
        try:
            self.input_stream.readline()
        except OSError:
            pass
        self.stream.write("\n")
        self.stream.flush()

    def fail(self, message: str, recovery: str = "") -> None:
        self._finish_current(failed=True)
        self.plain("")
        self._frame_top("SYSTEM FAULT")
        for line in textwrap.wrap(message or "update failed", width=max(12, self.width - 6)) or [""]:
            self._frame_row(f"! {line}", role="error", bold=True)
        if recovery:
            for line in textwrap.wrap(recovery, width=max(12, self.width - 6)) or [""]:
                self._frame_row(f"› {line}", role="warn")
        self._frame_row(f"› Transcript: {self.log_location()}", role="subtle")
        self._frame_bottom()
        self.plain("")

    def finish(self, result: Any) -> None:
        self._finish_current()
        elapsed = max(0.0, time.monotonic() - self.started_at)
        self.plain("")
        self._frame_top("TRANSACTION SUMMARY")
        status = str(getattr(result, "status", "") or "unknown").upper()
        ok = bool(getattr(result, "ok", False))
        self.kv("STATUS", status, role="success" if ok else "warn", bold=True)
        prev = _short(getattr(result, "previous_revision", ""))
        installed = _short(getattr(result, "installed_revision", ""))
        self.kv("REVISION", f"{prev}  →  {installed}", role="info")
        packages = int(getattr(result, "packages_updated", 0) or 0)
        self.kv("PACKAGES", f"{packages} changed", role="soft")
        changes = getattr(result, "package_changes", {}) or {}
        if isinstance(changes, Mapping):
            names = [str(item) for item in (changes.get("packages") or [])]
            for chunk_start in range(0, min(len(names), 16), 6):
                self._frame_row(
                    "             · " + ", ".join(names[chunk_start:chunk_start + 6]),
                    role="muted",
                )
            if len(names) > 16:
                self._frame_row(f"             … and {len(names) - 16} more package(s)", role="muted")
        changed = list(getattr(result, "changed", []) or [])
        self.kv("FILES", f"{len(changed)} changed", role="soft")
        components = list(getattr(result, "changed_components", []) or [])
        if components:
            self.kv("COMPONENTS", ", ".join(str(item) for item in components[:8]), role="soft")
        validation = list(getattr(result, "validation", []) or [])
        if validation:
            self.kv("VALIDATION", f"{len(validation)} check(s) passed", role="success")
        snapshot = str(getattr(result, "snapshot_name", "") or "")
        if snapshot:
            self.kv("SNAPSHOT", snapshot, role="info")
        if self.completed_phases:
            rail = " ".join(
                f"[✔]{PHASE_LABELS.get(phase, phase.upper())}"
                for phase in self.completed_phases
            )
            self.kv("RAIL", rail, role="subtle")
        self.kv("ELAPSED", f"{elapsed:.1f}s", role="muted")
        self.kv("TRANSCRIPT", self.log_location(), role="subtle")
        self._frame_bottom()
        message = str(getattr(result, "message", "") or "")
        if message:
            self.plain("")
            for line in textwrap.wrap(message, width=max(12, self.width - 4)) or [""]:
                self.plain(f"  » {line}", role="accent")
        self.plain("")


def _phase_ok(status: str) -> bool:
    return status in {"up_to_date", "updated", "rolled_back"}


def run_live(
    engine: Any,
    *,
    stream: TextIO | None = None,
    input_stream: TextIO | None = None,
    theme: Any = None,
    log_path: Path | None = None,
    use_color: bool | None = None,
    hold: bool | None = None,
) -> int:
    """Run a checked, confirmed, fully-streamed update in the terminal."""

    ui = LiveConsole(
        stream=stream,
        input_stream=input_stream,
        theme=theme,
        log_path=log_path,
        use_color=use_color,
    )
    try:
        try:
            installed = engine.installed_revision()
        except Exception:  # noqa: BLE001 - best-effort header
            installed = ""
        channel = str(getattr(engine, "remote_ref", "") or "main")
        ui.banner(channel=channel, installed=installed)
        ui.note("Scanning remote channel, verification policy, and local deployment plan…")
        try:
            check = engine.check(on_progress=ui.note)
        except Exception as exc:  # noqa: BLE001 - UpdateError or network failure
            ui.fail(str(getattr(exc, "message", "") or exc), str(getattr(exc, "recovery", "") or ""))
            return 1
        ui.show_check(check)
        status = str(getattr(check, "status", "") or "")
        if status not in {"update_available", "up_to_date"}:
            recovery = str(getattr(check, "recovery", "") or "")
            error = str(getattr(check, "error", "") or f"cannot update in state {status}")
            if status in {"remote_unavailable", "failed", "conflict", "rollback_pending"}:
                ui.fail(error, recovery)
            return 1
        if status == "update_available":
            prompt = (
                f"Deploy verified revision {_short(getattr(check, 'available_revision', ''))} "
                "and update Debian packages?"
            )
        else:
            prompt = "ZNERTIA is current; refresh Debian packages and re-validate anyway?"
        if not ui.ask(prompt, default=True):
            ui.plain("  » Cancelled. Nothing was changed.", role="warn")
            return 0
        ui.begin_apply()
        target = str(getattr(check, "available_revision", "") or "") or None
        try:
            result = engine.apply(
                confirmed=True,
                target_revision=target,
                on_progress=ui.progress,
            )
        except Exception as exc:  # noqa: BLE001 - keep terminal recovery concise
            ui.fail(str(getattr(exc, "message", "") or exc), str(getattr(exc, "recovery", "") or ""))
            return 1
        ui.finish(result)
        return 0 if _phase_ok(str(getattr(result, "status", ""))) else 1
    finally:
        should_hold = (
            bool(os.environ.get("ZNERTIA_UPDATE_HOLD"))
            if hold is None
            else hold
        )
        if should_hold and getattr(ui.stream, "isatty", lambda: False)():
            ui.wait_enter()
        ui.close()


__all__ = [
    "LiveConsole",
    "PHASES",
    "phase_for_message",
    "run_live",
]
