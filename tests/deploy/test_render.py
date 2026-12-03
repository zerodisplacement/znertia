from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from deploy.local import LocalProfileError, load_local_tokens, merge_tokens
from deploy.render import (
    TokenError,
    build_tokens,
    detect_backlight,
    detect_keyboard_layout,
    detect_locale,
    render_text,
)


class RenderTests(unittest.TestCase):
    def test_known_tokens_are_replaced(self) -> None:
        rendered = render_text(
            "{{HOME}} {{CONFIG_HOME}} {{USER}}",
            {
                "HOME": "/home/test",
                "CONFIG_HOME": "/home/test/.config",
                "USER": "test",
            },
        )
        self.assertEqual(rendered, "/home/test /home/test/.config test")

    def test_whitespace_inside_token_is_accepted(self) -> None:
        self.assertEqual(render_text("{{ HOME }}", {"HOME": "/home/x"}), "/home/x")

    def test_unknown_token_fails_closed(self) -> None:
        with self.assertRaises(TokenError) as raised:
            render_text("{{MISSING}}", {})
        self.assertIn("MISSING", str(raised.exception))

    def test_unrelated_braces_are_left_alone(self) -> None:
        self.assertEqual(render_text("{not-a-token}", {}), "{not-a-token}")

    def test_environment_and_xdg_roots(self) -> None:
        tokens = build_tokens(
            Path("/home/test"),
            env={
                "HOME": "/ignored-by-argument",
                "XDG_CONFIG_HOME": "/tmp/config",
                "XDG_DATA_HOME": "/tmp/data",
                "XDG_STATE_HOME": "/tmp/state",
                "XDG_CACHE_HOME": "/tmp/cache",
                "XDG_RUNTIME_DIR": "/run/user/1000",
                "USER": "test",
                "LANG": "en_GB.UTF-8",
            },
        )
        self.assertEqual(tokens["HOME"], "/home/test")
        self.assertEqual(tokens["CONFIG_HOME"], "/tmp/config")
        self.assertEqual(tokens["DATA_HOME"], "/tmp/data")
        self.assertEqual(tokens["STATE_HOME"], "/tmp/state")
        self.assertEqual(tokens["CACHE_HOME"], "/tmp/cache")
        self.assertEqual(tokens["RUNTIME_DIR"], "/run/user/1000")
        self.assertEqual(tokens["USER"], "test")
        self.assertEqual(tokens["LOCALE"], "en_GB.UTF-8")

    def test_local_override_is_applied(self) -> None:
        tokens = build_tokens(
            Path("/home/test"),
            env={"LANG": "C.UTF-8"},
            local={"BACKLIGHT_DEVICE": "amdgpu_bl1", "LOCALE": "en_IN.UTF-8"},
        )
        self.assertEqual(tokens["BACKLIGHT_DEVICE"], "amdgpu_bl1")
        self.assertEqual(tokens["LOCALE"], "en_IN.UTF-8")

    def test_unknown_local_override_fails(self) -> None:
        with self.assertRaises(TokenError):
            build_tokens(Path("/home/test"), local={"NOPE": "x"})

    def test_detects_backlight_and_keyboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sys" / "class" / "backlight" / "intel_backlight").mkdir(
                parents=True
            )
            (root / "etc" / "default").mkdir(parents=True)
            (root / "etc" / "default" / "keyboard").write_text(
                'XKBLAYOUT="de"\n', encoding="utf-8"
            )
            self.assertEqual(detect_backlight(root), "intel_backlight")
            self.assertEqual(detect_keyboard_layout({}, root), "de")
            self.assertEqual(detect_locale({"LC_ALL": "C"}), "C")


class LocalProfileTests(unittest.TestCase):
    def write(self, directory: str, text: str) -> Path:
        path = Path(directory) / "local.toml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_missing_file_returns_empty_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_local_tokens(Path(tmp) / "missing.toml"), {})

    def test_valid_tokens_are_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(
                tmp,
                'schema_version = 1\n[tokens]\nBACKLIGHT_DEVICE = "intel_backlight"\n',
            )
            self.assertEqual(
                load_local_tokens(path), {"BACKLIGHT_DEVICE": "intel_backlight"}
            )

    def test_unknown_token_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, 'schema_version = 1\n[tokens]\nNOPE = "x"\n')
            with self.assertRaises(LocalProfileError):
                load_local_tokens(path)

    def test_protected_token_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, 'schema_version = 1\n[tokens]\nHOME = "/tmp"\n')
            with self.assertRaises(LocalProfileError):
                load_local_tokens(path)

    def test_non_string_value_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "schema_version = 1\n[tokens]\nLOCALE = 1\n")
            with self.assertRaises(LocalProfileError):
                load_local_tokens(path)

    def test_merge_rejects_unknown_keys(self) -> None:
        with self.assertRaises(LocalProfileError):
            merge_tokens({"HOME": "/home/x"}, {"NOPE": "x"})


if __name__ == "__main__":
    unittest.main()
