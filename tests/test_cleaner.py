"""Tests for the Clean My Fire TV engine, tweaks, remote and regression fixes."""

from __future__ import annotations

import zipfile
from pathlib import Path

from app import apkmeta, catalog, cleaner, discovery, kodi, risk, stremio, voice
from app.adbutil import AdbResult
from app.controller import Controller
from app.history import HistoryStore
from app.operations import DeviceOperations
from app.packages import PackageInfo
from app.settings import Settings


def _make_pkg(name: str, *, system: bool = False, enabled: bool = True,
              code_path: str = "/data/app/pkg/base.apk") -> PackageInfo:
    return PackageInfo(
        name=name,
        label=name,
        is_system=system,
        enabled=enabled,
        code_path=code_path,
        version_name="1.0",
    )


def _sample_packages():
    return [
        # Protected RED packages (must never be touched by any clean preset)
        _make_pkg("com.amazon.tv.launcher", system=True,
                  code_path="/system/priv-app/launcher.apk"),
        _make_pkg("com.amazon.firebat", system=True,
                  code_path="/system/priv-app/firebat.apk"),
        _make_pkg("com.android.shell", system=True,
                  code_path="/system/priv-app/shell.apk"),
        _make_pkg("com.amazon.tv.ime", system=True,
                  code_path="/system/priv-app/ime.apk"),
        # Telemetry & Ads
        _make_pkg("com.amazon.tv.acr", system=True,
                  code_path="/system/app/acr.apk"),
        _make_pkg("com.amazon.kso.blackbird", system=True,
                  code_path="/system/app/blackbird.apk"),
        # Amazon Bloatware
        _make_pkg("com.amazon.shoptv.firetv.client", system=True,
                  code_path="/system/app/shoptv.apk"),
        _make_pkg("com.amazon.tmm.tutorial", system=True,
                  code_path="/system/app/tutorial.apk"),
        # Paid Streaming Services
        _make_pkg("com.netflix.ninja"),
        _make_pkg("com.disney.disneyplus"),
        _make_pkg("com.hulu.livingroomplus"),
        _make_pkg("com.amazon.amazonvideo.livingroom", system=True,
                  code_path="/system/app/prime.apk"),
        # Free / Open apps (must not be touched by paid_services or recommended)
        _make_pkg("org.xbmc.kodi"),
        _make_pkg("com.stremio.one"),
        _make_pkg("org.videolan.vlc"),
        _make_pkg("com.tubitv"),
        # Already disabled package (only targeted by restore_all)
        _make_pkg("com.amazon.sneakpeek", system=True, enabled=False,
                  code_path="/system/app/sneakpeek.apk"),
    ]


# ------------------------------------------------------------------ Clean presets
def test_all_clean_presets_exclude_protected_red_packages():
    pkgs = _sample_packages()
    assessments = risk.classify_all(pkgs)
    protected = {
        "com.amazon.tv.launcher",
        "com.amazon.firebat",
        "com.android.shell",
        "com.amazon.tv.ime",
    }
    for preset in cleaner.CLEAN_PRESETS:
        plan = cleaner.build_clean_candidates(preset.key, pkgs, assessments)
        chosen = {item.package.name for item in plan.candidates}
        assert not (chosen & protected), f"Preset {preset.key} included RED package!"


def test_recommended_preset_selects_telemetry_and_bloatware_and_trims_caches():
    pkgs = _sample_packages()
    assessments = risk.classify_all(pkgs)
    plan = cleaner.build_clean_candidates("recommended", pkgs, assessments)
    names = {item.package.name for item in plan.candidates}
    assert {"com.amazon.tv.acr", "com.amazon.kso.blackbird",
            "com.amazon.shoptv.firetv.client", "com.amazon.tmm.tutorial"} <= names
    assert "com.netflix.ninja" not in names
    assert "org.xbmc.kodi" not in names
    assert plan.trim_caches is True


