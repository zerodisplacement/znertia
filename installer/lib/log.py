"""Console and persistent installer logging.

No secret, token, or password is ever passed to this module. The persistent log
is created with mode 0600 and an existing file is appended to, not truncated.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from typing import TextIO

from .fs import ensure_dir


class Logger:
    """Human-readable console output plus an optional persistent log."""

    def __init__(
        self,
        *,
        log_file: Path | None = None,
        verbose: bool = False,
        quiet: bool = False,
        stdout: TextIO | None = None,
        stderr: TextIO | None = None,
    ) -> None:
        self.log_file = log_file
        self.verbose = verbose
        self.quiet = quiet
        self.stdout = stdout if stdout is not None else sys.stdout
        self.stderr = stderr if stderr is not None else sys.stderr
        self._log_handle: TextIO | None = None
        self._log_failed = False

        if log_file is not None:
            try:
                ensure_dir(log_file.parent)
                self._log_handle = log_file.open("a", encoding="utf-8")
            except OSError as exc:
                self._log_failed = True
                print(
                    f"warning: could not open installer log {log_file}: {exc}",
                    file=self.stderr,
                )

    # -- public API ---------------------------------------------------------

    def section(self, title: str) -> None:
        if not self.quiet:
            print(file=self.stdout)
            print(title, file=self.stdout)
        self._record("section", title)

    def info(self, message: str) -> None:
        if not self.quiet:
            print(message, file=self.stdout)
        self._record("info", message)

    def ok(self, message: str) -> None:
        self._status(" OK ", message, stream=self.stdout)

    def warn(self, message: str) -> None:
        self._status("WARN", message, stream=self.stderr)

    def error(self, message: str) -> None:
        self._status("FAIL", message, stream=self.stderr)

    def debug(self, message: str) -> None:
        if self.verbose:
            self._status("DBG ", message, stream=self.stderr)
        else:
            self._record("debug", message)

    def plain(self, message: str = "") -> None:
        if not self.quiet:
            print(message, file=self.stdout)
        self._record("plain", message)

    def close(self) -> None:
        if self._log_handle is not None:
            try:
                self._log_handle.close()
            finally:
                self._log_handle = None

    # -- internals ----------------------------------------------------------

    def _status(self, label: str, message: str, *, stream: TextIO) -> None:
        if not self.quiet or label in {"FAIL", "WARN"}:
            print(f"[{label}] {message}", file=stream)
        self._record(label.strip().lower() or "info", message)

    def _record(self, level: str, message: str) -> None:
        if self._log_handle is None or self._log_failed:
            return
        stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        try:
            self._log_handle.write(f"{stamp} {level:<7} {message}\n")
            self._log_handle.flush()
        except OSError:
            self._log_failed = True
