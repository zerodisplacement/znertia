"""Flatpak backend for Flathub applications."""

from __future__ import annotations

import gzip
import pathlib
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import asdict
from typing import Iterable

from ..cache import load_json, save_json, log
from ..model import Package, Transaction
from ..runner import (
    CommandNotFound,
    CommandTimeout,
    first_error,
    run,
    run_interactive,
    which,
)
from .base import Backend, BackendError

CACHE_NAME = "flatpak-packages.json"
RUNTIME_CACHE_NAME = "flatpak-runtimes.json"
APPSTREAM_CACHE = "flatpak-appstream.json"
CACHE_TTL = 24 * 3600
APP_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
REMOTE_RE = re.compile(r"^[A-Za-z0-9._-]+$")
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

EXCLUDED_IDS = {
    "org.freedesktop.GlxInfo",
    "org.freedesktop.LinuxAudio.BaseExtension",
}
EXCLUDED_PLATFORM_SUFFIXES = {"GlxInfo", "ClInfo", "VaInfo", "VdpauInfo", "VulkanInfo"}


def clean_field(value: str) -> str:
    return (value or "").replace("\u00a0", " ").replace("\t", " ").strip()


def clean_size(value: str) -> str:
    """Normalize locale separators in Flatpak size fields.

    With LC_ALL=C, Flatpak renders non-breaking spaces as ``?``. Only replace
    a question mark that sits between digits, so real text is left alone.
    """

    return re.sub(r"(?<=\d)\?(?=[\dA-Za-z])", " ", clean_field(value))


def sanitize_packages(packages: list[Package]) -> list[Package]:
    """Normalize size fields loaded from an older cache."""

    for package in packages:
        package.download_size = clean_size(package.download_size)
        package.installed_size = clean_size(package.installed_size)
    return packages


def excluded_id(app_id: str) -> bool:
    if app_id.endswith(".BaseApp"):
        return True
    if app_id in EXCLUDED_IDS:
        return True
    if app_id.startswith("org.freedesktop.Platform."):
        suffix = app_id.rsplit(".", 1)[-1]
        if suffix in EXCLUDED_PLATFORM_SUFFIXES:
            return True
    return False


def branch_rank(branch: str) -> int:
    if branch == "stable":
        return 0
    if branch == "lts":
        return 1
    return 2


def choose_runtime_rows(rows: list[dict[str, str]]) -> dict[tuple[str, str], dict[str, str]]:
    """Deduplicate runtime refs by (id, branch).

    Dated runtime branches are distinct ABIs, not duplicate refs, so the
    application-specific stable/lts branch ranking is intentionally not used.
    Identical refs seen from more than one installation collapse to one row.
    """

    chosen: dict[tuple[str, str], dict[str, str]] = {}
    for row in rows:
        app_id = row.get("application", "")
        branch = row.get("branch", "")
        if not app_id or not branch:
            continue
        key = (app_id, branch)
        previous = chosen.get(key)
        if previous is None or (not previous.get("version") and row.get("version")):
            chosen[key] = row
    return chosen


def runtime_ref(package: Package) -> str:
    """Flatpak command-line ref for a runtime (empty arch selects the default)."""

    return f"{package.id}//{package.branch}" if package.branch else package.id


def runtime_from_row(row: dict[str, str], scope: str, origin: str) -> Package:
    app_id = row.get("application", "")
    return Package(
        backend="flatpak",
        id=app_id,
        name=row.get("name") or app_id,
        version=row.get("version", ""),
        section="",
        origin=origin,
        scope=scope,
        download_size=row.get("download_size", ""),
        installed_size=row.get("installed_size", ""),
        branch=row.get("branch", ""),
        kind="RUNTIME",
        extra={"runtime": True, "role": "RUNTIME", "low_level": True},
    )


