"""ZNERTIA Software — a keyboard-first curses interface over APT and Flatpak."""

from __future__ import annotations

import curses
import re
import textwrap
from dataclasses import dataclass

from . import theme as theme_module
from .cache import cache_timestamp, log
from .model import Package, Transaction
from .notify import send as notify_send
from .theme import attr, bold, dim, init_colors
from .backends.apt import AptBackend
from .backends.base import Backend, BackendError
from .backends.flatpak import FlatpakBackend

SECTIONS = ("discover", "all", "runtimes", "installed", "updates")
SECTION_LABELS = {
    "discover": "DISCOVER",
    "all": "ALL PKGS",
    "runtimes": "RUNTIMES",
    "installed": "INSTALLED",
    "updates": "UPDATES",
}
SECTION_ACTION_PARTS = {
    "discover": (("I", "INSTALL"), ("X", "REMOVE"), ("U", "UPDATE")),
    "all": (("I", "INSTALL"), ("X", "REMOVE"), ("U", "UPDATE")),
    "runtimes": (("I", "INSTALL"), ("X", "REMOVE")),
    "installed": (("X", "REMOVE"),),
    "updates": (("U", "APPLY"),),
}
SEARCHABLE_KIND_SECTIONS = ("discover", "all")
SEARCH_PREFIX = "› "

# The redesigned shell uses title-case navigation and a short, single-line
# description per view. The uppercase labels above remain the stable source
# for the compact action hints and status text asserted by the test suite.
SECTION_TITLES = {
    "discover": "Discover",
    "all": "All Packages",
    "runtimes": "Runtimes",
    "installed": "Installed",
    "updates": "Updates",
}
SECTION_DESCRIPTIONS = {
    "discover": "Curated applications and tools from APT and Flatpak.",
    "all": "Every package available from your configured APT repositories.",
    "runtimes": "Shared Flatpak runtimes used by installed applications.",
    "installed": "Software currently installed through APT and Flatpak.",
    "updates": "Available upgrades for the packages on this system.",
}

# Nerd Font line glyphs keep the rail compact and consistent. They are only
# decoration; every view and action also has a plain text label or shortcut.
NAV_ICONS = {
    "discover": "\uf14e",  # compass
    "all": "\uf009",  # grid
    "runtimes": "\uf1b3",  # layered cubes
    "installed": "\uf058",  # check circle
    "updates": "\uf0aa",  # arrow circle up
}
ICON_SEARCH = "\uf002"
ICON_FILTER = "\uf0b0"
ICON_SPINNER = "\uf110"
ICON_WARNING = "\uf071"
ICON_PACKAGE = "\uf1b2"
ICON_INFO = "\uf05a"
ICON_CHECK = "\uf00c"
ICON_UPDATE = "\uf062"


def section_action_hints(section: str, compact: bool = False) -> str:
    """Contextual action keys, generated from one source of truth."""

    parts = SECTION_ACTION_PARTS[section]
    if compact:
        return "/".join(key for key, _ in parts)
    return "  ".join(f"{key} {label}" for key, label in parts)


def clip(text: str, width: int) -> str:
    text = (text or "").replace("\n", " ").replace("\t", " ").strip()
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width == 1:
        return "…"
    return text[: width - 1] + "…"


def pad(text: str, width: int, align: str = "left") -> str:
    text = clip(text, width)
    if align == "right":
        return text.rjust(width)
    if align == "center":
        return text.center(width)
    return text.ljust(width)


def search_query_view(query: str, width: int) -> str:
    """Show the newest text when a query outgrows the search field."""

    query = (query or "").replace("\n", " ").replace("\t", " ")
    if width <= 0:
        return ""
    if len(query) <= width:
        return query
    if width == 1:
        return query[-1:]
    return "…" + query[-(width - 1) :]


def wrap(text: str, width: int) -> list[str]:
    if width <= 4:
        return []
    lines: list[str] = []
    for paragraph in (text or "").split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            lines.append("")
            continue
        lines.extend(
            textwrap.wrap(
                paragraph,
                width=width,
                break_long_words=True,
                break_on_hyphens=False,
                replace_whitespace=True,
            )
            or [""]
        )
    return lines


def normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (name or "").lower())


def format_count(value: int) -> str:
    return f"{value:,}"


KIND_LABELS = {
    "APP": "desktop application",
    "TOOL": "command-line tool",
    "PKG": "system package",
    "RUNTIME": "Flatpak runtime",
}

ROLE_LABELS = {
    "APP": "desktop application",
    "TOOL": "command-line tool",
    "SYSTEM": "system package",
    "LIBRARY": "library",
    "DEV": "development files",
    "LANGUAGE": "language ecosystem",
    "FONT": "font package",
    "DOC": "documentation",
    "DEBUG": "debug symbols",
    "KERNEL": "kernel / firmware",
    "LEGACY": "legacy library",
    "INTROSPECTION": "introspection bindings",
    "META": "metapackage",
    "LOCALIZATION": "localization data",
    "ESSENTIAL": "essential system package",
    "RUNTIME": "Flatpak runtime",
}

LOW_LEVEL_WARNING = {
    "LIBRARY": "Low-level library; other software may depend on it.",
    "DEV": "Development dependency; usually needed only for building software.",
    "DEBUG": "Debug symbols; not needed for normal use.",
    "KERNEL": "Kernel or firmware component; changing it can affect boot or hardware.",
    "LEGACY": "Legacy library retained for compatibility.",
    "INTROSPECTION": "Language binding; other packages may depend on it.",
    "META": "Metapackage; installing or removing it changes many dependencies.",
    "ESSENTIAL": "Essential system package; removing it can break the system.",
    "RUNTIME": "Runtime dependency shared by Flatpak applications.",
}

# The information pane uses a fixed label gutter, like a classic package
# browser.  Values wrap underneath their label when they are longer than the
# available width (dependencies and descriptions routinely are).
INFO_LABEL_WIDTH = 15


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(kind, kind or "unknown")


def role_label(role: str) -> str:
    return ROLE_LABELS.get(role, role or "unknown")


def list_geometry(width: int) -> tuple[int, int, int, int, int, int]:
    """Return src/name/version/status x positions, name width and version width."""

    src_x = 4
    name_x = src_x + 9
    status_width = 10
    version_width = 14
    status_x = max(name_x + 12, width - status_width)
    version_x = max(name_x + 12, status_x - version_width - 1)
    name_width = max(12, version_x - name_x - 1)
    return src_x, name_x, version_x, status_x, name_width, version_width


def list_columns(layout: "Layout") -> tuple[int, int, int, int, int, int, int, int]:
    """Fixed result-table columns: name, description, source and size.

    The table deliberately aligns source and size into their own columns so
    APT and Flatpak rows read as one consistent table instead of mixing
    right-aligned metadata into a single ragged field.
    """

    row_width = max(12, layout.content_width - 1)
    name_offset = 4
    source_width = 7
    size_width = 10 if row_width >= 62 else 8
    name_width = max(14, min(30, int(row_width * 0.30)))
    fixed = name_offset + name_width + 2 + source_width + 2 + size_width
    min_summary = 10
    if row_width - fixed < min_summary:
        name_width = max(12, row_width - (fixed - name_width) - min_summary)
    summary_width = max(4, row_width - (name_offset + name_width + 2 + source_width + 2 + size_width) - 2)
    summary_x = name_offset + name_width + 2
    size_x = row_width - size_width
    source_x = size_x - 2 - source_width
    return row_width, name_width, summary_x, summary_width, source_x, source_width, size_x, size_width


