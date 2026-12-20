from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
VERIFY = REPO_ROOT / "iso" / "scripts" / "verify-iso.py"
XORRISO = shutil.which("xorriso")


def make_iso(
    root: Path,
    iso: Path,
    *,
    include_uefi: bool = True,
    hybrid: bool = True,
) -> None:
    (root / "live").mkdir(parents=True, exist_ok=True)
    (root / "boot" / "grub").mkdir(parents=True, exist_ok=True)
    (root / "live" / "vmlinuz-6.12-amd64").write_bytes(b"kernel")
    (root / "live" / "initrd.img-6.12-amd64").write_bytes(b"initrd")
    (root / "live" / "filesystem.squashfs").write_bytes(b"squashfs")
    (root / "boot" / "grub" / "grub.cfg").write_text("set default=0\n", encoding="utf-8")
    if include_uefi:
        (root / "boot" / "grub" / "efi.img").write_bytes(b"\0" * 65536)
    command = [
        XORRISO,
        "-as",
        "mkisofs",
        "-R",
        "-J",
        "-V",
        "ZNERTIA",
    ]
    if hybrid and include_uefi:
        (root / "boot" / "grub" / "boot_hybrid.img").write_bytes(
            b"\xfa" + b"\0" * 511
        )
        (root / "boot" / "grub" / "grub_eltorito").write_bytes(b"\0" * 65536)
        command.extend(
            [
                "--grub2-boot-info",
                "--grub2-mbr",
                str(root / "boot" / "grub" / "boot_hybrid.img"),
                "-efi-boot-part",
                "--efi-boot-image",
                "-no-emul-boot",
                "-boot-load-size",
                "4",
                "-boot-info-table",
                "-b",
                "boot/grub/grub_eltorito",
                "-eltorito-alt-boot",
                "-e",
                "boot/grub/efi.img",
                "-no-emul-boot",
                "-isohybrid-gpt-basdat",
                "-isohybrid-apm-hfsplus",
            ]
        )
    command.extend(["-o", str(iso), str(root)])
    result = subprocess.run(
        command,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr or result.stdout)


@unittest.skipUnless(XORRISO, "xorriso is required for ISO verification tests")
class VerifyIsoTests(unittest.TestCase):
    def run_verify(self, iso: Path, *extra: str):
        return subprocess.run(
            [sys.executable, str(VERIFY), str(iso), *extra],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_valid_iso_and_checksum_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            iso = root / "znertia-amd64.hybrid.iso"
            make_iso(root / "iso-root", iso)
            checksum = root / "znertia-amd64.hybrid.iso.sha256"
            digest = hashlib.sha256(iso.read_bytes()).hexdigest()
            checksum.write_text(f"{digest}  {iso.name}\n", encoding="utf-8")
            completed = self.run_verify(iso, "--checksum", str(checksum))
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_tampered_checksum_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            iso = root / "znertia-amd64.hybrid.iso"
            make_iso(root / "iso-root", iso)
            checksum = root / "znertia-amd64.hybrid.iso.sha256"
            checksum.write_text(f"{'0' * 64}  {iso.name}\n", encoding="utf-8")
            completed = self.run_verify(iso, "--checksum", str(checksum))
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("checksum mismatch", completed.stderr)

    def test_missing_uefi_boot_support_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            iso = root / "znertia-amd64.hybrid.iso"
            make_iso(root / "iso-root", iso, include_uefi=False)
            completed = self.run_verify(iso)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("UEFI boot support", completed.stderr)

    def test_non_hybrid_iso_fails_usb_boot_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            iso = root / "znertia-amd64.hybrid.iso"
            make_iso(root / "iso-root", iso, hybrid=False)
            completed = self.run_verify(iso)
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("hybrid", completed.stderr)

    def test_missing_iso_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = self.run_verify(Path(tmp) / "missing.iso")
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("does not exist", completed.stderr)


if __name__ == "__main__":
    unittest.main()
