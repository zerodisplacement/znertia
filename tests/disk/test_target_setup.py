from __future__ import annotations

import contextlib
import io
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from installer.disk import target_setup

REPO_ROOT = Path(__file__).resolve().parents[2]


class TargetSetupTests(unittest.TestCase):
    def _home_with_unit(self, root: Path) -> Path:
        home = root / "home" / "alice"
        unit_dir = home / ".config" / "systemd" / "user"
        unit_dir.mkdir(parents=True)
        (unit_dir / "walker.service").write_text(
            "[Unit]\nDescription=Walker\n[Service]\nExecStart=/bin/true\n"
            "[Install]\nWantedBy=default.target\n",
            encoding="utf-8",
        )
        return home

    def test_deploys_runtime_and_desktop_as_target_user(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = self._home_with_unit(root)
            payload = root / "payload"
            payload.mkdir()
            ready = types.SimpleNamespace(
                ready=True,
                summary=lambda: "offline payload ready: 1 package",
            )
            runtime = types.SimpleNamespace(installed=["walker"], skipped=[])
            deployed = types.SimpleNamespace(changed=7)
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch(
                "installer.lib.payload.inspect_payload", return_value=ready
            ), mock.patch(
                "installer.stages.runtime.run_runtime", return_value=runtime
            ) as runtime_call, mock.patch(
                "installer.stages.deploy.run_deploy", return_value=deployed
            ) as deploy_call, contextlib.redirect_stdout(
                stdout
            ), contextlib.redirect_stderr(stderr):
                code = target_setup.main(
                    [
                        "--repo-root",
                        str(REPO_ROOT),
                        "--home",
                        str(home),
                        "--payload",
                        str(payload),
                        "--theme",
                        "nord",
                        "--locale",
                        "hi_IN.UTF-8",
                        "--keyboard-layout",
                        "in",
                    ]
                )
            self.assertEqual(code, 0, stderr.getvalue())
            self.assertIn("ZNERTIA_TARGET_SETUP|", stdout.getvalue())
            self.assertTrue(runtime_call.call_args.kwargs["offline"])
            self.assertEqual(runtime_call.call_args.kwargs["payload_path"], payload)
            self.assertEqual(runtime_call.call_args.kwargs["home"], home)
            self.assertEqual(deploy_call.call_args.kwargs["home"], home)
            self.assertEqual(deploy_call.call_args.kwargs["theme"], "nord")
            deploy_env = deploy_call.call_args.kwargs["env"]
            self.assertEqual(deploy_env["LANG"], "hi_IN.UTF-8")
            self.assertEqual(deploy_env["LC_ALL"], "hi_IN.UTF-8")
            self.assertEqual(deploy_env["XKB_DEFAULT_LAYOUT"], "in")
            link = home / ".config/systemd/user/default.target.wants/walker.service"
            self.assertTrue(link.is_symlink())
            self.assertTrue((home / ".local/state/znertia/install.log").is_file())
            self.assertTrue((home / "Downloads").is_dir())
            self.assertIn(
                'XDG_DOWNLOAD_DIR="$HOME/Downloads"',
                (home / ".config/user-dirs.dirs").read_text(encoding="utf-8"),
            )


    def test_update_state_uses_build_channel_and_revision_marker(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            state = root / "state"
            repo.mkdir()
            revision = "a" * 40
            (repo / ".znertia-revision").write_text(revision + "\n", encoding="utf-8")
            (repo / ".znertia-channel").write_text("develop\n", encoding="utf-8")
            from installer.disk.system_config import read_build_channel

            self.assertTrue(
                target_setup._seed_update_state(
                    state_dir=state,
                    repo_root=repo,
                    channel=read_build_channel(repo),
                )
            )
            import json

            payload = json.loads((state / "update-state.json").read_text(encoding="utf-8"))
            self.assertEqual(payload["channel"], "develop")
            self.assertEqual(payload["installed_revision"], revision)
            self.assertEqual(payload["installed_revisions"], {"develop": revision})
            self.assertFalse(
                target_setup._seed_update_state(
                    state_dir=state,
                    repo_root=repo,
                    channel="develop",
                )
            )

    def test_incomplete_payload_fails_without_deploy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = self._home_with_unit(root)
            payload = root / "payload"
            payload.mkdir()
            ready = types.SimpleNamespace(
                ready=False,
                summary=lambda: "offline payload incomplete: missing repo",
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch(
                "installer.lib.payload.inspect_payload", return_value=ready
            ), mock.patch("installer.stages.runtime.run_runtime") as runtime_call, mock.patch(
                "installer.stages.deploy.run_deploy"
            ) as deploy_call, contextlib.redirect_stdout(
                stdout
            ), contextlib.redirect_stderr(stderr):
                code = target_setup.main(
                    [
                        "--repo-root",
                        str(REPO_ROOT),
                        "--home",
                        str(home),
                        "--payload",
                        str(payload),
                    ]
                )
            self.assertEqual(code, 1)
            runtime_call.assert_not_called()
            deploy_call.assert_not_called()
            self.assertIn("target user deployment failed", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
