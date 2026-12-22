"""Signed stable release verification with a pinned public key.

Stable channel revisions (``main``) must be pointed at by an annotated Git tag
whose OpenPGP signature verifies against the pinned public release key shipped
in this repository (``deploy/keys/release-signing-key.asc``). The user's
keyring is never trusted: verification uses an isolated temporary GNUPGHOME and
a keyring converted only from the pinned key.

The ``develop`` channel is verified by HTTPS origin + exact commit SHA instead
of a release signature.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

DEFAULT_KEY_PATH = Path(__file__).resolve().parent / "keys" / "release-signing-key.asc"
RELEASE_TAG_PREFIX = "v"
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_SIGNATURE_MARKER = b"-----BEGIN PGP SIGNATURE-----"


class SignatureError(RuntimeError):
    """Release signature or tag verification failed."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class ReleaseSignature:
    tag: str
    commit: str
    fingerprint: str = ""
    verified_with: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "tag": self.tag,
            "commit": self.commit,
            "fingerprint": self.fingerprint,
            "verified_with": self.verified_with,
        }


@dataclass(frozen=True)
class ToolResult:
    argv: tuple[str, ...]
    returncode: int
    stdout: bytes = b""
    stderr: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0


ToolRunner = Callable[[Sequence[str], Mapping[str, str] | None, float], ToolResult]


