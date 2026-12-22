"""APT backend built on apt-cache, apt-get and dpkg-query."""

from __future__ import annotations

import re
import time
from dataclasses import asdict
from typing import Any, Iterable

from ..cache import load_json, save_json, log
from ..model import Package, Transaction
from ..runner import (
    CommandFailed,
    CommandNotFound,
    CommandTimeout,
    first_error,
    run,
    run_interactive,
    sudo_available,
    which,
)
from .base import Backend, BackendError

CACHE_NAME = "apt-packages.json"
FULL_CACHE_NAME = "apt-all-packages.json"
CACHE_TTL = 6 * 3600
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")

DENY_SECTIONS = (
    "libs",
    "devel",
    "python",
    "perl",
    "ruby",
    "golang",
    "java",
    "javascript",
    "fonts",
    "doc",
    "debug",
    "kernel",
    "oldlibs",
    "introspection",
    "metapackages",
    "localization",
    "translations",
    "libdevel",
)

DENY_NAME = re.compile(
    r"^(python3?-|python-|golang-|node-|ruby-|perl-|fonts?-|x11-|"
    r"qt[0-9]?-|gir1\.2-|linux-|firmware-|mesa-|wayland-|wlroots-|task-)"
    r"|(-dev|-dbg|-dbgsym|-doc|-data|-common|-headers|-modules|-firmware)$"
)

# Roles are metadata only.  They are never used to drop a package from the
# All Packages view; they exist so the UI can identify package type and warn
# about low-level system/development dependencies.
SECTION_ROLES: dict[str, str] = {
    "libs": "LIBRARY",
    "libdevel": "DEV",
    "devel": "DEV",
    "python": "LANGUAGE",
    "perl": "LANGUAGE",
    "ruby": "LANGUAGE",
    "golang": "LANGUAGE",
    "java": "LANGUAGE",
    "javascript": "LANGUAGE",
    "fonts": "FONT",
    "doc": "DOC",
    "debug": "DEBUG",
    "kernel": "KERNEL",
    "oldlibs": "LEGACY",
    "introspection": "INTROSPECTION",
    "metapackages": "META",
    "localization": "LOCALIZATION",
    "translations": "LOCALIZATION",
}

LOW_LEVEL_ROLES = {
    "LIBRARY",
    "DEV",
    "DEBUG",
    "KERNEL",
    "LEGACY",
    "INTROSPECTION",
    "META",
    "ESSENTIAL",
}

COUNT_RE = re.compile(
    r"(\d+)\s+upgraded,\s+(\d+)\s+newly installed,\s+(\d+)\s+to remove"
    r"\s+and\s+(\d+)\s+not upgraded"
)
DISK_RE = re.compile(r"(After this operation,.*?disk space will be used\.)")
NEED_RE = re.compile(r"(Need to get .*? of archives\.)")


def parse_deb822(text: str) -> list[dict[str, str]]:
    """Parse apt-cache dumpavail output into field dictionaries."""

    paragraphs: list[dict[str, str]] = []
    current: dict[str, str] = {}
    last_key: str | None = None
    for raw in text.splitlines():
        if not raw.strip():
            if current:
                paragraphs.append(current)
                current = {}
                last_key = None
            continue
        if raw[0] in " \t" and last_key:
            current[last_key] = f"{current[last_key]}\n{raw.strip()}"
            continue
        if ":" in raw:
            key, _, value = raw.partition(":")
            key = key.strip()
            current[key] = value.strip()
            last_key = key
    if current:
        paragraphs.append(current)
    return paragraphs