def test_paid_services_preset_selects_only_paid_apps():
    pkgs = _sample_packages()
    assessments = risk.classify_all(pkgs)
    plan = cleaner.build_clean_candidates("paid_services", pkgs, assessments)
    names = {item.package.name for item in plan.candidates}
    assert names == {
        "com.netflix.ninja",
        "com.disney.disneyplus",
        "com.hulu.livingroomplus",
        "com.amazon.amazonvideo.livingroom",
    }
    assert not (names & {"org.xbmc.kodi", "com.stremio.one",
                          "org.videolan.vlc", "com.tubitv"})


def test_full_clean_and_maintenance_and_restore_all_presets():
    pkgs = _sample_packages()
    assessments = risk.classify_all(pkgs)

    full = cleaner.build_clean_candidates("full_clean", pkgs, assessments)
    full_names = {item.package.name for item in full.candidates}
    assert "com.amazon.tv.acr" in full_names
    assert "com.amazon.shoptv.firetv.client" in full_names
    assert "com.netflix.ninja" in full_names
    assert full.trim_caches is True
    assert full.speed_boost is True

    maint = cleaner.build_clean_candidates("maintenance", pkgs, assessments)
    assert maint.candidates == []
    assert maint.trim_caches is True
    assert "org.xbmc.kodi" in maint.stop_background_packages

    restore = cleaner.build_clean_candidates("restore_all", pkgs, assessments)
    assert [c.package.name for c in restore.candidates] == ["com.amazon.sneakpeek"]
    assert restore.candidates[0].action == risk.ACTION_ENABLE


# ------------------------------------------------------------------ Tweaks
class FakeSettingsAdb:
    def __init__(self):
        self.store = {
            ("global", "window_animation_scale"): "1.0",
            ("global", "transition_animation_scale"): "1.0",
            ("global", "animator_duration_scale"): "1.0",
            ("secure", "sleep_timeout"): "1200000",
            ("system", "screen_off_timeout"): "300000",
        }
        self.serial = "192.168.1.50:5555"

    def shell(self, command: str, timeout: float = 15) -> AdbResult:
        parts = command.split()
        if len(parts) >= 4 and parts[0] == "settings" and parts[1] == "get":
            val = self.store.get((parts[2], parts[3]), "null")
            return AdbResult(command=command, returncode=0, stdout=val + "\n", stderr="")
        if len(parts) >= 5 and parts[0] == "settings" and parts[1] == "put":
            self.store[(parts[2], parts[3])] = parts[4]
            return AdbResult(command=command, returncode=0, stdout="", stderr="")
        return AdbResult(command=command, returncode=1, stdout="", stderr="unsupported")


def test_read_apply_and_restore_device_tweaks(tmp_path):
    adb = FakeSettingsAdb()
    store = HistoryStore(tmp_path / "history.db")
    ops = DeviceOperations(adb, store)  # type: ignore[arg-type]

    before = cleaner.read_device_tweaks(adb)  # type: ignore[arg-type]
    assert before.animation_summary() == "1.0x"
    assert before.sleep_timeout == "1200000"

    applied = cleaner.apply_device_tweaks(
        adb, ops, animation_scale="0.5", sleep_timeout="3600000",
        screen_off_timeout="600000",
    )
    assert len(applied) == 5
    assert all(item.verified for item in applied)
    assert store.count_operations() == 5

    restored = cleaner.restore_default_tweaks(adb, ops)
    assert len(restored) == 5
    assert all(item.verified for item in restored)
    after = cleaner.read_device_tweaks(adb)  # type: ignore[arg-type]
    assert after.animation_summary() == "1.0x"
    assert after.sleep_timeout == "1200000"
    store.close()


