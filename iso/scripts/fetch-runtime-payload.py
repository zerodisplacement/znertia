#!/usr/bin/env python3
"""Fetch and verify the ISO offline runtime payload.

Every runtime and font archive declared in ``bootstrap/upstream.toml`` is
downloaded at ISO build time, verified against its pinned SHA-256, and staged
under ``<output-dir>/<archive-name>`` for the live image payload at
``/opt/znertia/payload/runtime``. The live installer only reads these local
archives; it never downloads runtimes.

A shared cache directory can be supplied so repeated builds do not download
the same archives again. Cached files are re-verified before every use, and a
checksum mismatch fails closed instead of being silently replaced.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_REPO_ROOT = Path(__file__).resolve().parents[2]
CHUNK = 1024 * 1024
TIMEOUT = 180.0


def _load_specs(repo_root: Path):
    # Import helpers from the checkout containing this script; --repo-root
    # selects the manifest checkout.
    sys.path.insert(0, str(SCRIPT_REPO_ROOT))
    try:
        from installer.lib.payload import archive_name
        from installer.lib.upstream import UpstreamError, load_upstream
    except ImportError as exc:  # pragma: no cover - broken checkout
        raise SystemExit(f"fetch-runtime-payload: cannot import installer: {exc}")

    try:
        upstream = load_upstream(repo_root / "bootstrap" / "upstream.toml")
    except UpstreamError as exc:
        raise SystemExit(f"fetch-runtime-payload: {exc}")

    specs = []
    for spec in (*upstream.runtimes, *upstream.fonts):
        if not spec.verifiable:
            raise SystemExit(
                f"fetch-runtime-payload: {spec.name} {spec.version} lacks a source URL "
                "or pinned SHA-256 in bootstrap/upstream.toml"
            )
        name = archive_name(spec)
        if not name or "/" in name or "\\" in name or name in {".", ".."}:
            raise SystemExit(
                f"fetch-runtime-payload: invalid archive name for {spec.name}: {name!r}"
            )
        specs.append((spec, name))
    return specs


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _verify(path: Path, expected: str, label: str) -> bool:
    if not path.is_file() or path.stat().st_size <= 0:
        return False
    actual = sha256_file(path)
    if actual != expected.lower():
        raise SystemExit(
            f"fetch-runtime-payload: checksum mismatch for existing {label} "
            f"at {path}: expected {expected.lower()}, got {actual}"
        )
    return True


def _download(url: str, destination: Path, expected: str, label: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    digest = hashlib.sha256()
    request = urllib.request.Request(url, headers={"User-Agent": "znertia-iso-build"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    digest.update(chunk)
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
    except (urllib.error.URLError, OSError, ValueError) as exc:
        temporary.unlink(missing_ok=True)
        raise SystemExit(
            f"fetch-runtime-payload: cannot download {label} from {url}: {exc}"
        )
    actual = digest.hexdigest()
    if actual != expected.lower():
        temporary.unlink(missing_ok=True)
        raise SystemExit(
            f"fetch-runtime-payload: checksum mismatch for {label} from {url}: "
            f"expected {expected.lower()}, got {actual}"
        )
    os.replace(temporary, destination)


def _copy_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    try:
        shutil.copyfile(source, temporary)
        os.chmod(temporary, 0o644)
        os.replace(temporary, destination)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _fetch_one(spec, name: str, output_dir: Path, cache_dir: Path | None):
    expected = (spec.sha256 or "").lower()
    destination = output_dir / name
    if _verify(destination, expected, f"payload archive {name}"):
        return (name, "payload", expected)
    if cache_dir is not None:
        cached = cache_dir / name
        if _verify(cached, expected, f"cached archive {name}"):
            _copy_atomic(cached, destination)
            return (name, "cache", expected)
        cached.parent.mkdir(parents=True, exist_ok=True)
        _download(spec.url or "", cached, expected, spec.name)
        _copy_atomic(cached, destination)
        return (name, "download", expected)
    _download(spec.url or "", destination, expected, spec.name)
    return (name, "download", expected)


def fetch_all(
    *,
    repo_root: Path,
    output_dir: Path,
    cache_dir: Path | None,
    workers: int = 4,
) -> list[tuple[str, str, str]]:
    specs = _load_specs(repo_root)
    output_dir.mkdir(parents=True, exist_ok=True)
    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
    # Downloads dominate build time and are independent per archive, so
    # fetch them concurrently. Verification stays fail-closed: the first
    # error (including SystemExit from checksum checks) aborts the build,
    # and results are reported in manifest order regardless of completion.
    from concurrent.futures import ThreadPoolExecutor

    def job(item):
        spec, name = item
        return _fetch_one(spec, name, output_dir, cache_dir)

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(specs) or 1))) as pool:
        futures = [pool.submit(job, item) for item in specs]
        results: list[tuple[str, str, str]] = []
        for future in futures:
            results.append(future.result())
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=SCRIPT_REPO_ROOT,
        help="ZNERTIA source checkout (default: repository containing this script)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="payload runtime directory inside the isolated build tree",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="optional archive cache outside the source tree",
    )
    args = parser.parse_args(argv)
    results = fetch_all(
        repo_root=args.repo_root.resolve(),
        output_dir=args.output_dir.resolve(),
        cache_dir=args.cache_dir.resolve() if args.cache_dir else None,
    )
    for name, source, expected in results:
        size = (args.output_dir / name).stat().st_size
        print(
            f"fetch-runtime-payload: {name} ({source}, {size} bytes, "
            f"sha256={expected})"
        )
    print(
        f"fetch-runtime-payload: {len(results)} verified archive(s) staged at "
        f"{args.output_dir}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
