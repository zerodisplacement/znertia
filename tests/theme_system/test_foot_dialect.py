"""Foot config dialect: Debian foot 1.21 vs modern foot (>=1.22 rename).

The two dialects are mutually rejected by the binaries, so the engine must
render the dialect the installed ``foot`` binary accepts. Detection probes
the binary; without one it falls back to the Debian legacy dialect.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
THEME_ROOT = REPO_ROOT / "src" / "theme-system"


def load_engine(home: Path):
    root = home / ".local" / "share" / "znertia" / "theme-system"
    shutil.copytree(
        THEME_ROOT,
        root,
        ignore=shutil.ignore_patterns("__pycache__", "generated", "state", "backups"),
    )
    engine = root / "bin" / "theme-engine.py"
    with mock.patch.dict(
        os.environ,
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
        },
    ), mock.patch("pathlib.Path.home", return_value=home):
        spec = importlib.util.spec_from_file_location("theme_engine_foot_test", engine)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def fake_foot(directory: Path, accepted_section: str) -> Path:
    """A foot stand-in accepting only configs containing the given section."""

    bindir = directory / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    script = bindir / "foot"
    pattern = "^" + accepted_section.replace("[", r"\[").replace("]", r"\]")
    script.write_text(
        "#!/bin/sh\n"
        f"grep -q '{pattern}' \"${{3:-$2}}\" 2>/dev/null\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return bindir


class FootDialectTests(unittest.TestCase):
    def test_no_foot_binary_renders_legacy_dialect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            with mock.patch.object(module.shutil, "which", return_value=None):
                self.assertEqual(module.foot_dialect(), "legacy")
                ini = module.render_all("nord")["foot/foot.ini"]
            self.assertRegex(ini, r"(?m)^\[colors\]$")
            self.assertRegex(ini, r"(?m)^\[cursor\]\ncolor=")
            self.assertNotRegex(ini, r"(?m)^\[colors-dark\]$")

    def test_modern_foot_binary_gets_dark_dialect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            module = load_engine(home)
            bindir = fake_foot(home, "[colors-dark]")
            env = {"PATH": f"{bindir}:{os.environ.get('PATH', '')}"}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(module.foot_dialect(), "dark")
                ini = module.render_all("everforest")["foot/foot.ini"]
            self.assertRegex(ini, r"(?m)^\[colors-dark\]$")
            self.assertNotRegex(ini, r"(?m)^\[colors\]$")
            self.assertNotRegex(ini, r"(?m)^\[cursor\]$")
            self.assertRegex(ini, r"(?m)^cursor=[0-9A-F]{6} [0-9A-F]{6}$")
            palette = module.load_palette("everforest")["palette"]
            self.assertIn(
                f"cursor={palette['background']['primary'][1:]} "
                f"{palette['foreground']['primary'][1:]}",
                ini,
            )

    def test_legacy_foot_binary_keeps_legacy_dialect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            module = load_engine(home)
            bindir = fake_foot(home, "[colors]")
            env = {"PATH": f"{bindir}:{os.environ.get('PATH', '')}"}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(module.foot_dialect(), "legacy")
                ini = module.render_all("nord")["foot/foot.ini"]
            self.assertRegex(ini, r"(?m)^\[colors\]$")
            self.assertRegex(ini, r"(?m)^\[cursor\]\ncolor=")

    def test_transform_round_trip_values_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            legacy = (
                "[colors]\nbackground=112233\nforeground=AABBCC\n"
                "[csd]\ncolor=AABBCC\n\n[cursor]\ncolor=112233 AABBCC\n"
            )
            dark = module.foot_ini_for_dialect(legacy, "dark")
            self.assertIn("[colors-dark]", dark)
            self.assertIn("cursor=112233 AABBCC", dark)
            self.assertNotIn("[cursor]", dark)
            self.assertEqual(module.foot_ini_for_dialect(legacy, "legacy"), legacy)

    def test_validation_rejects_mixed_dialects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            module = load_engine(Path(tmp))
            mixed = "[colors-dark]\nbackground=112233\n[cursor]\ncolor=112233 AABBCC\n"
            # validate_rendered needs every key; exercise the foot branch
            # through a full render instead.
            with mock.patch.object(module.shutil, "which", return_value=None):
                rendered = module.render_all("nord")
            rendered["foot/foot.ini"] = mixed
            with self.assertRaises(module.ThemeError):
                module.validate_rendered(rendered)


if __name__ == "__main__":
    unittest.main()