# ----------------------------------------------------------- Bug-fix regressions
def test_controller_shell_delegates_to_adb(tmp_path, monkeypatch):
    ctrl = Controller(Settings(tmp_path / "s.json"), HistoryStore(tmp_path / "h.db"))
    seen = []
    monkeypatch.setattr(
        ctrl.adb, "shell",
        lambda cmd, timeout=30: seen.append((cmd, timeout)) or AdbResult(cmd, 0, "ok", ""),
    )
    res = ctrl.shell("echo hi", timeout=12)
    assert res.ok and res.stdout == "ok"
    assert seen == [("echo hi", 12)]
    ctrl.history.close()


def test_controller_send_key_and_send_text_validation(tmp_path, monkeypatch):
    ctrl = Controller(Settings(tmp_path / "s.json"), HistoryStore(tmp_path / "h.db"))
    cmds = []
    monkeypatch.setattr(
        ctrl.adb, "shell",
        lambda cmd, timeout=20: cmds.append(cmd) or AdbResult(cmd, 0, "", ""),
    )
    bad = ctrl.send_key("KEYCODE_HOME; rm -rf /")
    assert not bad.ok
    assert cmds == []

    good = ctrl.send_key("KEYCODE_HOME")
    assert good.ok
    assert cmds[-1] == "input keyevent KEYCODE_HOME"

    txt = ctrl.send_text("hello world & test")
    assert txt.ok
    assert cmds[-1] == r"input text hello%sworld%s\&%stest"
    ctrl.history.close()


def test_kodi_create_no_window_defined():
    assert kodi.CREATE_NO_WINDOW == 0x08000000


def test_voice_status_script_has_outfile_param_and_reads_lists(tmp_path):
    assert "param([string]$OutFile" in voice._STATUS_SCRIPT
    sample = tmp_path / "voice.txt"
    sample.write_text(
        "ENGINE_COUNT=2\n"
        "RECOGNIZER=id1|en-US|Rec 1\n"
        "RECOGNIZER=id2|en-GB|Rec 2\n"
        "SOUND=Mic A\n"
        "SOUND=Mic B\n",
        encoding="utf-8",
    )
    vals, recs, mics = voice._read_result_multi(sample)
    assert vals["ENGINE_COUNT"] == "2"
    assert len(recs) == 2
    assert mics == ["Mic A", "Mic B"]


def test_discovery_scan_network_probes_arp_entries(monkeypatch):
    probed = []
    monkeypatch.setattr(
        discovery, "local_interfaces",
        lambda: [discovery.NetworkInterface("Wi-Fi", "192.168.1.10", 24, False)],
    )
    monkeypatch.setattr(
        discovery, "arp_table",
        lambda: [discovery.ArpEntry("192.168.1.50", "74-C2-46-11-22-33")],
    )

    def fake_probe(ip, port=5555, timeout=0.45):
        probed.append(ip)
        return ip == "192.168.1.50"

    monkeypatch.setattr(discovery, "tcp_probe", fake_probe)
    candidates = discovery.scan_network()
    assert "192.168.1.50" in probed
    top = candidates[0]
    assert top.ip == "192.168.1.50"
    assert top.adb_port_open is True
    assert top.amazon_hint is True


def test_operations_uninstall_user_records_distinct_action(tmp_path):
    class FakeClient:
        def shell(self, command, timeout=60):
            if command.startswith("pm uninstall --user 0"):
                return AdbResult(command, 0, "Success", "")
            if command == "pm list packages":
                return AdbResult(command, 0, "package:com.other.app\n", "")
            if command == "pm list packages -u":
                return AdbResult(command, 0, "package:com.other.app\npackage:com.demo\n", "")
            return AdbResult(command, 0, "", "")

    ops = DeviceOperations(FakeClient())  # type: ignore[arg-type]
    pkg = _make_pkg("com.demo", system=True, code_path="/system/app/demo.apk")
    res = ops._uninstall(pkg, full=False)
    assert res.action == risk.ACTION_UNINSTALL_USER
    assert res.verified is True


