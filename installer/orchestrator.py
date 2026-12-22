"""Stage orchestration.

Every stage runs in order and is journaled atomically. Preflight remains
read-only. Later stages write only through their own modules and narrow
privilege boundaries.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import __version__
from .lib.config import Profile
from .lib.errors import (
    ExitCode,
    InstallerError,
    InterruptedInstallError,
    PreflightError,
    UsageError,
)
from .lib.branding import print_wordmark
from .lib.hardware import network_probe
from .lib.log import Logger
from .lib.graphical_login import apply_graphical_login
from .lib.plymouth import apply_znertia_plymouth
from .lib.splash import apply_znertia_splash
from .lib.zram import apply_zram_config
from .lib.privileges import Privileges
from .lib.runner import Runner
from .stages import STAGES, StageSpec
from .stages.deploy import DeployReport, run_deploy
from .stages.login import LoginReport, run_login
from .stages.preflight import PreflightReport, run_preflight
from .stages.runtime import RuntimeReport, run_runtime
from .stages.system import SystemReport, run_system
from .stages.validate import ValidationReport, run_validation
from .state import InstallLock, Journal


@dataclass
class Context:
    repo_root: Path
    profile: Profile
    channel: str
    logger: Logger
    runner: Runner
    privileges: Privileges
    state_dir: Path
    json_output: bool = False
    offline: bool = False
    payload_path: Path | None = None


@dataclass
class InstallReport:
    dry_run: bool = False
    stages: dict[str, dict[str, object]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    status: str = "in-progress"

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": 1,
            "result": self.status,
            "dry_run": self.dry_run,
            "stages": self.stages,
            "warnings": list(self.warnings),
        }


def planned_stages() -> tuple[StageSpec, ...]:
    return STAGES


def unimplemented_stages() -> tuple[StageSpec, ...]:
    return tuple(stage for stage in STAGES if not stage.implemented)


def run_preflight_only(
    ctx: Context,
    *,
    prober: Callable[[str, int, float], bool] = network_probe,
) -> int:
    """Run Stage A and return a stable exit code."""

    if ctx.json_output:
        ctx.logger.info("Build status: read-only preflight.")
    else:
        ctx.logger.info(
            "Build status: read-only preflight. No system change is made."
        )

    report: PreflightReport = run_preflight(
        privileges=ctx.privileges,
        runner=ctx.runner,
        profile=ctx.profile,
        state_dir=ctx.state_dir,
        logger=ctx.logger,
        network_probe=prober,
        offline=ctx.offline,
        payload_path=ctx.payload_path,
        repo_root=ctx.repo_root,
    )

    if ctx.json_output:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))

    return report.exit_code()


def _stage_detail(payload: object) -> str:
    if hasattr(payload, "to_dict"):
        data = payload.to_dict()  # type: ignore[no-any-return]
    else:
        data = payload
    try:
        return json.dumps(data, sort_keys=True)[:4000]
    except (TypeError, ValueError):
        return str(data)[:4000]


def _stage_title(key: str) -> str:
    for stage in STAGES:
        if stage.key == key:
            return stage.title
    return key


def _record_stage(
    journal: Journal,
    report: InstallReport,
    name: str,
    status: str,
    payload: object,
) -> None:
    detail = _stage_detail(payload)
    journal.stage_finished(name, status, detail)
    data = payload.to_dict() if hasattr(payload, "to_dict") else payload
    report.stages[name] = {"status": status, "detail": data}


def run_install(
    ctx: Context,
    *,
    dry_run: bool = False,
    prober: Callable[[str, int, float], bool] = network_probe,
) -> int:
    """Run Stages A-F under one lock and one journal."""

    state_dir = ctx.state_dir
    journal_path = state_dir / "install-state.json"
    lock_path = state_dir / "install.lock"
    report = InstallReport(dry_run=dry_run)
    current_stage = "preflight"

    _ = ExitCode  # keep the stable contract visible to readers and linters

    with InstallLock(lock_path):
        # ZNERTIA terminal branding: large wordmark + stage/progress reporting.
        # Plain text only; never breaks non-interactive runs or redirection,
        # and is suppressed entirely for machine-readable JSON output. The
        # persistent log and error reporting are unaffected.
        print_wordmark(ctx.logger, ctx.repo_root, json_output=ctx.json_output)
        journal = Journal.create(
            journal_path,
            channel=ctx.channel,
            version=__version__,
        )
        journal.save()
        try:
            ctx.logger.section(_stage_title("preflight"))
            journal.stage_started("preflight")
            preflight = run_preflight(
                privileges=ctx.privileges,
                runner=ctx.runner,
                profile=ctx.profile,
                state_dir=state_dir,
                logger=ctx.logger,
                network_probe=prober,
                offline=ctx.offline,
                payload_path=ctx.payload_path,
                repo_root=ctx.repo_root,
            )
            if preflight.fatal:
                _record_stage(journal, report, "preflight", "failed", preflight)
                raise PreflightError(
                    "preflight failed; no system changes were made"
                )
            _record_stage(journal, report, "preflight", "complete", preflight)

            current_stage = "system"
            ctx.logger.section(_stage_title("system"))
            journal.stage_started("system")
            system: SystemReport = run_system(
                repo_root=ctx.repo_root,
                runner=ctx.runner,
                privileges=ctx.privileges,
                logger=ctx.logger,
                dry_run=dry_run,
                offline=ctx.offline,
                payload_path=ctx.payload_path,
            )
            _record_stage(
                journal,
                report,
                "system",
                "planned" if dry_run else "complete",
                system,
            )

            # ZNERTIA ZRAM-only swap (Stage B; 2x physical RAM, zstd).
            # Safe, never fatal: the package is in the apt runtime manifest and
            # this writes only the system-owned zram-generator drop-in.
            try:
                zram = apply_zram_config(
                    runner=ctx.runner,
                    privileges=ctx.privileges,
                    logger=ctx.logger,
                    dry_run=dry_run,
                )
                for warning in zram.warnings:
                    journal.add_warning(warning)
                    report.warnings.append(f"zram: {warning}")
                journal.stage_finished(
                    "system-zram",
                    "planned" if dry_run else (
                        "applied" if zram.applied else "skipped"
                    ),
                    json.dumps(zram.to_dict(), sort_keys=True)[:4000],
                )
            except Exception as exc:  # noqa: BLE001 - never break installation
                ctx.logger.warn(f"zram: skipped due to error: {exc}")
                journal.add_warning(f"zram skipped: {exc}")

            # ZNERTIA Plymouth boot splash (Stage B; safe, never fatal).
            # Installs Plymouth if required, deploys + selects the "znertia"
            # theme, rebuilds initramfs safely. GRUB is never touched.
            try:
                plymouth = apply_znertia_plymouth(
                    repo_root=ctx.repo_root,
                    runner=ctx.runner,
                    privileges=ctx.privileges,
                    logger=ctx.logger,
                    dry_run=dry_run,
                )
                for warning in plymouth.warnings:
                    journal.add_warning(warning)
                    report.warnings.append(f"plymouth: {warning}")
                journal.stage_finished(
                    "system-plymouth",
                    "applied" if plymouth.applied else "skipped",
                    json.dumps(plymouth.to_dict(), sort_keys=True)[:4000],
                )
            except Exception as exc:  # noqa: BLE001 - branding is never fatal
                ctx.logger.warn(f"plymouth: skipped due to error: {exc}")
                journal.add_warning(f"plymouth skipped: {exc}")

            # ZNERTIA boot splash kernel parameter (Stage B; safe, never fatal).
            # Adds `splash` to GRUB_CMDLINE_LINUX_DEFAULT preserving all other
            # settings; backs up /etc/default/grub; regenerates GRUB safely.
            # No GRUB visual theme. Separate from Plymouth theme selection.
            try:
                splash = apply_znertia_splash(
                    runner=ctx.runner,
                    privileges=ctx.privileges,
                    logger=ctx.logger,
                    dry_run=dry_run,
                )
                for warning in splash.warnings:
                    journal.add_warning(warning)
                    report.warnings.append(f"splash: {warning}")
                journal.stage_finished(
                    "system-splash",
                    "applied" if splash.applied else "skipped",
                    json.dumps(splash.to_dict(), sort_keys=True)[:4000],
                )
            except Exception as exc:  # noqa: BLE001 - splash is never fatal
                ctx.logger.warn(f"splash: skipped due to error: {exc}")
                journal.add_warning(f"splash skipped: {exc}")

            current_stage = "runtime"
            ctx.logger.section(_stage_title("runtime"))
            journal.stage_started("runtime")
            runtime: RuntimeReport = run_runtime(
                repo_root=ctx.repo_root,
                home=ctx.privileges.target_home,
                logger=ctx.logger,
                runner=ctx.runner,
                dry_run=dry_run,
                offline=ctx.offline,
                payload_path=ctx.payload_path,
            )
            _record_stage(
                journal,
                report,
                "runtime",
                "planned" if dry_run else "complete",
                runtime,
            )

            current_stage = "deploy"
            ctx.logger.section(_stage_title("deploy"))
            journal.stage_started("deploy")
            deployed: DeployReport = run_deploy(
                repo_root=ctx.repo_root,
                home=ctx.privileges.target_home,
                state_dir=state_dir,
                logger=ctx.logger,
                runner=ctx.runner,
                session_id=ctx.profile.desktop.session_id,
                theme=ctx.profile.desktop.default_theme,
                dry_run=dry_run,
            )
            for warning in deployed.plan.warnings:
                journal.add_warning(warning)
                report.warnings.append(warning)
            _record_stage(
                journal,
                report,
                "deploy",
                "planned" if dry_run else "complete",
                deployed,
            )

            current_stage = "login"
            ctx.logger.section(_stage_title("login"))
            journal.stage_started("login")
            login: LoginReport = run_login(
                home=ctx.privileges.target_home,
                runner=ctx.runner,
                logger=ctx.logger,
                dry_run=dry_run,
            )
            _record_stage(
                journal,
                report,
                "login",
                "planned" if dry_run else "complete",
                login,
            )

            # ZNERTIA graphical login (Stage E; safe, never fatal).
            # greetd + gtkgreet under cage -> configured Hyprland session;
            # graphical.target default; preserve existing config + backup; no
            # autologin and no root desktop.
            try:
                graphical = apply_graphical_login(
                    runner=ctx.runner,
                    privileges=ctx.privileges,
                    logger=ctx.logger,
                    dry_run=dry_run,
                    home=ctx.privileges.target_home,
                    repo_root=ctx.repo_root,
                    theme=ctx.profile.desktop.default_theme,
                    session_id=ctx.profile.desktop.session_id,
                )
                for warning in graphical.warnings:
                    journal.add_warning(warning)
                    report.warnings.append(f"graphical-login: {warning}")
                journal.stage_finished(
                    "login-graphical",
                    "applied" if graphical.applied else "skipped",
                    json.dumps(graphical.to_dict(), sort_keys=True)[:4000],
                )
            except Exception as exc:  # noqa: BLE001 - never break installation
                ctx.logger.warn(f"graphical-login: skipped due to error: {exc}")
                journal.add_warning(f"graphical-login skipped: {exc}")

            current_stage = "validate"
            ctx.logger.section(_stage_title("validate"))
            journal.stage_started("validate")
            if dry_run:
                validation = {
                    "schema_version": 1,
                    "stage": "validate",
                    "result": "skipped",
                    "reason": "dry run",
                }
                _record_stage(journal, report, "validate", "skipped", validation)
            else:
                validation_report: ValidationReport = run_validation(
                    repo_root=ctx.repo_root,
                    home=ctx.privileges.target_home,
                    state_dir=state_dir,
                    runner=ctx.runner,
                    logger=ctx.logger,
                    session_id=ctx.profile.desktop.session_id,
                )
                _record_stage(
                    journal, report, "validate", "complete", validation_report
                )

            report.status = "planned" if dry_run else "complete"
            journal.finish(report.status)
        except InstallerError as exc:
            journal.stage_finished(current_stage, "failed", exc.message)
            journal.finish("failed", recovery=exc.message)
            raise
        except KeyboardInterrupt:
            journal.stage_finished(current_stage, "interrupted")
            journal.finish("interrupted")
            raise InterruptedInstallError("installation interrupted") from None
        except Exception as exc:  # noqa: BLE001 - journal unexpected failures
            journal.stage_finished(current_stage, "failed", str(exc))
            journal.finish("failed", recovery=str(exc))
            raise

    if ctx.json_output:
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        ctx.logger.ok(
            f"Installation {'plan completed' if dry_run else 'completed'} "
            f"({len(report.stages)} stages)"
        )
    return int(ExitCode.SUCCESS)


def run(ctx: Context, *, install: bool, dry_run: bool = False) -> int:
    if install:
        return run_install(ctx, dry_run=dry_run)
    if dry_run:
        return run_preflight_only(ctx)
    return run_preflight_only(ctx)


def summarise_plan() -> list[str]:
    return [
        f"{stage.title}: {'implemented' if stage.implemented else 'not implemented'}"
        for stage in STAGES
    ]


__all__ = [
    "Context",
    "ExitCode",
    "InstallReport",
    "run",
    "run_install",
    "run_preflight_only",
    "planned_stages",
    "unimplemented_stages",
    "summarise_plan",
]