def detail_rows(package: Package, width: int) -> list[tuple[str, str, str]]:
    """Build scrollable (label, value, pair) rows for the information pane.

    Only fields that exist in the shared package model or backend-provided
    ``extra`` data are emitted; absent metadata is never fabricated.
    """

    value_width = max(16, width - INFO_LABEL_WIDTH - 3)
    rows: list[tuple[str, str, str]] = []

    def add(label: str, value: str, pair: str = "base") -> None:
        text = " ".join(str(value or "").split()) or "—"
        lines = wrap(text, value_width) or ["—"]
        rows.append((label, lines[0], pair))
        rows.extend(("", line, pair) for line in lines[1:])

    extra = package.extra or {}
    repository = " · ".join(
        part for part in (package.source_label, package.origin) if part
    )
    add("REPOSITORY", repository or "—")
    add("NAME", package.name or package.id)
    if package.id and package.id != package.name:
        add("PACKAGE ID", package.id)
    add("VERSION", package.version or "—")

    if package.is_update:
        old = package.installed_version or "—"
        add("STATUS", f"update {old} → {package.version or '—'}", "info")
    elif package.installed:
        add("STATUS", f"installed {package.installed_version or package.version}", "green")
    else:
        add("STATUS", "available", "muted")
    add("TYPE", kind_label(package.kind), "muted")
    role = package.role
    if role and role not in {"APP", "TOOL", "SYSTEM"}:
        add("ROLE", role_label(role), "muted")
    if package.is_low_level:
        message = LOW_LEVEL_WARNING.get(
            role, "Low-level dependency; check dependants before changing it."
        )
        add("WARNING", message, "warn")

    architecture = extra.get("architecture") or extra.get("Architecture")
    if architecture:
        add("ARCHITECTURE", str(architecture))
    if package.backend == "flatpak":
        if package.branch:
            add("BRANCH", package.branch)
        if package.scope:
            add("SCOPE", package.scope)
        if package.section:
            add("CATEGORIES", package.section)
    elif package.section:
        add("SECTION", package.section)
    if extra.get("priority"):
        add("PRIORITY", str(extra["priority"]))
    if package.developer:
        add("DEVELOPER", package.developer)
    if package.license:
        add("LICENSE", package.license)
    if package.homepage:
        add("HOMEPAGE", package.homepage)
    if package.download_size:
        add("DOWNLOAD", package.download_size)
    if package.installed_size:
        add("INSTALLED SIZE", package.installed_size)
    if extra.get("depends"):
        add("DEPENDS", str(extra["depends"]))
    if extra.get("recommends"):
        add("RECOMMENDS", str(extra["recommends"]))
    if package.alt_sources():
        add("ALSO AVAILABLE", " / ".join(package.alt_sources()), "warn")
    if package.summary:
        add("DESCRIPTION", package.summary)
    if package.description:
        body = " ".join(package.description.split())
        if not rows or rows[-1][0] != "DESCRIPTION":
            rows.append(("DESCRIPTION", "", "muted"))
        for line in wrap(body, value_width):
            rows.append(("", line, "base"))
    return rows