def test_apkmeta_catches_corrupt_axml_without_crashing(tmp_path):
    bad_apk = tmp_path / "corrupt.apk"
    with zipfile.ZipFile(bad_apk, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"NOT_AXML")
    info = apkmeta.inspect_apk(bad_apk)
    assert info.parsed is False
    assert "Not a readable APK/ZIP" in info.error


def test_app_window_imports_ask_confirm_and_action_labels():
    from app.ui import app_window
    assert callable(app_window.ask_confirm)
    assert "disable" in app_window.ACTION_LABELS


def _make_app_window(settings, store):
    import gc
    import time
    import tkinter as tk
    from app.ui.app_window import AppWindow

    last_exc = None
    for attempt in range(4):
        try:
            return AppWindow(settings, store)
        except tk.TclError as exc:
            last_exc = exc
            if "init.tcl" not in str(exc) or attempt == 3:
                store.close()
                raise
            gc.collect()
            time.sleep(0.2)
    store.close()
    raise last_exc


def test_stremio_render_addons_populates_rows(tmp_path, monkeypatch):
    from tests.test_gui_layout import pump
    from app.ui import app_window as aw
    from app.ui.pages import manager_page as mp

    monkeypatch.setattr(aw, "show_error", lambda *a, **k: None)
    monkeypatch.setattr(mp.voice, "status", lambda force=False: voice.VoiceStatus(False, "test"))
    settings = Settings(tmp_path / "s.json")
    settings.set("auto_connect", False, save=False)
    settings.set("monitor_enabled", False, save=False)
    store = HistoryStore(tmp_path / "h.db")
    win = _make_app_window(settings, store)
    try:
        win.show_page("stremio")
        page = win._pages["stremio"]
        page.rows = [
            stremio.AddonRow(
                addon_id="com.stremio.torrentio.addon",
                name="Torrentio",
                version="0.0.15",
                category="free",
                resources=["stream"],
                reachable=True,
                host="torrentio.strem.fun",
            )
        ]
        page.render_addons()
        pump(win, 2)
        children = page.addon_table.tree.get_children()
        assert len(children) == 1
        assert children[0] == "com.stremio.torrentio.addon"
    finally:
        win.destroy()
        store.close()


def test_manager_after_run_re_enables_send_button(tmp_path, monkeypatch):
    from app.assistant import nlu, planner
    from app.assistant.model import RunReport
    from app.ui import app_window as aw
    from app.ui.pages import manager_page as mp

    monkeypatch.setattr(aw, "show_error", lambda *a, **k: None)
    monkeypatch.setattr(mp.voice, "status", lambda force=False: voice.VoiceStatus(False, "test"))
    settings = Settings(tmp_path / "s.json")
    settings.set("auto_connect", False, save=False)
    settings.set("monitor_enabled", False, save=False)
    store = HistoryStore(tmp_path / "h.db")
    win = _make_app_window(settings, store)
    try:
        win.show_page("manager")
        page = win._pages["manager"]
        page._set_stage("Running...", stop=True, send=False)
        assert str(page.send_button.cget("state")) == "disabled"
        plan = planner.build(nlu.interpret("check my fire tv cube"))
        report = RunReport(plan=plan)
        page._after_run(report)
        assert str(page.send_button.cget("state")) == "normal"
    finally:
        win.destroy()
        store.close()


