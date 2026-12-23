"""Verified repository acquisition for the privileged update helper.

The helper never reads payloads from a user-writable checkout. It resolves the
channel head, fetches the exact revision into a root-owned staging directory
under ``/var/lib/znertia/staging/<revision>``, verifies the origin URL and
exact commit SHA, and for the stable ``main`` channel requires a valid signed
release tag verified against the pinned public key.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Mapping, Sequence

from .signing import (
    DEFAULT_KEY_PATH,
    SignatureError,
    ToolResult,
    ToolRunner,
    verify_channel_revision,
)

REPO_URL = "https://github.com/zerodisplacement/znertia.git"
CHANNELS = ("main", "develop")
DEFAULT_CHANNEL = "main"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")


class FetchError(RuntimeError):
    def __init__(self, message: str, *, recovery: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.recovery = recovery or "Check network access and the selected channel, then retry."


def _default_tool_runner(
    argv: Sequence[str], env: Mapping[str, str] | None, timeout: float
) -> ToolResult:
    merged = dict(os.environ)
    merged.update({"LC_ALL": "C", "LANG": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat"})
    if env:
        merged.update(env)
    try:
        completed = subprocess.run(
            list(argv),
            env=merged,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return ToolResult(
            argv=tuple(argv),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr.decode("utf-8", errors="replace"),
        )
    except FileNotFoundError as exc:
        return ToolResult(argv=tuple(argv), returncode=127, stderr=str(exc))
    except subprocess.TimeoutExpired:
        return ToolResult(argv=tuple(argv), returncode=124, stderr="command timed out")


def _text(result: ToolResult) -> str:
    return result.stdout.decode("utf-8", errors="replace")


def _first_line(text: str, fallback: str) -> str:
    for line in text.splitlines():
        value = line.strip()
        if value:
            return value[:500]
    return fallback


def normalize_channel(ref: str) -> str:
    value = (ref or "").strip().lower()
    if value not in CHANNELS:
        raise FetchError(
            f"unsupported update channel {ref!r}; expected one of {', '.join(CHANNELS)}"
        )
    if not _REF_RE.fullmatch(value) or value.startswith("-") or ".." in value:
        raise FetchError("invalid update channel")
    return value


def normalize_revision(value: str) -> str:
    revision = (value or "").strip().lower()
    if not _SHA_RE.fullmatch(revision):
        raise FetchError(f"invalid revision {value!r}; expected a full 40-character commit SHA")
    return revision


def repo_url_allowed(repo_url: str, *, allow_local_remote: bool = False) -> bool:
    if allow_local_remote:
        return True
    return repo_url in {REPO_URL, REPO_URL.removesuffix(".git")}


def git(
    args: Sequence[str],
    *,
    cwd: Path | None = None,
    timeout: float = 30.0,
    run: ToolRunner | None = None,
) -> ToolResult:
    runner = run or _default_tool_runner
    argv = ["git", *(["-C", str(cwd)] if cwd is not None else []), *args]
    return runner(argv, None, timeout)


def remote_branch_revision(
    repo_url: str, ref: str, *, timeout: float = 45.0, run: ToolRunner | None = None
) -> str:
    channel = normalize_channel(ref)
    query = f"refs/heads/{channel}"
    result = git(["ls-remote", repo_url, query], timeout=timeout, run=run)
    if not result.ok:
        detail = _first_line(result.stderr, _first_line(_text(result), f"exit {result.returncode}"))
        raise FetchError(f"remote unavailable: {detail}")
    lines = [line.strip() for line in _text(result).splitlines() if line.strip()]
    if not lines:
        raise FetchError(f"remote reference {query} was not found in {repo_url}")
    fields = lines[0].split()
    if len(fields) < 2:
        raise FetchError("malformed output from git ls-remote")
    revision, found_ref = fields[0].lower(), fields[1]
    if not _SHA_RE.fullmatch(revision):
        raise FetchError(f"invalid revision returned for remote reference {query}")
    if found_ref != query:
        raise FetchError(f"remote returned unexpected reference {found_ref!r}; expected {query!r}")
    return revision


def staging_ready(
    path: Path,
    repo_url: str,
    revision: str,
    *,
    run: ToolRunner | None = None,
) -> bool:
    """True when ``path`` is a verified checkout of ``repo_url`` at ``revision``."""

    if not path.is_dir() or path.is_symlink():
        return False
    head = git(["rev-parse", "HEAD"], cwd=path, timeout=10.0, run=run)
    if not head.ok or _text(head).strip().lower() != revision:
        return False
    origin = git(["remote", "get-url", "origin"], cwd=path, timeout=10.0, run=run)
    if not origin.ok or _text(origin).strip() != repo_url:
        return False
    status = git(
        ["status", "--porcelain", "--untracked-files=no"],
        cwd=path,
        timeout=15.0,
        run=run,
    )
    if not status.ok or _text(status).strip():
        return False
    return True


def fetch_verified_checkout(
    repo_url: str,
    ref: str,
    revision: str,
    destination: Path,
    *,
    channel: str | None = None,
    require_signature: bool | None = None,
    key_path: Path = DEFAULT_KEY_PATH,
    allow_local_remote: bool = False,
    run: ToolRunner | None = None,
) -> Path:
    """Fetch/verify exact revision into root-owned ``destination`` atomically."""

    channel_name = normalize_channel(channel or ref)
    target_revision = normalize_revision(revision)
    if not repo_url_allowed(repo_url, allow_local_remote=allow_local_remote):
        raise FetchError(
            f"untrusted remote repository {repo_url!r}; expected {REPO_URL!r}",
            recovery="ZNERTIA updates only fetch zerodisplacement/znertia.",
        )
    destination = Path(destination)
    if destination.is_symlink():
        raise FetchError(f"staging path must not be a symlink: {destination}")
    if destination.exists() and staging_ready(
        destination, repo_url, target_revision, run=run
    ):
        # Re-verify release policy even when reusing a staged revision.
        verify_channel_revision(
            destination,
            target_revision,
            channel=channel_name,
            key_path=key_path,
            require_signature=require_signature,
            run=run,
        )
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(destination.parent, 0o700)
    except OSError:
        pass
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{target_revision[:12]}-", dir=str(destination.parent))
    )
    checkout = temporary / "checkout"
    try:
        clone = git(
            [
                "clone",
                "--single-branch",
                "--branch",
                channel_name,
                repo_url,
                str(checkout),
            ],
            timeout=180.0,
            run=run,
        )
        if not clone.ok:
            detail = _first_line(clone.stderr, _first_line(_text(clone), f"exit {clone.returncode}"))
            raise FetchError(f"cannot fetch {repo_url} ({channel_name}): {detail}")
        origin = git(["remote", "get-url", "origin"], cwd=checkout, timeout=10.0, run=run)
        if not origin.ok or _text(origin).strip() != repo_url:
            raise FetchError(
                f"cloned repository origin mismatch: {_text(origin).strip()!r}; expected {repo_url!r}"
            )
        detach = git(["checkout", "--detach", target_revision], cwd=checkout, timeout=60.0, run=run)
        if not detach.ok:
            detail = _first_line(detach.stderr, _first_line(_text(detach), f"exit {detach.returncode}"))
            raise FetchError(f"cannot check out revision {target_revision}: {detail}")
        head = git(["rev-parse", "HEAD"], cwd=checkout, timeout=10.0, run=run)
        if not head.ok or _text(head).strip().lower() != target_revision:
            raise FetchError(
                f"intended revision verification failed: got {_text(head).strip() or 'unknown'}, "
                f"expected {target_revision}"
            )
        verify_channel_revision(
            checkout,
            target_revision,
            channel=channel_name,
            key_path=key_path,
            require_signature=require_signature,
            run=run,
        )
        # Never extract/ship VCS metadata or interpreter caches from staging
        # to consumers that copy from it; keep .git for re-verification.
        if destination.exists():
            shutil.rmtree(destination)
        os.replace(checkout, destination)
        try:
            os.chmod(destination, 0o755)
        except OSError:
            pass
        return destination
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


__all__ = [
    "CHANNELS",
    "DEFAULT_CHANNEL",
    "FetchError",
    "REPO_URL",
    "fetch_verified_checkout",
    "git",
    "normalize_channel",
    "normalize_revision",
    "remote_branch_revision",
    "repo_url_allowed",
    "staging_ready",
]
