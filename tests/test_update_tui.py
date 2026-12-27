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


def test_first_frame_is_simple_and_rendered_without_io() -> None:
    tui = load_tui()
    view = tui.View(installed_revision="a" * 40, status="NOT CHECKED", last_successful_update="never")
    frame = tui.render_frame(view, 110, 36)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    assert "ZNERTIA" in text
    assert "UPDATE" in text
    assert text.lower().count("system update") == 0
    assert "Update ZNERTIA" in text
    assert "Branch" in text
    assert "main" in text
    assert "Stay sharp. Stay up to date!" in text
    assert "Updates ZNERTIA and Debian packages." in text
    assert f"GitHub: {tui.GITHUB_URL}" in text
    assert "Installed " not in text
    assert "Last update" not in text
    assert "Enter  Update" in text
    assert "C  Switch branch" in text
    assert "Enter / U" not in text
    assert "C  ·  switch" not in text
    assert "Actions" not in text
    assert "ITEM" not in text
    assert "Details" not in text
    box = next(line for line in frame if "┌" in line)
    assert box.index("┌") == tui._geometry(110, 36).card_x
    assert box.index("┌") < 110 // 4
    assert len(frame) <= 36
    assert all(len(line) <= 110 for line in frame)
    assert view.installed_revision == "a" * 40


def test_default_screen_uses_existing_theme_without_exposing_update_phases() -> None:
    tui = load_tui()
    frame = tui.render_frame(tui.View(), 110, 36)
    text = "\n".join(frame)
    assert "ZNERTIA" in text and "UPDATE" in text
    assert "Updates ZNERTIA and Debian packages." in text
    assert "Update ZNERTIA" in text
    assert "Switch branch" in text
    assert "Checking" not in text
    assert "transaction" not in text.lower()
    assert "snapshot" not in text.lower()
    assert not frame[0].strip() and not frame[-1].strip()
    assert tui._THEME.current_theme() not in text
    channel_view = tui.View(channel="develop")
    channel_text = "\n".join(tui.render_frame(channel_view, 110, 36))
    assert "develop" in channel_text


def test_card_is_compact_left_aligned_and_controls_sit_below_it() -> None:
    tui = load_tui()
    geometry = tui._geometry(98, 30)
    assert geometry.card_x <= 4
    assert geometry.card_width <= 64
    assert geometry.card_x + geometry.card_width < 98 // 2 + 24
    assert geometry.controls_y > geometry.card_y + geometry.card_height
    update_box, switch_box = tui._button_bounds(98, 30)
    assert update_box[0] == geometry.controls_y
    assert update_box[1] == geometry.update_x
    assert switch_box[1] > update_box[3]
    frame = tui.render_frame(tui.View(), 98, 30)
    box = next(line for line in frame if "┌" in line)
    assert box.index("┌") == geometry.card_x


def test_github_link_is_left_inside_card_and_opens_repository(monkeypatch: Any) -> None:
    tui = load_tui()
    geometry = tui._geometry(110, 36)
    frame = tui.render_frame(tui.View(), 110, 36)
    link_row = frame[geometry.link_y]
    assert tui.GITHUB_URL in link_row
    assert link_row.index("GitHub:") == geometry.inner_x
    top, left, bottom, right = tui._link_bounds(110, 36)
    assert top == bottom == geometry.link_y
    assert left == geometry.inner_x
    assert right - left + 1 == len(tui.GITHUB_LABEL)

    opened: list[list[str]] = []

    class DummyPopen:
        def __init__(self, argv: list[str], **_kwargs: Any) -> None:
            opened.append(argv)

    monkeypatch.setattr(tui.shutil, "which", lambda name: "/usr/bin/xdg-open" if name == "xdg-open" else None)
    monkeypatch.setattr(tui.subprocess, "Popen", DummyPopen)
    tui._open_github()
    assert opened == [["/usr/bin/xdg-open", "https://github.com/zerodisplacement/znertia"]]


def test_help_modal_lists_shortcuts() -> None:
    tui = load_tui()
    view = tui.View(help=True)
    frame = "\n".join(line.rstrip() for line in tui.render_frame(view, 110, 36) if line.strip())
    assert "Update help" in frame
    assert "Enter / Click" in frame
    assert "Enter / U" not in frame
    assert "change update branch" in frame.lower()
    assert "Click GitHub link" in frame
    assert "Checks GitHub and refreshes Debian" in frame
    assert "everything is up to date" in frame
    assert "ESC / ENTER CLOSE" in frame
    assert "Update ZNERTIA" not in frame