def test_kodi_render_skins_binds_each_skin_dict(tmp_path, monkeypatch):
    from tests.test_gui_layout import pump
    from app.ui import app_window as aw
    from app.ui.pages import kodi_manager, manager_page as mp

    monkeypatch.setattr(aw, "show_error", lambda *a, **k: None)
    monkeypatch.setattr(mp.voice, "status", lambda force=False: voice.VoiceStatus(False, "test"))
    monkeypatch.setattr(kodi_manager.KodiManagerDialog, "refresh", lambda self: None)

    settings = Settings(tmp_path / "s.json")
    settings.set("auto_connect", False, save=False)
    settings.set("monitor_enabled", False, save=False)
    store = HistoryStore(tmp_path / "h.db")
    win = _make_app_window(settings, store)
    try:
        dialog = kodi_manager.KodiManagerDialog(win, win, None)
        dialog.skins = [
            {"addon": "skin.first", "title": "First", "version": "1.0",
             "installed": True, "active": False, "compatible": True,
             "reason": "ok", "source": "official"},
            {"addon": "skin.second", "title": "Second", "version": "2.0",
             "installed": True, "active": False, "compatible": True,
             "reason": "ok", "source": "official"},
        ]
        dialog.render_skins()
        pump(dialog, 2)

        seen = []
        monkeypatch.setattr(dialog, "on_activate", lambda s: seen.append(s["addon"]))
        monkeypatch.setattr(dialog, "on_dependencies", lambda s: seen.append("dep:" + s["addon"]))

        buttons = []

        def collect(w):
            for child in w.winfo_children():
                if child.winfo_class() == "TButton":
                    buttons.append(child)
                collect(child)

        collect(dialog.skin_list)
        activate_buttons = [b for b in buttons if b.cget("text") == "ACTIVATE SKIN"]
        dep_buttons = [b for b in buttons if b.cget("text") == "INSTALL DEPENDENCIES"]
        assert len(activate_buttons) == 2
        activate_buttons[0].invoke()
        dep_buttons[0].invoke()
        assert seen == ["skin.first", "dep:skin.first"]
        dialog.destroy()
    finally:
        win.destroy()
        store.close()


def test_cleanup_preview_state_passes_string_detail(tmp_path, monkeypatch):
    from app.packages import InventoryResult
    from app.ui import app_window as aw
    from app.ui.pages import cleanup_page, manager_page as mp

    monkeypatch.setattr(aw, "show_error", lambda *a, **k: None)
    monkeypatch.setattr(mp.voice, "status", lambda force=False: voice.VoiceStatus(False, "test"))
    captured = {}
    monkeypatch.setattr(
        cleanup_page, "show_info",
        lambda parent, theme, title, message, detail="", **kw: captured.update(
            {"title": title, "message": message, "detail": detail}
        ),
    )

    settings = Settings(tmp_path / "s.json")
    settings.set("auto_connect", False, save=False)
    settings.set("monitor_enabled", False, save=False)
    store = HistoryStore(tmp_path / "h.db")
    win = _make_app_window(settings, store)
    try:
        win.controller.inventory = InventoryResult(packages=_sample_packages())
        win.show_page("cleanup")
        win._pages["cleanup"].preview_state()
        assert isinstance(captured["message"], str)
        assert isinstance(captured["detail"], str)
        assert "com.amazon.sneakpeek" in captured["detail"]
    finally:
        win.destroy()
        store.close()


