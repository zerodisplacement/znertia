#!/usr/bin/env python3
"""Deploy ZNERTIA into an installed target user's home inside the chroot.

Runs as the target user after the base filesystem copy and account creation.
Reuses the existing installer Stage C (run_runtime) and Stage D (run_deploy)
against the offline payload bind-mounted read-only at ``--payload``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default="/usr/share/znertia")
    parser.add_argument("--home", required=True)
    parser.add_argument("--payload", default="/run/znertia-payload")
    parser.add_argument("--session-id", default="znertia")
    parser.add_argument("--theme", default="nord")
    parser.add_argument("--locale", default="en_US.UTF-8")
    parser.add_argument("--keyboard-layout", default="us")
    parser.add_argument("--channel", default=None, choices=("main", "develop"))
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root)
    home = Path(args.home)
    payload = Path(args.payload)
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from installer.disk.system_config import read_build_channel
    from installer.lib.log import Logger
    from installer.lib.payload import inspect_payload
    from installer.lib.runner import Runner
    from installer.lib.user_units import enable_user_units
    from installer.stages.deploy import run_deploy
    from installer.stages.runtime import run_runtime

    import os

    state_dir = home / ".local" / "state" / "znertia"
    state_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.setdefault("HOME", str(home))
    env.setdefault("USER", env.get("LOGNAME") or home.name)
    env.setdefault("LOGNAME", env["USER"])
    # Render locale/keyboard tokens from the user's chosen installer values,
    # not the live/installation locale. Inside the chroot these match the
    # target /etc/default/locale and /etc/default/keyboard.
    env["LANG"] = args.locale
    env["LC_ALL"] = args.locale
    env["XKB_DEFAULT_LAYOUT"] = args.keyboard_layout
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")

    logger = Logger(
        log_file=state_dir / "install.log",
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    channel = args.channel or read_build_channel(repo_root)
    try:
        status = inspect_payload(payload, repo_root)
        if not status.ready:
            raise RuntimeError(status.summary())
        runner = Runner(logger=logger, env=env)
        runtime = run_runtime(
            repo_root=repo_root,
            home=home,
            logger=logger,
            runner=runner,
            offline=True,
            payload_path=payload,
        )
        deployed = run_deploy(
            repo_root=repo_root,
            home=home,
            state_dir=state_dir,
            logger=logger,
            runner=runner,
            session_id=args.session_id,
            theme=args.theme,
            env=env,
        )
        enabled = enable_user_units(home)
        seeded = _seed_update_state(
            state_dir=state_dir,
            repo_root=repo_root,
            channel=channel,
        )
        summary = {
            "update_state_seeded": seeded,
            "result": "complete",
            "runtime_installed": list(runtime.installed),
            "runtime_skipped": list(runtime.skipped),
            "deploy_changes": deployed.changed,
            "enabled_user_units": enabled,
        }
        logger.ok(
            f"target user deployment complete ({deployed.changed} change(s), "
            f"{len(enabled)} user unit(s))"
        )
        print("ZNERTIA_TARGET_SETUP|" + json.dumps(summary, sort_keys=True))
        return 0
    except Exception as exc:  # noqa: BLE001 - report and fail cleanly
        logger.error(f"target user deployment failed: {exc}")
        print(f"ZNERTIA_TARGET_SETUP_ERROR|{exc}", file=sys.stderr)
        return 1
    finally:
        logger.close()


def _seed_update_state(*, state_dir: Path, repo_root: Path, channel: str) -> bool:
    """Record the ISO-installed revision/channel without faking an update.

    ``last_successful_update`` stays empty: the initial installation is a
    baseline, not an update. A verified revision from the ISO build checkout
    (if present) becomes the installed revision for the build's update
    channel; otherwise the first check resolves the remote revision and a
    subsequent apply records it.
    """

    state_path = state_dir / "update-state.json"
    if state_path.exists():
        return False
    revision = ""
    try:
        candidate = (repo_root / ".znertia-revision").read_text(encoding="utf-8").strip().lower()
    except OSError:
        candidate = ""
    if len(candidate) == 40 and all(ch in "0123456789abcdef" for ch in candidate):
        revision = candidate
    payload: dict[str, object] = {
        "schema_version": 1,
        "channel": channel,
        "installed_revision": revision,
        "installed_revisions": {channel: revision} if revision else {},
        "available_revision": "",
        "last_result": "installed",
        "installed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    state_dir.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=".update-state.", dir=str(state_dir))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, state_path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return True


if __name__ == "__main__":
    raise SystemExit(main())