def format_size(kb: str | int | None) -> str:
    try:
        value = int(kb or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    if value >= 1024 * 1024:
        return f"{value / (1024 * 1024):.1f} GB"
    if value >= 1024:
        return f"{value / 1024:.1f} MB"
    return f"{value} KB"


def classify_package(fields: dict[str, str]) -> str:
    """Best-effort distinction between desktop apps, CLI tools and other packages.

    Debian does not ship a complete AppStream catalogue by default, so this is
    deliberately conservative: only debtags that clearly indicate a program are
    treated as applications.
    """

    tags = fields.get("Tag", "")
    if (
        "interface::graphical" in tags
        or "x11::application" in tags
        or "uitoolkit::" in tags
    ):
        return "APP"
    if "interface::text-mode" in tags or "interface::commandline" in tags:
        return "TOOL"
    return "PKG"


def is_app_candidate(fields: dict[str, str]) -> bool:
    name = fields.get("Package", "")
    section = fields.get("Section", "")
    priority = fields.get("Priority", "")

    if not name or not PACKAGE_RE.match(name):
        return False
    if fields.get("Essential", "").lower() == "yes":
        return False
    if priority in {"required", "important"}:
        return False
    if any(section == prefix or section.startswith(prefix + "/") for prefix in DENY_SECTIONS):
        return False
    if DENY_NAME.search(name):
        return False
    description = fields.get("Description-en") or fields.get("Description") or ""
    if not description.strip():
        return False
    return True


def is_catalogue_package(fields: dict[str, str]) -> bool:
    """All Packages gate: include every paragraph with a package name.

    This deliberately does not call ``is_app_candidate``.  Missing metadata
    must never silently remove a package from the complete catalogue.
    """

    return bool(fields.get("Package", "").strip())


def package_role(fields: dict[str, str]) -> str:
    """Compact role label for a package, derived from APT metadata only."""

    name = fields.get("Package", "")
    section = fields.get("Section", "")
    priority = fields.get("Priority", "")
    if fields.get("Essential", "").lower() == "yes" or priority in {"required", "important"}:
        return "ESSENTIAL"
    for prefix, role in SECTION_ROLES.items():
        if section == prefix or section.startswith(prefix + "/"):
            return role
    if name.endswith(("-dev", "-headers")):
        return "DEV"
    if name.endswith(("-dbg", "-dbgsym")):
        return "DEBUG"
    if name.startswith(("firmware-", "linux-")) or name.endswith("-firmware"):
        return "KERNEL"
    if name.startswith("task-"):
        return "META"
    kind = classify_package(fields)
    return kind if kind in {"APP", "TOOL"} else "SYSTEM"


def package_from_fields(fields: dict[str, str]) -> Package:
    name = fields.get("Package", "")
    description = fields.get("Description-en") or fields.get("Description") or ""
    lines = description.splitlines()
    summary = lines[0].strip() if lines else ""
    body = "\n".join(line.strip() for line in lines[1:] if line.strip())
    role = package_role(fields)
    return Package(
        backend="apt",
        id=name,
        name=name,
        version=fields.get("Version", ""),
        summary=summary,
        description=body,
        section=fields.get("Section", ""),
        origin="Debian",
        installed_size=format_size(fields.get("Installed-Size")),
        developer=fields.get("Maintainer", ""),
        homepage=fields.get("Homepage", ""),
        kind=classify_package(fields),
        extra={
            "priority": fields.get("Priority", ""),
            "role": role,
            "low_level": role in LOW_LEVEL_ROLES,
            "depends": fields.get("Depends", ""),
            "recommends": fields.get("Recommends", ""),
        },
    )


def parse_updates(output: str, known: dict[str, Package]) -> list[Package]:
    updates: list[Package] = []
    seen: set[str] = set()
    for line in output.splitlines():
        if not line.startswith("Inst "):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        name = parts[1]
        if name in seen:
            continue
        old = ""
        new = ""
        bracket = re.search(r"\[([^\]]+)\]", line)
        paren = re.search(r"\(([^\s)]+)", line)
        if bracket:
            old = bracket.group(1)
        if paren:
            new = paren.group(1)
        if not new:
            continue
        base = known.get(name)
        if base is not None:
            package = Package(**asdict(base))
            package.extra = dict(base.extra)
        else:
            package = Package(backend="apt", id=name, name=name)
        package.version = new
        package.installed = True
        package.installed_version = old
        package.status = "update"
        package.extra["update_version"] = new
        updates.append(package)
        seen.add(name)
    return updates


def parse_transaction(output: str) -> tuple[list[str], int, int, int, int, str]:
    """Return display lines, new/upgrade/remove counts, not-upgraded, warning."""

    lines: list[str] = []
    new_count = upgrade_count = remove_count = not_upgraded = 0
    match = COUNT_RE.search(output)
    if match:
        upgrade_count, new_count, remove_count, not_upgraded = (int(x) for x in match.groups())

    warning = ""
    sections = (
        ("The following additional packages will be installed:", "dep"),
        ("The following NEW packages will be installed:", "new"),
        ("The following packages will be upgraded:", "upgrade"),
        ("The following packages will be REMOVED:", "remove"),
    )
    current: str | None = None
    for raw in output.splitlines():
        line = raw.rstrip()
        if not line.strip():
            current = None
            continue
        matched = None
        for header, kind in sections:
            if line.startswith(header):
                matched = kind
                break
        if matched:
            current = matched
            continue
        if current and line.startswith("  "):
            item = line.strip()
            if item and not item.endswith(":"):
                lines.append(f"{current.upper():7} {item}")
            continue
        if line.startswith("E:") or line.startswith("The following packages have unmet"):
            warning = line.strip()

    disk = DISK_RE.search(output)
    need = NEED_RE.search(output)
    if need:
        lines.append(need.group(1))
    if disk:
        lines.append(disk.group(1))

    if remove_count and not warning:
        warning = f"APT will remove {remove_count} package(s) as part of this transaction."
    return lines, new_count, upgrade_count, remove_count, not_upgraded, warning


class AptBackend(Backend):
    name = "apt"
    label = "APT"

    def __init__(self) -> None:
        self._packages: list[Package] = []
        self._all_packages: list[Package] = []
        self._installed: list[Package] = []
        self._updates: list[Package] = []
        self._by_id: dict[str, Package] = {}
        self._all_by_id: dict[str, Package] = {}
        self._installed_versions: dict[str, str] = {}
        self._desktop_packages: set[str] = set()
        self.warnings: list[str] = []

    def available(self) -> bool:
        return all(which(cmd) for cmd in ("apt-cache", "apt-get", "dpkg-query"))

    def unavailable_reason(self) -> str:
        missing = [cmd for cmd in ("apt-cache", "apt-get", "dpkg-query") if not which(cmd)]
        return f"missing commands: {', '.join(missing)}"

    @staticmethod
    def _cache_valid(
        data: dict[str, Any] | None, required_key: str, *, in_extra: bool = False
    ) -> bool:
        if not (
            data
            and data.get("built_at", 0) + CACHE_TTL > time.time()
            and isinstance(data.get("packages"), list)
        ):
            return False
        for item in data["packages"]:
            holder = item.get("extra", {}) if in_extra else item
            if not isinstance(holder, dict) or required_key not in holder:
                return False
        return True

    def load(self, refresh: bool = False) -> None:
        self.warnings = []
        cached = load_json(CACHE_NAME)
        cached_all = load_json(FULL_CACHE_NAME)
        if (
            not refresh
            and self._cache_valid(cached, "kind")
            and self._cache_valid(cached_all, "role", in_extra=True)
        ):
            try:
                self._packages = [Package(**item) for item in cached["packages"]]
                self._all_packages = [Package(**item) for item in cached_all["packages"]]
                self._by_id = {pkg.id: pkg for pkg in self._packages}
                self._all_by_id = {pkg.id: pkg for pkg in self._all_packages}
                log(
                    f"apt caches loaded: {len(self._packages)} curated, "
                    f"{len(self._all_packages)} total packages"
                )
            except Exception as exc:
                log(f"apt cache invalid: {exc}")
                self._packages = []
                self._all_packages = []

        if refresh or not self._packages or not self._all_packages:
            self._build_catalogue()

        self.refresh_installed()
        self.refresh_updates()

    def _build_catalogue(self) -> None:
        log("apt catalogue build started")
        try:
            result = run(["apt-cache", "dumpavail"], timeout=180, check=True)
        except (CommandFailed, CommandNotFound, CommandTimeout) as exc:
            raise BackendError(f"Could not read APT metadata: {exc}") from exc

        fields = parse_deb822(result.stdout)
        packages: list[Package] = []
        all_packages: list[Package] = []
        unnamed = 0
        for paragraph in fields:
            if is_app_candidate(paragraph):
                packages.append(package_from_fields(paragraph))
            if is_catalogue_package(paragraph):
                all_packages.append(package_from_fields(paragraph))
            else:
                unnamed += 1

        packages.sort(key=lambda pkg: pkg.name.lower())
        all_packages.sort(key=lambda pkg: pkg.name.lower())
        self._packages = packages
        self._all_packages = all_packages
        self._by_id = {pkg.id: pkg for pkg in packages}
        self._all_by_id = {pkg.id: pkg for pkg in all_packages}
        built_at = time.time()
        save_json(
            CACHE_NAME,
            {"built_at": built_at, "packages": [asdict(pkg) for pkg in packages]},
        )
        save_json(
            FULL_CACHE_NAME,
            {"built_at": built_at, "packages": [asdict(pkg) for pkg in all_packages]},
        )
        log(
            f"apt catalogue built: {len(packages)} curated / {len(all_packages)} total "
            f"packages from {len(fields)} paragraphs ({unnamed} unnamed skipped)"
        )

    def _desktop_map(self) -> set[str]:
        packages: set[str] = set()
        try:
            result = run(["dpkg-query", "-S", "/usr/share/applications"], timeout=60)
        except Exception:
            return packages
        for line in result.stdout.splitlines():
            head, sep, path = line.partition(": ")
            if not sep or not path.endswith(".desktop"):
                continue
            for name in head.split(","):
                name = name.strip()
                if name and PACKAGE_RE.match(name):
                    packages.add(name)
        return packages

    def refresh_installed(self) -> None:
        self._installed_versions = {}
        self._desktop_packages = self._desktop_map()
        fmt = (
            "${Package}\\t${Version}\\t${db:Status-Abbrev}\\t${Section}\\t"
            "${binary:Summary}\\t${Homepage}\\t${Maintainer}\\t${Installed-Size}\\n"
        )
        try:
            result = run(["dpkg-query", "-W", f"-f={fmt}"], timeout=60)
        except Exception as exc:
            self.warnings.append(f"Could not read installed APT packages: {exc}")
            self._installed = []
            return

        installed_map: dict[str, dict[str, str]] = {}
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 8:
                continue
            name, version, status, section, summary, homepage, maintainer, size = parts[:8]
            if not status.strip().startswith("ii"):
                continue
            installed_map[name] = {
                "version": version,
                "section": section,
                "summary": summary,
                "homepage": homepage,
                "maintainer": maintainer,
                "size": size,
            }
        self._installed_versions = {name: data["version"] for name, data in installed_map.items()}

        installed: list[Package] = []
        seen: set[str] = set()
        for name, data in installed_map.items():
            if name in self._by_id:
                package = Package(**asdict(self._by_id[name]))
                package.extra = dict(self._by_id[name].extra)
            else:
                candidate = {
                    "Package": name,
                    "Version": data["version"],
                    "Section": data["section"],
                    "Description": data["summary"],
                    "Homepage": data["homepage"],
                    "Maintainer": data["maintainer"],
                    "Installed-Size": data["size"],
                }
                if not (is_app_candidate(candidate) or name in self._desktop_packages):
                    continue
                base = self._all_by_id.get(name)
                if base is not None:
                    package = Package(**asdict(base))
                    package.extra = dict(base.extra)
                    package.version = data["version"] or package.version
                else:
                    package = package_from_fields(candidate)
            package.installed = True
            package.installed_version = data["version"]
            package.version = data["version"] or package.version
            package.status = "installed"
            if name in self._desktop_packages:
                package.kind = "APP"
            installed.append(package)
            seen.add(name)

        # A catalogue app installed from a package not in the filtered catalogue
        # still belongs in Installed if it owns a desktop entry.
        for name in self._desktop_packages:
            if name in seen or name not in installed_map:
                continue
            data = installed_map[name]
            candidate = {
                "Package": name,
                "Version": data["version"],
                "Section": data["section"],
                "Description": data["summary"],
                "Homepage": data["homepage"],
                "Maintainer": data["maintainer"],
                "Installed-Size": data["size"],
            }
            package = package_from_fields(candidate)
            package.installed = True
            package.installed_version = data["version"]
            package.status = "installed"
            package.kind = "APP"
            installed.append(package)
            seen.add(name)

        installed.sort(key=lambda pkg: pkg.name.lower())
        self._installed = installed

    def refresh_updates(self) -> None:
        try:
            result = run(["apt-get", "-s", "upgrade"], timeout=120)
        except Exception as exc:
            self.warnings.append(f"Could not read APT updates: {exc}")
            self._updates = []
            return
        known = {pkg.id: pkg for pkg in self._all_packages}
        known.update({pkg.id: pkg for pkg in self._installed})
        self._updates = parse_updates(result.stdout, known)

    def packages(self) -> list[Package]:
        return list(self._packages)

    def all_packages(self) -> list[Package]:
        return list(self._all_packages)

    def installed(self) -> list[Package]:
        return list(self._installed)

    def updates(self) -> list[Package]:
        return list(self._updates)

    def _validate(self, packages: Iterable[Package]) -> list[str]:
        ids: list[str] = []
        for package in packages:
            if package.backend != self.name:
                raise BackendError(f"wrong backend for {package.id}")
            if not PACKAGE_RE.match(package.id):
                raise BackendError(f"invalid APT package name: {package.id}")
            if (
                package.id not in self._by_id
                and package.id not in self._all_by_id
                and package.id not in self._installed_versions
            ):
                raise BackendError(f"unknown APT package: {package.id}")
            ids.append(package.id)
        if not ids:
            raise BackendError("no packages selected")
        return ids

    def _simulate(self, argv: list[str]) -> str:
        try:
            result = run(argv, timeout=180)
        except (CommandNotFound, CommandTimeout) as exc:
            raise BackendError(str(exc)) from exc
        output = f"{result.stdout}\n{result.stderr}".strip()
        error_lines = [line for line in output.splitlines() if line.startswith("E:")]
        if result.returncode != 0 or error_lines:
            detail = error_lines[0] if error_lines else first_error(output)
            raise BackendError(f"APT simulation failed: {detail}")
        return output

    @staticmethod
    def _low_level_note(packages: Iterable[Package]) -> str:
        count = sum(1 for package in packages if package.is_low_level)
        if not count:
            return ""
        return f"{count} selected package(s) are low-level system/development dependencies."

    def prepare_install(self, packages: list[Package]) -> Transaction:
        ids = self._validate(packages)
        output = self._simulate(["apt-get", "-s", "install", *ids])
        lines, new_count, upgrade_count, remove_count, _, warning = parse_transaction(output)
        note = self._low_level_note(packages)
        if note:
            warning = f"{warning} {note}".strip()
        return Transaction(
            kind="install",
            packages=list(packages),
            title="Install with APT",
            lines=lines or ["No additional packages required."],
            warning=warning,
            new_count=new_count,
            upgrade_count=upgrade_count,
            remove_count=remove_count,
            backend=self.name,
        )

    def prepare_remove(self, packages: list[Package]) -> Transaction:
        ids = self._validate(packages)
        output = self._simulate(["apt-get", "-s", "remove", *ids])
        lines, new_count, upgrade_count, remove_count, _, warning = parse_transaction(output)
        if remove_count > len(packages):
            warning = (
                f"This removes {remove_count} packages, including dependent packages "
                "you did not select."
            )
        note = self._low_level_note(packages)
        if note:
            warning = f"{warning} {note}".strip()
        return Transaction(
            kind="remove",
            packages=list(packages),
            title="Remove with APT",
            lines=lines or ["No packages will be removed."],
            warning=warning,
            new_count=new_count,
            upgrade_count=upgrade_count,
            remove_count=remove_count,
            backend=self.name,
        )

    def prepare_update(self, packages: list[Package]) -> Transaction:
        ids = self._validate(packages)
        output = self._simulate(["apt-get", "-s", "install", "--only-upgrade", *ids])
        lines, new_count, upgrade_count, remove_count, _, warning = parse_transaction(output)
        note = self._low_level_note(packages)
        if note:
            warning = f"{warning} {note}".strip()
        return Transaction(
            kind="update",
            packages=list(packages),
            title="Update with APT",
            lines=lines or ["No upgrades required."],
            warning=warning,
            new_count=new_count,
            upgrade_count=upgrade_count,
            remove_count=remove_count,
            backend=self.name,
        )

    def _perform(self, argv: list[str]) -> int:
        if not sudo_available():
            raise BackendError("sudo is required for APT operations")
        return run_interactive(
            argv,
            sudo=True,
            env_extra={"DEBIAN_FRONTEND": "noninteractive"},
        )

    def perform_install(self, packages: list[Package]) -> int:
        ids = self._validate(packages)
        return self._perform(["apt-get", "install", "-y", *ids])

    def perform_remove(self, packages: list[Package]) -> int:
        ids = self._validate(packages)
        return self._perform(["apt-get", "remove", "-y", *ids])

    def perform_update(self, packages: list[Package]) -> int:
        ids = self._validate(packages)
        return self._perform(["apt-get", "install", "-y", "--only-upgrade", *ids])
