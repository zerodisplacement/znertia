#!/usr/bin/env python3
"""Deploy ZNERTIA into an installed target user's home inside the chroot.

Runs as the target user after the base filesystem copy and account creation.
Reuses the existing installer Stage C (run_runtime) and Stage D (run_deploy)
against the offline payload bind-mounted read-only at ``--payload``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default="/usr/share/znertia")
    parser.add_argument("--home", required=True)
    parser.add_argument("--payload", default="/run/znertia-payload")
    parser.add_argument("--session-id", default="znertia")
    parser.add_argument("--theme", default="nord")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root)
    home = Path(args.home)
    payload = Path(args.payload)
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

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
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", env["LANG"])
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")

    logger = Logger(
        log_file=state_dir / "install.log",
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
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
        summary = {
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


if __name__ == "__main__":
    raise SystemExit(main())
