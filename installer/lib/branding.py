"""ZNERTIA terminal branding.

Emits the large ASCII ZNERTIA wordmark at the start of installation alongside
stage/status messages. Output is plain text on the logger's configured stream:
no cursor control, no color requirement, no TTY requirement. It is safe for
non-interactive execution and terminal output redirection, never blocks, and
never raises -- a missing or unreadable asset degrades silently. Machine-
readable JSON output is not polluted: callers skip emission in JSON mode, and
the logger already routes human output away from stdout in JSON mode.

The canonical wordmark is the exact reference art shipped at
``src/branding/znertia-wordmark.txt``; a pure-ASCII fallback lives at
``src/branding/znertia-wordmark.ascii.txt`` for locales that cannot render the
Unicode block glyphs.
"""

from __future__ import annotations

from pathlib import Path
from typing import TextIO

from .log import Logger

WORDMARK_RELPATH = Path("src") / "branding" / "znertia-wordmark.txt"
WORDMARK_ASCII_RELPATH = Path("src") / "branding" / "znertia-wordmark.ascii.txt"

# Fallback used if the asset is missing entirely. Keeps branding non-fatal.
_BUILTIN_ASCII = (
    "#######  #####  #######  ######  ########  ##   #####\n"
    "     ##  ##  ##  ##       ##   ##    ##     ##  ##   ##\n"
    "   ###   ##  ##  #####    ######     ##     ##  #######\n"
    "  ###    ##  ##  ##       ##   ##    ##     ##  ##   ##\n"
    "#######  #####   #######  ##   ##    ##     ##  ##   ##"
)

_BLOCK_MAP = {
    "█": "#",
    "═": "-",
    "║": "|",
    "╔": "+",
    "╗": "+",
    "╚": "+",
    "╝": "+",
}


def _read_asset(path: Path) -> str | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    text = text.strip("\n")
    return text or None


def _ascii_variant(text: str) -> str:
    return "".join(_BLOCK_MAP.get(ch, ch) for ch in text)


def _stream_encoding(stream: TextIO) -> str:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    return encoding


def _can_encode(text: str, encoding: str) -> bool:
    try:
        text.encode(encoding)
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def load_wordmark(
    repo_root: Path,
    *,
    stream: TextIO | None = None,
) -> str:
    """Return the wordmark text, choosing a representable variant.

    Prefers the exact Unicode reference; falls back to a pure-ASCII variant if
    the output stream's encoding cannot represent the block glyphs; finally
    falls back to a built-in minimal ASCII wordmark.
    """

    primary = _read_asset(repo_root / WORDMARK_RELPATH)
    if primary is None:
        ascii_asset = _read_asset(repo_root / WORDMARK_ASCII_RELPATH)
        return ascii_asset or _BUILTIN_ASCII

    if stream is not None and not _can_encode(primary, _stream_encoding(stream)):
        ascii_asset = _read_asset(repo_root / WORDMARK_ASCII_RELPATH)
        return ascii_asset or _ascii_variant(primary) or _BUILTIN_ASCII

    return primary


def print_wordmark(
    logger: Logger,
    repo_root: Path,
    *,
    json_output: bool = False,
) -> bool:
    """Print the ZNERTIA wordmark. Never raises; returns whether it printed.

    Skipped entirely in JSON mode (machine-readable output must stay clean) or
    when the logger is quiet. Human output goes through the logger's normal
    stream, so redirection and non-interactive execution are unaffected.
    """

    if json_output or getattr(logger, "quiet", False):
        return False
    try:
        wordmark = load_wordmark(repo_root, stream=getattr(logger, "stdout", None))
        # Leading blank line separates the banner from any prior output; no
        # trailing control sequences are emitted.
        logger.plain("")
        for line in wordmark.splitlines():
            logger.plain(line)
        logger.plain("")
        return True
    except Exception:  # noqa: BLE001 - branding must never break installation
        return False


__all__ = [
    "WORDMARK_ASCII_RELPATH",
    "WORDMARK_RELPATH",
    "load_wordmark",
    "print_wordmark",
]
