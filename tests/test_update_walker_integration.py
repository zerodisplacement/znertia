from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONTROL_CENTER = REPO_ROOT / "src" / "elephant" / "menus" / "control-center.toml"
OPEN_UPDATES = REPO_ROOT / "src" / "system-control" / "bin" / "open-updates"
ZUPDATE = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-update"
MANIFEST = REPO_ROOT / "deploy" / "manifest.toml"
WINDOWRULES = REPO_ROOT / "src" / "znertia" / "config" / "hyprland" / "windowrules.conf"


def _menu() -> dict:
    with CONTROL_CENTER.open("rb") as handle:
        return tomllib.load(handle)


def test_existing_walker_update_entry_opens_tui_directly_without_duplicate() -> None:
    menu = _menu()
    entries = menu["entries"]
    updates = [entry for entry in entries if entry.get("text", "").lower() in {"update", "updates"}]
    assert len(updates) == 1
    entry = updates[0]
    actions = entry.get("actions", {})
    command = actions.get("menus:default", "")
    assert command == "{{CORE_HOME}}/system-control/bin/open-updates"
    assert "submenu" not in entry
    assert command != "{{CORE_HOME}}/system-control/bin/control-center-action approval-notice"
    assert entry["value"] == "updates"
    assert "control-update" not in [item.get("submenu") for item in entries]


def test_other_walker_providers_and_control_center_entries_remain() -> None:
    menu = _menu()
    names = {entry.get("text") for entry in menu["entries"]}
    for required in {"Apps", "Trigger", "Style", "Packages", "Setup", "About", "System", "Updates"}:
        assert required in names
    assert menu["name"] == "control-center"
    assert menu["name_pretty"] == "System Control"


def test_open_updates_uses_existing_terminal_conventions_and_real_tui() -> None:
    shell = OPEN_UPDATES.read_text(encoding="utf-8")
    assert "command -v foot" in shell
    assert 'exec "$SCRIPT_DIR/foot-float" -a znertia-update' in shell
    assert '-e "$UPDATE_TUI"' in shell
    assert '"$SCRIPT_DIR/znertia-update"' in shell
    assert ZUPDATE.is_file()
    assert os.access(ZUPDATE, os.X_OK)
    assert os.access(OPEN_UPDATES, os.X_OK)
    assert ZUPDATE.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3")
    foot_float = OPEN_UPDATES.parent / "foot-float"
    assert foot_float.is_file()
    assert os.access(foot_float, os.X_OK)


def test_open_updates_launch_chain_with_fake_foot(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    config = tmp_path / ".config" / "foot"
    config.mkdir(parents=True)
    (config / "foot.ini").write_text("[colors]\nalpha=1.0\n", encoding="utf-8")
    log = tmp_path / "foot-args"
    fake_foot = bin_dir / "foot"
    fake_foot.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$FOOT_LOG"\n', encoding="utf-8")
    fake_foot.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["HOME"] = str(tmp_path)
    env.pop("XDG_CONFIG_HOME", None)
    env["FOOT_LOG"] = str(log)
    subprocess.run(["sh", str(OPEN_UPDATES)], env=env, check=True, timeout=10)
    args = log.read_text(encoding="utf-8").splitlines()
    # Debian 13 foot 1.21 only accepts [colors]; an unknown colors-dark section
    # override made every floating Foot tool exit 230 before opening.
    assert args == [
        "-o",
        "colors.alpha=0.75",
        "-a",
        "znertia-update",
        "--window-size-pixels=960x605",
        "-e",
        str(OPEN_UPDATES.parent / "znertia-update"),
    ]
    assert args[-1] == str(ZUPDATE)
    # Colours come from the themed Foot config (nord / everforest), so the
    # launcher must not pin background/foreground palette overrides.
    assert not any("background=" in arg or "foreground=" in arg for arg in args)


def test_foot_float_selects_modern_dialect_too(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "foot-args"
    fake_foot = bin_dir / "foot"
    fake_foot.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$FOOT_LOG"\n', encoding="utf-8")
    fake_foot.chmod(0o755)
    config = tmp_path / "config" / "foot"
    config.mkdir(parents=True)
    (config / "foot.ini").write_text("[colors-dark]\nalpha=1.0\n", encoding="utf-8")
    env = dict(os.environ)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
    env["XDG_CONFIG_HOME"] = str(tmp_path / "config")
    env["FOOT_LOG"] = str(log)
    subprocess.run(
        ["sh", str(OPEN_UPDATES.parent / "foot-float"), "--app-id=demo", "-e", "true"],
        env=env,
        check=True,
        timeout=10,
    )
    assert log.read_text(encoding="utf-8").splitlines() == [
        "-o",
        "colors-dark.alpha=0.75",
        "--app-id=demo",
        "-e",
        "true",
    ]


def test_waybar_and_installer_use_dialect_aware_alpha() -> None:
    waybar = (REPO_ROOT / "src" / "waybar" / "config.jsonc.template").read_text(encoding="utf-8")
    assert "foot-float" in waybar
    assert "colors-dark.alpha" not in waybar
    installer = (
        REPO_ROOT / "src" / "znertia-installer" / "bin" / "znertia-installer-window"
    ).read_text(encoding="utf-8")
    assert 'colors.alpha=0.75' in installer
    assert 'colors-dark.alpha=0.75' in installer


def test_update_window_is_floating_960x605_at_075_opacity() -> None:
    text = WINDOWRULES.read_text(encoding="utf-8")
    block = text.split("name = znertia-update-window", 1)[1]
    assert "match:class = znertia-update" in block
    assert "float = true" in block
    assert "center = true" in block
    assert "size = 960 605" in block


def test_system_control_tree_is_deployed_without_new_manifest_entry() -> None:
    with MANIFEST.open("rb") as handle:
        manifest = tomllib.load(handle)
    system_control = next(
        entry
        for entry in manifest["paths"]
        if entry.get("component") == "system-control"
        and entry.get("repo") == "src/system-control/"
        and entry.get("class") == "source"
    )
    assert system_control["strategy"] == "copy-tree"
    assert system_control["live"] == "~/.local/share/znertia/system-control/"
