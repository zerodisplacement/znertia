#!/usr/bin/env python3
"""Privileged CLI for the ZNERTIA target-disk installer backend.

The GUI/TUI runs as the live user and invokes this module through
``sudo -n``. The install plan (including the target password) is supplied as
JSON on stdin or from a 0600 file; the password is never accepted in argv and
never printed. Progress lines on stdout are structured as ``KIND|fields``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .devices import DiskError, discover_disks, format_size
from .executor import DiskInstallError, Executor, Progress
from .install import run_disk_install
from .plan import InstallPlan
from ..lib.runner import Runner


def _load_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DiskError(f"invalid plan JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise DiskError("plan JSON must be an object")
    return data


def _read_plan_text(source: str) -> str:
    if source == "-":
        return sys.stdin.read()
    return Path(source).read_text(encoding="utf-8")


def cmd_list_disks(args: argparse.Namespace) -> int:
    disks = discover_disks()
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "name": disk.name,
                        "path": disk.path,
                        "model": disk.display_name,
                        "size_bytes": disk.size_bytes,
                        "size_human": disk.size_human,
                        "removable": disk.removable,
                        "read_only": disk.read_only,
                        "partitions": list(disk.partitions),
                        "mounted": list(disk.mounted),
                        "eligible": disk.eligible,
                        "reasons": list(disk.ineligibility_reasons()),
                    }
                    for disk in disks
                ],
                indent=2,
            )
        )
        return 0
    for disk in disks:
        state = "eligible" if disk.eligible else "; ".join(
            disk.ineligibility_reasons()
        )
        print(
            f"{disk.path}\t{disk.display_name}\t{disk.size_human}\t{state}"
        )
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    if os.geteuid() != 0:
        print("ERROR|disk installation must run as root", file=sys.stderr)
        return 1
    progress = Progress(emit=lambda line: print(line, flush=True))
    try:
        plan_data = _load_json(_read_plan_text(args.plan))
        target_path = (
            plan_data.get("partition_path")
            if plan_data.get("target_kind") == "partition"
            else plan_data.get("resize_new_partition_path")
            if plan_data.get("target_kind") == "resize"
            else plan_data.get("disk_path")
        )
        if args.expected_disk and target_path != args.expected_disk:
            raise DiskError("plan target does not match --expected-disk")
        plan = InstallPlan.from_dict(plan_data)
        executor = Executor(Runner())
        run_disk_install(plan, executor=executor, progress=progress)
        progress.result(True, "ZNERTIA installation complete")
        return 0
    except (DiskError, DiskInstallError, OSError, ValueError) as exc:
        message = str(exc)
        print(f"ERROR|{message}", flush=True)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="znertia-disk-install",
        description="ZNERTIA target-disk installer backend (read-only list or root install)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list-disks", help="list whole disks read-only")
    list_parser.add_argument("--json", action="store_true")
    list_parser.set_defaults(func=cmd_list_disks)

    install_parser = sub.add_parser(
        "install", help="install to the explicitly confirmed target disk (root)"
    )
    install_parser.add_argument(
        "--plan",
        required=True,
        help="installation plan JSON path, or '-' to read stdin",
    )
    install_parser.add_argument(
        "--expected-disk",
        default=None,
        help="optional second identity check matching the plan disk path",
    )
    install_parser.set_defaults(func=cmd_install)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
