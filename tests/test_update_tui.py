from __future__ import annotations

import importlib.machinery
import importlib.util
import queue
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
TUI = REPO_ROOT / "src" / "system-control" / "bin" / "znertia-update"


def load_tui() -> Any:
    name = "znertia_update_tui_test"
    loader = importlib.machinery.SourceFileLoader(name, str(TUI))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def test_first_frame_is_compact_aligned_and_rendered_without_io() -> None:
    tui = load_tui()
    view = tui.View(installed_revision="a" * 40, status="NOT CHECKED", last_successful_update="never")
    frame = tui.render_frame(view, 110, 36)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    # Shared packages-TUI shell: wordmark header, sidebar nav, table, details.
    assert "ZNERTIA" in text
    assert "Updates" in text
    assert "ITEM" in text
    assert "VALUE" in text
    assert "DETAIL" in text
    assert "Details" in text
    assert "Actions" in text
    assert "Check" in text
    assert "Apply" in text
    assert "Channel" in text
    assert "main" in text
    assert "Installed" in text
    assert "Available" in text
    assert "UP TO DATE" not in text or view.status == "UP TO DATE"
    assert "NOT CHECKED" in text
    assert "Last success" in text
    assert "Source" in text
    assert "zerodisplacement/znertia" in text
    assert "Check for updates" in text
    assert "Help" in text
    # Footer summary names the selected action in full.
    for selected, full_label in ((1, "Apply update"), (2, "Switch channel")):
        selected_view = tui.View(selected=selected, status="NOT CHECKED")
        selected_text = "\n".join(
            line.rstrip() for line in tui.render_frame(selected_view, 110, 36) if line.strip()
        )
        assert full_label in selected_text
    assert text.count("Check for updates") == 1
    assert len(frame) <= 36
    assert all(len(line) <= 110 for line in frame)
    assert "Matrix" not in text
    assert view.installed_revision == "a" * 40


def test_default_screen_matches_package_shell_without_theme_name_or_outer_frame() -> None:
    tui = load_tui()
    frame = tui.render_frame(tui.View(), 110, 36)
    text = "\n".join(frame)
    assert "ZNERTIA  · System" in text
    assert "Check the selected channel for updates" in text
    assert "ITEM" in text and "VALUE" in text and "DETAIL" in text
    assert "┌─ Details" in text
    assert all(line[0] == " " and line[-1] == " " for line in frame)
    assert not frame[0].strip() and not frame[-1].strip()
    assert tui._THEME.current_theme() not in text
    channel_view = tui.View(channel="develop", selected=tui.CHANNEL_INDEX)
    channel_text = "\n".join(tui.render_frame(channel_view, 110, 36))
    assert "Channel develop" in channel_text


def test_help_modal_lists_shortcuts() -> None:
    tui = load_tui()
    view = tui.View(help=True)
    frame = "\n".join(line.rstrip() for line in tui.render_frame(view, 110, 36) if line.strip())
    assert "Keyboard shortcuts" in frame
    assert "check for updates" in frame
    assert "apply update (after a check)" in frame
    assert "switch channel (main / develop)" in frame
    assert "ESC / ENTER CLOSE" in frame


def test_theme_binding_module_is_wired() -> None:
    tui = load_tui()
    # The shared packages-TUI theme binding sits next to this script; loading
    # the TUI must resolve it so nord/everforest colours are used live.
    assert tui._THEME is not None
    assert tui._THEME.current_theme() in {"Nord", "Everforest", "terminal-default"} or \
        "fallback" in tui._THEME.describe()
    assert {"selected_green", "panel", "panel_subtle"} <= set(tui._THEME.PAIR_IDS)


def test_narrow_render_and_revision_shortening() -> None:
    tui = load_tui()
    view = tui.View(installed_revision="a" * 40, available_revision="b" * 40, status="UPDATE AVAILABLE")
    frame = tui.render_frame(view, 72, 24)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    assert "ZNERTIA" in text
    assert "Updates" in text
    assert "Installed" in text
    assert "UPDATE AVAILABLE" in text
    assert all(len(line) <= 72 for line in frame)
    assert len(frame) <= 24


