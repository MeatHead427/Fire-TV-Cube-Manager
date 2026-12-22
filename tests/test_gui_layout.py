"""GUI regression tests for real, visible rendering.

Why this file exists
--------------------
The original smoke test only proved that widgets could be *constructed* and that the
data model contained rows. It passed while the content container was 1 pixel tall, so
every page looked blank on screen. These tests therefore assert that the page container
has a usable size, that each page is mapped, and that representative controls are
mapped and sized after a real Tk event loop has run.
"""

from __future__ import annotations

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import ttk  # noqa: E402  (used by the dialog-gate helper)

from app.controller import ConnectionState
from app.deviceinfo import DeviceSnapshot
from app.history import HistoryStore
from app.packages import InventoryResult, PackageInfo
from app.settings import Settings
from app.ui import app_window as app_window_module
from app.ui.app_window import AppWindow

#: Representative controls that must be visible on each page.
PAGE_WIDGETS = {
    "manager": ("input", "transcript", "log", "table", "approve_button",
                "mic_button", "verify_button", "stage_label"),
    "sideload": ("grid_frame", "log", "refresh_button", "search_var",
                 "status_label", "scroller"),
    "dashboard": ("pill", "grid_info", "help_card", "conn_hint", "quick_clean_combo"),
    "device": ("grid_identity", "grid_resources", "grid_network", "storage_bar"),
    "apps": ("table", "counts_label", "remove_button", "search_var"),
    "optimizer": ("health_tile", "vpn_tile", "fix_button", "net_table",
                  "whitelist_list", "auto_var"),
    "cleanup": ("feature_table", "preset_combo", "clean_button", "tweaks_status"),
    "storage": ("table", "bar", "capacity_hint"),
    "tools": ("apk_info", "diag_text", "console_text", "package_box", "screenshot_button"),
    "history": ("table", "detail", "snap_table", "empty_label"),
    "settings": ("adb_status", "host_var", "auto_var", "monitor_var"),
}


def pump(window, times: int = 3) -> None:
    """Run the real Tk event loop so geometry is actually computed."""
    for _ in range(times):
        window.update_idletasks()
        window.update()


def widget_size(widget):
    """Return (width, height) for widgets, or None for Tk variables."""
    if hasattr(widget, "winfo_width"):
        return widget.winfo_width(), widget.winfo_height()
    return None


@pytest.fixture()
def window(tmp_path, monkeypatch):
    # Never let a layout warning turn into a modal dialog that blocks the test run.
    monkeypatch.setattr(app_window_module, "show_error", lambda *a, **k: None)

    # The speech probe shells out to PowerShell; keep the test deterministic.
    from app.ui.pages import manager_page as manager_module
    from app import voice

    monkeypatch.setattr(
        manager_module.voice, "status",
        lambda force=False: voice.VoiceStatus(False, "not probed in tests"))

    settings = Settings(tmp_path / "settings.json")
    settings.set("auto_connect", False, save=False)
    settings.set("monitor_enabled", False, save=False)
    store = HistoryStore(tmp_path / "history.db")

    try:
        window = AppWindow(settings, store)
    except tk.TclError as exc:  # pragma: no cover - headless CI
        store.close()
        pytest.skip(f"Tk display unavailable: {exc}")

    window.geometry("1360x880+60+60")
    window.deiconify()
    pump(window)
    try:
        yield window
    finally:
        try:
            window.destroy()
        except tk.TclError:  # pragma: no cover
            pass
        store.close()