def info_label_width(width: int) -> int:
    """Compact label gutter for the package details panel."""

    return min(13, max(11, width // 6))


def package_info_rows(package: Package, width: int) -> list[tuple[str, str, str]]:
    """Title-case detail rows for the redesigned information panel.

    The panel is deliberately scrollable: the first screen carries the
    description and the practical release facts, while dependency and
    maintainer data remain available underneath without dominating the view.
    Only values supplied by the shared model or backend ``extra`` data appear.
    """

    label_width = info_label_width(width)
    value_width = max(8, width - label_width - 1)
    rows: list[tuple[str, str, str]] = []

    def add(label: str, value: object, pair: str = "panel_soft") -> None:
        text = " ".join(str(value or "").split())
        if not text:
            return
        lines = wrap(text, value_width) or [""]
        rows.append((label, lines[0], pair))
        rows.extend(("", line, pair) for line in lines[1:])

    extra = package.extra or {}
    description = package.description or package.summary
    add("Description", description)
    if package.is_low_level:
        warning = LOW_LEVEL_WARNING.get(
            package.role, "Low-level dependency; check dependants before changing it."
        )
        add("Warning", warning, "panel_warn")

    repository = " · ".join(
        part
        for part in (
            ("APT" if package.backend == "apt" else "Flatpak"),
            package.origin,
        )
        if part
    )
    add("Repository", repository)
    if package.id and package.id != package.name:
        add("Package ID", package.id)

    version = package.version or "—"
    if package.is_update:
        version = f"{package.installed_version or '—'}  →  {package.version or '—'}"
    elif (
        package.installed
        and package.installed_version
        and package.installed_version != package.version
    ):
        version = f"{package.version or '—'}  (installed {package.installed_version})"
    add("Version", version)
    add("Type", kind_label(package.kind))
    if package.role and package.role not in {"APP", "TOOL", "SYSTEM"}:
        add("Role", role_label(package.role))

    architecture = extra.get("architecture") or extra.get("Architecture")
    if architecture:
        add("Architecture", architecture)
    if package.backend == "flatpak":
        add("Branch", package.branch)
        add("Scope", package.scope)
        add("Categories", package.section)
    else:
        add("Section", package.section)
    if extra.get("priority"):
        add("Priority", extra["priority"])
    add("Developer", package.developer)
    add("License", package.license)
    add("Homepage", package.homepage)
    add("Download", package.download_size)
    add("Installed", package.installed_size)
    add("Depends", extra.get("depends"))
    add("Recommends", extra.get("recommends"))
    if package.alt_sources():
        add("Also", "Available from " + " / ".join(package.alt_sources()), "panel_warn")
    return rows


@dataclass(frozen=True)
class Layout:
    """Character-cell geometry for the desktop-style installer shell."""

    width: int
    height: int
    sidebar_width: int
    divider_x: int
    content_x: int
    content_right: int
    content_width: int
    body_top: int
    body_bottom: int
    title_y: int
    subtitle_y: int
    search_y: int
    list_top: int
    list_bottom: int
    info_top: int
    info_bottom: int
    footer_rule: int
    footer_y: int
    compact: bool
    sidebar_labels: bool
    show_sidebar_label: bool

    @property
    def info_height(self) -> int:
        return self.info_bottom - self.info_top + 1

    @property
    def list_height(self) -> int:
        return max(0, self.list_bottom - self.list_top + 1)


def compute_layout(height: int, width: int) -> Layout:
    """Build responsive geometry for the shell at any supported size."""

    body_top = 3
    footer_rule = height - 3
    footer_y = height - 2
    body_bottom = footer_rule - 1
    body_height = max(1, body_bottom - body_top + 1)

    if width >= 106:
        sidebar_width = 20
    elif width >= 96:
        sidebar_width = 19
    elif width >= 86:
        sidebar_width = 18
    elif width >= 76:
        sidebar_width = 7
    else:
        sidebar_width = 6
    divider_x = 1 + sidebar_width
    content_x = divider_x + 2
    content_right = width - 3
    content_width = max(8, content_right - content_x + 1)

    if body_height >= 30:
        info_height = 9
    elif body_height >= 24:
        info_height = 8
    elif body_height >= 18:
        info_height = 6
    else:
        info_height = 4

    list_top = body_top + 5
    info_top = body_bottom - info_height + 1
    list_bottom = info_top - 2
    if list_bottom < list_top:
        info_height = max(3, body_height - (list_top - body_top) - 1)
        info_top = body_bottom - info_height + 1
        list_bottom = info_top - 2

    return Layout(
        width=width,
        height=height,
        sidebar_width=sidebar_width,
        divider_x=divider_x,
        content_x=content_x,
        content_right=content_right,
        content_width=content_width,
        body_top=body_top,
        body_bottom=body_bottom,
        title_y=body_top,
        subtitle_y=body_top + 1,
        search_y=body_top + 3,
        list_top=list_top,
        list_bottom=list_bottom,
        info_top=info_top,
        info_bottom=body_bottom,
        footer_rule=footer_rule,
        footer_y=footer_y,
        compact=width < 86,
        sidebar_labels=sidebar_width >= 13,
        show_sidebar_label=sidebar_width >= 13 and body_height >= 18,
    )


@dataclass
class Pending:
    kind: str
    transactions: list[Transaction]


class InstallerApp:
    def __init__(
        self,
        stdscr: curses.window,
        section: str = "discover",
        refresh: bool = False,
    ) -> None:
        self.stdscr = stdscr
        self.section = section if section in SECTIONS else "discover"
        self.refresh_on_load = refresh
        self.query = ""
        self.search_focus = False
        self.index = 0
        self.scroll = 0
        self.marked: set[tuple[str, str]] = set()
        self.status = "Loading package metadata…"
        self.warnings: list[str] = []
        self.modal: dict | None = None
        self.pending: Pending | None = None
        self.loading = True
        self.quit = False
        self.backends: list[Backend] = []
        self.backend_map: dict[str, Backend] = {}
        self.discover: list[Package] = []
        self.all_packages: list[Package] = []
        self.runtimes: list[Package] = []
        self.installed: list[Package] = []
        self.updates: list[Package] = []
        self._visible: list[Package] = []
        self._preview_scroll = 0
        self._data_version = 0
        self._filter_cache: tuple[tuple[str, str, int, str], list[Package]] | None = None
        self.type_filter = "all"
        self._load_total = 0
        self._load_done = 0
        self.notice = ""

    # ------------------------------------------------------------------ setup

    def run(self) -> None:
        curses.raw()
        curses.noecho()
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        self.stdscr.keypad(True)
        init_colors()
        log(f"theme palette: {theme_module.describe()}")
        try:
            self.stdscr.bkgd(" ", attr("window"))
        except curses.error:
            pass
        self.draw()
        self.load_data(refresh=self.refresh_on_load)
        self.loading = False
        self.status = self.ready_status()
        if theme_module.refresh_if_changed():
            self.stdscr.bkgd(" ", attr("window"))
        self.draw()
        while not self.quit:
            try:
                key = self.stdscr.get_wch()
            except curses.error:
                continue
            if theme_module.refresh_if_changed():
                log(f"theme palette changed: {theme_module.describe()}")
                self.stdscr.bkgd(" ", attr("window"))
                self.draw()
            self.handle_key(key)
            if not self.quit:
                self.draw()

    def ready_status(self, width: int | None = None) -> str:
        if width is None:
            try:
                width = self.stdscr.getmaxyx()[1] if self.stdscr is not None else 200
            except Exception:
                width = 200
        counts = {
            "discover": format_count(len(self.discover)),
            "all": format_count(len(self.all_packages)),
            "runtimes": format_count(len(self.runtimes)),
            "installed": format_count(len(self.installed)),
            "updates": format_count(len(self.updates)),
        }
        if width >= 140:
            return (
                f"READY  DISCOVER {counts['discover']}   ALL PACKAGES {counts['all']}   "
                f"RUNTIMES {counts['runtimes']}   INSTALLED {counts['installed']}   "
                f"UPDATES {counts['updates']}"
            )
        if width >= 100:
            return (
                f"READY  DISCOVER {counts['discover']}   ALL {counts['all']}   "
                f"RUNTIMES {counts['runtimes']}   INSTALLED {counts['installed']}   "
                f"UPDATES {counts['updates']}"
            )
        return (
            f"READY  D {counts['discover']} · ALL {counts['all']} · "
            f"RT {counts['runtimes']} · I {counts['installed']} · U {counts['updates']}"
        )

    def load_data(self, refresh: bool = False) -> None:
        self.loading = True
        self.warnings = []
        self._load_done = 0
        self.backends = [AptBackend(), FlatpakBackend()]
        self._load_total = len(self.backends)
        self.backend_map = {backend.name: backend for backend in self.backends}
        for backend in self.backends:
            if not backend.available():
                self.warnings.append(f"{backend.label}: {backend.unavailable_reason()}")
                self._load_done += 1
                continue
            self.status = f"Reading {backend.label} metadata…"
            self.draw()
            try:
                backend.load(refresh=refresh)
                warnings = getattr(backend, "warnings", [])
                if warnings:
                    self.warnings.extend(f"{backend.label}: {warning}" for warning in warnings)
            except Exception as exc:
                self.warnings.append(f"{backend.label}: {exc}")
            finally:
                self._load_done += 1
        self.rebuild()
        self.loading = False
        self.status = self.ready_status()

    @staticmethod
    def _mark_installed(package: Package, installed: dict[tuple[str, str], Package]) -> Package:
        match = installed.get(package.key)
        if match is not None:
            package.installed = True
            package.installed_version = match.installed_version or match.version
            package.scope = match.scope or package.scope
            package.origin = match.origin or package.origin
            package.status = "installed"
        return package

    def rebuild(self) -> None:
        installed_keys: dict[tuple[str, str], Package] = {}
        runtime_installed: dict[tuple[str, str], Package] = {}
        for backend in self.backends:
            try:
                for package in backend.installed():
                    installed_keys[package.key] = package
            except Exception:
                continue
            getter = getattr(backend, "installed_runtimes", None)
            if getter is None:
                continue
            try:
                for package in getter():
                    runtime_installed[package.key] = package
            except Exception:
                continue

        discover: list[Package] = []
        all_packages: list[Package] = []
        for backend in self.backends:
            try:
                for package in backend.packages():
                    discover.append(self._mark_installed(package, installed_keys))
            except Exception:
                continue
            getter = getattr(backend, "all_packages", None)
            if getter is None:
                continue
            try:
                for package in getter():
                    all_packages.append(self._mark_installed(package, installed_keys))
            except Exception:
                continue

        runtimes: list[Package] = []
        for backend in self.backends:
            getter = getattr(backend, "runtimes", None)
            if getter is None:
                continue
            try:
                for package in getter():
                    match = runtime_installed.get(package.key)
                    if match is not None:
                        package.installed = True
                        package.installed_version = match.installed_version or match.version
                        package.version = match.version or package.version
                        package.scope = match.scope or package.scope
                        package.origin = match.origin or package.origin
                        package.status = "installed"
                        package.extra["installation"] = match.extra.get(
                            "installation", match.scope or package.scope
                        )
                        package.extra["installations"] = list(
                            match.extra.get("installations") or [match.scope or package.scope]
                        )
                    runtimes.append(package)
            except Exception:
                continue

        runtime_keys = {package.key for package in runtimes}
        for package in runtime_installed.values():
            if package.key not in runtime_keys:
                runtimes.append(package)
                runtime_keys.add(package.key)

        installed = list(installed_keys.values())
        updates: list[Package] = []
        for backend in self.backends:
            try:
                updates.extend(backend.updates())
            except Exception:
                continue

        # Mark applications that exist in both backends under the same name.
        by_name: dict[str, list[Package]] = {}
        for package in discover:
            by_name.setdefault(normalize_name(package.name), []).append(package)
        for group in by_name.values():
            backends = {package.backend for package in group}
            if len(backends) < 2:
                continue
            for package in group:
                alt = [
                    f"{other.source_label} {other.id}"
                    for other in group
                    if other.backend != package.backend
                ]
                if alt:
                    package.extra["alt_sources"] = alt

        discover.sort(key=lambda pkg: (pkg.name.lower(), pkg.backend, pkg.id))
        all_packages.sort(key=lambda pkg: (pkg.name.lower(), pkg.backend, pkg.id))
        installed.sort(key=lambda pkg: (pkg.name.lower(), pkg.backend, pkg.scope))
        runtimes.sort(key=lambda pkg: (pkg.name.lower(), pkg.id, pkg.branch))
        updates.sort(key=lambda pkg: (pkg.name.lower(), pkg.backend))

        self.discover = discover
        self.all_packages = all_packages
        self.runtimes = runtimes
        self.installed = installed
        self.updates = updates
        self._data_version += 1
        self._filter_cache = None
        self.clamp_index()

    def packages_for_section(self, section: str) -> list[Package]:
        if section == "discover":
            return self.discover
        if section == "all":
            return self.all_packages
        if section == "runtimes":
            return self.runtimes
        if section == "installed":
            return self.installed
        return self.updates

    def section_packages(self) -> list[Package]:
        return self.packages_for_section(self.section)

    def filtered(self) -> list[Package]:
        cache_key = (self.section, self.query, self._data_version, self.type_filter)
        if self._filter_cache is not None and self._filter_cache[0] == cache_key:
            return self._filter_cache[1]
        packages = self.section_packages()
        if self.section in SEARCHABLE_KIND_SECTIONS and self.type_filter != "all":
            wanted = "APP" if self.type_filter == "app" else "TOOL"
            packages = [package for package in packages if package.kind == wanted]
        tokens = [token for token in self.query.lower().split() if token]
        if not tokens:
            self._filter_cache = (cache_key, packages)
            return packages

        scored: list[tuple[int, str, Package]] = []
        for package in packages:
            name = package.name.lower()
            app_id = package.id.lower()
            haystack = " ".join(
                [
                    package.name,
                    package.id,
                    package.summary,
                    package.developer,
                    package.section,
                    package.origin,
                    package.version,
                    package.installed_version,
                    package.role,
                    role_label(package.role),
                    package.branch,
                ]
            ).lower()
            if not all(token in haystack for token in tokens):
                continue
            score = 0
            for token in tokens:
                if name.startswith(token):
                    score += 120
                elif token in name:
                    score += 70
                elif token in app_id:
                    score += 45
                elif token in package.summary.lower():
                    score += 20
            scored.append((-score, package.name.lower(), package))
        scored.sort(key=lambda item: (item[0], item[1]))
        result = [item[2] for item in scored]
        self._filter_cache = (cache_key, result)
        return result

    def visible(self) -> list[Package]:
        packages = self.filtered()
        if self.index >= len(packages):
            self.index = max(0, len(packages) - 1)
        if self.index < 0:
            self.index = 0
        self._visible = packages
        return packages

    def current(self) -> Package | None:
        packages = self.visible()
        if not packages:
            return None
        return packages[self.index]

    def clamp_index(self) -> None:
        packages = self.filtered()
        if not packages:
            self.index = 0
            self.scroll = 0
            self._preview_scroll = 0
            return
        self.index = max(0, min(self.index, len(packages) - 1))

    def action_packages(self) -> list[Package]:
        packages = self.visible()
        if not packages:
            return []
        marked = [package for package in packages if package.key in self.marked]
        if marked:
            return marked
        current = packages[self.index]
        return [current]

    def toggle_mark(self) -> None:
        current = self.current()
        if current is None:
            return
        if current.key in self.marked:
            self.marked.remove(current.key)
        else:
            self.marked.add(current.key)
        self.move(1)

    def move(self, delta: int) -> None:
        packages = self.visible()
        if not packages:
            return
        self.index = max(0, min(self.index + delta, len(packages) - 1))
        self._preview_scroll = 0

    # ------------------------------------------------------------------- draw

    def put(self, y: int, x: int, text: str, attributes: int, width: int | None = None) -> None:
        try:
            height, screen_width = self.stdscr.getmaxyx()
            if y < 0 or y >= height or x < 0 or x >= screen_width:
                return
            limit = screen_width - x if width is None else min(width, screen_width - x)
            if limit <= 0:
                return
            self.stdscr.addnstr(y, x, text, limit, attributes)
        except curses.error:
            pass

    def fill(self, y: int, x: int, width: int, attributes: int, char: str = " ") -> None:
        if width <= 0:
            return
        self.put(y, x, char * width, attributes, width)

    def rule(self, y: int, x: int, width: int, pair: str = "window_border") -> None:
        self.put(y, x, "─" * width, attr(pair), width)

    def put_right(
        self,
        y: int,
        right: int,
        text: str,
        attributes: int,
        max_width: int | None = None,
    ) -> None:
        """Right-align text so its final cell sits on ``right``."""

        if max_width is not None:
            text = clip(text, max_width)
        text = clip(text, right + 1)
        if not text:
            return
        self.put(y, max(0, right - len(text) + 1), text, attributes, len(text))

    def put_centered(self, y: int, x: int, width: int, text: str, attributes: int) -> None:
        text = clip(text, width)
        start = max(0, (width - len(text)) // 2)
        self.put(y, x + start, text, attributes, max(0, width - start))

    # --------------------------------------------------------------- shell

    def draw(self) -> None:
        self.stdscr.erase()
        height, width = self.stdscr.getmaxyx()
        if height < 20 or width < 70:
            self.draw_too_small(height, width)
            self.stdscr.refresh()
            return

        layout = compute_layout(height, width)
        self.draw_header(layout)
        self.draw_header_rule(layout)
        self.draw_sidebar(layout)
        self.draw_content(layout)
        self.draw_footer_rule(layout)
        self.draw_footer(layout)
        if self.modal:
            self.draw_modal(height, width)
        self.update_cursor(layout)
        self.stdscr.refresh()

    def draw_too_small(self, height: int, width: int) -> None:
        title = "ZNERTIA Software Installer"
        hint = f"Window too small · {width} × {height} · minimum 70 × 20"
        self.put(
            max(0, height // 2 - 1),
            max(0, (width - len(title)) // 2),
            clip(title, width),
            bold("window_accent"),
        )
        self.put(
            max(0, height // 2),
            max(0, (width - len(hint)) // 2),
            clip(hint, width),
            attr("window_subtle"),
        )

    def draw_frame(self, layout: Layout) -> None:
        height, width = layout.height, layout.width
        stroke = bold("window")
        for y in range(1, height - 1):
            self.put(y, 0, "│", stroke)
            self.put(y, width - 1, "│", stroke)
        self.put(0, 0, "┌" + "─" * (width - 2) + "┐", stroke, width)
        self.put(
            height - 1,
            0,
            "└" + "─" * (width - 2) + "┘",
            stroke,
            width,
        )

    def draw_header(self, layout: Layout) -> None:
        y = 1
        x = 2
        wordmark = "ZNERTIA"
        self.put(y, x, wordmark, bold("window_accent"))
        divider = x + len(wordmark) + 2
        self.put(y, divider, "·", attr("window_subtle"))
        self.put(y, divider + 2, "Software", attr("window"))

        right = layout.width - 3
        if self.loading:
            label = "Loading"
            if self._load_total:
                label += f" {self._load_done}/{self._load_total}"
            start = max(divider + 20, right - len(label) - 3)
            self.put(y, start, ICON_SPINNER, bold("window_accent"))
            self.put(y, start + 2, clip(label, right - start - 2), attr("window_soft"))
        elif self.warnings:
            label = f"{len(self.warnings)} warning{'s' if len(self.warnings) != 1 else ''}"
            start = max(divider + 20, right - len(label) - 3)
            self.put(y, start, ICON_WARNING, attr("window_warn"))
            self.put(y, start + 2, clip(label, right - start - 2), attr("window_warn"))

    def draw_header_rule(self, layout: Layout) -> None:
        y = 2
        width = max(1, layout.width - 4)
        self.put(y, 2, "─" * width, attr("window_border"), width)

    def draw_sidebar(self, layout: Layout) -> None:
        x = 2
        width = max(1, layout.sidebar_width - 1)
        for y in range(layout.body_top, layout.body_bottom + 1):
            self.fill(y, x, width, attr("window"))

        if layout.show_sidebar_label:
            self.put(layout.body_top + 1, x + 1, "Library", attr("window_subtle"))

        nav_top = layout.body_top + (2 if layout.show_sidebar_label else 1)
        gap = 1 if layout.body_bottom - layout.body_top + 1 >= 24 else 0
        row = nav_top
        for section in SECTIONS:
            if row > layout.body_bottom - 1:
                break
            self.draw_nav_item(row, section, layout, x, width)
            row += 1 + gap

        footer_rows = 2 if layout.body_bottom - layout.body_top + 1 >= 20 else 1
        footer_top = layout.body_bottom - footer_rows + 1
        if footer_top > row:
            if layout.sidebar_labels:
                self.put(
                    footer_top,
                    x + 1,
                    "?  Help",
                    attr("window_subtle"),
                    min(7, width),
                )
            else:
                self.put_centered(
                    layout.body_bottom,
                    x,
                    width,
                    "?",
                    attr("window_subtle"),
                )

    def draw_nav_item(
        self,
        y: int,
        section: str,
        layout: Layout,
        x: int,
        width: int,
    ) -> None:
        active = section == self.section
        if active:
            self.fill(y, x, width, attr("selected"))
            self.put(y, x, "›", bold("selected_green"))

        if layout.sidebar_labels:
            icon_x = x + 2
            label_x = x + 4
        else:
            icon_x = x + max(0, (width - 1) // 2)
            label_x = x + 2

        icon_pair = "selected_green" if active else "window_subtle"
        self.put(y, icon_x, NAV_ICONS[section], bold(icon_pair) if active else attr(icon_pair))

        if not layout.sidebar_labels:
            return

        label = SECTION_TITLES[section]
        label_pair = "selected" if active else "window_soft"
        available = layout.divider_x - label_x - 1
        self.put(
            y,
            label_x,
            clip(label, max(1, available)),
            bold(label_pair) if active else attr(label_pair),
            max(1, available),
        )

        if section in ("installed", "updates"):
            count = len(self.packages_for_section(section))
            if count:
                if active:
                    count_pair = "selected_muted"
                elif section == "updates":
                    count_pair = "window_info"
                else:
                    count_pair = "window_soft"
                self.put_right(
                    y,
                    layout.divider_x - 2,
                    format_count(count),
                    attr(count_pair),
                    max(1, layout.sidebar_width - 9),
                )

    def draw_content(self, layout: Layout) -> None:
        self.draw_title(layout)
        self.draw_search(layout)
        self.draw_results(layout)
        self.draw_info(layout)

    def draw_title(self, layout: Layout) -> None:
        title = SECTION_TITLES[self.section]
        self.put(layout.title_y, layout.content_x, title, bold("window_accent"), layout.content_width)

        count = len(self.visible())
        noun = "runtime" if self.section == "runtimes" else "package"
        count_label = f"{format_count(count)} {noun}{'' if count == 1 else 's'}"
        self.put_right(
            layout.title_y,
            layout.content_right,
            count_label,
            attr("window_soft"),
            max(1, layout.content_width // 2),
        )

        description = SECTION_DESCRIPTIONS[self.section]
        if self.query:
            description = f"Results for “{clip(self.query, 36)}”  ·  {description}"
        if self.section in SEARCHABLE_KIND_SECTIONS and self.type_filter != "all":
            description = f"{description}  ·  {self.filter_label()} only"
        self.put(
            layout.subtitle_y,
            layout.content_x,
            clip(description, layout.content_width),
            attr("window_soft"),
            layout.content_width,
        )

    def filter_label(self) -> str:
        return {"all": "All types", "app": "Apps", "tool": "Tools"}[self.type_filter]

    def search_text_width(self, layout: Layout) -> int:
        filter_width = 0
        if self.section in SEARCHABLE_KIND_SECTIONS:
            filter_width = len(f" {ICON_FILTER} {self.filter_label()} ") + 2
        return max(4, layout.content_width - 5 - filter_width)

    def draw_search(self, layout: Layout) -> None:
        y = layout.search_y
        x = layout.content_x
        width = layout.content_width
        right = layout.content_right
        field_pair = "selected" if self.search_focus else "panel"
        icon_pair = "selected_green" if self.search_focus else "panel_green"
        self.fill(y, x, width, attr(field_pair))
        self.put(y, x, "›", bold(icon_pair))

        self.put(y, x + 2, ICON_SEARCH, bold(icon_pair) if self.search_focus else attr(icon_pair))

        available = self.search_text_width(layout)
        text_x = x + 4
        if self.query:
            shown = search_query_view(self.query, available)
            text_pair = "selected" if self.search_focus else "panel"
        else:
            shown = "Search applications, packages and runtimes"
            text_pair = "selected_muted" if self.search_focus else "panel_muted"
        self.put(y, text_x, shown, attr(text_pair), available)

        if self.section in SEARCHABLE_KIND_SECTIONS:
            chip = f" {ICON_FILTER} {self.filter_label()} "
            chip_x = max(text_x + 2, right - len(chip) + 1)
            if self.type_filter != "all":
                self.fill(y, chip_x, len(chip), attr("tab_active"))
                self.put(y, chip_x, chip, bold("tab_active"), len(chip))
            else:
                quiet_pair = "selected_muted" if self.search_focus else "panel_subtle"
                self.put(y, chip_x, clip(chip, right - chip_x + 1), attr(quiet_pair))

    def draw_results(self, layout: Layout) -> None:
        packages = self.visible()
        visible_rows = layout.list_height
        if visible_rows <= 0:
            return

        self.draw_results_header(layout)
        if not packages:
            self.draw_list_state(layout, packages)
            return

        if self.index < self.scroll:
            self.scroll = self.index
        if self.index >= self.scroll + visible_rows:
            self.scroll = self.index - visible_rows + 1
        self.scroll = max(0, min(self.scroll, max(0, len(packages) - visible_rows)))

        for offset in range(visible_rows):
            index = self.scroll + offset
            if index >= len(packages):
                break
            package = packages[index]
            self.draw_result_row(
                layout.list_top + offset,
                layout.content_x,
                package,
                index == self.index,
                package.key in self.marked,
                layout,
            )
        self.draw_scrollbar(layout, len(packages), visible_rows)

    def draw_results_header(self, layout: Layout) -> None:
        y = layout.list_top - 1
        if y <= layout.search_y:
            return
        (
            _row_width,
            name_width,
            summary_x,
            summary_width,
            source_x,
            source_width,
            size_x,
            size_width,
        ) = list_columns(layout)
        x = layout.content_x
        header_pair = attr("window_subtle")
        self.put(y, x + 4, pad("PACKAGE", name_width), header_pair, name_width)
        self.put(
            y,
            x + summary_x,
            pad("DESCRIPTION", summary_width),
            header_pair,
            summary_width,
        )
        self.put(
            y,
            x + source_x,
            pad("SOURCE", source_width),
            header_pair,
            source_width,
        )
        self.put(
            y,
            x + size_x,
            pad("SIZE", size_width, align="right"),
            header_pair,
            size_width,
        )

    def draw_result_row(
        self,
        y: int,
        x: int,
        package: Package,
        selected: bool,
        marked: bool,
        layout: Layout,
    ) -> None:
        (
            row_width,
            name_width,
            summary_x,
            summary_width,
            source_x,
            source_width,
            size_x,
            size_width,
        ) = list_columns(layout)
        if selected:
            self.fill(y, x, row_width, attr("selected"))
            self.put(y, x, "›", bold("selected_green"))

        if package.is_update:
            glyph = ICON_UPDATE
            glyph_pair = "selected_green" if selected else "window_info"
        elif package.installed:
            glyph = "✓"
            glyph_pair = "selected_green" if selected else "window_accent"
        elif package.is_low_level:
            glyph = "!"
            glyph_pair = "selected_soft" if selected else "window_warn"
        else:
            glyph, glyph_pair = "", ""
        if glyph:
            self.put(y, x + 1, glyph, bold(glyph_pair) if selected else attr(glyph_pair))
        if marked:
            self.put(
                y,
                x + 2,
                ICON_CHECK,
                bold("selected_green" if selected else "window_accent"),
            )

        name = package.name or package.id
        self.put(
            y,
            x + 4,
            pad(name, name_width),
            bold("selected") if selected else attr("window"),
            name_width,
        )

        summary = package.summary or package.id or "No description available"
        self.put(
            y,
            x + summary_x,
            pad(summary, summary_width),
            attr("selected_soft" if selected else "window_soft"),
            summary_width,
        )

        source = "APT" if package.backend == "apt" else "Flatpak"
        size = package.installed_size or package.download_size or "—"
        meta_pair = attr("selected_soft" if selected else "window_soft")
        self.put(
            y,
            x + source_x,
            pad(source, source_width),
            meta_pair,
            source_width,
        )
        self.put(
            y,
            x + size_x,
            pad(size, size_width, align="right"),
            meta_pair,
            size_width,
        )

    def draw_scrollbar(self, layout: Layout, total: int, visible_rows: int) -> None:
        if total <= visible_rows or visible_rows <= 0:
            return
        x = layout.content_x + layout.content_width - 1
        thumb_height = max(1, round(visible_rows * visible_rows / total))
        max_scroll = max(1, total - visible_rows)
        thumb_top = round(self.scroll / max_scroll * (visible_rows - thumb_height))
        for offset in range(visible_rows):
            if thumb_top <= offset < thumb_top + thumb_height:
                self.put(layout.list_top + offset, x, "┃", bold("window_accent"))
            else:
                self.put(layout.list_top + offset, x, "│", attr("window_subtle"))

    def draw_list_state(self, layout: Layout, packages: list[Package]) -> None:
        area_height = layout.list_height
        if area_height <= 0:
            return
        if self.loading:
            icon = ICON_SPINNER
            title = "Loading packages"
            hint = "Reading metadata from APT and Flatpak"
        elif self.query:
            icon = ICON_SEARCH
            title = "No packages found"
            hint = f"Nothing matches “{clip(self.query, 34)}”. Try another search."
        elif self.warnings:
            icon = ICON_WARNING
            title = "Couldn’t load packages"
            hint = "Some repositories failed. Press ? for details or r to retry."
        elif self.section == "updates":
            icon = ICON_CHECK
            title = "Everything is up to date"
            hint = "No updates are currently available."
        elif self.section == "installed":
            icon = ICON_PACKAGE
            title = "Nothing installed yet"
            hint = "Install software from Discover or All Packages."
        elif self.section == "runtimes":
            icon = "\uf1b3"
            title = "No runtimes found"
            hint = "Refresh metadata to check the Flatpak remote."
        else:
            icon = ICON_PACKAGE
            title = "No packages available"
            hint = "Refresh metadata or check the configured repositories."

        block: list[tuple[str, str, str]] = [(icon, "window_accent", "icon")]
        if area_height >= 3:
            block.append((title, "window", "title"))
        if area_height >= 4:
            block.append((hint, "window_soft", "hint"))
        if self.loading and self._load_total and area_height >= 5:
            bar_width = max(8, min(20, layout.content_width // 4))
            filled = round(bar_width * self._load_done / self._load_total)
            bar = "─" * filled + "·" * (bar_width - filled)
            block.append((bar, "window_accent", "bar"))

        start = layout.list_top + max(0, (area_height - len(block)) // 2)
        for offset, (text, pair, kind) in enumerate(block):
            y = start + offset
            if y > layout.list_bottom:
                break
            attributes = bold(pair) if kind in {"icon", "title"} else attr(pair)
            max_width = max(1, layout.content_width - 2)
            self.put_centered(
                y,
                layout.content_x,
                layout.content_width,
                clip(text, max_width),
                attributes,
            )

    def draw_info(self, layout: Layout) -> None:
        package = self.current()
        x = layout.content_x
        y = layout.info_top
        width = layout.content_width
        height = layout.info_height
        self.draw_rounded_box(
            y,
            x,
            height,
            width,
            title="Details",
            border_pair="window_border",
            fill_pair="window",
            title_pair="window_accent",
        )
        inner_rows = height - 2
        if inner_rows <= 0:
            return
        inner_x = x + 2
        inner_width = max(8, width - 4)

        if package is None:
            self.put(y + 1, inner_x, ICON_PACKAGE, attr("window_subtle"))
            self.put(
                y + 1,
                inner_x + 2,
                "Select a package to view its details.",
                attr("window_soft"),
                max(1, inner_width - 2),
            )
            return

        if package.is_update:
            status, status_pair = "Update available", "window_info"
        elif package.installed:
            status, status_pair = "Installed", "window_accent"
        elif package.is_runtime:
            status, status_pair = "Runtime", "window_soft"
        else:
            status, status_pair = "Available", "window_soft"

        name = package.name or package.id
        name_width = max(8, inner_width - len(status) - 3)
        self.put(
            y + 1,
            inner_x,
            clip(name, name_width),
            bold("window"),
            name_width,
        )
        self.put_right(y + 1, x + width - 3, status, bold(status_pair))

        body_rows = package_info_rows(package, inner_width)
        visible_rows = inner_rows - 1
        if visible_rows <= 0:
            return
        max_scroll = max(0, len(body_rows) - visible_rows)
        self._preview_scroll = max(0, min(self._preview_scroll, max_scroll))
        start = self._preview_scroll
        label_width = info_label_width(inner_width)
        value_x = inner_x + label_width + 1
        value_width = max(1, inner_width - label_width - 1)
        for offset in range(visible_rows):
            index = start + offset
            if index >= len(body_rows):
                break
            label, value, pair = body_rows[index]
            row_y = y + 2 + offset
            if label:
                self.put(
                    row_y,
                    inner_x,
                    pad(label, label_width),
                    bold("window_soft"),
                    label_width,
                )
            value_pair = "window_warn" if pair in {"panel_warn", "window_warn"} else "window"
            self.put(
                row_y,
                value_x,
                clip(value, value_width),
                attr(value_pair),
                value_width,
            )

        if len(body_rows) > visible_rows:
            end = min(start + visible_rows, len(body_rows))
            hint = f" {start + 1}-{end}/{len(body_rows)} "
        else:
            hint = " Enter  Full details "
        self.put_right(y, x + width - 3, hint, attr("window_subtle"), max(8, width // 2))

    def draw_rounded_box(
        self,
        y: int,
        x: int,
        height: int,
        width: int,
        title: str = "",
        border_pair: str = "window",
        fill_pair: str = "window",
        title_pair: str = "window_soft",
    ) -> None:
        if height <= 0 or width <= 0:
            return
        stroke = bold(border_pair)
        for row in range(height):
            self.fill(y + row, x, width, attr(fill_pair))
        self.put(y, x, "┌", stroke)
        self.put(y, x + width - 1, "┐", stroke)
        self.put(y + height - 1, x, "└", stroke)
        self.put(y + height - 1, x + width - 1, "┘", stroke)
        self.put(y, x + 1, "─" * (width - 2), stroke, width - 2)
        self.put(
            y + height - 1,
            x + 1,
            "─" * (width - 2),
            stroke,
            width - 2,
        )
        for row in range(1, height - 1):
            self.put(y + row, x, "│", stroke)
            self.put(y + row, x + width - 1, "│", stroke)
        if title and width > 8:
            label = f" {title} "
            self.put(
                y,
                x + 2,
                label,
                bold(title_pair),
                min(len(label), width - 4),
            )

    # --------------------------------------------------------------- footer

    def draw_footer_rule(self, layout: Layout) -> None:
        y = layout.footer_rule
        width = max(1, layout.width - 4)
        self.put(y, 2, "─" * width, attr("window_border"), width)

    def footer_actions(self) -> tuple[tuple[str, str], tuple[str, str]]:
        if self.loading:
            return ("Loading", "tab_active"), ("Help", "selected")
        packages = self.action_packages()
        current = self.current()
        if current is None or not packages:
            return ("Refresh", "tab_active"), ("Help", "selected")

        if self.section == "updates":
            primary = ("Update", "tab_active")
        elif self.section == "installed":
            primary = ("Remove", "danger")
        elif any(package.is_update for package in packages):
            primary = ("Update", "tab_active")
        elif all(package.installed for package in packages):
            primary = ("Remove", "danger")
        else:
            primary = ("Install", "tab_active")
        return primary, ("Details", "selected")

    def footer_summary(self) -> list[tuple[str, str]]:
        if self.notice:
            return [("!  " + self.notice, "window_warn")]
        if self.loading:
            return [("Reading package catalog", "window_soft")]
        marked = [package for package in self.visible() if package.key in self.marked]
        if marked:
            apt = sum(1 for package in marked if package.backend == "apt")
            flatpak = len(marked) - apt
            return [
                (f"{len(marked)} selected", "window"),
                (f"·  {apt} APT  ·  {flatpak} Flatpak", "window_soft"),
            ]
        current = self.current()
        if current is None:
            return [("No package selected", "window_subtle")]
        name = clip(current.name or current.id, 34)
        if current.is_update:
            state = "Update"
        elif current.installed:
            state = "Installed"
        else:
            state = ""
        source = "APT" if current.backend == "apt" else "Flatpak"
        version = current.installed_version if current.installed and not current.is_update else current.version
        size = current.installed_size or current.download_size
        detail = "  ·  ".join(part for part in (state, source, version, size) if part)
        return [(name, "window"), (f"·  {detail}", "window_soft")]

    def draw_footer(self, layout: Layout) -> None:
        y = layout.footer_y
        x = 2
        width = layout.width - 4
        self.fill(y, x, width, attr("window"))

        primary, secondary = self.footer_actions()
        right = layout.width - 3
        primary_start = self.draw_button(y, right, *primary)
        secondary_right = primary_start - 2
        secondary_start = self.draw_button(y, secondary_right, *secondary)
        summary_right = secondary_start - 3

        segments = self.footer_summary()
        cursor = x
        for index, (text, pair) in enumerate(segments):
            if cursor > summary_right:
                break
            available = summary_right - cursor + 1
            shown = clip(text, available)
            if shown:
                attributes = bold(pair) if index == 0 else attr(pair)
                self.put(y, cursor, shown, attributes, len(shown))
                cursor += len(shown)
            if index < len(segments) - 1:
                cursor += 1

    def draw_button(self, y: int, right: int, label: str, pair: str) -> int:
        text = f" {label} "
        start = right - len(text) + 1
        if start < 1:
            return right
        if pair in {"tab_active", "danger"}:
            self.fill(y, start, len(text), attr(pair))
            self.put(y, start, text, bold(pair), len(text))
        else:
            # Secondary actions remain terminal-clean: accent text, no panel.
            rendered_pair = "window_accent" if pair in {"selected", "window_accent"} else pair
            self.put(y, start, text, bold(rendered_pair), len(text))
        return start

    # ---------------------------------------------------------------- modal

    def draw_modal(self, height: int, width: int) -> None:
        modal = self.modal
        if not modal:
            return
        kind = modal.get("type")
        if kind == "help":
            lines = self.help_lines()
            title = "Keyboard shortcuts"
        elif kind == "confirm":
            lines, title = self.confirm_lines()
        elif kind == "result":
            lines = modal.get("lines", [])
            title = modal.get("title", "Result")
        elif kind == "error":
            lines = wrap(modal.get("message", ""), 66)
            title = "Something went wrong"
        elif kind == "details":
            lines, title = self.details_lines(modal.get("package"))
        else:
            return

        box_width = min(width - 6, 88)
        box_height = min(height - 4, max(9, len(lines) + 5))
        x = max(1, (width - box_width) // 2)
        y = max(1, (height - box_height) // 2)
        self.draw_rounded_box(
            y,
            x,
            box_height,
            box_width,
            title=title,
            border_pair="window",
            fill_pair="window",
            title_pair="window_accent",
        )

        content_top = y + 1
        content_bottom = y + box_height - 3
        max_lines = max(1, content_bottom - content_top + 1)
        scroll = int(modal.get("scroll", 0))
        scroll = max(0, min(scroll, max(0, len(lines) - max_lines)))
        modal["scroll"] = scroll
        for offset in range(max_lines):
            index = scroll + offset
            if index >= len(lines):
                break
            line = lines[index]
            attributes = attr("window_soft")
            if line.startswith("!"):
                attributes = attr("window_warn")
                line = line[1:]
            elif line.startswith("+"):
                attributes = bold("window_accent")
                line = line[1:]
            elif line.startswith("-"):
                attributes = attr("window_subtle")
                line = line[1:]
            self.put(
                content_top + offset,
                x + 2,
                clip(line, box_width - 4),
                attributes,
                box_width - 4,
            )

        if len(lines) > max_lines:
            end = min(scroll + max_lines, len(lines))
            hint = f"{scroll + 1}-{end}/{len(lines)}"
            self.put_right(y, x + box_width - 3, f" {hint} ", attr("window_subtle"))

        footer = modal.get("footer") or "Enter / Esc close"
        self.put(
            y + box_height - 2,
            x + 2,
            clip(footer, box_width - 4),
            bold("window_accent"),
            box_width - 4,
        )

    def help_lines(self) -> list[str]:
        lines = [
            "+Navigation",
            "  ↑ ↓ / J K        move selection",
            "  PgUp PgDn        page",
            "  Home End / G G   first / last",
            "  Tab / Shift-Tab  switch section",
            "  /                search",
            "  Esc              leave search / clear query",
            "  Space            mark item",
            "  a / c            mark all visible / clear marks",
            "  f                cycle type filter (all / apps / tools)",
            "  Enter / V        full details",
            "  [ / ]            scroll the information panel",
            "",
            "+Actions",
            "  i                install selected (or current)",
            "  x                remove selected (or current)",
            "  U                update selected (or current)",
            "  r                refresh metadata",
            "  q                quit",
            "",
            "+Views",
            "  Discover         curated applications and command-line tools",
            "  All Packages     every available APT package",
            "  Runtimes         Flatpak runtime refs (one per id + branch)",
            "  Installed        installed software and current versions",
            "  Updates          packages with an available upgrade",
            "",
            "+Sources",
            "  APT              Debian packages via apt-cache / apt-get / dpkg",
            "  Flatpak          Flathub applications and runtimes via flatpak",
            "  !                low-level system / development dependency",
            "  *                also available from the other backend",
            "",
            "+Safety",
            "  Every operation is confirmed before execution.",
            "  APT transactions are simulated first, including removals.",
            "  Flatpak removal never passes --delete-data.",
            "  The interface never runs as root; sudo authenticates in the terminal.",
        ]
        if self.warnings:
            lines.extend(["", "+Warnings"])
            lines.extend(f"!{warning}" for warning in self.warnings[:8])
        return lines

    def confirm_lines(self) -> tuple[list[str], str]:
        pending = self.pending
        if pending is None:
            return ["No pending operation."], "Confirm"
        title = pending.kind.title()
        lines = [f"+{title}", ""]
        all_packages = [pkg for txn in pending.transactions for pkg in txn.packages]
        for package in all_packages[:8]:
            version = package.installed_version if pending.kind == "remove" else package.version
            source = "APT" if package.backend == "apt" else "Flatpak"
            lines.append(f"  {source:<7} {package.name}  {version or '—'}")
        if len(all_packages) > 8:
            lines.append(f"  … and {len(all_packages) - 8} more")
        lines.append("")
        for txn in pending.transactions:
            backend_label = "APT" if txn.backend == "apt" else "Flatpak"
            lines.append(f"+{backend_label}  {txn.title}")
            for line in txn.lines[:10]:
                lines.append(f"  {line}")
            if len(txn.lines) > 10:
                lines.append(f"  … {len(txn.lines) - 10} more lines")
            if txn.warning:
                lines.append(f"!{txn.warning}")
            lines.append("")
        if pending.kind == "remove":
            lines.append("!This is a removal operation. Review the package list carefully.")
        lines.append("+Enter confirm    Esc cancel")
        return lines, f"Confirm {title}"

    def details_lines(self, package: Package | None) -> tuple[list[str], str]:
        if package is None:
            return ["No selection."], "Package details"
        source = "APT" if package.backend == "apt" else "Flatpak"
        lines = [f"+{package.name or package.id}", f"-{source}  {package.id}", ""]
        label_width = info_label_width(76)
        for label, value, pair in package_info_rows(package, 76):
            if label:
                prefix = "!" if pair == "panel_warn" else "  "
                lines.append(f"{prefix}{label:<{label_width}}  {value}")
            else:
                lines.append(f"  {'':<{label_width}}  {value}")
        return lines, "Package details"

    def key_hints(self, width: int) -> str:
        """Short, state-dependent key map for the help footer."""

        if self.modal:
            if self.modal.get("type") == "confirm":
                return "↑↓ REVIEW   ENTER CONFIRM   ESC CANCEL"
            return "↑↓ SCROLL   ENTER / ESC CLOSE"
        if self.search_focus:
            return "↑↓ MOVE   ENTER ACCEPT   ESC CLEAR   CTRL-U RESET"
        actions = section_action_hints(self.section)
        compact_actions = section_action_hints(self.section, compact=True)
        if width >= 140:
            return (
                "↑↓ J/K MOVE  PGUP/PGDN PAGE  HOME/END EDGE  / SEARCH  SPACE MARK  "
                f"ENTER INFO  [ ] SCROLL  TAB  {actions}  ? HELP  q QUIT"
            )
        if width >= 118:
            return (
                "↑↓ J/K MOVE  / SEARCH  SPACE MARK  ENTER INFO  [ ] SCROLL  TAB  "
                f"{actions}  ? HELP  q QUIT"
            )
        if width >= 92:
            return (
                "↑↓ MOVE  / SEARCH  SPACE MARK  ENTER INFO  [ ] SCROLL  TAB  "
                f"{compact_actions}  ? HELP  q QUIT"
            )
        return (
            "↑↓ MOVE  / SEARCH  SPACE  ENTER INFO  [ ] SCROLL  TAB  "
            f"{compact_actions}  ?  q"
        )

    def update_cursor(self, layout: Layout) -> None:
        try:
            if self.search_focus and not self.modal:
                available = self.search_text_width(layout)
                x = layout.content_x + 4 + len(search_query_view(self.query, available))
                self.stdscr.move(layout.search_y, min(layout.content_right, x))
                curses.curs_set(1)
            else:
                curses.curs_set(0)
        except curses.error:
            pass

    # ------------------------------------------------------------------ input

    def handle_key(self, key) -> None:
        if key == curses.KEY_RESIZE:
            self.draw()
            return
        if key in (3, "\x03"):
            self.quit = True
            return
        self.notice = ""
        if self.modal:
            self.handle_modal(key)
            return
        if self.search_focus:
            self.handle_search(key)
            return
        self.handle_list(key)

    @staticmethod
    def is_enter(key) -> bool:
        return key in (curses.KEY_ENTER, 10, 13, "\n", "\r")

    @staticmethod
    def is_escape(key) -> bool:
        return key in (27, "\x1b")

    @staticmethod
    def is_backspace(key) -> bool:
        return key in (curses.KEY_BACKSPACE, 8, 127, "\b", "\x7f")

    def handle_search(self, key) -> None:
        if self.is_enter(key):
            self.search_focus = False
            return
        if self.is_escape(key):
            if self.query:
                self.query = ""
                self.index = 0
                self.scroll = 0
            else:
                self.search_focus = False
            return
        if self.is_backspace(key):
            self.query = self.query[:-1]
            self.index = 0
            self.scroll = 0
            self.clamp_index()
            return
        if isinstance(key, str):
            if key.isprintable():
                self.query += key
                self.index = 0
                self.scroll = 0
                self.clamp_index()
            return
        if key == 21:  # Ctrl-U
            self.query = ""
            self.index = 0
            self.scroll = 0
        elif key == curses.KEY_UP:
            self.move(-1)
        elif key == curses.KEY_DOWN:
            self.move(1)
        elif key == curses.KEY_PPAGE:
            self.move(-10)
        elif key == curses.KEY_NPAGE:
            self.move(10)
        elif key == curses.KEY_HOME:
            self.index = 0
            self._preview_scroll = 0
        elif key == curses.KEY_END:
            self.index = max(0, len(self.visible()) - 1)
            self._preview_scroll = 0

    def open_details(self) -> None:
        package = self.current()
        if package:
            self.modal = {
                "type": "details",
                "package": package,
                "scroll": 0,
                "footer": "↑↓ SCROLL   ESC CLOSE",
            }

    def handle_list(self, key) -> None:
        if isinstance(key, str):
            if key == "q":
                self.quit = True
            elif key == "?":
                self.modal = {"type": "help", "scroll": 0, "footer": "ESC / ENTER CLOSE"}
            elif key == "/":
                self.search_focus = True
            elif key == "\t":
                self.change_section(1)
            elif key == "k":
                self.move(-1)
            elif key == "j":
                self.move(1)
            elif key == "g":
                self.index = 0
                self.scroll = 0
                self._preview_scroll = 0
            elif key == "G":
                self.index = max(0, len(self.visible()) - 1)
                self._preview_scroll = 0
            elif key == " ":
                self.toggle_mark()
            elif key == "a":
                self.marked.update(package.key for package in self.visible())
                self.status = f"Marked {len(self.marked)} item(s)."
            elif key == "c":
                self.marked.clear()
                self.status = "Marks cleared."
            elif key == "f":
                self.cycle_type_filter()
            elif key == "[":
                self._preview_scroll = max(0, self._preview_scroll - 5)
            elif key == "]":
                self._preview_scroll += 5
            elif key == "i":
                self.prepare_action("install")
            elif key == "x":
                self.prepare_action("remove")
            elif key == "U":
                self.prepare_action("update")
            elif key == "r":
                self.refresh()
            elif key in ("v", "\n", "\r"):
                self.open_details()
            elif self.is_escape(key) and self.query:
                self.query = ""
                self.index = 0
                self.scroll = 0
            return

        if key == curses.KEY_UP:
            self.move(-1)
        elif key == curses.KEY_DOWN:
            self.move(1)
        elif key == curses.KEY_PPAGE:
            self.move(-10)
        elif key == curses.KEY_NPAGE:
            self.move(10)
        elif key == curses.KEY_HOME:
            self.index = 0
            self.scroll = 0
            self._preview_scroll = 0
        elif key == curses.KEY_END:
            self.index = max(0, len(self.visible()) - 1)
            self._preview_scroll = 0
        elif key == curses.KEY_BTAB:
            self.change_section(-1)
        elif key == curses.KEY_ENTER:
            self.open_details()
        elif key == 27 and self.query:
            self.query = ""
            self.index = 0
            self.scroll = 0

    def handle_modal(self, key) -> None:
        modal = self.modal
        if not modal:
            return
        if key == curses.KEY_RESIZE:
            return
        if key in (curses.KEY_UP, "k"):
            modal["scroll"] = max(0, int(modal.get("scroll", 0)) - 1)
        elif key in (curses.KEY_DOWN, "j"):
            modal["scroll"] = int(modal.get("scroll", 0)) + 1
        elif key == curses.KEY_PPAGE:
            modal["scroll"] = max(0, int(modal.get("scroll", 0)) - 10)
        elif key == curses.KEY_NPAGE:
            modal["scroll"] = int(modal.get("scroll", 0)) + 10
        elif modal.get("type") == "confirm" and self.is_enter(key):
            self.execute_pending()
        elif modal.get("type") == "confirm" and isinstance(key, str) and key in ("y", "Y"):
            self.execute_pending()
        elif self.is_escape(key) or self.is_enter(key):
            self.modal = None
        elif isinstance(key, str) and key == "q":
            self.modal = None


    def cycle_type_filter(self) -> None:
        """Cycle the app/tool filter: all → apps → tools → all."""

        if self.section not in SEARCHABLE_KIND_SECTIONS:
            self.status = "Type filter is available in Discover and All Packages."
            self.notice = self.status
            return
        order = ("all", "app", "tool")
        self.type_filter = order[(order.index(self.type_filter) + 1) % len(order)]
        self.index = 0
        self.scroll = 0
        self._filter_cache = None
        self.status = f"{SECTION_LABELS[self.section]}  ·  {len(self.visible())} items"

    def change_section(self, delta: int) -> None:
        index = SECTIONS.index(self.section)
        self.section = SECTIONS[(index + delta) % len(SECTIONS)]
        self.index = 0
        self.scroll = 0
        self._preview_scroll = 0
        self.marked.clear()
        self.status = f"{SECTION_LABELS[self.section]}  ·  {len(self.visible())} items"

    # ----------------------------------------------------------------- actions

    def prepare_action(self, kind: str) -> None:
        packages = self.action_packages()
        if not packages:
            self.status = "No package selected."
            self.notice = self.status
            return
        if kind == "install" and self.section not in ("discover", "all", "runtimes"):
            self.status = "Install is available in Discover, All Packages and Runtimes."
            self.notice = self.status
            return
        if kind == "update" and self.section == "runtimes":
            self.status = "Runtime updates are not offered in this view."
            self.notice = self.status
            return
        if kind == "remove" and not all(package.installed for package in packages):
            self.status = "Select installed packages to remove."
            self.notice = self.status
            return
        if kind == "update" and not all(package.is_update for package in packages):
            self.status = "Select available updates to apply."
            self.notice = self.status
            return

        groups: dict[str, list[Package]] = {}
        for package in packages:
            groups.setdefault(package.backend, []).append(package)

        self.status = "Preparing transaction…"
        self.draw()
        transactions: list[Transaction] = []
        try:
            for backend_name, group in groups.items():
                backend = self.backend_map.get(backend_name)
                if backend is None:
                    raise BackendError(f"backend unavailable: {backend_name}")
                if kind == "install":
                    transactions.append(backend.prepare_install(group))
                elif kind == "remove":
                    transactions.append(backend.prepare_remove(group))
                else:
                    transactions.append(backend.prepare_update(group))
        except BackendError as exc:
            self.modal = {
                "type": "error",
                "message": str(exc),
                "scroll": 0,
                "footer": "ESC / ENTER CLOSE",
            }
            self.status = "Transaction preparation failed."
            return
        except Exception as exc:
            self.modal = {
                "type": "error",
                "message": f"Unexpected error: {exc}",
                "scroll": 0,
                "footer": "ESC / ENTER CLOSE",
            }
            self.status = "Transaction preparation failed."
            return

        self.pending = Pending(kind, transactions)
        self.modal = {
            "type": "confirm",
            "scroll": 0,
            "footer": "ENTER CONFIRM   ESC CANCEL",
        }
        self.status = "Review the transaction and confirm."

    def execute_pending(self) -> None:
        pending = self.pending
        if pending is None:
            self.modal = None
            return
        self.modal = None
        self.status = "Running package operation…"
        self.draw()
        self.suspend()
        success = True
        last_code = 0
        try:
            print()
            print("ZNERTIA // SOFTWARE")
            print("────────────────────────────────────────────────────────────")
            print(f"{pending.kind.upper()}")
            for transaction in pending.transactions:
                print(f"  {transaction.backend.upper()}: {transaction.title}")
                for package in transaction.packages:
                    print(f"    {package.name}  {package.version or package.installed_version or ''}")
            print()
            print("The system package manager may request authentication.")
            print("The interface itself never runs as root.")
            print()

            for transaction in pending.transactions:
                backend = self.backend_map.get(transaction.backend)
                if backend is None:
                    print(f"Backend unavailable: {transaction.backend}")
                    success = False
                    last_code = 1
                    break
                if pending.kind == "install":
                    code = backend.perform_install(transaction.packages)
                elif pending.kind == "remove":
                    code = backend.perform_remove(transaction.packages)
                else:
                    code = backend.perform_update(transaction.packages)
                last_code = code
                if code != 0:
                    success = False
                    print(f"\nOperation failed (exit {code}).")
                    break
            print()
            if success:
                print("Operation finished successfully.")
            else:
                print("Operation did not complete. Review the output above.")
            try:
                input("\nPress Enter to return to ZNERTIA…")
            except EOFError:
                pass
        finally:
            self.resume()

        self.pending = None
        self.status = "Refreshing installed state…"
        self.draw()
        self.reload_state()
        self.rebuild()
        self.marked.clear()
        if success:
            self.status = "Operation complete."
            self.modal = {
                "type": "result",
                "title": "COMPLETE",
                "lines": [
                    "+Operation complete.",
                    "",
                    "Installed state and available updates have been refreshed.",
                    "",
                    "+ENTER close",
                ],
                "scroll": 0,
                "footer": "ENTER CLOSE",
            }
            notify_send(
                "ZNERTIA Software",
                f"{pending.kind.capitalize()} completed successfully.",
            )
        else:
            self.status = "Operation failed."
            self.modal = {
                "type": "result",
                "title": "FAILED",
                "lines": [
                    "!The package manager reported an error.",
                    f"!Exit code: {last_code}",
                    "",
                    "Review the terminal output above and the installer log:",
                    "~/.local/state/znertia-installer/installer.log",
                    "",
                    "!ENTER close",
                ],
                "scroll": 0,
                "footer": "ENTER CLOSE",
            }
            notify_send(
                "ZNERTIA Software",
                f"{pending.kind.capitalize()} failed (exit {last_code}).",
            )

    def reload_state(self) -> None:
        for backend in self.backends:
            try:
                backend.refresh_installed()
            except Exception as exc:
                self.warnings.append(f"{backend.label}: {exc}")
            getter = getattr(backend, "refresh_installed_runtimes", None)
            if getter is not None:
                try:
                    getter()
                except Exception as exc:
                    self.warnings.append(f"{backend.label}: {exc}")
            try:
                backend.refresh_updates()
            except Exception as exc:
                self.warnings.append(f"{backend.label}: {exc}")
        self.status = self.ready_status()

    def refresh(self) -> None:
        self.status = "Refreshing metadata…"
        self.draw()
        self.load_data(refresh=True)
        self.rebuild()
        self.status = self.ready_status()
        self.draw()

    # --------------------------------------------------------------- terminal

    def suspend(self) -> None:
        try:
            curses.def_prog_mode()
            curses.endwin()
        except curses.error:
            pass

    def resume(self) -> None:
        try:
            curses.reset_prog_mode()
            self.stdscr.clear()
            self.stdscr.refresh()
        except curses.error:
            pass


def run_tui(section: str = "discover", refresh: bool = False) -> int:
    def _main(stdscr: curses.window) -> None:
        app = InstallerApp(stdscr, section=section, refresh=refresh)
        app.run()

    curses.wrapper(_main)
    return 0
