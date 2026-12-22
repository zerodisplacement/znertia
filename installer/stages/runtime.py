"""Stage C: verified user-local runtime installation.

Nothing is downloaded unless the upstream entry declares both a source URL and
a SHA-256 digest. Placeholder checksums fail closed before any network access.
Archives are extracted into a staging directory, checked for path traversal,
then moved into a versioned runtime root with an atomic ``current`` link.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from deploy.manifest import expand_path

from ..lib.errors import IntegrityError
from ..lib.log import Logger
from ..lib.payload import (
    DEFAULT_PAYLOAD_ROOT,
    RUNTIME_DIRNAME,
    archive_name,
)
from ..lib.runner import Runner
from ..lib.upstream import FontSpec, RuntimeSpec, UpstreamError, load_upstream

DOWNLOAD_TIMEOUT = 180.0
CHUNK = 1024 * 1024


@dataclass
class RuntimeReport:
    installed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    planned: list[str] = field(default_factory=list)
    unresolved: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stage": "runtime",
            "installed": list(self.installed),
            "skipped": list(self.skipped),
            "planned": list(self.planned),
            "unresolved": list(self.unresolved),
        }


def _archive_kind(spec: RuntimeSpec | FontSpec, url: str) -> str:
    if getattr(spec, "kind", "") == "raw-binary":
        return "raw"
    name = (spec.archive or url).lower()
    for suffix, kind in (
        (".tar.gz", "tar"),
        (".tgz", "tar"),
        (".tar.xz", "tar"),
        (".txz", "tar"),
        (".tar.bz2", "tar"),
        (".tbz2", "tar"),
        (".tar", "tar"),
        (".zip", "zip"),
    ):
        if name.endswith(suffix):
            return kind
    raise IntegrityError(
        f"unsupported archive format for {spec.name}: {spec.archive or url}"
    )


def _safe_relative(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise IntegrityError(f"unsafe archive member path: {name}")
    return path


def _extract_tar(
    archive: Path, destination: Path, *, strip_components: int = 0
) -> None:
    """Extract tar members under ``destination`` without trusting the archive.

    Members are written explicitly instead of handing a rebuilt ``TarInfo``
    list to ``extractall``: a rebuilt object loses ``offset_data``, so the
    reader would copy bytes from the wrong place in the archive. Symlinks are
    recreated only when their target stays inside the staging tree.
    """

    try:
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                relative = _safe_relative(member.name)
                parts = relative.parts[strip_components:]
                if not parts:
                    continue
                target = destination.joinpath(*parts)

                if member.issym():
                    link = PurePosixPath(member.linkname)
                    if link.is_absolute() or ".." in link.parts:
                        raise IntegrityError(
                            f"unsafe archive link target: {member.name} -> {member.linkname}"
                        )
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.is_symlink() or target.exists():
                        target.unlink()
                    target.symlink_to(member.linkname)
                    continue

                if member.islnk():
                    link = PurePosixPath(member.linkname)
                    if link.is_absolute() or ".." in link.parts:
                        raise IntegrityError(
                            f"unsafe archive link target: {member.name} -> {member.linkname}"
                        )
                    source_parts = link.parts[strip_components:]
                    if not source_parts:
                        continue
                    source = destination.joinpath(*source_parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
                    continue

                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue

                if not member.isfile():
                    # Devices, FIFOs, and other special entries are never
                    # needed by ZNERTIA runtimes.
                    continue

                source = tar.extractfile(member)
                if source is None:
                    raise IntegrityError(
                        f"cannot read archive member {member.name}"
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                with source, target.open("wb") as handle:
                    shutil.copyfileobj(source, handle)
                os.chmod(target, member.mode & 0o777)
    except (tarfile.TarError, OSError, ValueError) as exc:
        raise IntegrityError(f"cannot extract {archive.name}: {exc}") from exc


def _extract_zip(
    archive: Path, destination: Path, *, strip_components: int = 0
) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                relative = _safe_relative(info.filename)
                parts = relative.parts[strip_components:]
                if not parts:
                    continue
                target = destination.joinpath(*parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(info) as source, target.open("wb") as handle:
                    shutil.copyfileobj(source, handle)
                mode = (info.external_attr >> 16) & 0o777
                if mode:
                    os.chmod(target, mode)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise IntegrityError(f"cannot extract {archive.name}: {exc}") from exc


def extract_archive(
    archive: Path,
    destination: Path,
    *,
    kind: str,
    strip_components: int = 0,
) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if kind == "tar":
        _extract_tar(archive, destination, strip_components=strip_components)
    elif kind == "zip":
        _extract_zip(archive, destination, strip_components=strip_components)
    else:  # pragma: no cover - guarded by _archive_kind
        raise IntegrityError(f"unsupported archive kind {kind!r}")


def download_verified(
    url: str,
    expected_sha256: str,
    destination: Path,
    *,
    logger: Logger | None = None,
) -> Path:
    expected = expected_sha256.lower()
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise IntegrityError(f"invalid SHA-256 for {url}: {expected_sha256!r}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    temporary = destination.with_name(destination.name + ".part")
    request = urllib.request.Request(url, headers={"User-Agent": "znertia-installer"})
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
    except (urllib.error.URLError, OSError) as exc:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise IntegrityError(f"cannot download {url}: {exc}") from exc

    actual = digest.hexdigest()
    if actual != expected:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise IntegrityError(
            f"checksum mismatch for {url}: expected {expected}, got {actual}"
        )
    os.replace(temporary, destination)
    if logger is not None:
        logger.debug(f"verified {url} sha256={actual}")
    return destination


def verify_local_archive(
    archive: Path,
    expected_sha256: str,
    *,
    label: str | None = None,
) -> Path:
    """Verify a pre-fetched offline archive against its pinned SHA-256."""

    expected = expected_sha256.lower()
    if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
        raise IntegrityError(
            f"invalid SHA-256 for {label or archive.name}: {expected_sha256!r}"
        )
    if not archive.is_file():
        raise IntegrityError(
            f"offline archive is missing for {label or archive.name}: {archive}",
            hint="rebuild the ISO offline payload or pass a complete --payload-path",
        )
    digest = hashlib.sha256()
    try:
        with archive.open("rb") as handle:
            while True:
                chunk = handle.read(CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError as exc:
        raise IntegrityError(
            f"cannot read offline archive {archive}: {exc}"
        ) from exc
    actual = digest.hexdigest()
    if actual != expected:
        raise IntegrityError(
            f"checksum mismatch for offline archive {archive}: "
            f"expected {expected}, got {actual}"
        )
    return archive


def _replace_symlink(link: Path, target: Path) -> None:
    link.parent.mkdir(parents=True, exist_ok=True)
    temporary = link.with_name(link.name + ".znertia-new")
    try:
        temporary.unlink()
    except FileNotFoundError:
        pass
    os.symlink(str(target), temporary)
    os.replace(temporary, link)


def _find_file(root: Path, name: str) -> Path | None:
    direct = root / name
    if direct.is_file():
        return direct
    for candidate in sorted(root.rglob(name)):
        if candidate.is_file():
            return candidate
    return None


def _download_archive(
    spec: RuntimeSpec | FontSpec,
    cache_dir: Path,
    logger: Logger,
    *,
    local_archive: Path | None = None,
) -> tuple[Path, str]:
    if local_archive is not None:
        if not spec.sha256:
            raise IntegrityError(f"{spec.name} has no pinned SHA-256")
        verify_local_archive(local_archive, spec.sha256, label=spec.name)
        return local_archive, _archive_kind(spec, str(local_archive))
    url = spec.url or ""
    if not spec.sha256:
        raise IntegrityError(f"{spec.name} has no pinned SHA-256")
    archive_name = spec.archive or Path(url.split("?", 1)[0]).name
    if not archive_name:
        raise IntegrityError(f"no archive name for runtime {spec.name}")
    archive = download_verified(
        url, spec.sha256, cache_dir / archive_name, logger=logger
    )
    return archive, _archive_kind(spec, url)


def _extract_into(
    spec: RuntimeSpec | FontSpec, archive: Path, kind: str, staging: Path
) -> None:
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        extract_archive(
            archive,
            staging,
            kind=kind,
            strip_components=getattr(spec, "strip_components", 0),
        )
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _installed_binary_path(spec: RuntimeSpec, version: Path) -> Path:
    """Path of the command inside a versioned runtime directory."""

    if spec.kind == "binary-release":
        return version / "bin" / spec.command
    return version / spec.command


def _present_version_dir(spec: RuntimeSpec, home: Path) -> bool:
    root = expand_path(spec.install_root, home)
    version = root / spec.version
    binary = _installed_binary_path(spec, version)
    current = expand_path(spec.current_link, home)
    return binary.is_file() and (current.exists() or current.is_symlink())


def _already_present(spec: RuntimeSpec | FontSpec, home: Path) -> bool:
    if isinstance(spec, FontSpec):
        root = expand_path(spec.install_root, home)
        return root.is_dir() and any(root.rglob("*.ttf"))
    if spec.kind == "provider":
        target = expand_path(spec.current_link, home)
        return target.is_file()
    return _present_version_dir(spec, home)


def _install_versioned(
    spec: RuntimeSpec,
    *,
    home: Path,
    cache_dir: Path,
    logger: Logger,
    local_archive: Path | None = None,
) -> None:
    root = expand_path(spec.install_root, home)
    version = root / spec.version
    current = expand_path(spec.current_link, home)
    expected_name = spec.binary or spec.command

    if version.exists():
        binary = _installed_binary_path(spec, version)
        if binary.is_file():
            _replace_symlink(current, version)
            logger.info(f"runtime already extracted: {spec.name} {spec.version}")
            return
        shutil.rmtree(version)

    archive, kind = _download_archive(
        spec, cache_dir, logger, local_archive=local_archive
    )
    staging = root / f".{spec.version}.znertia-new"
    _extract_into(spec, archive, kind, staging)
    try:
        binary = _find_file(staging, expected_name)
        if binary is None:
            raise IntegrityError(
                f"{spec.name} archive does not contain '{expected_name}'"
            )
        target_name = spec.command
        if spec.kind == "binary-release":
            target_name = spec.command
            if binary.parent.name != "bin":
                bin_dir = staging / "bin"
                bin_dir.mkdir(exist_ok=True)
                os.replace(binary, bin_dir / target_name)
        elif binary.name != target_name:
            os.replace(binary, staging / target_name)
        if spec.kind == "binary-release" and not (staging / "bin" / target_name).is_file():
            raise IntegrityError(
                f"{spec.name} archive does not provide bin/{target_name}"
            )
        installed = _installed_binary_path(spec, staging)
        if not installed.is_file():
            raise IntegrityError(
                f"{spec.name} archive did not produce {installed.name}"
            )
        # Upstream archives do not consistently mark binaries executable.
        os.chmod(installed, 0o755)
        root.mkdir(parents=True, exist_ok=True)
        os.replace(staging, version)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    _replace_symlink(current, version)
    logger.ok(f"installed runtime {spec.name} {spec.version}")


def _install_raw_binary(
    spec: RuntimeSpec,
    *,
    home: Path,
    cache_dir: Path,
    logger: Logger,
    local_archive: Path | None = None,
) -> None:
    """Install a directly-downloaded executable into its versioned directory."""

    root = expand_path(spec.install_root, home)
    version = root / spec.version
    current = expand_path(spec.current_link, home)
    if version.exists():
        binary = version / spec.command
        if binary.is_file():
            os.chmod(binary, 0o755)
            _replace_symlink(current, version)
            logger.info(f"runtime already installed: {spec.name} {spec.version}")
            return
        shutil.rmtree(version)

    archive, _kind = _download_archive(
        spec, cache_dir, logger, local_archive=local_archive
    )
    staging = root / f".{spec.version}.znertia-new"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    try:
        target = staging / spec.command
        shutil.copyfile(archive, target)
        os.chmod(target, 0o755)
        root.mkdir(parents=True, exist_ok=True)
        os.replace(staging, version)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _replace_symlink(current, version)
    logger.ok(f"installed runtime {spec.name} {spec.version}")


def _install_provider(
    spec: RuntimeSpec,
    *,
    home: Path,
    cache_dir: Path,
    logger: Logger,
    local_archive: Path | None = None,
) -> None:
    target = expand_path(spec.current_link, home)
    expected_name = spec.binary or spec.command
    archive, kind = _download_archive(
        spec, cache_dir, logger, local_archive=local_archive
    )
    staging = target.parent / f".{spec.name}.znertia-new"
    _extract_into(spec, archive, kind, staging)
    try:
        source = _find_file(staging, expected_name)
        if source is None:
            raise IntegrityError(
                f"{spec.name} archive does not contain '{expected_name}'"
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".znertia-new")
        shutil.copy2(source, temporary)
        os.chmod(temporary, 0o644)
        os.replace(temporary, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    logger.ok(f"installed provider {spec.name} -> {target}")


def install_runtime_spec(
    spec: RuntimeSpec,
    *,
    home: Path,
    cache_dir: Path,
    logger: Logger,
    local_archive: Path | None = None,
) -> None:
    if spec.kind == "provider":
        _install_provider(
            spec,
            home=home,
            cache_dir=cache_dir,
            logger=logger,
            local_archive=local_archive,
        )
        return
    if spec.kind == "raw-binary":
        _install_raw_binary(
            spec,
            home=home,
            cache_dir=cache_dir,
            logger=logger,
            local_archive=local_archive,
        )
        return
    if spec.kind in {"single-binary", "binary-release"}:
        _install_versioned(
            spec,
            home=home,
            cache_dir=cache_dir,
            logger=logger,
            local_archive=local_archive,
        )
        return
    raise IntegrityError(f"unknown runtime kind for {spec.name}: {spec.kind}")


def install_font_spec(
    spec: FontSpec,
    *,
    home: Path,
    cache_dir: Path,
    logger: Logger,
    local_archive: Path | None = None,
) -> bool:
    root = expand_path(spec.install_root, home)
    if root.is_dir() and any(root.rglob("*.ttf")):
        logger.info(f"font bundle already present: {spec.name}")
        return False
    archive, kind = _download_archive(
        spec, cache_dir, logger, local_archive=local_archive
    )
    staging = root.parent / f".{root.name}.znertia-new"
    _extract_into(spec, archive, kind, staging)
    try:
        if root.exists():
            if any(root.iterdir()):
                raise IntegrityError(
                    f"font destination exists but is not a usable bundle: {root}"
                )
            root.rmdir()
        root.parent.mkdir(parents=True, exist_ok=True)
        for font in staging.rglob("*.ttf"):
            os.chmod(font, 0o644)
        os.replace(staging, root)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    logger.ok(f"installed font bundle {spec.name}")
    return True


def _refresh_font_cache(
    *, home: Path, runner: Runner | None, logger: Logger
) -> None:
    fonts_root = home / ".local" / "share" / "fonts"
    if runner is not None:
        if runner.which("fc-cache") is None:
            raise IntegrityError(
                "fc-cache is not available; install the 'fontconfig' Debian package"
            )
        result = runner.run(
            ["fc-cache", "-f", str(fonts_root)],
            timeout=180.0,
        )
        if not result.ok:
            raise IntegrityError(
                "fc-cache failed: " + result.first_error_line,
                hint="run 'fc-cache -f' manually after the installation",
            )
    else:  # pragma: no cover - exercised through the installer runner
        import subprocess

        executable = shutil.which("fc-cache")
        if executable is None:
            raise IntegrityError(
                "fc-cache is not available; install the 'fontconfig' Debian package"
            )
        completed = subprocess.run(
            [executable, "-f", str(fonts_root)],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise IntegrityError(
                "fc-cache failed: " + (completed.stderr.strip() or "unknown error")
            )
    logger.ok("refreshed the user font cache")


def run_runtime(
    *,
    repo_root: Path,
    home: Path,
    logger: Logger,
    runner: Runner | None = None,
    dry_run: bool = False,
    offline: bool = False,
    payload_path: Path | None = None,
) -> RuntimeReport:
    try:
        upstream = load_upstream(repo_root / "bootstrap" / "upstream.toml")
    except UpstreamError as exc:
        raise IntegrityError(str(exc)) from exc

    report = RuntimeReport()
    pending: list[RuntimeSpec | FontSpec] = []
    for spec in (*upstream.runtimes, *upstream.fonts):
        if _already_present(spec, home):
            report.skipped.append(spec.name)
            continue
        if not spec.verifiable:
            report.unresolved.append(f"{spec.name} {spec.version}")
            continue
        pending.append(spec)

    if report.unresolved:
        raise IntegrityError(
            "runtime artifacts cannot be installed because their source URL or "
            "SHA-256 is not pinned: " + ", ".join(report.unresolved),
            hint=(
                "complete bootstrap/upstream.toml with verified upstream URLs and "
                "checksums; the installer will not download unverifiable code"
            ),
        )

    cache_dir = home / ".local" / "share" / "znertia" / "downloads"
    local_archives: dict[int, Path] = {}
    if offline:
        runtime_dir = (
            Path(payload_path) if payload_path is not None else DEFAULT_PAYLOAD_ROOT
        ) / RUNTIME_DIRNAME
        if not runtime_dir.is_dir():
            raise IntegrityError(
                f"offline runtime payload directory is missing: {runtime_dir}",
                hint="rebuild the ISO offline payload or pass a complete --payload-path",
            )
        # Verify every needed archive up front so a bad payload cannot leave a
        # partially installed runtime/font set.
        for spec in pending:
            name = archive_name(spec)
            if not name or "/" in name or "\\" in name or name in {".", ".."}:
                raise IntegrityError(
                    f"invalid offline archive name for {spec.name}: {name!r}"
                )
            archive = runtime_dir / name
            verify_local_archive(archive, spec.sha256, label=spec.name)
            local_archives[id(spec)] = archive
    fonts_installed = False
    for spec in pending:
        local_archive = local_archives.get(id(spec))
        if dry_run:
            report.planned.append(f"{spec.name} {spec.version}")
            continue
        if isinstance(spec, RuntimeSpec):
            install_runtime_spec(
                spec,
                home=home,
                cache_dir=cache_dir,
                logger=logger,
                local_archive=local_archive,
            )
        else:
            fonts_installed = (
                install_font_spec(
                    spec,
                    home=home,
                    cache_dir=cache_dir,
                    logger=logger,
                    local_archive=local_archive,
                )
                or fonts_installed
            )
        report.installed.append(spec.name)

    if not dry_run and fonts_installed:
        _refresh_font_cache(home=home, runner=runner, logger=logger)
    return report


__all__ = [
    "RuntimeReport",
    "download_verified",
    "extract_archive",
    "install_font_spec",
    "install_runtime_spec",
    "run_runtime",
    "verify_local_archive",
]
