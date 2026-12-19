"""Isolated APT environment for the offline payload repository.

Offline installation must not add a network source to
``/etc/apt/sources.list.d`` or refresh the host package lists. Instead every
APT command receives explicit ``-o`` options pointing at a temporary APT
state/config tree whose only source is a local ``file:`` flat repository. The
system dpkg status database remains the install target, so dependencies already
satisfied by the running Debian system stay satisfied.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import PackageError


@dataclass
class OfflineAptEnvironment:
    root: Path
    repo_dir: Path
    options: tuple[str, ...]

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> "OfflineAptEnvironment":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.cleanup()


def create_offline_apt_environment(
    repo_dir: Path,
    *,
    parent: Path | None = None,
) -> OfflineAptEnvironment:
    """Create a temporary APT config/lists/cache tree for ``repo_dir``."""

    repo = Path(repo_dir).resolve()
    if not (repo / "Packages").is_file() or not (repo / "Release").is_file():
        raise PackageError(
            f"offline APT repository is missing Packages or Release: {repo}",
            hint=(
                "verify the ISO payload was built completely, or pass "
                "--payload-path pointing at a valid payload directory"
            ),
        )
    if parent is not None:
        parent.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="znertia-offline-apt.", dir=parent))
    try:
        for relative in (
            "etc/apt/sources.list.d",
            "etc/apt/apt.conf.d",
            "etc/apt/preferences.d",
            "var/lib/apt/lists/partial",
            "var/cache/apt/archives/partial",
            "var/log/apt",
        ):
            (root / relative).mkdir(parents=True, exist_ok=True)
        (root / "etc/apt/preferences").write_text("", encoding="utf-8")
        uri = repo.as_uri()
        (root / "etc/apt/sources.list").write_text(
            f"deb [trusted=yes] {uri} ./\n", encoding="utf-8"
        )
        options = (
            "-o", f"Dir::Etc::sourcelist={root}/etc/apt/sources.list",
            "-o", f"Dir::Etc::sourceparts={root}/etc/apt/sources.list.d",
            "-o", f"Dir::Etc::parts={root}/etc/apt/apt.conf.d",
            "-o", f"Dir::Etc::preferences={root}/etc/apt/preferences",
            "-o", f"Dir::Etc::preferencesparts={root}/etc/apt/preferences.d",
            "-o", f"Dir::State::lists={root}/var/lib/apt/lists",
            "-o", f"Dir::Cache={root}/var/cache/apt",
            "-o", f"Dir::Log={root}/var/log/apt",
            "-o", "Acquire::Languages=none",
            "-o", "APT::Sandbox::User=root",
        )
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return OfflineAptEnvironment(root=root, repo_dir=repo, options=options)


__all__ = [
    "OfflineAptEnvironment",
    "create_offline_apt_environment",
]
