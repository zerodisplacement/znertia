"""Shared package model and transaction descriptions.

Backend-specific data lives in ``extra`` so the common model can stay small
without pretending APT and Flatpak are identical.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Package:
    backend: str
    id: str
    name: str
    version: str = ""
    summary: str = ""
    description: str = ""
    section: str = ""
    origin: str = ""
    scope: str = ""
    installed: bool = False
    installed_version: str = ""
    download_size: str = ""
    installed_size: str = ""
    developer: str = ""
    license: str = ""
    homepage: str = ""
    branch: str = ""
    status: str = "available"
    kind: str = "APP"
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str]:
        # A Flatpak runtime is identified by id *and* branch: different dated
        # branches are distinct runtimes, not duplicate refs.  Application keys
        # are deliberately unchanged so existing Discover marks keep working.
        if self.is_runtime:
            return (self.backend, f"{self.id}/{self.branch}")
        return (self.backend, self.id)

    @property
    def source_label(self) -> str:
        return "APT" if self.backend == "apt" else "FLATPAK"

    @property
    def is_update(self) -> bool:
        return self.status == "update" or bool(self.extra.get("update_version"))

    @property
    def role(self) -> str:
        return str(self.extra.get("role") or "")

    @property
    def is_low_level(self) -> bool:
        return bool(self.extra.get("low_level"))

    @property
    def is_runtime(self) -> bool:
        return bool(self.extra.get("runtime"))

    def alt_sources(self) -> list[str]:
        return list(self.extra.get("alt_sources") or [])


@dataclass
class Transaction:
    """A prepared, user-facing description of a package operation."""

    kind: str
    packages: list[Package]
    title: str
    lines: list[str] = field(default_factory=list)
    warning: str = ""
    remove_count: int = 0
    new_count: int = 0
    upgrade_count: int = 0
    backend: str = ""

    def summary_text(self) -> str:
        return "\n".join(self.lines)