def _default_runner(
    argv: Sequence[str], env: Mapping[str, str] | None, timeout: float
) -> ToolResult:
    merged = dict(os.environ)
    merged.update({"LC_ALL": "C", "LANG": "C", "GIT_TERMINAL_PROMPT": "0"})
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


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def load_pinned_key(key_path: Path = DEFAULT_KEY_PATH) -> bytes:
    path = Path(key_path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise SignatureError(f"pinned release public key is unavailable: {path}: {exc}") from exc
    if b"-----BEGIN PGP PUBLIC KEY BLOCK-----" not in data:
        raise SignatureError(f"pinned release public key is not an ASCII-armored public key: {path}")
    if b"PRIVATE KEY" in data:
        raise SignatureError("pinned release key file unexpectedly contains private key material")
    return data


def _dearmor_key(
    armored_path: Path,
    output_path: Path,
    *,
    run: ToolRunner,
) -> None:
    result = run(
        [
            "gpg",
            "--batch",
            "--yes",
            "--dearmor",
            "--output",
            str(output_path),
            str(armored_path),
        ],
        None,
        30.0,
    )
    if not result.ok or not output_path.is_file() or output_path.stat().st_size == 0:
        detail = result.stderr.strip().splitlines()
        raise SignatureError(
            "cannot convert pinned release key to a keyring: "
            + (detail[-1] if detail else f"gpg exit {result.returncode}")
        )


def _split_tag_signature(raw: bytes) -> tuple[bytes, bytes]:
    index = raw.find(_SIGNATURE_MARKER)
    if index < 0:
        raise SignatureError("release tag is not PGP-signed")
    payload = raw[:index]
    signature = raw[index:]
    if b"-----END PGP SIGNATURE-----" not in signature:
        raise SignatureError("release tag signature is truncated")
    return payload, signature


def _gpgv_fingerprint(status: str) -> str:
    for line in status.splitlines():
        if "[GNUPG:] VALIDSIG " in line:
            fields = line.split()
            # VALIDSIG <fpr> <date> <ts> <expire> <ver> <reserved> <pk> <algo> <hash> <sigclass> <primary>
            if len(fields) >= 3:
                return fields[2]
    return ""


def verify_release_tag(
    checkout: Path,
    revision: str,
    *,
    key_path: Path = DEFAULT_KEY_PATH,
    run: ToolRunner | None = None,
    gpgv: str = "gpgv",
) -> ReleaseSignature:
    """Require at least one valid signed ``v*`` annotated tag on ``revision``."""

    runner = run or _default_runner
    revision = revision.strip().lower()
    if not _SHA_RE.fullmatch(revision):
        raise SignatureError(f"invalid revision for signed release verification: {revision!r}")
    key_data = load_pinned_key(key_path)

    list_result = runner(
        [
            "git",
            "-C",
            str(checkout),
            "tag",
            "--points-at",
            revision,
            "--list",
            f"{RELEASE_TAG_PREFIX}*",
        ],
        None,
        20.0,
    )
    if not list_result.ok:
        raise SignatureError(
            f"cannot list release tags on {revision}: {_decode(list_result.stdout).strip()}"
        )
    tags = sorted(tag.strip() for tag in _decode(list_result.stdout).splitlines() if tag.strip())
    if not tags:
        raise SignatureError(
            f"stable revision {revision} has no signed release tag "
            f"({RELEASE_TAG_PREFIX}*); stable updates require a signed release"
        )

    with tempfile.TemporaryDirectory(prefix="znertia-signing-") as tmp:
        temp = Path(tmp)
        key_file = temp / "pinned-release-key.asc"
        key_file.write_bytes(key_data)
        keyring = temp / "pinned-release-keyring.gpg"
        _dearmor_key(key_file, keyring, run=runner)
        homedir = temp / "gnupg"
        homedir.mkdir(mode=0o700)

        errors: list[str] = []
        for tag in tags:
            type_result = runner(
                ["git", "-C", str(checkout), "cat-file", "-t", tag], None, 10.0
            )
            if not type_result.ok or _decode(type_result.stdout).strip() != "tag":
                errors.append(f"{tag}: not an annotated tag")
                continue
            tag_result = runner(
                ["git", "-C", str(checkout), "cat-file", "tag", tag], None, 10.0
            )
            if not tag_result.ok:
                errors.append(f"{tag}: cannot read tag object")
                continue
            try:
                payload, signature = _split_tag_signature(tag_result.stdout)
            except SignatureError as exc:
                errors.append(f"{tag}: {exc.message}")
                continue
            data_file = temp / f"{tag}.payload"
            sig_file = temp / f"{tag}.sig"
            data_file.write_bytes(payload)
            sig_file.write_bytes(signature)
            verify = runner(
                [
                    gpgv,
                    "--homedir",
                    str(homedir),
                    "--keyring",
                    str(keyring),
                    "--status-fd",
                    "1",
                    str(sig_file),
                    str(data_file),
                ],
                None,
                20.0,
            )
            status_text = _decode(verify.stdout)
            fingerprint = _gpgv_fingerprint(status_text)
            if verify.ok and fingerprint:
                return ReleaseSignature(
                    tag=tag,
                    commit=revision,
                    fingerprint=fingerprint,
                    verified_with=str(key_path),
                )
            detail = verify.stderr.strip().splitlines()
            reason = detail[-1] if detail else f"gpgv exit {verify.returncode}"
            errors.append(f"{tag}: {reason}")

    raise SignatureError(
        f"no valid signed release tag for {revision}: " + "; ".join(errors[:4])
    )


def verify_channel_revision(
    checkout: Path,
    revision: str,
    *,
    channel: str,
    key_path: Path = DEFAULT_KEY_PATH,
    require_signature: bool | None = None,
    run: ToolRunner | None = None,
) -> ReleaseSignature | None:
    """Verify the release policy of the selected channel."""

    must_sign = channel == "main" if require_signature is None else require_signature
    if not must_sign:
        if not _SHA_RE.fullmatch(revision.strip().lower()):
            raise SignatureError(f"invalid revision {revision!r}")
        return None
    return verify_release_tag(checkout, revision, key_path=key_path, run=run)


def encode_public_key_armor(keyring: Path) -> str:
    """Return ASCII armor for a binary public key/exported key (test helper)."""

    data = Path(keyring).read_bytes()
    encoded = base64.b64encode(data).decode("ascii")
    lines = [encoded[index : index + 64] for index in range(0, len(encoded), 64)]
    return (
        "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\n"
        + "\n".join(lines)
        + "\n-----END PGP PUBLIC KEY BLOCK-----\n"
    )


__all__ = [
    "DEFAULT_KEY_PATH",
    "RELEASE_TAG_PREFIX",
    "ReleaseSignature",
    "SignatureError",
    "ToolResult",
    "ToolRunner",
    "load_pinned_key",
    "verify_channel_revision",
    "verify_release_tag",
]
