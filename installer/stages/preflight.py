"""Stage A: read-only preflight.

This stage performs no writes outside the installer's own log and journal. It
must reject unsupported or unsuitable systems before any system change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable

from ..lib import hardware
from ..lib.config import Profile
from ..lib.errors import ExitCode
from ..lib.log import Logger
from ..lib.payload import DEFAULT_PAYLOAD_ROOT, PayloadStatus, inspect_payload
from ..lib.privileges import Privileges
from ..lib.runner import Runner


class CheckStatus(StrEnum):
    OK = "ok"
    WARN = "warn"
    FAIL = "fail"
    SKIP = "skip"


@dataclass(frozen=True)
class Check:
    check_id: str
    title: str
    status: CheckStatus
    summary: str
    hint: str | None = None


@dataclass(frozen=True)
class PreflightFacts:
    privileges: Privileges
    os: hardware.OsInfo
    arch: str
    user_home_exists: bool
    dpkg_audit: bool | None
    package_activity: tuple[hardware.PackageActivity, ...]
    held_locks: tuple[str, ...]
    network_ok: bool
    disk_free_gib: float
    memory_mib: int
    conflicts: tuple[hardware.DesktopSession, ...]
    hyprland_sessions: tuple[hardware.DesktopSession, ...]
    existing_install: str | None
    backlights: tuple[str, ...]
    gpu_vendors: tuple[str, ...]
    batteries: tuple[str, ...]
    root: Path
    offline: bool = False
    payload: PayloadStatus | None = None


@dataclass
class PreflightReport:
    checks: list[Check] = field(default_factory=list)
    facts: PreflightFacts | None = None
    profile: Profile | None = None

    @property
    def fatal(self) -> bool:
        return any(check.status is CheckStatus.FAIL for check in self.checks)

    @property
    def warnings(self) -> list[Check]:
        return [check for check in self.checks if check.status is CheckStatus.WARN]

    def exit_code(self) -> int:
        return int(
            ExitCode.PREFLIGHT_FAILED if self.fatal else ExitCode.SUCCESS
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "preflight",
            "result": "fail" if self.fatal else "pass",
            "checks": [
                {
                    "id": check.check_id,
                    "title": check.title,
                    "status": check.status.value,
                    "summary": check.summary,
                    "hint": check.hint,
                }
                for check in self.checks
            ],
            "facts": None if self.facts is None else _facts_to_dict(self.facts),
        }


def _facts_to_dict(facts: PreflightFacts) -> dict[str, Any]:
    return {
        "os": {
            "id": facts.os.id,
            "version_id": facts.os.version_id,
            "codename": facts.os.codename,
            "pretty_name": facts.os.pretty_name,
        },
        "architecture": facts.arch,
        "target_user": facts.privileges.target_user,
        "target_uid": facts.privileges.target_uid,
        "target_home": str(facts.privileges.target_home),
        "can_sudo": facts.privileges.can_sudo,
        "passwordless_sudo": facts.privileges.passwordless_sudo,
        "network_ok": facts.network_ok,
        "disk_free_gib": round(facts.disk_free_gib, 2),
        "memory_mib": facts.memory_mib,
        "conflicting_desktops": [
            {
                "name": session.name,
                "provider": session.provider,
                "path": str(session.path),
            }
            for session in facts.conflicts
        ],
        "hyprland_sessions": [session.name for session in facts.hyprland_sessions],
        "existing_install": facts.existing_install,
        "backlights": list(facts.backlights),
        "gpu_vendors": list(facts.gpu_vendors),
        "batteries": list(facts.batteries),
        "package_activity": [
            {"pid": item.pid, "command": item.command}
            for item in facts.package_activity
        ],
        "held_package_locks": list(facts.held_locks),
        "offline": facts.offline,
        "offline_payload": (
            None if facts.payload is None else facts.payload.to_dict()
        ),
    }


def collect_facts(
    *,
    privileges: Privileges,
    runner: Runner,
    profile: Profile,
    state_dir: Path,
    root: Path = Path("/"),
    network_probe: Callable[[str, int, float], bool] = hardware.network_probe,
    disk_path: Path | None = None,
    offline: bool = False,
    payload_path: Path | None = None,
    repo_root: Path | None = None,
) -> PreflightFacts:
    if runner.which("dpkg") is not None:
        audit = runner.run(["dpkg", "--audit"], timeout=60.0)
        dpkg_audit: bool | None = audit.ok and not audit.stdout.strip()
    else:
        dpkg_audit = None

    home = privileges.target_home
    target_disk = disk_path or (home if home.is_dir() else root)
    existing = hardware.existing_install_journal(state_dir)
    if offline:
        network_ok = False
        active_repo_root = (
            repo_root
            if repo_root is not None
            else Path(__file__).resolve().parents[2]
        )
        payload = inspect_payload(
            payload_path or DEFAULT_PAYLOAD_ROOT, active_repo_root
        )
    else:
        network_ok = network_probe(
            profile.network.probe_host,
            profile.network.probe_port,
            profile.network.probe_timeout_seconds,
        )
        payload = None

    return PreflightFacts(
        privileges=privileges,
        os=hardware.detect_os(root),
        arch=hardware.detect_arch(runner),
        user_home_exists=home.is_dir(),
        dpkg_audit=dpkg_audit,
        package_activity=tuple(hardware.detect_package_activity(root)),
        held_locks=tuple(hardware.detect_held_package_locks(root)),
        network_ok=network_ok,
        disk_free_gib=hardware.free_disk_gib(target_disk),
        memory_mib=hardware.read_mem_total_mib(root),
        conflicts=tuple(hardware.detect_conflicting_desktops(root)),
        hyprland_sessions=tuple(hardware.detect_hyprland_sessions(root)),
        existing_install=str(existing) if existing is not None else None,
        backlights=tuple(hardware.detect_backlights(root)),
        gpu_vendors=tuple(hardware.detect_gpu_vendors(root)),
        batteries=tuple(hardware.detect_batteries(root)),
        root=root,
        offline=offline,
        payload=payload,
    )


def evaluate(facts: PreflightFacts, profile: Profile) -> PreflightReport:
    checks: list[Check] = []

    # -- privileges ---------------------------------------------------------
    priv = facts.privileges
    if priv.can_sudo:
        sudo_note = (
            "passwordless sudo available"
            if priv.passwordless_sudo
            else "sudo available (may prompt)"
        )
        checks.append(
            Check(
                "privileges",
                "Privileges",
                CheckStatus.OK,
                f"target user {priv.target_user} (uid {priv.target_uid}); {sudo_note}",
            )
        )
    else:
        checks.append(
            Check(
                "privileges",
                "Privileges",
                CheckStatus.FAIL,
                "no usable sudo for system preparation",
                hint="install sudo and grant the target user administrative access",
            )
        )

    if facts.user_home_exists:
        checks.append(
            Check(
                "user-home",
                "User home",
                CheckStatus.OK,
                str(priv.target_home),
            )
        )
    else:
        checks.append(
            Check(
                "user-home",
                "User home",
                CheckStatus.FAIL,
                f"home directory does not exist: {priv.target_home}",
                hint="log in once as the target user so the home directory is created",
            )
        )

    if priv.warnings:
        checks.append(
            Check(
                "privilege-notes",
                "Privilege notes",
                CheckStatus.WARN,
                "; ".join(priv.warnings),
            )
        )

    # -- operating system ---------------------------------------------------
    if facts.os.id == "debian" and facts.os.version_id in profile.system.supported_debian_versions:
        checks.append(
            Check(
                "os",
                "Operating system",
                CheckStatus.OK,
                facts.os.pretty_name,
            )
        )
    else:
        supported = ", ".join(profile.system.supported_debian_versions)
        checks.append(
            Check(
                "os",
                "Operating system",
                CheckStatus.FAIL,
                f"{facts.os.pretty_name} (ID={facts.os.id!r}, VERSION_ID={facts.os.version_id!r})",
                hint=f"supported Debian versions: {supported}",
            )
        )

    if facts.arch in profile.system.supported_architectures:
        checks.append(
            Check("architecture", "Architecture", CheckStatus.OK, facts.arch)
        )
    else:
        supported = ", ".join(profile.system.supported_architectures)
        checks.append(
            Check(
                "architecture",
                "Architecture",
                CheckStatus.FAIL,
                facts.arch,
                hint=f"supported architectures: {supported}",
            )
        )

    # -- package system -----------------------------------------------------
    if facts.dpkg_audit is None:
        checks.append(
            Check(
                "dpkg-audit",
                "Package database",
                CheckStatus.WARN,
                "dpkg is unavailable; package database was not checked",
            )
        )
    elif facts.dpkg_audit:
        checks.append(
            Check("dpkg-audit", "Package database", CheckStatus.OK, "no broken packages reported")
        )
    else:
        checks.append(
            Check(
                "dpkg-audit",
                "Package database",
                CheckStatus.FAIL,
                "dpkg --audit reported problems",
                hint="repair the package database before installing ZNERTIA",
            )
        )

    if facts.package_activity:
        detail = ", ".join(
            f"{item.command} (pid {item.pid})" for item in facts.package_activity
        )
        checks.append(
            Check(
                "package-activity",
                "Package manager activity",
                CheckStatus.FAIL,
                detail,
                hint="wait for the running package operation to finish",
            )
        )
    elif facts.held_locks:
        checks.append(
            Check(
                "package-activity",
                "Package manager activity",
                CheckStatus.FAIL,
                "held package locks: " + ", ".join(facts.held_locks),
                hint="wait for the lock holder to finish",
            )
        )
    else:
        checks.append(
            Check(
                "package-activity",
                "Package manager activity",
                CheckStatus.OK,
                "no active APT/dpkg operation detected",
            )
        )

    # -- offline payload, network, disk, memory -----------------------------
    if facts.offline:
        checks.append(
            Check(
                "network",
                "Network",
                CheckStatus.SKIP,
                "offline mode: network access is not required",
            )
        )
        if facts.payload is None:
            checks.append(
                Check(
                    "offline-payload",
                    "Offline payload",
                    CheckStatus.FAIL,
                    "offline mode requested but the payload was not inspected",
                    hint="rebuild the installer or pass --payload-path",
                )
            )
        elif facts.payload.ready:
            checks.append(
                Check(
                    "offline-payload",
                    "Offline payload",
                    CheckStatus.OK,
                    facts.payload.summary(),
                )
            )
        else:
            checks.append(
                Check(
                    "offline-payload",
                    "Offline payload",
                    CheckStatus.FAIL,
                    facts.payload.summary(),
                    hint=(
                        "use a complete ZNERTIA ISO payload or pass "
                        "--payload-path pointing at a valid payload directory"
                    ),
                )
            )
    elif facts.network_ok:
        checks.append(
            Check(
                "network",
                "Network",
                CheckStatus.OK,
                f"TCP {profile.network.probe_host}:{profile.network.probe_port} reachable",
            )
        )
    else:
        checks.append(
            Check(
                "network",
                "Network",
                CheckStatus.FAIL,
                f"cannot reach {profile.network.probe_host}:{profile.network.probe_port}",
                hint="connect to a network and verify DNS before installing",
            )
        )

    if facts.disk_free_gib >= profile.system.min_free_gib:
        checks.append(
            Check(
                "disk",
                "Disk space",
                CheckStatus.OK,
                f"{facts.disk_free_gib:.1f} GiB free (minimum {profile.system.min_free_gib:g} GiB)",
            )
        )
    elif facts.offline:
        # Offline payload mode currently provisions the running system only;
        # there is no target-disk selection or disk-install stage. The live
        # ISO's overlay/tmpfs free space is therefore advisory, not a blocker.
        checks.append(
            Check(
                "disk",
                "Disk space",
                CheckStatus.WARN,
                f"{facts.disk_free_gib:.1f} GiB free in the running system "
                f"(installed-system minimum {profile.system.min_free_gib:g} GiB; "
                "advisory in offline/live payload mode: no target-disk install stage exists)",
                hint="the live overlay is temporary; a separate target-disk install is not implemented",
            )
        )
    else:
        checks.append(
            Check(
                "disk",
                "Disk space",
                CheckStatus.FAIL,
                f"{facts.disk_free_gib:.1f} GiB free (minimum {profile.system.min_free_gib:g} GiB)",
                hint="free disk space before installing",
            )
        )

    if facts.memory_mib >= profile.system.min_memory_mib:
        checks.append(
            Check(
                "memory",
                "Memory",
                CheckStatus.OK,
                f"{facts.memory_mib} MiB detected (minimum {profile.system.min_memory_mib} MiB)",
            )
        )
    else:
        checks.append(
            Check(
                "memory",
                "Memory",
                CheckStatus.FAIL,
                f"{facts.memory_mib} MiB detected (minimum {profile.system.min_memory_mib} MiB)",
                hint="add memory or use a lighter target before installing",
            )
        )

    # -- desktop conflicts --------------------------------------------------
    if facts.conflicts:
        providers = sorted({session.provider or "unknown" for session in facts.conflicts})
        status = (
            CheckStatus.FAIL
            if profile.system.reject_foreign_desktop
            else CheckStatus.WARN
        )
        checks.append(
            Check(
                "desktop-conflict",
                "Existing desktop",
                status,
                ", ".join(providers),
                hint=(
                    "ZNERTIA expects a fresh Debian system without another desktop; "
                    "remove or explicitly override the existing desktop before installing"
                ),
            )
        )
    else:
        checks.append(
            Check(
                "desktop-conflict",
                "Existing desktop",
                CheckStatus.OK,
                "no conflicting desktop session files detected",
            )
        )

    if facts.hyprland_sessions:
        checks.append(
            Check(
                "hyprland-session",
                "Hyprland session",
                CheckStatus.OK,
                ", ".join(session.name for session in facts.hyprland_sessions),
            )
        )
    else:
        checks.append(
            Check(
                "hyprland-session",
                "Hyprland session",
                CheckStatus.WARN,
                "no Hyprland Wayland session entry found",
                hint="Stage E must install a graphical session entry",
            )
        )

    if facts.existing_install:
        checks.append(
            Check(
                "existing-install",
                "Existing ZNERTIA install",
                CheckStatus.WARN,
                facts.existing_install,
                hint="repair and upgrade mode is not implemented in this build",
            )
        )
    else:
        checks.append(
            Check(
                "existing-install",
                "Existing ZNERTIA install",
                CheckStatus.OK,
                "none detected",
            )
        )

    # -- hardware profile ---------------------------------------------------
    hardware_bits: list[str] = []
    if facts.gpu_vendors:
        hardware_bits.append("GPU: " + ", ".join(facts.gpu_vendors))
    if facts.backlights:
        hardware_bits.append("backlight: " + ", ".join(facts.backlights))
    if facts.batteries:
        hardware_bits.append("battery: " + ", ".join(facts.batteries))
    if hardware_bits:
        checks.append(
            Check(
                "hardware",
                "Hardware profile",
                CheckStatus.OK,
                "; ".join(hardware_bits),
            )
        )
    else:
        checks.append(
            Check(
                "hardware",
                "Hardware profile",
                CheckStatus.WARN,
                "no GPU, backlight, or battery information detected",
                hint="machine-local profile values may need manual confirmation",
            )
        )

    return PreflightReport(checks=checks, facts=facts, profile=profile)


def print_report(report: PreflightReport, logger: Logger) -> None:
    logger.section("ZNERTIA installer - Stage A preflight")
    for check in report.checks:
        message = f"{check.title}: {check.summary}"
        if check.status is CheckStatus.FAIL:
            logger.error(message)
            if check.hint:
                logger.plain(f"       {check.hint}")
        elif check.status is CheckStatus.WARN:
            logger.warn(message)
            if check.hint:
                logger.plain(f"       {check.hint}")
        elif check.status is CheckStatus.SKIP:
            logger.info(f"[SKIP] {message}")
        else:
            logger.ok(message)

    logger.plain()
    if report.fatal:
        failed = sum(1 for check in report.checks if check.status is CheckStatus.FAIL)
        logger.error(f"Preflight failed: {failed} blocking check(s). No changes were made.")
    else:
        warnings = len(report.warnings)
        suffix = f" with {warnings} warning(s)" if warnings else ""
        logger.ok(f"Preflight passed{suffix}. No system changes were made.")


def run_preflight(
    *,
    privileges: Privileges,
    runner: Runner,
    profile: Profile,
    state_dir: Path,
    logger: Logger,
    root: Path = Path("/"),
    network_probe: Callable[[str, int, float], bool] = hardware.network_probe,
    disk_path: Path | None = None,
    offline: bool = False,
    payload_path: Path | None = None,
    repo_root: Path | None = None,
) -> PreflightReport:
    facts = collect_facts(
        privileges=privileges,
        runner=runner,
        profile=profile,
        state_dir=state_dir,
        root=root,
        network_probe=network_probe,
        disk_path=disk_path,
        offline=offline,
        payload_path=payload_path,
        repo_root=repo_root,
    )
    report = evaluate(facts, profile)
    print_report(report, logger)
    return report