def test_theme_binding_module_is_wired() -> None:
    tui = load_tui()
    # The shared packages-TUI theme binding sits next to this script; loading
    # the TUI must resolve it so nord/everforest colours are used live.
    assert tui._THEME is not None
    assert tui._THEME.current_theme() in {"Nord", "Everforest", "terminal-default"} or \
        "fallback" in tui._THEME.describe()
    assert {"selected_green", "panel", "panel_subtle"} <= set(tui._THEME.PAIR_IDS)


def test_installed_script_dir_is_preferred_over_repo_module_shadow() -> None:
    source = TUI.read_text(encoding="utf-8")
    assert "while str(_SCRIPT_DIR) in sys.path:" in source
    assert "sys.path.insert(0, str(_SCRIPT_DIR))" in source
    # The local module import must happen after the script dir is moved front.
    assert source.index("while str(_SCRIPT_DIR) in sys.path:") < source.index(
        "import znertia_update_theme as _theme_module"
    )


def test_narrow_render_and_revision_shortening() -> None:
    tui = load_tui()
    view = tui.View(installed_revision="a" * 40, available_revision="b" * 40, status="UPDATE AVAILABLE")
    frame = tui.render_frame(view, 72, 24)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    assert "ZNERTIA" in text
    assert "UPDATE" in text
    assert "Update available" in text
    assert "Update ZNERTIA" in text
    assert all(len(line) <= 72 for line in frame)
    assert len(frame) <= 24


def test_too_small_window_shows_minimum_hint() -> None:
    tui = load_tui()
    frame = tui.render_frame(tui.View(), 42, 24)
    text = "\n".join(line.rstrip() for line in frame if line.strip())
    assert "ZNERTIA Updates" in text
    assert "minimum 70 × 20" in text
    assert all(len(line) <= 42 for line in frame)


def test_update_progress_is_friendly_and_does_not_expose_transaction_phases() -> None:
    tui = load_tui()
    view = tui.View(
        busy=True,
        status="APPLYING",
        progress=["Fetching…", "Validating…"],
    )
    frame = "\n".join(line.rstrip() for line in tui.render_frame(view, 110, 36) if line.strip())
    assert "Updating" in frame
    assert "Validating…" in frame
    assert "Updating…" in frame
    assert "transaction" not in frame.lower()
    assert "preflight" not in frame.lower()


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
    assert "Click Update" in view.result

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
    assert view.status == "UPDATED"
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


def test_rollback_pending_states_are_not_reported_as_success() -> None:
    tui = load_tui()
    view = tui.View()
    tui._apply_check(
        view,
        tui.UpdateCheck(
            installed_revision="b" * 40,
            available_revision="",
            status="rollback_pending",
            checked_at="now",
            error="current boot is not the scheduled rollback subvolume",
            recovery="Boot the rollback entry and verify again.",
        ),
    )
    assert view.status == "ROLLBACK PENDING"
    assert not view.can_apply
    assert not view.update_available
    assert view.error == "current boot is not the scheduled rollback subvolume"
    frame = "\n".join(
        line.rstrip() for line in tui.render_frame(view, 110, 36) if line.strip()
    )
    assert "Rollback pending" in frame
    assert "Reboot to finish rollback" in frame

    tui._apply_result(
        view,
        tui.UpdateResult(
            ok=False,
            status="rollback-pending-reboot",
            previous_revision="b" * 40,
            installed_revision="b" * 40,
            target_revision="a" * 40,
            message="Rollback scheduled; reboot required. Success is not reported until the restored system boots and passes verification.",
            recovery="Reboot into the ZNERTIA rollback entry, then verify.",
        ),
    )
    assert view.status == "ROLLBACK PENDING"
    assert view.status not in {"UP TO DATE", "FAILED"}
    assert "reboot required" in view.result.lower()
    assert "not reported until" in view.result.lower()
    assert "Rollback scheduled; reboot required" in view.progress[-1]


