from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from installer.lib.runner import (
    CommandNotFound,
    CommandTimeout,
    Runner,
    RunnerError,
)


def make_executable(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


class RunnerTests(unittest.TestCase):
    def test_captures_stdout_and_exit_code(self) -> None:
        runner = Runner()
        result = runner.run(["/bin/sh", "-c", "printf hello"])
        self.assertTrue(result.ok)
        self.assertEqual(result.stdout, "hello")
        self.assertEqual(result.returncode, 0)

    def test_check_raises_on_failure(self) -> None:
        runner = Runner()
        with self.assertRaises(RunnerError):
            runner.run(["/bin/sh", "-c", "printf bad >&2; exit 3"], check=True)

    def test_missing_command(self) -> None:
        runner = Runner()
        with self.assertRaises(CommandNotFound):
            runner.run(["znertia-command-that-does-not-exist"])

    def test_timeout(self) -> None:
        runner = Runner()
        with self.assertRaises(CommandTimeout):
            runner.run(["/bin/sh", "-c", "sleep 2"], timeout=0.1)

    def test_which_uses_runner_path(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            binary = make_executable(Path(temp_dir) / "hello", "#!/bin/sh\necho hi\n")
            runner = Runner(env={"PATH": temp_dir})
            self.assertEqual(runner.which("hello"), str(binary))
            result = runner.run(["hello"])
            self.assertEqual(result.stdout.strip(), "hi")

    def test_no_shell_interpolation(self) -> None:
        runner = Runner()
        result = runner.run(["/bin/echo", "$(id)"])
        self.assertEqual(result.stdout.strip(), "$(id)")

    def test_env_extra(self) -> None:
        runner = Runner()
        result = runner.run(
            ["/bin/sh", "-c", "printf %s \"$ZNERTIA_TEST\""],
            env_extra={"ZNERTIA_TEST": "value"},
        )
        self.assertEqual(result.stdout, "value")

    def test_empty_command_rejected(self) -> None:
        runner = Runner()
        with self.assertRaises(ValueError):
            runner.run([])


if __name__ == "__main__":
    unittest.main()