def parse_remote_rows(output: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        while len(parts) < 6:
            parts.append("")
        rows.append(
            {
                "application": clean_field(parts[0]),
                "name": clean_field(parts[1]),
                "version": clean_field(parts[2]),
                "branch": clean_field(parts[3]),
                "download_size": clean_size(parts[4]),
                "installed_size": clean_size(parts[5]),
            }
        )
    return rows


def parse_installed_rows(output: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        while len(parts) < 6:
            parts.append("")
        rows.append(
            {
                "application": clean_field(parts[0]),
                "name": clean_field(parts[1]),
                "version": clean_field(parts[2]),
                "origin": clean_field(parts[3]),
                "installation": clean_field(parts[4]),
                "size": clean_size(parts[5]),
            }
        )
    return rows


def parse_update_rows(output: str) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        while len(parts) < 3:
            parts.append("")
        app_id = clean_field(parts[0])
        if app_id:
            rows[app_id] = {
                "version": clean_field(parts[1]),
                "branch": clean_field(parts[2]),
            }
    return rows


def _base_text(element: ET.Element, tag: str) -> str:
    for child in element.findall(tag):
        if child.get(XML_LANG) is None:
            return (child.text or "").strip()
    for child in element.findall(tag):
        return (child.text or "").strip()
    return ""


def parse_appstream(path: pathlib.Path) -> dict[str, dict[str, str]]:
    """Extract unlocalized desktop metadata from Flathub AppStream data."""

    metadata: dict[str, dict[str, str]] = {}
    if not path.exists():
        return metadata
    try:
        with gzip.open(path, "rb") as handle:
            for _event, element in ET.iterparse(handle, events=("end",)):
                if element.tag != "component" or element.get("type") != "desktop-application":
                    continue
                app_id = _base_text(element, "id")
                if not app_id:
                    element.clear()
                    continue
                description = ""
                desc_element = element.find("description")
                if desc_element is not None:
                    paragraphs = [
                        " ".join("".join(paragraph.itertext()).split())
                        for paragraph in desc_element.findall("p")
                    ]
                    description = "\n\n".join(p for p in paragraphs if p)
                    if not description:
                        description = " ".join("".join(desc_element.itertext()).split())
                developer = _base_text(element, "developer_name")
                developer_element = element.find("developer/name")
                if developer_element is not None and developer_element.text:
                    developer = developer_element.text.strip()
                categories = [
                    (category.text or "").strip()
                    for category in element.findall("categories/category")
                    if (category.text or "").strip()
                ]
                metadata[app_id] = {
                    "name": _base_text(element, "name"),
                    "summary": _base_text(element, "summary"),
                    "description": description,
                    "developer": developer,
                    "license": _base_text(element, "project_license"),
                    "homepage": _base_text(element, "url"),
                    "categories": ", ".join(categories),
                }
                element.clear()
    except Exception as exc:
        log(f"appstream parse failed for {path}: {exc}")
    return metadata


class FlatpakBackend(Backend):
    name = "flatpak"
    label = "FLATPAK"

    def __init__(self, remote: str = "flathub") -> None:
        self.remote = remote
        self.scope = ""
        self._packages: list[Package] = []
        self._by_id: dict[str, Package] = {}
        self._runtimes: list[Package] = []
        self._runtimes_by_id: dict[tuple[str, str], Package] = {}
        self._installed: list[Package] = []
        self._installed_runtimes: list[Package] = []
        self._updates: list[Package] = []
        self.warnings: list[str] = []
        self._appstream: dict[str, dict[str, str]] = {}

    def available(self) -> bool:
        return which("flatpak") is not None

    def unavailable_reason(self) -> str:
        return "flatpak is not installed"

    def _scope_args(self, scope: str) -> list[str]:
        return ["--user"] if scope == "user" else ["--system"]

    def _remote_exists(self, scope: str) -> bool:
        try:
            result = run(
                ["flatpak", "remotes", *self._scope_args(scope), "--columns=name"],
                timeout=20,
            )
        except Exception:
            return False
        return any(line.strip() == self.remote for line in result.stdout.splitlines())

    def _detect_scope(self) -> str:
        if self._remote_exists("user"):
            return "user"
        if self._remote_exists("system"):
            return "system"
        raise BackendError(
            f"Flatpak remote '{self.remote}' was not found in the user or system installation"
        )

    def _appstream_candidates(self, scope: str) -> list[pathlib.Path]:
        arch = "x86_64"
        try:
            arch_result = run(["flatpak", "--default-arch"], timeout=10)
            arch = arch_result.stdout.strip() or arch
        except Exception:
            pass
        bases = [pathlib.Path.home() / ".local" / "share" / "flatpak"]
        if scope != "system":
            # A freshly added user remote has no AppStream copy until the first
            # metadata refresh; the system copy describes the same Flathub IDs.
            bases.append(pathlib.Path("/var/lib/flatpak"))
        else:
            bases.insert(0, pathlib.Path("/var/lib/flatpak"))
        return [
            base / "appstream" / self.remote / arch / "active" / "appstream.xml.gz"
            for base in bases
        ]

    def _load_appstream(self, scope: str, refresh: bool) -> dict[str, dict[str, str]]:
        path = next((candidate for candidate in self._appstream_candidates(scope) if candidate.exists()), None)
        if path is None:
            return {}
        try:
            source_mtime = path.stat().st_mtime
        except OSError:
            source_mtime = 0.0
        cached = load_json(APPSTREAM_CACHE)
        if (
            not refresh
            and cached
            and cached.get("source_path") == str(path)
            and cached.get("source_mtime") == source_mtime
            and isinstance(cached.get("apps"), dict)
        ):
            return cached["apps"]
        metadata = parse_appstream(path)
        save_json(
            APPSTREAM_CACHE,
            {"source_path": str(path), "source_mtime": source_mtime, "apps": metadata},
        )
        log(f"flatpak appstream parsed: {len(metadata)} applications from {path}")
        return metadata

    def _remote_ls(self, scope: str, *, cached: bool = False, kind: str = "--app") -> str:
        argv = [
            "flatpak",
            "remote-ls",
            *self._scope_args(scope),
            kind,
        ]
        if cached:
            argv.append("--cached")
        argv.extend(
            [
                "--columns=application,name,version,branch,download-size,installed-size",
                self.remote,
            ]
        )
        try:
            result = run(argv, timeout=90)
        except (CommandNotFound, CommandTimeout) as exc:
            raise BackendError(str(exc)) from exc
        if result.returncode != 0:
            raise BackendError(f"Flatpak catalogue error: {first_error(result.stderr)}")
        return result.stdout

    def _updates_ls(self, scope: str, *, cached: bool = False) -> str:
        argv = [
            "flatpak",
            "remote-ls",
            *self._scope_args(scope),
            "--app",
            "--updates",
        ]
        if cached:
            argv.append("--cached")
        argv.extend(["--columns=application,version,branch", self.remote])
        try:
            result = run(argv, timeout=90)
        except (CommandNotFound, CommandTimeout) as exc:
            raise BackendError(str(exc)) from exc
        if result.returncode != 0:
            raise BackendError(f"Flatpak update query error: {first_error(result.stderr)}")
        return result.stdout

    def _build_catalogue(self, scope: str, refresh: bool) -> None:
        self._appstream = self._load_appstream(scope, refresh)
        try:
            output = self._remote_ls(scope)
        except BackendError as exc:
            cached = load_json(CACHE_NAME)
            if cached and cached.get("packages"):
                self._packages = sanitize_packages(
                    [Package(**item) for item in cached["packages"]]
                )
                self._by_id = {pkg.id: pkg for pkg in self._packages}
                self.scope = str(cached.get("scope") or scope)
                self.warnings.append(f"Using cached Flatpak catalogue: {exc}")
                log("flatpak network failed; loaded cached catalogue")
                return
            raise

        rows = parse_remote_rows(output)
        chosen: dict[str, dict[str, str]] = {}
        for row in rows:
            app_id = row["application"]
            if not app_id or excluded_id(app_id):
                continue
            previous = chosen.get(app_id)
            if previous is None:
                chosen[app_id] = row
                continue
            previous_rank = branch_rank(previous["branch"])
            current_rank = branch_rank(row["branch"])
            if current_rank < previous_rank:
                chosen[app_id] = row
            elif current_rank == previous_rank and not previous["version"] and row["version"]:
                chosen[app_id] = row

        packages: list[Package] = []
        for app_id, row in sorted(chosen.items(), key=lambda item: item[1]["name"].lower()):
            meta = self._appstream.get(app_id, {})
            packages.append(
                Package(
                    backend=self.name,
                    id=app_id,
                    name=row["name"] or meta.get("name") or app_id,
                    version=row["version"],
                    summary=meta.get("summary", ""),
                    description=meta.get("description", ""),
                    section=meta.get("categories", ""),
                    origin=self.remote,
                    scope=scope,
                    download_size=row["download_size"],
                    installed_size=row["installed_size"],
                    developer=meta.get("developer", ""),
                    license=meta.get("license", ""),
                    homepage=meta.get("homepage", ""),
                    branch=row["branch"],
                )
            )

        self._packages = packages
        self._by_id = {pkg.id: pkg for pkg in packages}
        save_json(
            CACHE_NAME,
            {
                "built_at": time.time(),
                "scope": scope,
                "remote": self.remote,
                "packages": [asdict(pkg) for pkg in packages],
            },
        )
        log(f"flatpak catalogue built: {len(packages)} applications")

    def _build_runtime_catalogue(self, scope: str, refresh: bool) -> None:
        try:
            output = self._remote_ls(scope, kind="--runtime")
        except BackendError as exc:
            cached = load_json(RUNTIME_CACHE_NAME)
            if cached and cached.get("packages"):
                self._runtimes = sanitize_packages(
                    [Package(**item) for item in cached["packages"]]
                )
                self._runtimes_by_id = {
                    (pkg.id, pkg.branch): pkg for pkg in self._runtimes
                }
                self.warnings.append(f"Using cached Flatpak runtimes: {exc}")
                log("flatpak runtime network failed; loaded cached catalogue")
                return
            raise

        chosen = choose_runtime_rows(parse_remote_rows(output))
        packages = [
            runtime_from_row(row, scope, self.remote)
            for _key, row in sorted(
                chosen.items(), key=lambda item: (item[0][0].lower(), item[0][1])
            )
        ]
        self._runtimes = packages
        self._runtimes_by_id = {(pkg.id, pkg.branch): pkg for pkg in packages}
        save_json(
            RUNTIME_CACHE_NAME,
            {
                "built_at": time.time(),
                "scope": scope,
                "remote": self.remote,
                "packages": [asdict(pkg) for pkg in packages],
            },
        )
        log(f"flatpak runtime catalogue built: {len(packages)} runtimes")

    def load(self, refresh: bool = False) -> None:
        self.warnings = []
        self.scope = self._detect_scope()
        cached = load_json(CACHE_NAME)
        if (
            not refresh
            and cached
            and cached.get("built_at", 0) + CACHE_TTL > time.time()
            and cached.get("scope") == self.scope
            and cached.get("packages")
            and all("kind" in item for item in cached["packages"])
        ):
            try:
                self._packages = sanitize_packages(
                    [Package(**item) for item in cached["packages"]]
                )
                self._by_id = {pkg.id: pkg for pkg in self._packages}
                log(f"flatpak cache loaded: {len(self._packages)} applications")
            except Exception as exc:
                log(f"flatpak cache invalid: {exc}")
                self._build_catalogue(self.scope, refresh)
        else:
            self._build_catalogue(self.scope, refresh)

        cached_runtimes = load_json(RUNTIME_CACHE_NAME)
        if (
            not refresh
            and cached_runtimes
            and cached_runtimes.get("built_at", 0) + CACHE_TTL > time.time()
            and cached_runtimes.get("scope") == self.scope
            and cached_runtimes.get("remote") == self.remote
            and cached_runtimes.get("packages")
            and all(pkg.get("runtime") for pkg in cached_runtimes["packages"])
        ):
            try:
                self._runtimes = sanitize_packages(
                    [Package(**item) for item in cached_runtimes["packages"]]
                )
                self._runtimes_by_id = {
                    (pkg.id, pkg.branch): pkg for pkg in self._runtimes
                }
                log(f"flatpak runtime cache loaded: {len(self._runtimes)} runtimes")
            except Exception as exc:
                log(f"flatpak runtime cache invalid: {exc}")
                self._build_runtime_catalogue(self.scope, refresh)
        else:
            self._build_runtime_catalogue(self.scope, refresh)

        self.refresh_installed()
        self.refresh_installed_runtimes()
        self.refresh_updates(network=refresh)

    def refresh_installed(self) -> None:
        installed: list[Package] = []
        seen: set[tuple[str, str]] = set()
        for scope in ("user", "system"):
            try:
                result = run(
                    [
                        "flatpak",
                        "list",
                        *self._scope_args(scope),
                        "--app",
                        "--columns=application,name,version,origin,installation,size",
                    ],
                    timeout=60,
                )
            except Exception:
                continue
            if result.returncode != 0:
                continue
            for row in parse_installed_rows(result.stdout):
                app_id = row["application"]
                if not app_id:
                    continue
                key = (app_id, scope)
                if key in seen:
                    continue
                seen.add(key)
                base = self._by_id.get(app_id)
                if base is not None:
                    package = Package(**asdict(base))
                    package.extra = dict(base.extra)
                else:
                    package = Package(
                        backend=self.name,
                        id=app_id,
                        name=row["name"] or app_id,
                        origin=row["origin"] or self.remote,
                        scope=scope,
                        installed_size=row["size"],
                    )
                package.installed = True
                package.installed_version = row["version"]
                package.version = row["version"] or package.version
                package.status = "installed"
                package.scope = scope
                package.origin = row["origin"] or package.origin
                package.extra["installation"] = row["installation"] or scope
                installed.append(package)

        installed.sort(key=lambda pkg: (pkg.name.lower(), pkg.scope))
        self._installed = installed

    def refresh_installed_runtimes(self) -> None:
        """Index installed runtimes from both scopes without duplicate refs."""

        installed: list[Package] = []
        by_key: dict[tuple[str, str], Package] = {}
        for scope in ("user", "system"):
            try:
                result = run(
                    [
                        "flatpak",
                        "list",
                        *self._scope_args(scope),
                        "--runtime",
                        "--columns=application,name,version,branch,origin,installation,size",
                    ],
                    timeout=60,
                )
            except Exception:
                continue
            if result.returncode != 0:
                continue
            for raw in result.stdout.splitlines():
                if not raw.strip():
                    continue
                parts = [clean_field(part) for part in raw.split("\t")]
                while len(parts) < 7:
                    parts.append("")
                app_id, name, version, branch, origin, installation, size = parts[:7]
                if not app_id:
                    continue
                key = (app_id, branch)
                existing = by_key.get(key)
                if existing is not None:
                    scopes = existing.extra.setdefault("installations", [])
                    if scope not in scopes:
                        scopes.append(scope)
                    continue
                package = runtime_from_row(
                    {
                        "application": app_id,
                        "name": name,
                        "version": version,
                        "branch": branch,
                        "download_size": "",
                        "installed_size": clean_size(size),
                    },
                    scope,
                    origin or self.remote,
                )
                package.installed = True
                package.installed_version = version
                package.version = version or package.version
                package.status = "installed"
                package.scope = scope
                package.extra["installation"] = installation or scope
                package.extra["installations"] = [scope]
                installed.append(package)
                by_key[key] = package

        installed.sort(key=lambda pkg: (pkg.name.lower(), pkg.id, pkg.branch))
        self._installed_runtimes = installed

    def refresh_updates(self, network: bool = False) -> None:
        installed = self._installed
        if not installed:
            self._updates = []
            return

        by_scope: dict[str, list[Package]] = {}
        for package in installed:
            by_scope.setdefault(package.scope or "user", []).append(package)

        updates: list[Package] = []
        seen: set[tuple[str, str]] = set()
        for scope, packages in by_scope.items():
            try:
                output = self._updates_ls(scope, cached=not network)
            except Exception as exc:
                self.warnings.append(f"Could not read Flatpak updates: {exc}")
                continue
            remote_updates = parse_update_rows(output)
            for package in packages:
                row = remote_updates.get(package.id)
                if not row:
                    continue
                remote_version = row["version"]
                if not remote_version or remote_version == package.installed_version:
                    continue
                key = (package.id, scope)
                if key in seen:
                    continue
                seen.add(key)
                update = Package(**asdict(package))
                update.extra = dict(package.extra)
                update.version = remote_version
                update.status = "update"
                update.branch = row["branch"] or package.branch
                update.extra["update_version"] = remote_version
                updates.append(update)

        updates.sort(key=lambda pkg: (pkg.name.lower(), pkg.scope))
        self._updates = updates

    def packages(self) -> list[Package]:
        return list(self._packages)

    def runtimes(self) -> list[Package]:
        return list(self._runtimes)

    def installed(self) -> list[Package]:
        return list(self._installed)

    def installed_runtimes(self) -> list[Package]:
        return list(self._installed_runtimes)

    def updates(self) -> list[Package]:
        return list(self._updates)

    def _validate(self, packages: Iterable[Package]) -> list[Package]:
        selected = list(packages)
        for package in selected:
            if package.backend != self.name:
                raise BackendError(f"wrong backend for {package.id}")
            if not APP_ID_RE.match(package.id):
                raise BackendError(f"invalid Flatpak application ID: {package.id}")
            if (
                package.id not in self._by_id
                and (package.id, package.branch) not in self._runtimes_by_id
                and not package.installed
            ):
                raise BackendError(f"unknown Flatpak application: {package.id}")
            if not REMOTE_RE.match(package.origin or self.remote):
                raise BackendError(f"invalid Flatpak remote: {package.origin}")
        if not selected:
            raise BackendError("no applications selected")
        return selected

    def prepare_install(self, packages: list[Package]) -> Transaction:
        selected = self._validate(packages)
        lines: list[str] = []
        already = [pkg for pkg in selected if pkg.installed]
        for package in selected:
            size = package.download_size or "size unknown"
            lines.append(f"{package.name}  {package.version or '—'}  {size}")
        lines.append("")
        if any(package.is_runtime for package in selected):
            lines.append("Installing a runtime does not install an application.")
        else:
            lines.append(
                "Flatpak will also install required runtimes if they are not already present."
            )
        warning = ""
        if already:
            warning = "Already installed: " + ", ".join(pkg.name for pkg in already)
        return Transaction(
            kind="install",
            packages=selected,
            title="Install with Flatpak",
            lines=lines,
            warning=warning,
            new_count=len(selected),
            backend=self.name,
        )

    def prepare_remove(self, packages: list[Package]) -> Transaction:
        selected = self._validate(packages)
        lines = [f"{pkg.name}  {pkg.installed_version or pkg.version or '—'}" for pkg in selected]
        lines.append("")
        lines.append("Application data is preserved; --delete-data is never passed automatically.")
        return Transaction(
            kind="remove",
            packages=selected,
            title="Remove with Flatpak",
            lines=lines,
            warning="Flatpak may also remove runtimes that are no longer used.",
            remove_count=len(selected),
            backend=self.name,
        )

    def prepare_update(self, packages: list[Package]) -> Transaction:
        selected = self._validate(packages)
        lines = [
            f"{pkg.name}  {pkg.installed_version or '—'} → {pkg.version or '—'}"
            for pkg in selected
        ]
        return Transaction(
            kind="update",
            packages=selected,
            title="Update with Flatpak",
            lines=lines,
            upgrade_count=len(selected),
            backend=self.name,
        )

    def _perform(self, kind: str, packages: list[Package]) -> int:
        groups: dict[tuple[str, str], list[Package]] = {}
        for package in packages:
            scope = package.scope or self.scope or "user"
            origin = package.origin or self.remote
            groups.setdefault((scope, origin), []).append(package)

        for (scope, origin), group in groups.items():
            ids = [runtime_ref(package) if package.is_runtime else package.id for package in group]
            if kind == "install":
                argv = ["flatpak", "install", *self._scope_args(scope), "--assumeyes", origin, *ids]
            elif kind == "remove":
                argv = ["flatpak", "uninstall", *self._scope_args(scope), "--assumeyes", *ids]
            else:
                argv = ["flatpak", "update", *self._scope_args(scope), "--assumeyes", *ids]
            code = run_interactive(argv, sudo=(scope == "system"))
            if code != 0:
                return code
        return 0

    def perform_install(self, packages: list[Package]) -> int:
        return self._perform("install", self._validate(packages))

    def perform_remove(self, packages: list[Package]) -> int:
        return self._perform("remove", self._validate(packages))

    def perform_update(self, packages: list[Package]) -> int:
        return self._perform("update", self._validate(packages))
