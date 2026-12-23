"""Btrfs snapshots and boot-integrated rollback.

Rollback semantics:

1. ``schedule_rollback()`` clones a read-only snapshot into a writable
   subvolume under ``@snapshots``, prepares its ``/etc/fstab`` root entry,
   installs a GRUB menuentry that boots that clone, makes it the default, and
   records a *pending* request. Nothing has been rolled back yet.
2. On the next boot, the installed ``znertia-rollback-verify.timer`` triggers
   ``znertia-rollback-verify.service`` (which calls ``verify_boot()``) after
   boot has had time to complete. Only when the running kernel command line
   and fstab point at the clone subvolume and the system has reached a healthy
   ``running`` state does the request become ``verified``. History and user
   status only report a successful rollback after that marker exists.
3. The verified clone stays the active root subvolume; the old ``@`` is left
   untouched as an archive. Future snapshots are taken from the running root,
   so repeated rollbacks continue to work.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence

from .packages import CommandResult, CommandRunner

SCHEMA_VERSION = 1
SNAPSHOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,80}$")
ROLLBACK_ID_RE = re.compile(r"^[a-f0-9]{6,32}$")
GRUB_SCRIPT_NAME = "09_znertia_rollback"
GRUB_DEFAULTS_NAME = "zz-znertia-rollback.cfg"
VERIFY_UNIT = "znertia-rollback-verify.service"
VERIFY_TIMER = "znertia-rollback-verify.timer"
ROLLBACK_TITLE_PREFIX = "ZNERTIA rollback"


class SnapshotError(RuntimeError):
    def __init__(self, message: str, *, recovery: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.recovery = recovery


@dataclass(frozen=True)
class SnapshotInfo:
    name: str
    path: str
    created_at: str
    transaction_id: str = ""
    readonly: bool = True
    revision: str = ""
    channel: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "created_at": self.created_at,
            "transaction_id": self.transaction_id,
            "readonly": self.readonly,
            "revision": self.revision,
            "channel": self.channel,
        }


@dataclass
class RollbackRequest:
    id: str
    snapshot: str
    clone: str
    clone_subvolume: str  # relative to Btrfs top level, e.g. @snapshots/name
    root_uuid: str
    kernel: str
    initrd: str
    created_at: str
    status: str = "pending"  # pending | verified
    boot_id: str = ""
    verified_at: str = ""
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "snapshot": self.snapshot,
            "clone": self.clone,
            "clone_subvolume": self.clone_subvolume,
            "root_uuid": self.root_uuid,
            "kernel": self.kernel,
            "initrd": self.initrd,
            "created_at": self.created_at,
            "status": self.status,
            "boot_id": self.boot_id,
            "verified_at": self.verified_at,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RollbackRequest":
        if data.get("schema_version") != SCHEMA_VERSION:
            raise SnapshotError("unsupported rollback request schema")
        return cls(
            id=str(data.get("id", "")),
            snapshot=str(data.get("snapshot", "")),
            clone=str(data.get("clone", "")),
            clone_subvolume=str(data.get("clone_subvolume", "")),
            root_uuid=str(data.get("root_uuid", "")),
            kernel=str(data.get("kernel", "")),
            initrd=str(data.get("initrd", "")),
            created_at=str(data.get("created_at", "")),
            status=str(data.get("status", "pending") or "pending"),
            boot_id=str(data.get("boot_id", "")),
            verified_at=str(data.get("verified_at", "")),
            message=str(data.get("message", "")),
        )


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _default_runner(
    argv: list[str], env: Mapping[str, str] | None, timeout: float
) -> CommandResult:
    import subprocess

    merged = dict(os.environ)
    if env:
        merged.update(env)
    try:
        completed = subprocess.run(
            argv,
            env=merged,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        return CommandResult(
            argv=tuple(argv),
            returncode=completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
    except FileNotFoundError as exc:
        return CommandResult(argv=tuple(argv), returncode=127, stderr=str(exc))
    except subprocess.TimeoutExpired:
        return CommandResult(argv=tuple(argv), returncode=124, stderr="command timed out")


def _atomic_write(path: Path, data: bytes, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temp = Path(temporary)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temp.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    _atomic_write(
        path,
        (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        0o600,
    )


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"cannot read snapshot state {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise SnapshotError(f"malformed snapshot state in {path}")
    return data


class SnapshotManager:
    def __init__(
        self,
        *,
        root: Path = Path("/"),
        state_dir: Path | None = None,
        run: CommandRunner | None = None,
        snapshots_rel: str = ".snapshots",
        root_subvolume: str = "@",
        snapshots_subvolume: str = "@snapshots",
    ) -> None:
        self.root = Path(root)
        self.state_dir = (
            Path(state_dir)
            if state_dir is not None
            else self.root / "var/lib/znertia"
        )
        self.run = run or _default_runner
        self.snapshots_rel = snapshots_rel
        self.root_subvolume = root_subvolume
        self.snapshots_subvolume = snapshots_subvolume
        self.snapshots_dir = self.root / snapshots_rel
        self.metadata_path = self.state_dir / "snapshots.json"
        self.request_path = self.state_dir / "rollback-request.json"
        self.history_path = self.state_dir / "rollback-history.json"

    # -- helpers -----------------------------------------------------------

    def _command(
        self,
        argv: list[str],
        *,
        action: str,
        timeout: float = 300.0,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        result = self.run(argv, env, timeout)
        if not result.ok:
            detail = (result.stderr.strip() or result.stdout.strip()).splitlines()
            message = detail[-1] if detail else f"exit {result.returncode}"
            raise SnapshotError(f"{action} failed: {message[:400]}")
        return result

    def root_filesystem(self) -> str:
        """Filesystem of the installed root, or "" if it cannot be determined.

        The installer records it in ``install.json``; fall back to the live
        mount table for systems installed before that field existed. This is
        what lets the updater branch: snapshot/rollback exist only on Btrfs.
        """
        install_json = _read_json(self.state_dir / "install.json")
        recorded = str(install_json.get("filesystem", "")).strip().lower()
        if recorded:
            return recorded
        try:
            for line in Path("/proc/mounts").read_text(encoding="utf-8").splitlines():
                fields = line.split()
                if len(fields) >= 3 and fields[1] == "/":
                    return fields[2].strip().lower()
        except OSError:
            pass
        return ""

    def _install_profile(self) -> dict[str, str]:
        install_json = _read_json(self.state_dir / "install.json")
        result: dict[str, str] = {}
        for key, default in (
            ("filesystem", ""),
            ("encryption", "none"),
            ("raid_level", "none"),
        ):
            value = str(install_json.get(key, default) or default).strip().lower()
            result[key] = value or default
        return result

    def rollback_unavailable_reason(self) -> str:
        """Human reason boot rollback is unavailable, or "" when supported.

        The generated GRUB menuentry only knows how to search a plain Btrfs
        filesystem UUID. LUKS roots hide that filesystem behind cryptsetup and
        RAID1 roots require md assembly before GRUB can read Btrfs; scheduling
        either entry could leave the next boot pointing at an unreadable root.
        Refuse boot rollback there and keep file-level recovery available.
        """
        profile = self._install_profile()
        filesystem = profile.get("filesystem", "") or self.root_filesystem()
        if filesystem != "btrfs":
            return f"root filesystem is {filesystem or 'unknown'}; boot rollback requires Btrfs"
        encryption = profile.get("encryption", "none")
        if encryption not in {"", "none"}:
            return (
                f"root is {encryption}-encrypted; boot rollback GRUB entries are "
                "unsupported for encrypted roots"
            )
        raid = profile.get("raid_level", "none")
        if raid not in {"", "none"}:
            return (
                f"root uses RAID level {raid}; boot rollback GRUB entries are "
                "unsupported for RAID roots"
            )
        return ""

    def available(self) -> bool:
        # A present btrfs binary does not mean the root filesystem *is* Btrfs
        # (ext4 installs also ship btrfs-progs). Require a supported Btrfs root
        # first, then verify the tooling actually works.
        if self.root_filesystem() != "btrfs":
            return False
        if self.rollback_unavailable_reason():
            return False
        try:
            result = self.run(["btrfs", "--version"], None, 10.0)
        except Exception:  # noqa: BLE001 - probe must not crash
            return False
        return result.ok

    def _metadata(self) -> dict[str, Any]:
        data = _read_json(self.metadata_path)
        if not data:
            return {"schema_version": SCHEMA_VERSION, "snapshots": {}}
        if data.get("schema_version") != SCHEMA_VERSION or not isinstance(data.get("snapshots"), dict):
            raise SnapshotError(f"malformed snapshot metadata {self.metadata_path}")
        return data

    def _save_metadata(self, data: Mapping[str, Any]) -> None:
        _atomic_write_json(self.metadata_path, data)

    # -- snapshots ---------------------------------------------------------

    def create(
        self,
        name: str,
        *,
        transaction_id: str = "",
        source: Path | None = None,
        revision: str = "",
        channel: str = "",
    ) -> SnapshotInfo:
        if not SNAPSHOT_NAME_RE.fullmatch(name):
            raise SnapshotError(f"invalid snapshot name {name!r}")
        snapshots_dir = self.snapshots_dir
        snapshots_dir.mkdir(parents=True, exist_ok=True)
        if self.root == Path("/"):
            source_path = Path("/") if source is None else source
        else:
            source_path = source if source is not None else self.root
        destination = snapshots_dir / name
        if destination.exists():
            raise SnapshotError(f"snapshot already exists: {name}")
        metadata = self._metadata()
        # Record an in-progress entry before the command so a crash can be
        # identified and cleaned up by recovery.
        metadata["snapshots"][name] = {
            "name": name,
            "path": str(destination),
            "created_at": _now(),
            "transaction_id": transaction_id,
            "readonly": True,
            "revision": revision,
            "channel": channel,
            "status": "creating",
        }
        self._save_metadata(metadata)
        try:
            self._command(
                [
                    "btrfs",
                    "subvolume",
                    "snapshot",
                    "-r",
                    str(source_path),
                    str(destination),
                ],
                action=f"create snapshot {name}",
                timeout=600.0,
            )
        except BaseException:
            metadata["snapshots"].pop(name, None)
            self._save_metadata(metadata)
            raise
        metadata["snapshots"][name]["status"] = "ready"
        self._save_metadata(metadata)
        return SnapshotInfo(
            name=name,
            path=str(destination),
            created_at=str(metadata["snapshots"][name]["created_at"]),
            transaction_id=transaction_id,
            readonly=True,
            revision=revision,
            channel=channel,
        )

    def remove_partial(self, name: str) -> bool:
        """Delete a partial snapshot created for an interrupted transaction."""

        if not SNAPSHOT_NAME_RE.fullmatch(name):
            raise SnapshotError(f"invalid snapshot name {name!r}")
        metadata = self._metadata()
        entry = metadata["snapshots"].get(name)
        if not isinstance(entry, dict) or entry.get("status") == "ready":
            return False
        destination = self.snapshots_dir / name
        if destination.exists():
            self._command(
                ["btrfs", "subvolume", "delete", str(destination)],
                action=f"delete partial snapshot {name}",
            )
        metadata["snapshots"].pop(name, None)
        self._save_metadata(metadata)
        return True

    def list(self) -> list[SnapshotInfo]:
        metadata = self._metadata()
        snapshots = metadata.get("snapshots", {})
        result: list[SnapshotInfo] = []
        for name in sorted(snapshots):
            entry = snapshots[name]
            if not isinstance(entry, dict) or entry.get("status") != "ready":
                continue
            result.append(
                SnapshotInfo(
                    name=name,
                    path=str(entry.get("path", self.snapshots_dir / name)),
                    created_at=str(entry.get("created_at", "")),
                    transaction_id=str(entry.get("transaction_id", "")),
                    readonly=True,
                    revision=str(entry.get("revision", "") or ""),
                    channel=str(entry.get("channel", "") or ""),
                )
            )
        return result

    def delete(self, name: str) -> None:
        if not SNAPSHOT_NAME_RE.fullmatch(name):
            raise SnapshotError(f"invalid snapshot name {name!r}")
        metadata = self._metadata()
        if name not in metadata.get("snapshots", {}):
            raise SnapshotError(f"snapshot not found: {name}")
        destination = self.snapshots_dir / name
        if destination.exists():
            self._command(
                ["btrfs", "subvolume", "delete", str(destination)],
                action=f"delete snapshot {name}",
            )
        metadata["snapshots"].pop(name, None)
        self._save_metadata(metadata)

    # -- rollback preparation ---------------------------------------------

    def _discover_kernel(self) -> tuple[str, str]:
        boot = self.root / "boot"
        kernels = sorted(
            (path for path in boot.glob("vmlinuz-*") if path.is_file()),
            key=lambda path: path.name,
        )
        if not kernels:
            raise SnapshotError("cannot schedule rollback: no /boot/vmlinuz-* kernel found")
        kernel = kernels[-1]
        version = kernel.name.removeprefix("vmlinuz-")
        initrd = boot / f"initrd.img-{version}"
        if not initrd.is_file():
            raise SnapshotError(f"cannot schedule rollback: missing {initrd}")
        return f"/boot/{kernel.name}", f"/boot/{initrd.name}"

    def _root_uuid(self) -> str:
        fstab = self.root / "etc/fstab"
        try:
            lines = fstab.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError as exc:
            raise SnapshotError(f"cannot read /etc/fstab: {exc}") from exc
        for line in lines:
            fields = line.split()
            if len(fields) >= 4 and fields[1] == "/" and fields[2] == "btrfs":
                if fields[0].startswith("UUID="):
                    return fields[0].removeprefix("UUID=")
        raise SnapshotError("cannot determine root btrfs UUID from /etc/fstab")

    def _render_grub_script(self, request: RollbackRequest) -> str:
        title = f"{ROLLBACK_TITLE_PREFIX} {request.id}"
        return (
            "#!/bin/sh\n"
            "exec tail -n +3 $0\n"
            f"menuentry '{title}' --class znertia {{ \n"
            f"    search --no-floppy --fs-uuid --set=root {request.root_uuid}\n"
            f"    linux {request.kernel} root=UUID={request.root_uuid} ro "
            f"rootflags=subvol={request.clone_subvolume} quiet splash\n"
            f"    initrd {request.initrd}\n"
            "}\n"
        )

    def _render_grub_defaults(self, request: RollbackRequest) -> str:
        return (
            "# ZNERTIA boot-integrated rollback (managed; removed by verified boot)\n"
            f'GRUB_DEFAULT="{ROLLBACK_TITLE_PREFIX} {request.id}"\n'
        )

    def _prepare_clone_fstab(self, request: RollbackRequest) -> None:
        """Mount the writable clone and point its root fstab entry at itself."""

        prep = self.state_dir / "rollback-prep"
        prep.mkdir(parents=True, exist_ok=True)
        clone_abs = self.snapshots_dir / request.clone
        if self.root != Path("/"):
            # Unit-test roots have no real mount namespace. The clone's fstab
            # lives under the snapshots directory directly.
            clone_root = clone_abs
        else:
            self._command(
                [
                    "mount",
                    "-t",
                    "btrfs",
                    "-o",
                    f"subvol={self.snapshots_subvolume}/{request.clone}",
                    f"UUID={request.root_uuid}",
                    str(prep),
                ],
                action="mount rollback clone for preparation",
            )
            clone_root = prep
        try:
            fstab = clone_root / "etc/fstab"
            if not fstab.is_file():
                raise SnapshotError("rollback clone has no /etc/fstab")
            lines = fstab.read_text(encoding="utf-8").splitlines()
            updated: list[str] = []
            found = False
            for line in lines:
                fields = line.split()
                if len(fields) >= 4 and fields[1] == "/" and fields[2] == "btrfs":
                    options = [item for item in fields[3].split(",") if item and not item.startswith("subvol=")]
                    options.insert(0, f"subvol={request.clone_subvolume}")
                    fields[3] = ",".join(options)
                    updated.append(" ".join(fields))
                    found = True
                else:
                    updated.append(line)
            if not found:
                raise SnapshotError("rollback clone /etc/fstab has no root btrfs entry")
            _atomic_write(
                fstab,
                ("\n".join(updated) + "\n").encode("utf-8"),
                0o644,
            )
        finally:
            if self.root == Path("/"):
                self._command(["umount", str(prep)], action="unmount rollback clone")

    def schedule_rollback(
        self, snapshot: str, *, rollback_id: str | None = None
    ) -> RollbackRequest:
        if not SNAPSHOT_NAME_RE.fullmatch(snapshot):
            raise SnapshotError(f"invalid snapshot name {snapshot!r}")
        unsupported = self.rollback_unavailable_reason()
        if unsupported:
            raise SnapshotError(
                f"boot rollback is unavailable: {unsupported}",
                recovery=(
                    "Use file-level recover for configuration changes, or "
                    "reinstall/recover the system manually; no GRUB default was changed."
                ),
            )
        metadata = self._metadata()
        entry = metadata.get("snapshots", {}).get(snapshot)
        if not isinstance(entry, dict) or entry.get("status") != "ready":
            raise SnapshotError(f"snapshot not found or not complete: {snapshot}")
        snapshot_path = self.snapshots_dir / snapshot
        if not snapshot_path.exists():
            raise SnapshotError(f"snapshot directory missing: {snapshot_path}")
        pending = self._load_request()
        if pending is not None and pending.status == "pending":
            raise SnapshotError(
                "another rollback is already scheduled and awaiting reboot/verification",
                recovery="Reboot to verify the pending rollback before scheduling another.",
            )
        rid = (rollback_id or uuid.uuid4().hex[:12]).lower()
        if not ROLLBACK_ID_RE.fullmatch(rid):
            raise SnapshotError(f"invalid rollback id {rid!r}")
        clone = f"znertia-rollback-{rid}"
        clone_path = self.snapshots_dir / clone
        if clone_path.exists():
            raise SnapshotError(f"rollback clone already exists: {clone}")
        root_uuid = self._root_uuid()
        kernel, initrd = self._discover_kernel()
        request = RollbackRequest(
            id=rid,
            snapshot=snapshot,
            clone=clone,
            clone_subvolume=f"{self.snapshots_subvolume}/{clone}",
            root_uuid=root_uuid,
            kernel=kernel,
            initrd=initrd,
            created_at=_now(),
            status="pending",
            message="Rollback scheduled; reboot required before it can be verified.",
        )
        self._command(
            [
                "btrfs",
                "subvolume",
                "snapshot",
                str(snapshot_path),
                str(clone_path),
            ],
            action=f"create writable rollback clone {clone}",
            timeout=600.0,
        )
        try:
            self._prepare_clone_fstab(request)
            grub_dir = self.root / "etc/grub.d"
            grub_dir.mkdir(parents=True, exist_ok=True)
            script = grub_dir / GRUB_SCRIPT_NAME
            _atomic_write(script, self._render_grub_script(request).encode("utf-8"), 0o755)
            defaults_dir = self.root / "etc/default/grub.d"
            defaults_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write(
                defaults_dir / GRUB_DEFAULTS_NAME,
                self._render_grub_defaults(request).encode("utf-8"),
                0o644,
            )
            # Enable a post-boot timer rather than a boot-blocking service:
            # ``systemctl is-system-running`` reports ``starting`` until the
            # boot transaction completes, so verification must run after it.
            wants = self.root / "etc/systemd/system/timers.target.wants"
            wants.mkdir(parents=True, exist_ok=True)
            unit = self.root / "etc/systemd/system" / VERIFY_UNIT
            timer = self.root / "etc/systemd/system" / VERIFY_TIMER
            if not unit.is_file():
                raise SnapshotError(f"rollback verification unit is missing: {unit}")
            if not timer.is_file():
                raise SnapshotError(f"rollback verification timer is missing: {timer}")
            link = wants / VERIFY_TIMER
            if link.is_symlink() or link.exists():
                link.unlink()
            os.symlink(f"/etc/systemd/system/{VERIFY_TIMER}", link)
            self._command(["update-grub"], action="regenerate GRUB for rollback", timeout=300.0)
        except BaseException:
            # Roll back the scheduling side effects; a half-scheduled boot
            # would be unsafe. The snapshot itself is kept.
            self._remove_scheduled_artifacts()
            try:
                self._command(
                    ["btrfs", "subvolume", "delete", str(clone_path)],
                    action="remove unused rollback clone",
                )
            except SnapshotError:
                pass
            raise
        _atomic_write_json(self.request_path, request.to_dict())
        return request

    def _remove_scheduled_artifacts(self) -> None:
        (self.root / "etc/grub.d" / GRUB_SCRIPT_NAME).unlink(missing_ok=True)
        (self.root / "etc/default/grub.d" / GRUB_DEFAULTS_NAME).unlink(missing_ok=True)
        timer_link = self.root / "etc/systemd/system/timers.target.wants" / VERIFY_TIMER
        timer_link.unlink(missing_ok=True)

    def _load_request(self) -> RollbackRequest | None:
        if not self.request_path.is_file():
            return None
        data = _read_json(self.request_path)
        if not data:
            return None
        return RollbackRequest.from_dict(data)

    def rollback_status(self) -> dict[str, Any]:
        request = self._load_request()
        if request is None:
            return {"status": "none", "verified": False}
        data = request.to_dict()
        data["verified"] = request.status == "verified"
        return data

    def _system_running(self) -> tuple[bool, str]:
        result = self.run(["systemctl", "is-system-running"], None, 15.0)
        state = (result.stdout.strip() or result.stderr.strip()).lower()
        return result.ok and state == "running", state

    def _current_boot_id(self) -> str:
        boot_file = self.root / "proc/sys/kernel/random/boot_id"
        try:
            return boot_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _read_cmdline(self) -> str:
        cmdline = self.root / "proc/cmdline"
        try:
            return cmdline.read_text(encoding="utf-8", errors="replace").strip()
        except OSError as exc:
            raise SnapshotError(f"cannot read /proc/cmdline: {exc}") from exc

    @staticmethod
    def _cmdline_subvolume(cmdline: str) -> str:
        for token in cmdline.split():
            if token.startswith("rootflags="):
                flags = token.removeprefix("rootflags=").strip("\"'")
                for item in flags.split(","):
                    if item.startswith("subvol="):
                        return item.removeprefix("subvol=").lstrip("/")
        return ""

    def verify_boot(
        self,
        *,
        cmdline: str | None = None,
        system_state: str | None = None,
        boot_id: str | None = None,
    ) -> dict[str, Any]:
        """Verify (after reboot) that the scheduled rollback booted cleanly."""

        request = self._load_request()
        if request is None:
            return {"verified": False, "status": "none"}
        if request.status == "verified":
            return {
                "verified": True,
                "status": "verified",
                "id": request.id,
                "verified_at": request.verified_at,
                "boot_id": request.boot_id,
                "clone_subvolume": request.clone_subvolume,
            }
        expected = request.clone_subvolume.lstrip("/")
        actual_cmdline = self._read_cmdline() if cmdline is None else cmdline
        actual_subvol = self._cmdline_subvolume(actual_cmdline)
        if actual_subvol != expected:
            raise SnapshotError(
                "current boot is not the scheduled rollback subvolume: "
                f"cmdline has subvol={actual_subvol or 'unset'}, expected {expected}; "
                "rollback is NOT verified",
                recovery="Boot the rollback entry (or the normal entry) and verify again; rollback remains pending.",
            )
        if not (self.snapshots_dir / request.clone).is_dir():
            raise SnapshotError(
                f"rollback clone subvolume is missing: {request.clone}; rollback NOT verified"
            )
        fstab_path = self.root / "etc/fstab"
        try:
            fstab_text = fstab_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SnapshotError(f"cannot read running /etc/fstab: {exc}") from exc
        if f"subvol={expected}" not in fstab_text:
            raise SnapshotError(
                f"running /etc/fstab does not point at {expected}; rollback NOT verified",
                recovery="Boot the rollback entry again; do not record success until fstab matches.",
            )
        if system_state is None:
            healthy, observed = self._system_running()
            if not healthy:
                raise SnapshotError(
                    f"system state is {observed or 'unknown'}, not running; rollback NOT verified",
                    recovery="Resolve failed units or schedule rollback again; pending request retained.",
                )
        elif system_state != "running":
            raise SnapshotError(
                f"system state is {system_state}, not running; rollback NOT verified"
            )
        request.status = "verified"
        request.boot_id = boot_id if boot_id is not None else self._current_boot_id()
        request.verified_at = _now()
        request.message = "Rollback boot verified."
        _atomic_write_json(self.request_path, request.to_dict())
        history = _read_json(self.history_path)
        entries = history.get("history", []) if isinstance(history.get("history"), list) else []
        entries.append(
            {
                "id": request.id,
                "snapshot": request.snapshot,
                "clone_subvolume": request.clone_subvolume,
                "verified_at": request.verified_at,
                "boot_id": request.boot_id,
            }
        )
        _atomic_write_json(
            self.history_path,
            {"schema_version": SCHEMA_VERSION, "history": entries[-50:]},
        )
        # Verification is complete; do not schedule the timer again on later
        # boots. A future rollback re-enables it when scheduled.
        timer_link = self.root / "etc/systemd/system/timers.target.wants" / VERIFY_TIMER
        timer_link.unlink(missing_ok=True)
        # Keep the verified clone as the default boot entry; update the title
        # so future grub updates still select it deterministically.
        script = self.root / "etc/grub.d" / GRUB_SCRIPT_NAME
        if script.is_file():
            new_title = f"{ROLLBACK_TITLE_PREFIX} {request.id} verified"
            text = self._render_grub_script(request).replace(
                f"menuentry '{ROLLBACK_TITLE_PREFIX} {request.id}'",
                f"menuentry '{new_title}'",
            )
            _atomic_write(script, text.encode("utf-8"), 0o755)
            _atomic_write(
                self.root / "etc/default/grub.d" / GRUB_DEFAULTS_NAME,
                (
                    "# ZNERTIA boot-integrated rollback (verified)\n"
                    f'GRUB_DEFAULT="{new_title}"\n'
                ).encode("utf-8"),
                0o644,
            )
            self._command(["update-grub"], action="retain verified rollback GRUB entry", timeout=300.0)
        return {
            "verified": True,
            "status": "verified",
            "id": request.id,
            "snapshot": request.snapshot,
            "clone_subvolume": request.clone_subvolume,
            "verified_at": request.verified_at,
            "boot_id": request.boot_id,
        }


__all__ = [
    "RollbackRequest",
    "SCHEMA_VERSION",
    "SnapshotError",
    "SnapshotInfo",
    "SnapshotManager",
]