def test_update_and_sideload_controls_apply_and_revert():
    class StatefulAdb:
        def __init__(self):
            self.settings = {
                ("global", "ota_disable_automatic_update"): "0",
                ("secure", "dyno_auto_app_offload_threshold"): "838860800",
                ("secure", "install_non_market_apps"): "1",
                ("global", "package_verifier_enable"): "1",
                ("global", "verifier_verify_adb_installs"): "null",
            }
            self.installed = {
                "com.amazon.device.software.ota",
                "com.amazon.tv.forcedotaupdater.v2",
                "com.esaba.downloader",
                "org.xbmc.kodi",
            }
            self.appops = {}

        def shell(self, cmd, timeout=15):
            parts = cmd.split()
            if parts[:2] == ["pm", "path"]:
                pkg = parts[2]
                out = f"package:/system/app/{pkg}.apk\n" if pkg in self.installed else ""
                return AdbResult(["adb", "shell", cmd], 0, out, "")
            if parts[:2] == ["settings", "put"]:
                ns, key, val = parts[2], parts[3], parts[4]
                self.settings[(ns, key)] = val
                return AdbResult(["adb", "shell", cmd], 0, "", "")
            if parts[:2] == ["settings", "get"]:
                ns, key = parts[2], parts[3]
                return AdbResult(["adb", "shell", cmd], 0, self.settings.get((ns, key), "null") + "\n", "")
            if parts[:2] == ["appops", "set"]:
                pkg, op, mode = parts[2], parts[3], parts[4]
                self.appops[(pkg, op)] = mode
                return AdbResult(["adb", "shell", cmd], 0, "", "")
            if parts[:2] == ["appops", "get"]:
                pkg, op = parts[2], parts[3]
                mode = self.appops.get((pkg, op), "default")
                return AdbResult(["adb", "shell", cmd], 0, f"{op}: {mode}\n", "")
            return AdbResult(["adb", "shell", cmd], 0, "", "")

    adb = StatefulAdb()
    upd_res = cleaner.apply_update_controls(adb, disable_auto_updates=True)
    sl_res = cleaner.apply_sideload_controls(adb, allow_unrestricted=True)
    assert upd_res and all(r.verified for r in upd_res)
    assert sl_res and all(r.verified for r in sl_res)

    state = cleaner.read_update_sideload_state(adb)
    assert state.auto_updates_restricted is True
    assert state.sideload_unrestricted is True
    assert state.ota_bg_restricted["com.amazon.device.software.ota"] is True
    assert state.installer_permissions["org.xbmc.kodi"] == "allow"
    assert "Restricted" in state.summary()
    assert "Unrestricted" in state.summary()

    # Revert both toggles cleanly back to defaults
    rev_upd = cleaner.apply_update_controls(adb, disable_auto_updates=False)
    rev_sl = cleaner.apply_sideload_controls(adb, allow_unrestricted=False)
    assert all(r.verified for r in rev_upd)
    assert all(r.verified for r in rev_sl)
    reverted = cleaner.read_update_sideload_state(adb)
    assert reverted.auto_updates_restricted is False
    assert reverted.sideload_unrestricted is False
    assert reverted.auto_offload_threshold == cleaner.DEFAULT_AUTO_OFFLOAD_THRESHOLD
    assert reverted.installer_permissions["org.xbmc.kodi"] == "default"


def test_connected_fire_tv_serials_excludes_non_amazon_devices(tmp_path, monkeypatch):
    from app import adbutil

    settings = Settings(tmp_path / "settings.json")
    store = HistoryStore(tmp_path / "history.db")
    try:
        ctrl = Controller(settings, store)
        ctrl.adb.adb_path = "adb"
        monkeypatch.setattr(
            ctrl.adb, "devices",
            lambda: [
                ("T30W2507500581", "device"),
                ("192.168.4.41:5555", "device"),
                ("192.168.4.29:5555", "device"),
                ("192.168.4.99:5555", "unauthorized"),
            ],
        )

        class FakeProbe:
            def __init__(self, _adb_path):
                self.serial = ""

            def getprop(self, prop):
                table = {
                    "T30W2507500581": {"ro.product.manufacturer": "Generic", "ro.product.model": "T30W"},
                    "192.168.4.41:5555": {"ro.product.manufacturer": "Amazon", "ro.product.model": "AFTR"},
                    "192.168.4.29:5555": {"ro.product.manufacturer": "Amazon", "ro.product.model": "AFTKRT"},
                }
                return table.get(self.serial, {}).get(prop, "")

        monkeypatch.setattr(adbutil, "AdbClient", FakeProbe)
        found = ctrl.connected_fire_tv_serials()
        assert found == [
            ("192.168.4.41:5555", "AFTR (192.168.4.41:5555)"),
            ("192.168.4.29:5555", "AFTKRT (192.168.4.29:5555)"),
        ]
    finally:
        store.close()
