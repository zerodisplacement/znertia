from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from pathlib import Path

from installer.lib.branding import (
    WORDMARK_ASCII_RELPATH,
    WORDMARK_RELPATH,
    load_wordmark,
    print_wordmark,
)
from installer.lib.log import Logger

REPO_ROOT = Path(__file__).resolve().parents[2]

REFERENCE = """\
███████╗███╗   ██╗███████╗██████╗ ████████╗██╗ █████╗
╚══███╔╝████╗  ██║██╔════╝██╔══██╗╚══██╔══╝██║██╔══██╗
  ███╔╝ ██╔██╗ ██║█████╗  ██████╔╝   ██║   ██║███████║
 ███╔╝  ██║╚██╗██║██╔══╝  ██╔══██╗   ██║   ██║██╔══██║
███████╗██║ ╚████║███████╗██║  ██║   ██║   ██║██║  ██║
╚══════╝╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝   ╚═╝   ╚═╝╚═╝  ╚═╝
"""


def logger_with(stream: io.StringIO, **kwargs) -> Logger:
    return Logger(stdout=stream, stderr=io.StringIO(), **kwargs)


class AsciiOnly(io.StringIO):
    encoding = "ascii"


class WordmarkAssetTests(unittest.TestCase):
    def test_exact_reference_asset(self) -> None:
        text = (REPO_ROOT / WORDMARK_RELPATH).read_text(encoding="utf-8")
        # Normalize only trailing newline / line-pad differences invisible in output.
        self.assertEqual(text.strip("\n"), REFERENCE.strip("\n").rstrip())
        for line in text.splitlines():
            self.assertTrue(set(line) <= set("█╚═║╔╗╝ "), repr(line))

    def test_wordmark_spells_znertia_and_has_shadow_layer(self) -> None:
        text = (REPO_ROOT / WORDMARK_RELPATH).read_text(encoding="utf-8")
        self.assertEqual(len(text.strip("\n").splitlines()), 6)
        # layered shadow outlines present
        for glyph in ("█", "╚", "╝", "╔", "╗", "═", "║"):
            self.assertIn(glyph, text)

    def test_ascii_fallback_asset_is_pure_ascii(self) -> None:
        text = (REPO_ROOT / WORDMARK_ASCII_RELPATH).read_text(encoding="ascii")
        text.encode("ascii")  # no error
        self.assertEqual(len(text.strip("\n").splitlines()), 6)


class PrintWordmarkTests(unittest.TestCase):
    def test_prints_large_wordmark_to_stream(self) -> None:
        out = io.StringIO()
        printed = print_wordmark(logger_with(out), REPO_ROOT)
        self.assertTrue(printed)
        body = out.getvalue()
        self.assertIn("███████╗███╗   ██╗███████╗██████╗ ████████╗██╗ █████╗", body)
        self.assertIn("╚══════╝╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝   ╚═╝   ╚═╝╚═╝  ╚═╝", body)
        self.assertEqual(len(body.strip("\n").splitlines()), 6)

    def test_json_mode_is_clean(self) -> None:
        out = io.StringIO()
        printed = print_wordmark(logger_with(out), REPO_ROOT, json_output=True)
        self.assertFalse(printed)
        self.assertEqual(out.getvalue(), "")

    def test_quiet_mode_is_clean(self) -> None:
        out = io.StringIO()
        printed = print_wordmark(logger_with(out, quiet=True), REPO_ROOT)
        self.assertFalse(printed)
        self.assertEqual(out.getvalue(), "")

    def test_non_tty_redirection_is_safe(self) -> None:
        out = io.StringIO()  # not a TTY
        print_wordmark(logger_with(out), REPO_ROOT)
        self.assertTrue(out.getvalue())

    def test_ascii_only_terminal_uses_ascii_fallback(self) -> None:
        out = AsciiOnly()
        print_wordmark(logger_with(out), REPO_ROOT)
        value = out.getvalue()
        value.encode("ascii")  # no error
        self.assertIn("#######", value)
        self.assertNotIn("█", value)

    def test_missing_asset_never_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            printed = print_wordmark(logger_with(out), Path(tmp))
            self.assertTrue(printed)  # builtin fallback
            self.assertTrue(out.getvalue().strip())

    def test_load_wordmark_prefers_exact_when_representable(self) -> None:
        class Utf8(io.StringIO):
            encoding = "utf-8"

        self.assertEqual(
            load_wordmark(REPO_ROOT, stream=Utf8()).strip("\n"),
            REFERENCE.strip("\n").rstrip(),
        )


if __name__ == "__main__":
    unittest.main()