def test_update_button_starts_one_combined_update_without_review_modal() -> None:
    tui = load_tui()
    calls: list[dict[str, Any]] = []

    class FakeEngine:
        def apply(self, **kwargs: Any) -> Any:
            calls.append(kwargs)
            return tui.UpdateResult(
                ok=True,
                status="up_to_date",
                previous_revision="a" * 40,
                installed_revision="a" * 40,
                target_revision="a" * 40,
                message="Everything is up to date. ZNERTIA and Debian packages are current.",
            )

    view = tui.View()
    events: queue.Queue[tuple[str, Any]] = queue.Queue()
    tui._start_update(view, events, FakeEngine())  # type: ignore[arg-type]
    assert view.busy
    assert view.status == "APPLYING"
    assert not view.confirm

    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            kind, payload = events.get(timeout=0.1)
        except queue.Empty:
            continue
        if kind == "apply_done":
            view.busy = False
            tui._apply_result(view, payload)
            break
    assert calls and calls[0]["confirmed"] is True
    assert calls[0].get("target_revision") is None
    assert view.status == "UP TO DATE"
    assert view.result.startswith("Everything is up to date")
    frame = "\n".join(tui.render_frame(view, 110, 36))
    assert "Everything is up to date" in frame


def test_default_mode_stays_in_same_framed_ui(monkeypatch: Any) -> None:
    tui = load_tui()
    import io

    class TTY(io.StringIO):
        def isatty(self) -> bool:
            return True

    calls: list[Any] = []
    monkeypatch.setattr(tui, "_make_engine", lambda: object())
    monkeypatch.setattr(
        tui,
        "run_tui",
        lambda engine, **kwargs: calls.append(kwargs) or 0,
    )
    monkeypatch.setattr(
        tui,
        "_LIVE",
        type("LiveStub", (), {"run_live": staticmethod(lambda *a, **k: calls.append("live") or 0)}),
    )
    monkeypatch.setattr(tui.shutil, "which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(tui.sys, "stdin", TTY())
    monkeypatch.setattr(tui.sys, "stdout", TTY())
    assert tui.main([]) == 0
    assert calls == [{}]


def test_terminal_flag_still_allows_direct_live_mode(monkeypatch: Any) -> None:
    tui = load_tui()
    import io

    class TTY(io.StringIO):
        def isatty(self) -> bool:
            return True

    calls: list[Any] = []
    monkeypatch.setattr(tui, "_make_engine", lambda: object())
    monkeypatch.setattr(
        tui,
        "_LIVE",
        type("LiveStub", (), {"run_live": staticmethod(lambda engine, theme=None: calls.append(theme) or 0)}),
    )
    monkeypatch.setattr(tui.shutil, "which", lambda name: "/usr/bin/git")
    monkeypatch.setattr(tui.sys, "stdin", TTY())
    monkeypatch.setattr(tui.sys, "stdout", TTY())
    assert tui.main(["--terminal"]) == 0
    assert calls == [tui._THEME]


def test_busy_frame_shows_live_stream_panel_underneath_controls() -> None:
    tui = load_tui()
    view = tui.View(
        busy=True,
        status="APPLYING",
        progress=[
            "Package phase: upgrade",
            "upgrade: Unpacking curl (8.14.1)",
            "Packages: 2 changed (0 new, 2 upgraded)",
        ],
        live_phase="packages",
    )
    frame = tui.render_frame(view, 110, 36)
    text = "\n".join(frame)
    assert "LIVE UPDATE STREAM" in text
    assert "03/10 PACKAGES" in text
    assert "Unpacking curl (8.14.1)" in text
    assert "event(s) streaming" in text
    assert "transaction" not in text.lower()
    panel = [line for line in frame if "LIVE UPDATE STREAM" in line]
    assert panel and panel[0].index("LIVE UPDATE STREAM") < 110 // 2
    assert all(len(line) <= 110 for line in frame)


def test_completed_frame_keeps_stats_underneath() -> None:
    tui = load_tui()
    view = tui.View(status="UPDATED", checked=True)
    tui._apply_result(
        view,
        tui.UpdateResult(
            ok=True,
            status="updated",
            previous_revision="a" * 40,
            installed_revision="b" * 40,
            target_revision="b" * 40,
            changed=["x", "y"],
            validation=["ok"],
            message="Updated ZNERTIA.",
            packages_updated=3,
        ),
    )
    frame = "\n".join(tui.render_frame(view, 110, 36))
    assert "LIVE UPDATE STREAM" in frame
    assert "3 package(s) updated" in frame
    assert "2 file(s) changed" in frame
    assert "Update complete" in frame
    assert "transaction" not in frame.lower()
