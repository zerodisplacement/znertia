"""Backend contract shared by APT and Flatpak."""

from __future__ import annotations

from ..model import Package, Transaction


class BackendError(Exception):
    """A user-facing backend failure."""


class Backend:
    name = "backend"
    label = "BACKEND"

    def available(self) -> bool:
        raise NotImplementedError

    def unavailable_reason(self) -> str:
        return "backend is not available"

    def load(self, refresh: bool = False) -> None:
        raise NotImplementedError

    def packages(self) -> list[Package]:
        raise NotImplementedError

    def installed(self) -> list[Package]:
        raise NotImplementedError

    def updates(self) -> list[Package]:
        raise NotImplementedError

    def refresh_installed(self) -> None:
        raise NotImplementedError

    def refresh_updates(self) -> None:
        raise NotImplementedError

    def prepare_install(self, packages: list[Package]) -> Transaction:
        raise NotImplementedError

    def prepare_remove(self, packages: list[Package]) -> Transaction:
        raise NotImplementedError

    def prepare_update(self, packages: list[Package]) -> Transaction:
        raise NotImplementedError

    def perform_install(self, packages: list[Package]) -> int:
        raise NotImplementedError

    def perform_remove(self, packages: list[Package]) -> int:
        raise NotImplementedError

    def perform_update(self, packages: list[Package]) -> int:
        raise NotImplementedError
