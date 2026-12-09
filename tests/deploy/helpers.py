from __future__ import annotations

import os
from pathlib import Path

from deploy.manifest import Manifest, load_manifest
from deploy.overlay import Overlay
from deploy.plan import Planner
from deploy.render import build_tokens

REPO_ROOT = Path(__file__).resolve().parents[2]

MANIFEST_HEADER = """\
schema_version = 1
manifest_version = "test-1"
project = "znertia"
description = "test manifest"

[policy]
source_root = "src"
generated_root = "~/.config/generated"
state_root = "~/.local/state"
runtime_root = "~/.local/share"
backup_before_write = true
require_preflight = true
preserve_unknown_files = true
preserve_user_state = true
atomic_writes = true
allow_root_tui = false

[classes.source]
description = "source"
versioned = true
deploy = "render-or-copy"

[classes.generated]
description = "generated"
versioned = false
deploy = "regenerate"

[classes.link]
description = "link"
versioned = false
deploy = "symlink-after-target-verification"

[classes.state]
description = "state"
versioned = false
deploy = "preserve"

[classes.runtime]
description = "runtime"
versioned = false
deploy = "fetch-with-checksum"

[classes.local]
description = "local"
versioned = false
deploy = "preserve-and-merge"

[classes.ignore]
description = "ignore"
versioned = false
deploy = "never-touch"

[invariants]
live_paths_unchanged = true
no_live_copy_in_git = true
unknown_files_are_conflicts = true
state_survives_upgrade = true
generated_before_links = true
services_restart_only_when_affected = true
rollback_required_on_failure = true
"""


def write_manifest(repo: Path, paths: str) -> Path:
    manifest_path = repo / "deploy" / "manifest.toml"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(MANIFEST_HEADER + "\n" + paths, encoding="utf-8")
    return manifest_path


def make_fixture(tmp: Path) -> tuple[Path, Path, Manifest]:
    repo = tmp / "repo"
    home = tmp / "home"
    home.mkdir(parents=True)
    (repo / "deploy").mkdir(parents=True)
    (repo / "src" / "config").mkdir(parents=True)
    (repo / "src" / "tree" / "nested").mkdir(parents=True)

    (repo / "src" / "config" / "app.conf.template").write_text(
        "home={{HOME}}\n"
        "config={{CONFIG_HOME}}\n"
        "layout={{KEYBOARD_LAYOUT}}\n"
        "locale={{LOCALE}}\n",
        encoding="utf-8",
    )
    (repo / "src" / "config" / "plain.txt").write_text(
        "plain managed copy\n", encoding="utf-8"
    )
    (repo / "src" / "tree" / "a.txt").write_text("tree a\n", encoding="utf-8")
    (repo / "src" / "tree" / "nested" / "run.sh").write_text(
        "#!/bin/sh\nprintf 'fixture\\n'\n", encoding="utf-8"
    )
    (repo / "src" / "tree" / "__pycache__").mkdir()
    (repo / "src" / "tree" / "__pycache__" / "ignored.pyc").write_bytes(b"cache")

    manifest_path = write_manifest(
        repo,
        """
[[paths]]
component = "config"
live = "~/.config/app/app.conf"
repo = "src/config/app.conf.template"
class = "source"
strategy = "render-copy"

[[paths]]
component = "config"
live = "~/.config/app/plain.txt"
repo = "src/config/plain.txt"
class = "source"
strategy = "copy"

[[paths]]
component = "config"
live = "~/.config/app/tree/"
repo = "src/tree/"
class = "source"
strategy = "copy-tree"

[[paths]]
component = "config"
live = "~/.config/generated/"
class = "generated"
strategy = "regenerate"
generated_by = "tests"

[[paths]]
component = "config"
live = "~/.config/app/style.css"
class = "link"
strategy = "symlink"
generated_from = "src/config/style.css.template"
target = "~/.config/generated/style.css"

[[paths]]
component = "systemd-user"
live = "~/.config/systemd/user/*.wants/"
class = "generated"
strategy = "systemctl-enable"

[[paths]]
component = "config"
live = "~/.config/app/state.toml"
class = "state"
strategy = "preserve"

[[paths]]
component = "local"
live = "~/.config/znertia/local.toml"
class = "local"
strategy = "preserve-and-merge"

[[paths]]
component = "runtime"
live = "~/.local/share/upstream/"
class = "runtime"
strategy = "fetch-with-checksum"

[[paths]]
component = "ignore"
live = "~/.cache/"
class = "ignore"
strategy = "never-touch"
""",
    )
    return repo, home, load_manifest(manifest_path)


def tokens_for(home: Path) -> dict[str, str]:
    return build_tokens(
        home,
        env={
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "USER": "fixture",
            "LANG": "C.UTF-8",
        },
        local={"KEYBOARD_LAYOUT": "us"},
        root=home,
    )


def plan_fixture(
    repo: Path,
    home: Path,
    manifest: Manifest,
    *,
    owned_files: dict[str, str] | None = None,
    owned_links: dict[str, str] | None = None,
    force: bool = False,
    overlay: Overlay | None = None,
):
    return Planner(
        manifest,
        repo_root=repo,
        home=home,
        tokens=tokens_for(home),
        owned_files=owned_files,
        owned_links=owned_links,
        force=force,
        root=home,
        overlay=overlay,
    ).plan()


def read_state(path: Path) -> dict:
    import json

    return json.loads(path.read_text(encoding="utf-8"))


def mode(path: Path) -> int:
    return os.stat(path).st_mode & 0o777
