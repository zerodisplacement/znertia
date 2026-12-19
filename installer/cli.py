"""Installer command-line interface."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path

from . import __version__
from .lib.config import DEFAULT_PROFILE, load_profile
from .lib.errors import ExitCode, InstallerError, UsageError
from .lib.log import Logger
from .lib.privileges import detect_privileges
from .lib.runner import Runner
from .orchestrator import Context, run, summarise_plan

PROGRAM = "znertia-install"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description=(
            "ZNERTIA fresh-system installer. Runs preflight by default; "
            "--install runs the package, runtime, deployment, service, and "
            "validation stages."
        ),
    )
    parser.add_argument(
        "--channel",
        metavar="stable|devs",
        help="release channel (defaults to the profile value)",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="run read-only checks and exit without changes",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="simulate installation (or preflight when --install is absent)",
    )
    parser.add_argument(
        "--install",
        action="store_true",
        help="run installation stages A-F",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="assume yes for future confirmations",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit the preflight report as JSON on stdout",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help=(
            "install from the local ISO offline payload without network "
            "package or runtime downloads"
        ),
    )
    parser.add_argument(
        "--payload-path",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            "offline payload directory (default: /opt/znertia/payload); "
            "requires --offline"
        ),
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="show the stage plan and exit",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=None,
        metavar="PATH",
        help="installer profile to load",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        metavar="PATH",
        help="override the installer state directory",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        metavar="PATH",
        help="override the persistent log path",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="show debug output",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="suppress non-error console output",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"{PROGRAM} {__version__}",
    )
    return parser


def default_state_dir(env: dict[str, str] | None = None) -> Path:
    active_env = env if env is not None else dict(os.environ)
    if active_env.get("XDG_STATE_HOME"):
        base = Path(active_env["XDG_STATE_HOME"])
    else:
        base = Path(active_env.get("HOME", str(Path.home()))) / ".local" / "state"
    return base / "znertia"


def _resolve_channel(requested: str | None, allowed: tuple[str, ...], default: str) -> str:
    channel = requested or default
    if channel not in allowed:
        raise UsageError(
            f"unsupported channel '{channel}' (expected: {', '.join(allowed)})"
        )
    return channel


def _print_error(error: InstallerError, *, verbose: bool) -> None:
    print(f"{PROGRAM}: {error.message}", file=sys.stderr)
    if error.hint:
        print(f"hint: {error.hint}", file=sys.stderr)
    if verbose:
        traceback.print_exc()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.preflight_only and args.install:
        print(
            f"{PROGRAM}: --preflight-only and --install are mutually exclusive",
            file=sys.stderr,
        )
        return int(ExitCode.USAGE)

    if args.payload_path is not None and not args.offline:
        print(
            f"{PROGRAM}: --payload-path requires --offline",
            file=sys.stderr,
        )
        return int(ExitCode.USAGE)

    if args.plan:
        for line in summarise_plan():
            print(line)
        return int(ExitCode.SUCCESS)

    logger: Logger | None = None
    try:
        profile = load_profile(args.profile or DEFAULT_PROFILE)
        channel = _resolve_channel(
            args.channel, profile.release.channels, profile.release.default_channel
        )
        state_dir = args.state_dir or default_state_dir()
        log_file = args.log_file or (state_dir / "install.log")

        console_stdout = sys.stderr if args.json else sys.stdout
        logger = Logger(
            log_file=log_file,
            verbose=args.verbose,
            quiet=args.quiet,
            stdout=console_stdout,
        )
        runner = Runner(logger=logger)
        privileges = detect_privileges(runner)

        repo_root = Path(__file__).resolve().parent.parent
        ctx = Context(
            repo_root=repo_root,
            profile=profile,
            channel=channel,
            logger=logger,
            runner=runner,
            privileges=privileges,
            state_dir=state_dir,
            json_output=args.json,
            offline=args.offline,
            payload_path=args.payload_path,
        )
        return run(ctx, install=args.install, dry_run=args.dry_run)
    except InstallerError as error:
        _print_error(error, verbose=args.verbose)
        return int(error.exit_code)
    except KeyboardInterrupt:
        print(f"{PROGRAM}: interrupted", file=sys.stderr)
        return int(ExitCode.INTERRUPTED)
    except Exception as error:  # noqa: BLE001 - top-level guard
        print(f"{PROGRAM}: internal error: {error}", file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return int(ExitCode.VALIDATION_FAILED)
    finally:
        if logger is not None:
            logger.close()


if __name__ == "__main__":
    sys.exit(main())
