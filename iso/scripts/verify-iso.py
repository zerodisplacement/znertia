#!/usr/bin/env python3
"""Verify a built ZNERTIA ISO and its SHA-256 checksum.

Checks performed:

* the ISO file exists and is non-empty;
* when a checksum file is supplied, the SHA-256 sidecar/listed digest matches;
* when ``xorriso`` is available, the ISO volume identifier is ``ZNERTIA`` and
  the required live boot files (kernel, initrd, squashfs, GRUB config and
  UEFI boot support) are present in the image listing.

The script does not boot the image and does not claim installation or runtime
acceptance. Use a disposable VM for that.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VOLUME_ID = "ZNERTIA"
REQUIRED_SUFFIXES = (
    "live/vmlinuz",
    "live/initrd.img",
)
REQUIRED_EXACT = (
    "live/filesystem.squashfs",
    "boot/grub/grub.cfg",
)
UEFI_MARKERS = (
    "boot/grub/efi.img",
    "boot/grub/x86_64-efi/",
    "EFI/BOOT/",
    "efi/boot/",
)
HYBRID_PLATFORMS = ("BIOS", "UEFI")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def read_checksum_file(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"checksum file is empty: {path}")
    line = text.splitlines()[0].strip()
    parts = line.split()
    if len(parts) == 1:
        return parts[0].lower(), ""
    if len(parts) < 2:
        raise ValueError(f"malformed checksum line: {line!r}")
    return parts[0].lower(), parts[1].lstrip("*")


def verify_checksum(iso: Path, checksum_path: Path) -> None:
    expected, listed_name = read_checksum_file(checksum_path)
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError(f"invalid SHA-256 in {checksum_path}: {expected!r}")
    actual = sha256_file(iso)
    if listed_name and Path(listed_name).name != iso.name:
        raise ValueError(
            f"checksum file names {listed_name!r}, not {iso.name!r}"
        )
    if actual != expected:
        raise ValueError(
            f"checksum mismatch for {iso}: expected {expected}, got {actual}"
        )


def _run(argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        text=True,
        capture_output=True,
        check=False,
    )


def inspect_iso(iso: Path, xorriso: str) -> None:
    info = _run([xorriso, "-indev", str(iso), "-pvd_info"])
    if info.returncode != 0:
        raise ValueError(f"xorriso could not read {iso}: {info.stderr.strip()}")
    if f"Volume Id    : {VOLUME_ID}" not in info.stdout and (
        f"Volume id: {VOLUME_ID}" not in info.stdout
    ):
        # Different xorriso versions label the field differently; fall back to
        # a permissive line match for the expected volume id.
        if not re.search(rf"Volume\s+Id\s*:\s*{re.escape(VOLUME_ID)}\b", info.stdout, re.I):
            raise ValueError(
                f"ISO volume id is not {VOLUME_ID!r}: {info.stdout.strip()}"
            )

    listing = _run([xorriso, "-indev", str(iso), "-find", "/", "-type", "f"])
    if listing.returncode != 0:
        raise ValueError(
            f"xorriso could not list {iso}: {listing.stderr.strip()}"
        )
    paths = set()
    for line in listing.stdout.splitlines():
        value = line.strip()
        if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
            value = value[1:-1]
        if value.startswith("/"):
            paths.add(value.lstrip("/"))
    if not paths:
        raise ValueError(f"xorriso returned an empty file listing for {iso}")

    missing: list[str] = []
    for exact in REQUIRED_EXACT:
        if exact not in paths:
            missing.append(exact)
    for prefix in REQUIRED_SUFFIXES:
        if not any(path.startswith(prefix) for path in paths):
            missing.append(prefix + "*")
    if not any(marker in "\n".join(sorted(paths)) for marker in UEFI_MARKERS):
        missing.append("UEFI boot support (efi.img or EFI/BOOT)")
    if missing:
        raise ValueError(
            "ISO is missing required live/UEFI path(s): " + ", ".join(missing)
        )

    report = _run(
        [
            xorriso,
            "-indev",
            str(iso),
            "-report_el_torito",
            "plain",
            "-report_system_area",
            "plain",
        ]
    )
    if report.returncode != 0:
        raise ValueError(
            f"xorriso could not inspect boot layout for {iso}: {report.stderr.strip()}"
        )
    report_text = report.stdout
    platforms: set[str] = set()
    for line in report_text.splitlines():
        match = re.search(r"El Torito boot img\s*:\s*\d+\s+(\S+)", line)
        if match:
            platforms.add(match.group(1).upper())
    missing_platforms = [
        platform for platform in HYBRID_PLATFORMS if platform not in platforms
    ]
    if missing_platforms:
        raise ValueError(
            "ISO is missing hybrid boot support: missing El Torito platform(s) "
            + ", ".join(missing_platforms)
        )
    has_mbr = any("MBR" in line for line in report_text.splitlines() if "System area summary" in line or "Boot record" in line)
    has_gpt = any("GPT" in line for line in report_text.splitlines() if "System area summary" in line or "Boot record" in line)
    has_efi_partition = "EFI boot partition" in report_text or (
        "GPT partition path" in report_text and "efi.img" in report_text
    )
    if "No System Area was loaded" in report_text or not (has_mbr and has_gpt and has_efi_partition):
        raise ValueError(
            "ISO is not a hybrid USB image: missing MBR/GPT EFI System Partition "
            "boot layout"
        )



SQUASHFS_REQUIRED = (
    "usr/share/znertia/installer/tui.py",
    "usr/share/znertia/installer/disk/install.py",
    "usr/share/znertia/installer/disk/target_setup.py",
    "usr/share/znertia/installer/disk/target_system.py",
    "usr/share/znertia/deploy/manifest.toml",
    "usr/share/znertia/bootstrap/upstream.toml",
    "usr/share/znertia/system/gtkgreet/gtkgreet-znertia",
    "usr/share/znertia/system/flatpak/flathub.flatpakrepo",
    "etc/flatpak/remotes.d/flathub.flatpakrepo",
    "usr/share/znertia/src/znertia-installer/bin/znertia-installer-window",
    "usr/share/znertia/src/znertia-installer/lib/znertia_installer/app.py",
    "usr/share/znertia/src/fastfetch/config.jsonc",
    "usr/share/znertia/src/btop/btop.conf",
    "usr/share/znertia/src/system-control/bin/open-bluetui",
    "usr/share/znertia/src/system-control/bin/znertia-update",
    "usr/share/znertia/src/bin/bluetui.template",
    "usr/share/znertia/src/bin/nmrs-tui.template",
    "usr/local/bin/znertia-installer-session",
    "opt/znertia/payload/repo/Packages",
    "opt/znertia/payload/repo/Release",
    "etc/greetd/config.toml",
    "usr/sbin/grub-install",
    "usr/lib/grub/x86_64-efi",
)


def inspect_squashfs(iso: Path, xorriso: str) -> None:
    unsquashfs = shutil.which("unsquashfs")
    if unsquashfs is None:
        raise ValueError("unsquashfs is required for --check-squashfs")
    with tempfile.TemporaryDirectory(prefix="znertia-verify-") as temp:
        squashfs = Path(temp) / "filesystem.squashfs"
        extract = _run(
            [
                xorriso,
                "-osirrox",
                "on",
                "-indev",
                str(iso),
                "-extract",
                "/live/filesystem.squashfs",
                str(squashfs),
            ]
        )
        if extract.returncode != 0 or not squashfs.is_file():
            raise ValueError(
                f"could not extract live/filesystem.squashfs: {extract.stderr.strip()}"
            )
        listing = _run([unsquashfs, "-ll", str(squashfs)])
        if listing.returncode != 0:
            raise ValueError(
                f"unsquashfs could not list filesystem.squashfs: {listing.stderr.strip()}"
            )
        paths: set[str] = set()
        for line in listing.stdout.splitlines():
            for token in line.split():
                if token.startswith("squashfs-root/"):
                    paths.add(token[len("squashfs-root/") :].lstrip("/"))
        if not paths:
            raise ValueError("unsquashfs returned an empty listing")
        missing = [path for path in SQUASHFS_REQUIRED if path not in paths and not any(p.startswith(path + "/") for p in paths)]
        if missing:
            raise ValueError(
                "squashfs is missing required installer/payload path(s): "
                + ", ".join(missing)
            )
        debs = [p for p in paths if p.endswith(".deb") and p.startswith("opt/znertia/payload/repo/")]
        if not debs:
            raise ValueError("offline payload repository contains no .deb archives")
        runtime = [
            p for p in paths if p.startswith("opt/znertia/payload/runtime/")
        ]
        if not runtime:
            raise ValueError("offline runtime payload directory is empty")
        config = _run(
            [
                unsquashfs,
                "-cat",
                str(squashfs),
                "etc/greetd/config.toml",
            ]
        )
        if config.returncode == 0 and config.stdout.strip():
            if "/usr/local/bin/znertia-installer-session" not in config.stdout:
                raise ValueError(
                    "live greetd config does not launch the ZNERTIA installer session"
                )
        print(
            f"verify-iso: squashfs OK ({len(paths)} entries, {len(debs)} payload .deb, "
            f"{len(runtime)} runtime archive entries)"
        )

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path, help="path to the built ISO image")
    parser.add_argument(
        "--checksum",
        type=Path,
        default=None,
        help="SHA-256 sidecar file to verify against the ISO",
    )
    parser.add_argument(
        "--skip-xorriso",
        action="store_true",
        help="skip ISO filesystem inspection (checksum/existence only)",
    )
    parser.add_argument(
        "--check-squashfs",
        action="store_true",
        help="extract and verify the live filesystem SquashFS contents",
    )
    args = parser.parse_args(argv)

    iso = args.iso
    try:
        if not iso.is_file():
            raise ValueError(f"ISO does not exist: {iso}")
        if iso.stat().st_size <= 0:
            raise ValueError(f"ISO is empty: {iso}")
        if args.checksum is not None:
            verify_checksum(iso, args.checksum)
            print(f"verify-iso: checksum OK ({args.checksum})")

        if not args.skip_xorriso:
            xorriso = shutil.which("xorriso")
            if xorriso is None:
                print(
                    "verify-iso: xorriso is unavailable; skipped ISO filesystem inspection",
                    file=sys.stderr,
                )
            else:
                inspect_iso(iso, xorriso)
                print(f"verify-iso: ISO structure OK ({iso})")
                if args.check_squashfs:
                    inspect_squashfs(iso, xorriso)
    except (OSError, ValueError) as exc:
        print(f"verify-iso: {exc}", file=sys.stderr)
        return 1
    print(f"verify-iso: OK ({iso}, {iso.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