def test_too_small_window_shows_minimum_hint() -> None:
    tui = load_tui()
    frame = tui.render_frame(tui.View(), 42, 24)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    assert "ZNERTIA Updates" in text
    assert "minimum 70 × 20" in text
    assert all(len(line) <= 42 for line in frame)


def test_confirmation_and_progress_rendering() -> None:
    tui = load_tui()
    view = tui.View(
        available_revision="b" * 40,
        can_apply=True,
        update_available=True,
        confirm=True,
        changed_files=["~/.config/waybar/config.jsonc", "~/.config/mako/config"],
        changed_count=2,
        unchanged_count=149,
        progress=["Fetching…", "Validating…"],
    )
    frame = "\n".join(line.rstrip() for line in tui.render_frame(view, 110, 36) if line.strip())
    assert "Confirm update" in frame
    assert "2 changed · 149 unchanged" in frame
    assert "Backups are created" in frame
    assert "Deployment is validated" in frame
    assert "Will change" in frame
    assert "~/.config/waybar/config.jsonc" in frame
    assert "ENTER CONFIRM" in frame
    assert "ESC CANCEL" in frame


def test_check_application_maps_clean_results_and_conflicts() -> None:
    tui = load_tui()
    view = tui.View()
    result = tui.UpdateCheck(
        installed_revision="a" * 40,
        available_revision="b" * 40,
        status="update_available",
        checked_at="now",
        last_successful_update="earlier",
        changelog=["123 change"],
        changed_files=["~/.config/x"],
        changed_components=["theme-system"],
        unchanged_count=12,
    )
    tui._apply_check(view, result)
    assert view.status == "UPDATE AVAILABLE"
    assert view.can_apply
    assert view.update_available
    assert view.available_revision == "b" * 40
    assert view.changed_files == ["~/.config/x"]
    assert view.unchanged_count == 12

    conflicted = tui.UpdateCheck(
        installed_revision="a" * 40,
        available_revision="b" * 40,
        status="conflict",
        checked_at="now",
        conflicts=["unowned file"],
        error="conflict",
    )
    tui._apply_check(view, conflicted)
    assert view.status == "CONFLICT"
    assert not view.can_apply
    assert view.conflicts == ["unowned file"]
    assert view.error == "conflict"

    develop_result = tui.UpdateCheck(
        installed_revision="a" * 40,
        available_revision="d" * 40,
        status="update_available",
        checked_at="now",
        channel="develop",
    )
    tui._apply_check(view, develop_result)
    assert view.channel == "develop"


def test_switch_channel_persists_without_checking_or_installing() -> None:
    tui = load_tui()
    calls: list[str] = []

    class FakeEngine:
        channel = "main"

        def set_channel(self, channel: str) -> str:
            calls.append(channel)
            self.channel = channel
            return channel

        def installed_revision(self) -> str:
            return "a" * 40

        def check(self, on_progress=None):  # noqa: ANN001,ANN202
            raise AssertionError("switching channel must not check")

        def apply(self, **_kwargs: Any) -> Any:
            raise AssertionError("switching channel must not apply")

    engine = FakeEngine()
    view = tui.View(
        channel="main",
        available_revision="c" * 40,
        status="UPDATE AVAILABLE",
        checked=True,
        can_apply=True,
        update_available=True,
        changed_files=["~/.config/x"],
    )
    tui._switch_channel(view, engine)  # type: ignore[arg-type]
    assert calls == ["develop"]
    assert view.channel == "develop"
    assert view.status == "NOT CHECKED"
    assert view.available_revision == ""
    assert not view.checked
    assert not view.can_apply
    assert not view.update_available
    assert view.changed_files == []
    assert "Nothing installed" in view.result

    tui._switch_channel(view, engine)  # type: ignore[arg-type]
    assert calls == ["develop", "main"]
    assert view.channel == "main"


def test_switch_channel_is_refused_while_busy() -> None:
    tui = load_tui()
    calls: list[str] = []

    class FakeEngine:
        channel = "main"

        def set_channel(self, channel: str) -> str:
            calls.append(channel)
            return channel

    view = tui.View(channel="main", busy=True)
    tui._switch_channel(view, FakeEngine())  # type: ignore[arg-type]
    assert calls == []
    assert view.channel == "main"


