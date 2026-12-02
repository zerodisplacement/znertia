from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from installer.cli import _resolve_channel, build_parser, default_state_dir, main
from installer.lib.errors import UsageError


class ParserTests(unittest.TestCase):
    def test_defaults(self) -> None:
        args = build_parser().parse_args([])
        self.assertIsNone(args.channel)
        self.assertFalse(args.preflight_only)
        self.assertFalse(args.dry_run)
        self.assertFalse(args.install)
        self.assertFalse(args.json)

    def test_flags(self) -> None:
        args = build_parser().parse_args(
            ["--channel", "devs", "--preflight-only", "--json", "--verbose"]
        )
        self.assertEqual(args.channel, "devs")
        self.assertTrue(args.preflight_only)
        self.assertTrue(args.json)
        self.assertTrue(args.verbose)


class ChannelTests(unittest.TestCase):
    def test_allowed(self) -> None:
        self.assertEqual(_resolve_channel(None, ("stable", "devs"), "stable"), "stable")
        self.assertEqual(_resolve_channel("devs", ("stable", "devs"), "stable"), "devs")

    def test_rejected(self) -> None:
        with self.assertRaises(UsageError):
            _resolve_channel("beta", ("stable", "devs"), "stable")


class StateDirTests(unittest.TestCase):
    def test_xdg_state_home(self) -> None:
        path = default_state_dir({"XDG_STATE_HOME": "/tmp/example-state", "HOME": "/home/example"})
        self.assertEqual(path, Path("/tmp/example-state/znertia"))

    def test_home_fallback(self) -> None:
        path = default_state_dir({"HOME": "/home/example"})
        self.assertEqual(path, Path("/home/example/.local/state/znertia"))


class MainTests(unittest.TestCase):
    def test_plan(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--plan"])
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("Stage A", text)
        self.assertIn("implemented", text)
        self.assertIn("not implemented", text)

    def test_install_is_refused(self) -> None:
        output = io.StringIO()
        with redirect_stderr(output):
            code = main(["--install"])
        self.assertEqual(code, 2)
        self.assertIn("not implemented", output.getvalue())

    def test_conflicting_modes_are_refused(self) -> None:
        output = io.StringIO()
        with redirect_stderr(output):
            code = main(["--install", "--preflight-only"])
        self.assertEqual(code, 2)

    def test_bad_channel_is_refused(self) -> None:
        output = io.StringIO()
        with redirect_stderr(output):
            code = main(["--preflight-only", "--channel", "beta"])
        self.assertEqual(code, 2)
        self.assertIn("unsupported channel", output.getvalue())


if __name__ == "__main__":
    unittest.main()