def test_kodi_manager_dialog_shows_all_controls(window, monkeypatch):
    """The Kodi manager must exist, show its three tabs and keep its buttons."""
    from app import kodi
    from app.ui.pages import kodi_manager

    # No background work and no network in a layout test.
    monkeypatch.setattr(kodi_manager.KodiManagerDialog, "refresh", lambda self: None)

    dialog = kodi_manager.KodiManagerDialog(window, window, None)
    dialog.skins = [{"addon": "skin.arctic.zephyr.mod",
                     "title": "Arctic: Zephyr - Reloaded", "version": "3.0.3",
                     "installed": True, "active": False, "compatible": True,
                     "reason": "needs xbmc.gui 5.17.0", "source": "official"}]
    dialog.addons = [{"addon": "plugin.video.elementum", "kind": "torrent",
                      "version": "1.1.114a", "enabled": True,
                      "dependencies": [], "name": "Elementum"}]
    dialog.render_skins()
    dialog.render_addons()
    pump(dialog, 5)

    tabs = [dialog.notebook.tab(index, "text").strip()
            for index in range(dialog.notebook.index("end"))]
    assert tabs == ["SKINS", "ADD-ONS", "DASHBOARD"]
    buttons = [child.cget("text") for child in dialog.footer.winfo_children()
               if hasattr(child, "cget") and child.winfo_class() == "TButton"]
    assert "CLOSE" in buttons
    assert "RESTORE PREVIOUS SETTINGS" in buttons

    labels = []

    def walk(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton":
                labels.append(child.cget("text"))
            walk(child)

    walk(dialog.skin_list)
    walk(dialog.addon_list)
    assert "ACTIVATE SKIN" in labels
    assert "INSTALL DEPENDENCIES" in labels
    assert "REMOVE" in labels
    assert "DISABLE" in labels

    # The footer must be inside the visible window, not below it.
    pump(dialog, 3)
    assert dialog.footer.winfo_rooty() + dialog.footer.winfo_height() <= \
        dialog.winfo_rooty() + dialog.winfo_height() + 2
    dialog.destroy()


def test_the_kodi_card_offers_the_manager(window):
    """SIDELOAD's Kodi card must expose a working MANAGE KODI button."""
    window.show_page("sideload")
    pump(window, 4)
    page = window._pages["sideload"]
    assert "manage" in page.buttons["kodi"]
    assert str(page.buttons["kodi"]["manage"].cget("state")) == "normal"
    # No other card pretends to have a Kodi manager.
    for key in SIDELOAD_KEYS:
        if key != "kodi":
            assert "manage" not in page.buttons[key]


def test_manage_stremio_page_is_in_the_navigation(window):
    """The MANAGE STREMIO page must exist, be reachable and expose its actions."""
    window.show_page("stremio")
    pump(window, 5)
    page = window._pages["stremio"]
    assert page.winfo_ismapped() == 1
    assert page.scroll.winfo_ismapped() == 1
    labels = []

    def walk(widget):
        for child in widget.winfo_children():
            if child.winfo_class() == "TButton":
                labels.append(child.cget("text"))
            walk(child)

    walk(page)
    for expected in ("VERIFY STREMIO", "LAUNCH STREMIO", "BACK UP (APPROVE ON TV)",
                     "VERIFY ADD-ONS", "VERIFY TORRENTIO", "CONFIGURE GUIDANCE",
                     "REVIEW PAID ADD-ONS", "CHECK CONFIGURATION",
                     "EXPORT DIAGNOSTIC REPORT"):
        assert expected in labels, expected
    # It must be in the sidebar too.
    assert "stremio" in window._nav
    assert "Manage Sideloaded" in window._nav["stremio"]["text"].cget("text")
    assert page.sideloaded_table.winfo_ismapped() == 1
    assert page.kodi_skins_table.winfo_ismapped() == 1
    assert page.add_skin_update_btn.winfo_ismapped() == 1
    assert page.push_update_btn.winfo_ismapped() == 1
    assert page.push_log.winfo_ismapped() == 1
    assert len(page.kodi_skins_table.tree.get_children()) >= 14

    # One-click queue toggle updates button count & row badge.
    page.toggle_skin_in_queue("skin.arctic.zephyr.mod")
    pump(window, 2)
    assert "PUSH UPDATE TO TV (1)" == page.push_update_btn.cget("text")
    assert "QUEUED" in page.kodi_skins_table.row("skin.arctic.zephyr.mod")["queued"]
    page.toggle_skin_in_queue("skin.arctic.zephyr.mod")
    pump(window, 2)
    assert "PUSH UPDATE TO TV (0)" == page.push_update_btn.cget("text")

    # Attaching a scanned device populates the sideloaded apps table and nav count.
    attach_fake_device(window)
    window.dispatcher._drain()
    pump(window, 3)
    assert "Manage Sideloaded (1)" == window._nav["stremio"]["text"].cget("text")
    assert len(page.sideloaded_table.tree.get_children()) == 1


def attach_fake_device(window) -> None:
    snapshot = DeviceSnapshot(
        name="AFTGAZL", manufacturer="Amazon",
        model_code="AFTGAZL", model_name="Fire TV Cube (3rd Generation, 2022)",
        generation="3rd generation", codename="gazelle", model_identified=True,
        fire_os="Fire OS 7", fire_os_derived=False, android_version="9", api_level=28,
        build_display="PS7652.3126N", cpu_abi="arm64-v8a",
        ram_total_kb=1900000, ram_available_kb=900000,
        storage_total_bytes=5_500_000_000, storage_used_bytes=3_100_000_000,
        storage_avail_bytes=2_400_000_000, storage_mount="/data",
        uptime_seconds=3600, ip_address="192.168.1.50",
        connection_type="Wi-Fi (wlan0)", serial_masked="\u20261234",
    )
    packages = [
        PackageInfo(name="com.example.demo", label="Demo App", is_system=False,
                    enabled=True, version_name="1.4.2",
                    code_path="/data/app/demo/base.apk", size_bytes=10 * 1024 * 1024),
        PackageInfo(name="com.amazon.tv.launcher", label="Fire TV Home", is_system=True,
                    is_privileged=True, enabled=True, version_name="7.6.5",
                    code_path="/system/priv-app/launcher.apk",
                    size_bytes=40 * 1024 * 1024),
        PackageInfo(name="com.wbd.stream", label="Max", is_system=True, enabled=False,
                    version_name="2.3.1", code_path="/data/app/com.wbd.stream/base.apk"),
    ]
    controller = window.controller
    controller.snapshot = snapshot
    controller.inventory = InventoryResult(packages=packages, sizes_available=True)
    controller.recompute_assessments()
    controller.adb.serial = "192.168.1.50:5555"
    controller.set_state(ConnectionState.CONNECTED, "Connected (test)")
    pump(window)


# --------------------------------------------------------------------------- tests
def test_page_container_has_real_size(window):
    host = window.page_host
    assert host.winfo_ismapped() == 1
    assert host.winfo_width() > 600, f"content container too narrow: {host.winfo_width()}"
    assert host.winfo_height() > 300, f"content container too short: {host.winfo_height()}"


def test_every_page_is_mapped_and_sized(window):
    failures = []
    for key in PAGE_WIDGETS:
        window.show_page(key)
        pump(window, 2)
        page = window._pages[key]
        width, height = page.winfo_width(), page.winfo_height()
        if not page.winfo_ismapped() or width < 400 or height < 250:
            failures.append(f"{key}: mapped={page.winfo_ismapped()} size={width}x{height}")
    assert not failures, "Pages did not render: " + "; ".join(failures)


def test_representative_controls_are_visible(window):
    missing = []
    for key, names in PAGE_WIDGETS.items():
        window.show_page(key)
        pump(window, 2)
        page = window._pages[key]
        for name in names:
            widget = getattr(page, name, None)
            if widget is None:
                missing.append(f"{key}.{name} does not exist")
                continue
            size = widget_size(widget)
            if size is None:
                continue  # Tk variable: existence is enough
            width, height = size
            if not widget.winfo_ismapped() or width < 2 or height < 2:
                missing.append(f"{key}.{name} mapped={widget.winfo_ismapped()} "
                               f"size={width}x{height}")
    assert not missing, "Controls are not visible: " + "; ".join(missing)


def test_navigation_cycle_keeps_pages_visible(window):
    order = ["apps", "storage", "history", "device", "settings", "tools",
             "cleanup", "dashboard", "apps"]
    for key in order:
        window.show_page(key)
        pump(window, 2)
        page = window._pages[key]
        assert page.winfo_height() > 250, f"{key} collapsed after navigation"
        assert page.winfo_ismapped() == 1, f"{key} is not mapped after navigation"


def test_busy_strip_does_not_steal_content_space(window):
    """Regression for the original defect: the busy row must not own the stretch."""
    baseline = window.page_host.winfo_height()
    window.set_busy(True, "Working\u2026")
    pump(window)
    busy_height = window.page_host.winfo_height()
    window.set_busy(False)
    pump(window)
    assert baseline > 300
    assert busy_height > baseline * 0.8, (baseline, busy_height)
    assert window.page_host.winfo_height() > 300


def test_apps_page_shows_rows_and_filters(window):
    attach_fake_device(window)
    window.show_page("apps")
    pump(window)
    apps = window._pages["apps"]

    tree = apps.table.tree
    assert tree.winfo_ismapped() == 1
    assert tree.winfo_height() > 100
    assert tree.winfo_width() > 400
    assert len(tree.get_children()) == 3

    apps.filter_var.set("PROTECTED SYSTEM COMPONENTS")
    apps.render_rows()
    pump(window)
    assert len(tree.get_children()) == 1

    apps.filter_var.set("ALL APPLICATIONS")
    apps.search_var.set("demo")
    apps.render_rows()
    pump(window)
    assert len(tree.get_children()) == 1


def test_dashboard_reflects_connected_device(window):
    attach_fake_device(window)
    window.show_page("dashboard")
    pump(window)
    dashboard = window._pages["dashboard"]
    assert "Fire TV Cube" in dashboard.tile_device.value.cget("text")
    assert dashboard.pill.winfo_ismapped() == 1
    assert dashboard.adb_label.winfo_ismapped() == 1
    assert dashboard.help_card.winfo_ismapped() == 0, "help card should hide when connected"


def test_history_empty_state_is_explained(window):
    window.show_page("history")
    pump(window)
    page = window._pages["history"]
    assert page.empty_label.winfo_ismapped() == 1
    assert "No history available" in page.empty_label.cget("text")
    assert page.table.tree.winfo_ismapped() == 1


def test_layout_self_check_does_not_false_alarm(window, monkeypatch):
    """The guard must not fire while Tk is still mapping the window."""
    alarms = []
    monkeypatch.setattr(app_window_module, "show_error",
                        lambda *args, **kwargs: alarms.append(args))
    for _ in range(8):
        window.update_idletasks()
        window.update()
    window._verify_layout(attempt=6)
    pump(window)
    assert alarms == []


def test_layout_self_check_detects_a_collapsed_content_area(window, monkeypatch):
    alarms = []
    monkeypatch.setattr(app_window_module, "show_error",
                        lambda *args, **kwargs: alarms.append(args))
    window.page_host.grid_configure(row=1)      # move it into the unweighted row
    for _ in range(6):
        window.update_idletasks()
        window.update()
    window._verify_layout(attempt=6)
    pump(window)
    assert alarms, "the guard failed to report a collapsed content area"


# ------------------------------------------------------- talk to manager interface
def test_manager_page_is_reachable_and_rendered(window):
    assert "manager" in window._pages
    window.show_page("manager")
    pump(window, 3)
    page = window._pages["manager"]
    assert page.winfo_ismapped() == 1
    assert page.winfo_width() > 600
    assert page.input.winfo_ismapped() == 1
    assert page.input.winfo_height() > 40
    assert page.transcript.winfo_height() > 80
    assert page.table.tree.winfo_ismapped() == 1
    assert page.approve_button.winfo_ismapped() == 1
    assert window.header_title.cget("text") == "Talk to Manager"


def test_typed_instruction_is_interpreted_immediately(window):
    from app.assistant import nlu, planner
    from app.assistant.model import RunReport, StepOutcome

    class StubEngine:
        """Interpret and plan for real; never touch a device."""

        def interpret(self, text):
            return planner.build(nlu.interpret(text))

        def research(self, plan, emit=None, should_stop=None):
            report = RunReport(plan=plan)
            for step in plan.by_phase("research"):
                outcome = StepOutcome(step.key, step.title, step.phase,
                                      status="ok", detail="stub")
                report.add(outcome)
                if emit:
                    emit("step", outcome)
            return report

    window.show_page("manager")
    pump(window)
    page = window._pages["manager"]
    page.engine = StubEngine()
    page.input.insert("1.0", "check kodi version")
    page.on_send()
    pump(window, 4)
    assert page.plan is not None
    assert page.plan.intent == "kodi.info"
    assert len(page.plan.steps) == 4
    rows = page.table.tree.get_children()
    assert len(rows) == 4
    assert page.table.tree.set(rows[0], "status") in ("not run", "ok", "failed")


def test_confirmation_buttons_stay_on_screen_at_high_dpi(window, monkeypatch):
    """The old dialog grew past the monitor and pushed Confirm/Cancel off-screen."""
    from app.ui.widgets import Dialog

    dialog = Dialog(window, window.theme, "Approval needed", width=700, height=4000,
                    resizable=True)
    dialog.add_button("Cancel", dialog.destroy, "Ghost.TButton")
    dialog.add_button("Ok", dialog.destroy, "Accent.TButton")
    dialog.update_idletasks()
    dialog.update()
    pump(window)
    screen_h = window.winfo_screenheight()
    geometry = dialog.geometry().split("+")[0]
    height = int(geometry.split("x")[1])
    assert height <= screen_h - 100, f"dialog is {height}px tall on a {screen_h}px screen"
    # Structural guarantee: the button row is packed against the bottom edge before
    # the expanding body, so it cannot be squeezed out of the window.
    assert dialog.footer.pack_info()["side"] == "bottom"
    assert dialog.body.pack_info()["expand"] in ("1", 1, True)
    assert dialog.footer.winfo_reqheight() > 10
    dialog.destroy()


def _find_dialog(window, title: str):
    for child in window.winfo_children():
        if isinstance(child, tk.Toplevel) and child.winfo_exists():
            try:
                if child.title() == title:
                    return child
            except tk.TclError:
                continue
    return None


def _dialog_controls(dialog):
    check = None
    buttons = {}
    for child in dialog.winfo_children():
        for grand in [child] + child.winfo_children():
            for widget in [grand] + list(grand.winfo_children()):
                if isinstance(widget, tk.Checkbutton):
                    check = widget
                elif isinstance(widget, ttk.Button):
                    try:
                        buttons[str(widget.cget("text"))] = widget
                    except tk.TclError:
                        continue
    return check, buttons


def test_approval_dialog_gate(window):
    """Cancel returns False; the checkbox must be ticked before 'Go' works."""
    from app.ui.widgets import ask_confirm

    def panic_close() -> None:
        """Safety net: never let a missed dialog block the whole suite."""
        for child in window.winfo_children():
            if isinstance(child, tk.Toplevel) and child.winfo_exists():
                try:
                    child.destroy()
                except tk.TclError:
                    pass

    def drive_cancel(attempt: int = 0) -> None:
        dialog = _find_dialog(window, "Cancel test")
        if dialog is None:
            if attempt < 60:
                window.after(50, lambda: drive_cancel(attempt + 1))
            return
        _check, buttons = _dialog_controls(dialog)
        if "Cancel" in buttons:
            buttons["Cancel"].invoke()

    window.after(150, drive_cancel)
    window.after(12000, panic_close)
    assert ask_confirm(window, window.theme, "Cancel test", "Proceed?",
                       ["step one"], confirm_text="Go", danger=False,
                       extra_check="I approve") is False

    seen = {}

    def drive_approve(attempt: int = 0) -> None:
        dialog = _find_dialog(window, "Approve test")
        if dialog is None:
            if attempt < 60:
                window.after(50, lambda: drive_approve(attempt + 1))
            return
        check, buttons = _dialog_controls(dialog)
        if "Go" in buttons:
            seen["state_before"] = str(buttons["Go"].cget("state"))
        if check is not None:
            check.invoke()
        if "Go" in buttons and str(buttons["Go"].cget("state")) != "disabled":
            buttons["Go"].invoke()
        else:
            window.after(50, lambda: drive_approve(attempt))

    window.after(150, drive_approve)
    window.after(12000, panic_close)
    assert ask_confirm(window, window.theme, "Approve test", "Proceed?",
                       ["step one"], confirm_text="Go", danger=False,
                       extra_check="I approve") is True
    assert seen.get("state_before") == "disabled"


# ------------------------------------------------------------- sideload catalog
SIDELOAD_KEYS = ["stremio", "kodi", "tubi", "pluto", "plex",
                 "vlc", "smarttube", "jellyfin", "tivimate", "mxplayer", "nova",
                 "bapl", "ipvanish", "unlinked", "apktime", "flixvision",
                 "fluidplayer", "movieboxtv", "cineplus"]


def test_sideload_page_renders_eleven_cards_with_truthful_gating(window):
    window.show_page("sideload")
    pump(window, 4)
    page = window._pages["sideload"]
    assert page.winfo_ismapped() == 1
    assert page.grid_frame.winfo_ismapped() == 1
    assert len(page.entries) == 19
    assert set(page.buttons) == set(SIDELOAD_KEYS)

    def state(key: str, name: str) -> str:
        return str(page.buttons[key][name].cget("state"))

    # Add-ons only where the application really has them.
    assert state("stremio", "addons") == "normal"
    assert state("kodi", "addons") == "normal"
    for key in ("tubi", "pluto", "plex", "vlc", "smarttube", "jellyfin",
                "tivimate", "mxplayer", "nova"):
        assert state(key, "addons") == "disabled"

    # Skins only for Kodi; appearance settings elsewhere open guidance.
    assert state("kodi", "skins") == "normal"
    assert state("tubi", "skins") == "disabled"
    assert state("pluto", "skins") == "disabled"
    assert state("nova", "skins") == "normal", "playback settings, not a skin engine"

    # Store-only applications offer OPEN STORE instead of a fake INSTALL button.
    assert state("tubi", "store") == "normal"
    assert state("tubi", "install") == "disabled"
    assert state("stremio", "install") == "normal"
    assert state("stremio", "store") == "disabled"
    assert state("tivimate", "store") == "normal"
    assert state("tivimate", "install") == "disabled"
    assert state("vlc", "install") == "normal"
    assert state("nova", "install") == "normal", "NOVA has an official per-ABI APK"
    assert state("nova", "store") == "disabled"

    # Every card has the expandable section and the prominent setup button.
    for key in SIDELOAD_KEYS:
        assert "toggle" in page.buttons[key]
        assert page._panels[key] is not None

    # Search filters the cards without rebuilding the page.
    page.search_var.set("plex")
    page.render()
    pump(window, 2)
    assert list(page.buttons) == ["plex"]
    page.search_var.set("")
    page.render()
    pump(window, 2)
    assert len(page.buttons) == 19


def test_sideload_component_panel_toggles_and_lists_real_rows(window):
    window.show_page("sideload")
    pump(window, 4)
    page = window._pages["sideload"]

    assert page._panels["vlc"].winfo_ismapped() == 0, "collapsed until asked"
    page.toggle_panel(page.find("vlc"))
    pump(window, 3)
    assert page._panels["vlc"].winfo_ismapped() == 1
    labels = [child.cget("text") for child in page._panels["vlc"].winfo_children()[0]
              .winfo_children() if "text" in child.keys()]
    assert any("REQUIRED COMPONENTS" == text for text in labels)
    assert any("SUBTITLES" == text for text in labels)
    page.toggle_panel(page.find("vlc"))
    pump(window, 3)
    assert page._panels["vlc"].winfo_ismapped() == 0

    # An application without add-ons says so rather than showing fake rows.
    page.toggle_panel(page.find("tubi"))
    pump(window, 3)
    empty = [child.cget("text") for child in page._panels["tubi"].winfo_children()[0]
             .winfo_children() if "text" in child.keys()]
    assert any("No add-ons" in str(text) for text in empty)


def test_automatic_refresh_reports_and_caches(window, monkeypatch):
    import time as _time

    from app import streaming

    def fake_resolve(entry, abis, fetch=None, installed_version=""):
        return streaming.Resolution(True, "official page", "3.7.1",
                                    "https://example.invalid/vlc.apk", "vlc.apk")

    monkeypatch.setattr(streaming, "resolve_latest", fake_resolve)
    window.show_page("sideload")
    pump(window, 3)
    page = window._pages["sideload"]

    page.begin_background_refresh(auto=True)
    assert "CATALOG UPDATING" in page.status_label.cget("text")
    deadline = _time.time() + 15
    while not page.catalog_state.refreshed and _time.time() < deadline:
        pump(window, 1)
        _time.sleep(0.05)
    pump(window, 3)
    assert page.catalog_state.refreshed, "the refresh must finish or time out loudly"
    assert "CATALOG UPDATED" in page.status_label.cget("text")
    assert page.state["vlc"]["latest"] == "3.7.1"
    saved = streaming.load_state()
    assert saved.for_entry(page.find("vlc"))["version"] == "3.7.1"


def test_failed_refresh_keeps_cached_versions(window, monkeypatch):
    import time as _time

    from app import streaming

    streaming.save_state(streaming.CatalogState(
        refreshed="2026-12-12T09:00:00",
        results={"vlc": {"ok": True, "version": "3.6.0", "kind": "official page"}}))

    def broken_resolve(entry, abis, fetch=None, installed_version=""):
        raise OSError("the network is down")

    monkeypatch.setattr(streaming, "resolve_latest", broken_resolve)
    window.show_page("sideload")
    pump(window, 3)
    page = window._pages["sideload"]
    page.catalog_state = streaming.load_state()

    page.begin_background_refresh(auto=True)
    deadline = _time.time() + 15
    while getattr(page, "_refreshing", False) and _time.time() < deadline:
        pump(window, 1)
        _time.sleep(0.05)
    pump(window, 3)
    assert "CACHED" in page.status_label.cget("text")
    assert page.state["vlc"]["latest"] == "3.6.0", "cached data must survive a failure"
    assert streaming.load_state().for_entry(page.find("vlc"))["version"] == "3.6.0"
    window.show_page("sideload")
    pump(window, 4)
    page = window._pages["sideload"]
    plan = page.current_plan(page.find("vlc"))
    assert plan.key == "vlc"
    assert plan.steps, "a plan always explains what would happen"
    assert all(step.kind in ("install", "settings", "manual", "verify", "info")
               for step in plan.steps)
    assert isinstance(page.cached_latest(page.find("vlc")), str)


def test_optimizer_page_and_v170_ui_upgrades(window):
    assert "optimizer" in window._nav
    assert window.vpn_pill.winfo_ismapped() == 1

    window.show_page("optimizer")
    pump(window, 4)
    opt = window._pages["optimizer"]
    assert opt.winfo_ismapped() == 1
    assert opt.fix_button.winfo_ismapped() == 1
    assert opt.net_table.winfo_ismapped() == 1
    assert opt.whitelist_list.winfo_ismapped() == 1

    window.show_page("dashboard")
    pump(window, 3)
    dash = window._pages["dashboard"]
    assert dash.dock_frame.winfo_ismapped() == 1
    assert len(dash.dock_frame.winfo_children()) >= 1
    assert dash.dash_ram_meter.winfo_ismapped() == 1

    window.show_page("storage")
    pump(window, 3)
    storage = window._pages["storage"]
    assert storage.junk_table.winfo_ismapped() == 1

    window.show_page("tools")
    pump(window, 3)
    tools = window._pages["tools"]
    assert tools.tools_dock_frame.winfo_ismapped() == 1
    assert "XAPK" in tools.apk_info.get("1.0", "end")


def test_app_icon_assets_exist_and_load(window):
    from app import paths

    for icon_path in (paths.APP_ICON_ICO, paths.APP_ICON_PNG, paths.APP_ICON_BADGE_PNG):
        assert icon_path.is_file(), f"missing icon asset: {icon_path}"
        assert icon_path.stat().st_size > 0, f"empty icon asset: {icon_path}"

    assert getattr(window, "_app_icon_photo", None) is not None
    assert getattr(window, "_brand_icon_photo", None) is not None


def test_sideloaded_update_check_is_manual_and_one_at_a_time(window, monkeypatch):
    import time as _time
    from app import streaming
    from app.controller import Event

    # Dashboard exposes a button linking to manual sideloaded update check
    window.show_page("dashboard")
    pump(window, 3)
    dash = window._pages["dashboard"]
    assert dash.btn_check_sl_updates.winfo_ismapped() == 1

    # Switch to Manage Sideloaded and verify manual buttons exist & are mapped
    window.show_page("stremio")
    pump(window, 3)
    page = window._pages["stremio"]
    assert page.sl_check_updates_btn.winfo_ismapped() == 1
    assert page.sl_update_one_btn.winfo_ismapped() == 1

    # Attach Fire OS 8 style inventory: 1 Amazon overlay + 3 real sideloaded apps
    pkgs = [
        PackageInfo(
            name="com.amazon.tv.settings.v2.overlay.localisation.common",
            label="Overlay", is_system=False, enabled=True,
            installer="com.amazon.tv.settings.v2",
            code_path="/data/app/overlay/base.apk",
        ),
        PackageInfo(
            name="io.github.visnkmr.bapl",
            label="Background Apps and Process List", is_system=False, enabled=True,
            version_name="1.3G23i", version_code=49, installer="link.unlinked",
            code_path="/data/app/bapl/base.apk",
        ),
        PackageInfo(
            name="org.xbmc.kodi",
            label="Kodi", is_system=False, enabled=True,
            version_name="21.3", version_code=2103000, installer="link.unlinked",
            code_path="/data/app/kodi/base.apk",
        ),
        PackageInfo(
            name="flix.com.vision",
            label="FLIX VISION", is_system=False, enabled=True,
            version_name="4.4.0r", version_code=95,
            installer="com.android.packageinstaller",
            code_path="/data/app/flix/base.apk",
        ),
    ]
    window.controller.adb.serial = "192.168.4.29:5555"
    window.controller.inventory = InventoryResult(packages=pkgs, sizes_available=True)
    window.controller.recompute_assessments()
    window.controller._emit(Event.INVENTORY, window.controller.inventory)
    window.dispatcher._drain()
    pump(window, 3)

    # Fire OS 8 overlay must be excluded; no automatic update check may have run
    sideload_ids = {p.name for p in window.controller.sideloaded_packages()}
    assert "com.amazon.tv.settings.v2.overlay.localisation.common" not in sideload_ids
    assert sideload_ids == {"io.github.visnkmr.bapl", "org.xbmc.kodi", "flix.com.vision"}
    assert page._sideload_updates == {}
    assert page.sideloaded_table.row("org.xbmc.kodi")["update"] == "Not checked"

    # Clicking CHECK FOR UPDATES checks statuses without installing anything
    def fake_check(packages, abis, entries=None, **kwargs):
        return {
            "io.github.visnkmr.bapl": streaming.SideloadUpdateStatus(
                package="io.github.visnkmr.bapl",
                label="Background Apps and Process List",
                installed_version="1.3G23i", installed_code=49,
                latest_version="65", state="update_available",
                entry_key="bapl", can_download=True,
            ),
            "org.xbmc.kodi": streaming.SideloadUpdateStatus(
                package="org.xbmc.kodi", label="Kodi",
                installed_version="21.3", installed_code=2103000,
                latest_version="21.3", state="up_to_date",
                entry_key="kodi", can_download=True,
            ),
            "flix.com.vision": streaming.SideloadUpdateStatus(
                package="flix.com.vision", label="FLIX VISION",
                installed_version="4.4.0r", installed_code=95,
                state="manual", entry_key="flixvision", can_download=False,
            ),
        }

    monkeypatch.setattr(streaming, "check_sideloaded_updates", fake_check)
    page.check_sideloaded_updates()
    deadline = _time.time() + 5
    while page._checking_updates and _time.time() < deadline:
        pump(window, 1)
        _time.sleep(0.05)
    window.dispatcher._drain()
    pump(window, 3)

    assert "65" in page.sideloaded_table.row("io.github.visnkmr.bapl")["update"]
    assert "49" in page.sideloaded_table.row("io.github.visnkmr.bapl")["update"]
    assert page.sideloaded_table.row("org.xbmc.kodi")["update"] == "Up to date (21.3)"
    assert page.sideloaded_table.row("flix.com.vision")["update"] == "Manual APK update"
    assert "1 update(s) available" in page.sl_update_summary_label.cget("text")


def test_cleanup_page_has_update_and_sideload_toggles(window):
    window.show_page("cleanup")
    pump(window, 4)
    page = window._pages["cleanup"]
    for attr in (
        "chk_disable_updates",
        "chk_allow_sideload",
        "btn_read_protections",
        "btn_apply_protections",
        "btn_apply_all_devices",
        "btn_ota_dns_guide",
        "protections_status",
    ):
        widget = getattr(page, attr)
        assert widget.winfo_ismapped() == 1, f"{attr} should be visible"
        assert widget.winfo_width() > 20, f"{attr} has collapsed width"
    assert page.disable_updates_var.get() is True
    assert page.allow_sideload_var.get() is True


def test_clone_fire_tv_button_and_dialog(window, monkeypatch):
    from app.ui.pages.clone_dialog import CloneFireTvDialog

    window.show_page("dashboard")
    pump(window, 3)
    dash = window._pages["dashboard"]
    assert dash.btn_clone_fire_tv.winfo_ismapped() == 1
    assert dash.btn_clone_fire_tv.winfo_width() > 20

    window.show_page("tools")
    pump(window, 3)
    tools = window._pages["tools"]
    assert tools.clone_button.winfo_ismapped() == 1
    assert tools.clone_button.winfo_width() > 20

    monkeypatch.setattr(
        window.controller, "connected_fire_tv_serials",
        lambda: [
            ("192.168.4.41:5555", "AFTR (192.168.4.41:5555)"),
            ("192.168.4.29:5555", "AFTKRT (192.168.4.29:5555)"),
        ],
    )
    window.controller.adb.serial = "192.168.4.41:5555"
    dialog = CloneFireTvDialog(window, window)
    pump(dialog, 4)
    try:
        assert dialog.btn_clone.winfo_ismapped() == 1
        assert dialog.btn_scan_network.winfo_ismapped() == 1
        assert dialog.log_text.winfo_ismapped() == 1
        for attr in ("chk_apps", "chk_protections", "chk_tweaks",
                     "chk_bloatware", "chk_kodi_skin"):
            assert getattr(dialog, attr).winfo_ismapped() == 1
        # Target list excludes the source (192.168.4.41:5555) and pre-checks the other Fire TV
        assert list(dialog.target_table.checked_ids()) == ["192.168.4.29:5555"]
    finally:
        dialog.destroy()


