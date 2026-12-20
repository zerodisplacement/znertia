#!/usr/bin/env python3
"""Configure the installed target system's graphical login inside the chroot.

Runs as root inside the target chroot and reuses the existing Stage E
``apply_graphical_login`` helper so the installed system gets greetd + cage +
gtkgreet without autologin, matching a normal ZNERTIA installation.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default="/usr/share/znertia")
    parser.add_argument("--home", required=True)
    parser.add_argument("--theme", default="nord")
    parser.add_argument("--session-id", default="znertia")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root)
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from installer.lib.graphical_login import apply_graphical_login
    from installer.lib.log import Logger
    from installer.lib.privileges import Privileges
    from installer.lib.runner import Runner

    import os

    env = dict(os.environ)
    env.setdefault("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", env["LANG"])
    logger = Logger(
        log_file=Path("/var/log/znertia-install.log"),
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    try:
        runner = Runner(logger=logger, env=env)
        privileges = Privileges(
            euid=0,
            is_root=True,
            target_user="root",
            target_uid=0,
            target_home=Path("/root"),
            can_sudo=True,
            passwordless_sudo=True,
            warnings=(),
        )
        report = apply_graphical_login(
            runner=runner,
            privileges=privileges,
            logger=logger,
            dry_run=False,
            home=Path(args.home),
            repo_root=repo_root,
            theme=args.theme,
            session_id=args.session_id,
        )
        for warning in report.warnings:
            print(f"WARN|graphical-login: {warning}")
        config = Path("/etc/greetd/config.toml")
        text = config.read_text(encoding="utf-8") if config.is_file() else ""
        if "gtkgreet" not in text or "[initial_session]" in text:
            raise RuntimeError(
                "installed greetd configuration was not written correctly"
            )
        print("ZNERTIA_TARGET_SYSTEM|graphical-login configured")
        return 0
    except Exception as exc:  # noqa: BLE001
        logger.error(f"target system configuration failed: {exc}")
        print(f"ZNERTIA_TARGET_SYSTEM_ERROR|{exc}", file=sys.stderr)
        return 1
    finally:
        logger.close()


if __name__ == "__main__":
    raise SystemExit(main())
