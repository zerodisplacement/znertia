"""Authorization client for the privileged update helper.

The user-facing engine never performs root operations directly. It invokes the
fixed-verb root helper through Polkit (``pkexec``) or a terminal ``sudo``
fallback and exchanges one JSON object per invocation. The helper independently
fetches and verifies the target revision; this client only carries verb names
and verified identifiers (channel, revision, transaction id, snapshot name).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping

HELPER_PATH = Path("/usr/libexec/znertia-update-helper")
PROGRESS_PREFIX = "PROGRESS|"

Executor = Callable[..., tuple[int, str, str]]


class PrivilegedError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "privileged",
        recovery: str = "",
        conflicts: list[dict[str, Any]] | None = None,
        transaction_id: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.recovery = recovery or "Run recover or check the update again."
        self.conflicts = list(conflicts or [])
        self.transaction_id = transaction_id


def _default_executor(
    argv: list[str], timeout: float, *, interactive: bool = False
) -> tuple[int, str, str]:
    try:
        # Interactive authorization (sudo -v) must talk to the user's
        # controlling terminal directly: capturing its output hides the
        # password prompt and leaves the updater looking frozen. Normal helper
        # invocations stay captured so stdout remains a clean JSON document.
        if interactive:
            completed = subprocess.run(
                argv,
                timeout=timeout,
                check=False,
                env={
                    **os.environ,
                    "LC_ALL": "C",
                    "LANG": "C",
                    "DEBIAN_FRONTEND": "noninteractive",
                },
            )
            return completed.returncode, "", ""
        completed = subprocess.run(
            argv,
            text=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
            env={
                **os.environ,
                "LC_ALL": "C",
                "LANG": "C",
                "DEBIAN_FRONTEND": "noninteractive",
            },
        )
        return completed.returncode, completed.stdout, completed.stderr
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired:
        return 124, "", f"command timed out after {timeout:.0f}s"


def helper_available(helper_path: Path = HELPER_PATH) -> bool:
    path = Path(helper_path)
    return path.is_file() and os.access(path, os.X_OK)


class HelperClient:
    """JSON-over-stdout client with pkexec first and sudo fallback."""

    def __init__(
        self,
        *,
        helper_path: Path = HELPER_PATH,
        executor: Executor | None = None,
        pkexec: str | None = None,
        sudo: str | None = None,
        timeout: float = 3600.0,
    ) -> None:
        self.helper_path = Path(helper_path)
        self.executor = executor or _default_executor
        self.pkexec = pkexec if pkexec is not None else shutil.which("pkexec")
        self.sudo = sudo if sudo is not None else shutil.which("sudo")
        self.timeout = timeout
        # Optional (before, after) callbacks let a full-screen terminal UI
        # temporarily leave curses mode around an interactive terminal prompt.
        self.interactive_hooks: tuple[
            Callable[[], None], Callable[[], None]
        ] | None = None

    def _parse_progress(self, stderr: str, on_progress: Callable[[str], None] | None) -> None:
        if on_progress is None:
            return
        for line in stderr.splitlines():
            if line.startswith(PROGRESS_PREFIX):
                message = line[len(PROGRESS_PREFIX) :].strip()
                if message:
                    on_progress(message[:240])

    def _invoke(
        self,
        argv: list[str],
        *,
        on_progress: Callable[[str], None] | None = None,
        interactive: bool = False,
        timeout: float | None = None,
    ) -> tuple[int, str, str]:
        try:
            result = self.executor(
                argv, float(timeout or self.timeout), interactive=interactive
            )
        except TypeError:
            # Test doubles may accept only (argv, timeout).
            result = self.executor(argv, float(timeout or self.timeout))
        if not isinstance(result, tuple) or len(result) != 3:
            raise PrivilegedError("privileged command returned malformed result")
        rc, stdout, stderr = result
        self._parse_progress(str(stderr), on_progress)
        return int(rc), str(stdout), str(stderr)

    def _authorized_invoke(
        self,
        args: list[str],
        *,
        on_progress: Callable[[str], None] | None = None,
        timeout: float | None = None,
    ) -> tuple[int, str, str]:
        helper = str(self.helper_path)
        if os.geteuid() == 0:
            return self._invoke(
                [helper, *args],
                on_progress=on_progress,
                timeout=timeout,
            )
        attempts: list[tuple[list[str], bool]] = []
        pkexec_failed_no_agent = False
        if self.pkexec:
            attempts.append(([self.pkexec, helper, *args], False))
        if self.sudo:
            attempts.append(([self.sudo, "-n", helper, *args], False))
        if not attempts:
            raise PrivilegedError(
                "no authorization method available (pkexec or sudo is required)",
                code="authorization",
                recovery="Install pkexec (Polkit) or sudo and retry.",
            )

        last: tuple[int, str, str] = (127, "", "no authorization attempt ran")
        for index, (argv, interactive) in enumerate(attempts):
            rc, stdout, stderr = self._invoke(
                argv,
                on_progress=on_progress,
                interactive=interactive,
                timeout=timeout,
            )
            last = (rc, stdout, stderr)
            if rc == 0:
                return last
            # If the helper produced a structured JSON error, it was authorized
            # and the operation itself failed: never retry with sudo.
            if self._looks_like_helper_json(stdout):
                return last
            combined = (stderr or "").lower()
            if argv[0] == self.pkexec:
                pkexec_failed_no_agent = rc in (126, 127) or any(
                    marker in combined
                    for marker in (
                        "no authentication agent",
                        "not authorized",
                        "dismissed",
                        "polkit",
                    )
                )
                if not pkexec_failed_no_agent:
                    return last
                continue
            if argv[0] == self.sudo and "-n" in argv:
                if any(
                    marker in combined
                    for marker in ("password is required", "a terminal is required")
                ):
                    # Terminal sudo fallback: refresh the credential from the
                    # controlling terminal (prompt visible, password hidden),
                    # then capture only the helper's stdout JSON. A full-screen
                    # UI can provide hooks to suspend its curses display while
                    # the prompt is active.
                    hooks = self.interactive_hooks
                    if hooks is not None:
                        hooks[0]()
                    try:
                        auth = self._invoke(
                            [self.sudo, "-v"],
                            interactive=True,
                            timeout=300.0,
                        )
                    finally:
                        if hooks is not None:
                            hooks[1]()
                    if auth[0] != 0:
                        return auth
                    return self._invoke(
                        [self.sudo, "-n", helper, *args],
                        on_progress=on_progress,
                        timeout=timeout,
                    )
                return last
        if pkexec_failed_no_agent and self.sudo is None:
            raise PrivilegedError(
                "Polkit authorization is unavailable (no authentication agent) and sudo is not installed",
                code="authorization",
                recovery="Run the update from a graphical session with a Polkit agent, or install sudo.",
            )
        return last

    @staticmethod
    def _looks_like_helper_json(stdout: str) -> bool:
        text = stdout.strip()
        if not text:
            return False
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return False
        return isinstance(data, dict)

    def _call(
        self,
        verb: str,
        args: list[str] | None = None,
        *,
        on_progress: Callable[[str], None] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        argv = [verb, *(args or [])]
        rc, stdout, stderr = self._authorized_invoke(
            argv, on_progress=on_progress, timeout=timeout
        )
        text = stdout.strip()
        payload: dict[str, Any] | None = None
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    payload = parsed
            except json.JSONDecodeError:
                # Helper output must be exactly one JSON document; be strict
                # so progress or shell chatter never gets mistaken for data.
                payload = None
        if payload is None:
            detail = (stderr.strip().splitlines() or [f"exit {rc}"])[-1]
            raise PrivilegedError(
                f"update helper {verb} failed: {detail[:400]}",
                code="authorization" if rc in (126, 127) else "helper",
                recovery=(
                    "Authorization was cancelled or unavailable; nothing was changed."
                    if rc in (126, 127)
                    else "The privileged helper did not return a valid result; run recover before retrying."
                ),
            )
        if payload.get("ok") is False or rc != 0:
            raise PrivilegedError(
                str(payload.get("error", "") or f"update helper {verb} failed"),
                code=str(payload.get("code", "helper") or "helper"),
                recovery=str(payload.get("recovery", "") or ""),
                conflicts=payload.get("conflicts") if isinstance(payload.get("conflicts"), list) else [],
                transaction_id=str(payload.get("transaction_id", "") or ""),
            )
        return payload

    # -- fixed verbs -------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return self._call("status", timeout=60.0)

    def recover(self, *, on_progress: Callable[[str], None] | None = None) -> dict[str, Any]:
        return self._call("recover", on_progress=on_progress, timeout=900.0)

    def snapshot(
        self,
        *,
        channel: str,
        revision: str = "",
        on_progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        args = ["--channel", channel]
        if revision:
            args.extend(["--revision", revision])
        return self._call("snapshot", args, on_progress=on_progress, timeout=900.0)

    def _transaction_call(
        self,
        verb: str,
        *,
        transaction_id: str,
        channel: str,
        revision: str,
        on_progress: Callable[[str], None] | None = None,
        timeout: float = 3600.0,
    ) -> dict[str, Any]:
        return self._call(
            verb,
            [
                "--transaction",
                transaction_id,
                "--channel",
                channel,
                "--revision",
                revision,
            ],
            on_progress=on_progress,
            timeout=timeout,
        )

    def packages(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("packages", **kwargs)

    def system(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("system", **kwargs)

    def begin_phase(
        self,
        *,
        transaction_id: str,
        channel: str,
        revision: str,
        phase: str,
        on_progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if phase not in {"runtime", "user"}:
            raise PrivilegedError(f"invalid user-side phase {phase!r}", code="validation")
        return self._call(
            "begin-phase",
            [
                "--transaction",
                transaction_id,
                "--channel",
                channel,
                "--revision",
                revision,
                "--phase",
                phase,
            ],
            on_progress=on_progress,
            timeout=300.0,
        )

    def complete_phase(
        self,
        *,
        transaction_id: str,
        channel: str,
        revision: str,
        phase: str,
        on_progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if phase not in {"runtime", "user"}:
            raise PrivilegedError(f"invalid user-side phase {phase!r}", code="validation")
        return self._call(
            "complete-phase",
            [
                "--transaction",
                transaction_id,
                "--channel",
                channel,
                "--revision",
                revision,
                "--phase",
                phase,
            ],
            on_progress=on_progress,
            timeout=300.0,
        )

    def migrate(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("migrate", **kwargs)

    def validate(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("validate", **kwargs)

    def services(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("services", **kwargs)

    def finalize(self, **kwargs: Any) -> dict[str, Any]:
        return self._transaction_call("finalize", **kwargs)

    def rollback(
        self, *, snapshot: str, on_progress: Callable[[str], None] | None = None
    ) -> dict[str, Any]:
        return self._call(
            "rollback",
            ["--snapshot", snapshot],
            on_progress=on_progress,
            timeout=900.0,
        )

    def verify_boot(self) -> dict[str, Any]:
        return self._call("verify-boot", timeout=300.0)


__all__ = [
    "HELPER_PATH",
    "HelperClient",
    "PrivilegedError",
    "helper_available",
]