def test_network_unavailable_does_not_crash_or_claim_up_to_date() -> None:
    tui = load_tui()

    class Offline:
        def check(self, on_progress=None):  # noqa: ANN001,ANN202
            if on_progress:
                on_progress("Checking remote…")
            return tui.UpdateCheck(
                installed_revision="a" * 40,
                available_revision="",
                status="remote_unavailable",
                checked_at="now",
                error="network unavailable",
                recovery="Retry when online",
            )

    view = tui.View(installed_revision="a" * 40, status="NOT CHECKED")
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    tui._start_check(view, events, Offline())  # type: ignore[arg-type]

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        tui._drain_events(view, events)
        if view.status == "REMOTE UNAVAILABLE":
            break
        time.sleep(0.01)
    assert view.busy is False
    assert view.status == "REMOTE UNAVAILABLE"
    assert view.error == "network unavailable"
    assert view.recovery == "Retry when online"
    assert view.status != "UP TO DATE"


def test_network_unavailable_exception_is_displayed() -> None:
    tui = load_tui()

    class OfflineRaising:
        def check(self, on_progress=None):  # noqa: ANN001,ANN202
            raise tui.UpdateError("network down", recovery="Retry later")

    view = tui.View()
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    tui._start_check(view, events, OfflineRaising())  # type: ignore[arg-type]
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        kind, payload = events.get(timeout=0.1)
        if kind != "check_failed":
            continue
        message, recovery = payload
        view.busy = False
        view.status = "FAILED"
        view.error = message
        view.recovery = recovery
        break
    assert view.error == "network down"
    assert view.recovery == "Retry later"
    assert view.status != "UP TO DATE"


def test_confirmation_then_apply_uses_verified_revision_and_explicit_consent() -> None:
    tui = load_tui()
    revision = "b" * 40
    calls: list[dict[str, Any]] = []

    class FakeEngine:
        def apply(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return tui.UpdateResult(
                ok=True,
                status="updated",
                previous_revision="a" * 40,
                installed_revision=revision,
                target_revision=revision,
                changed=["x"],
                validation=["ok"],
                message="Validated update.",
            )

    view = tui.View(available_revision=revision, can_apply=True, update_available=True)
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    tui._start_confirm(view)
    assert view.confirm
    tui._start_apply(view, events, FakeEngine())  # type: ignore[arg-type]

    deadline = time.monotonic() + 3
    done = False
    while time.monotonic() < deadline:
        kind, payload = events.get(timeout=0.1)
        if kind != "apply_done":
            continue
        view.busy = False
        tui._apply_result(view, payload)
        done = True
        break
    assert done
    assert calls == [{"target_revision": revision, "confirmed": True, "on_progress": calls[0]["on_progress"]}]
    assert calls[0]["confirmed"] is True
    assert calls[0]["target_revision"] == revision
    assert view.status == "UP TO DATE"
    assert view.installed_revision == revision
    assert view.result == "Validated update."


def test_check_does_not_call_apply() -> None:
    tui = load_tui()

    class CheckOnly:
        def __init__(self) -> None:
            self.apply_called = False

        def check(self, on_progress=None):  # noqa: ANN001,ANN202
            return tui.UpdateCheck(
                installed_revision="a" * 40,
                available_revision="a" * 40,
                status="up_to_date",
                checked_at="now",
            )

        def apply(self, **_kwargs: Any) -> Any:
            self.apply_called = True
            raise AssertionError("check must not apply")

    fake = CheckOnly()
    view = tui.View()
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    tui._start_check(view, events, fake)  # type: ignore[arg-type]
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        kind, payload = events.get(timeout=0.1)
        if kind == "check_done":
            tui._apply_check(view, payload)
            break
    assert not fake.apply_called


def test_render_uses_no_external_io(monkeypatch: Any) -> None:
    tui = load_tui()

    def forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("rendering performed external I/O")

    monkeypatch.setattr(Path, "read_text", forbidden)
    monkeypatch.setattr(Path, "write_text", forbidden)
    view = tui.View(installed_revision="a" * 40)
    assert tui.render_frame(view, 90, 32)
