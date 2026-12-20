"""Tests for the Talk to Manager assistant: understanding, planning, execution.

The executor is exercised against a fake ADB endpoint, so these tests prove the
*application* workflow (research -> approval gate -> change -> manual -> verify)
without touching a real device.
"""

from __future__ import annotations

import pytest

from app import kodi
from app.assistant import nlu, planner
from app.assistant.executor import AssistantEngine
from app.assistant.model import CHANGE, MANUAL, RESEARCH, RunReport

INSTRUCTION = (
    "Connect to my Amazon Fire TV Cube. Check whether Kodi is installed. Update Kodi "
    "to the latest compatible stable version if an update is needed. Research and "
    "select the best currently working, compatible Kodi entertainment dashboard. I "
    "want a complete Kodi build that includes a modern skin, movies, TV shows, live "
    "television, favorites, search, artwork and posters, integrated streaming "
    "add-ons, working menus and widgets and easy Fire TV remote navigation. Preserve "
    "my existing Kodi settings and create a recoverable backup before changing "
    "anything. Ask for my approval before making changes. Install and configure the "
    "selected components. Verify that the dashboard is installed, activated, and "
    "functioning.")

RELEASES_HTML = """
<a href="kodi-22.0-Piers_rc2-armeabi-v7a.apk">rc</a>
<a href="kodi-21.3-Omega-armeabi-v7a.apk">stable</a>
"""
ADDONS_HTML = '<a href="skin.arctic.zephyr.mod/">skin</a>'
SKIN_HTML = '<a href="skin.arctic.zephyr.mod-3.0.3.zip">zip</a>'

GUISETTINGS_INACTIVE = ('<settings><setting id="lookandfeel.skin">'
                        'skin.estuary</setting></settings>')
GUISETTINGS_ACTIVE = ('<settings><setting id="lookandfeel.skin">'
                      'skin.arctic.zephyr.mod</setting></settings>')


# --------------------------------------------------------------------- fake device
class FakeAdb:
    def __init__(self):
        self.serial = "192.168.1.50:5555"
        self.pushed = []
        self.files = {"guisettings": GUISETTINGS_INACTIVE}
        self.addons = ["skin.xenon"]

    class Result:
        def __init__(self, out="", code=0):
            self.stdout, self.stderr, self.returncode = out, "", code

        @property
        def ok(self):
            return self.returncode == 0

        def summary(self, limit=300):
            return self.stdout[:limit] or "ok"

    def is_ready(self, timeout=10):
        return True

    def getprop(self, name, timeout=10):
        return {"ro.product.cpu.abilist": "armeabi-v7a,armeabi",
                "ro.product.cpu.abi": "armeabi-v7a",
                "ro.build.version.sdk": "28"}.get(name, "")

    def shell(self, command, timeout=30):
        if command.startswith("pm list packages org.xbmc.kodi"):
            return self.Result("package:org.xbmc.kodi")
        if command.startswith("pm list packages"):
            return self.Result("package:org.xbmc.kodi\npackage:com.netflix.ninja\n"
                               "package:com.stremio.one")
        if command.startswith("dumpsys package org.xbmc.kodi"):
            return self.Result("versionCode=21030000 minSdk=21\n    versionName=21.3\n")
        if command.startswith("pidof"):
            return self.Result("")
        if command.startswith("ls -d /sdcard/Android/data/org.xbmc.kodi/files/.kodi"):
            return self.Result("/sdcard/Android/data/org.xbmc.kodi/files/.kodi")
        if command.startswith("ls /sdcard/Android/data/org.xbmc.kodi/files/.kodi/addons"):
            return self.Result("\n".join(self.addons))
        if command.startswith("cat /sdcard/Android/data/org.xbmc.kodi/files/.kodi"):
            return self.Result(self.files["guisettings"])
        if command.startswith("ls -l /sdcard/Download/"):
            return self.Result("-rw-rw---- 1 root sdcard_rw 54 2026-01-01 00:00 x.zip")
        return self.Result("")

    def run(self, args, timeout=30, use_serial=True):
        self.pushed.append(list(args))
        # Model Kodi: a folder pushed into addons/ is registered (enabled) at the
        # next start, which is what the installer waits for.
        if args and str(args[0]) == "push" and len(args) >= 3 \
                and "/addons/" in str(args[2]):
            name = Path(str(args[1])).name
            if name and name not in self.addons:
                self.addons.append(name)
        return self.Result("pushed")

    def pull(self, remote, local, timeout=60):
        """Materialise the paths a recovery point needs, as real files."""
        import sqlite3
        from pathlib import Path

        class Result:
            returncode = 0
            stderr = ""
            ok = True

        target = Path(local)
        target.parent.mkdir(parents=True, exist_ok=True)
        name = str(remote)
        if name.endswith("Addons33.db"):
            if target.exists():
                target.unlink()
            conn = sqlite3.connect(target)
            conn.execute("create table installed (id integer primary key, addonID text, "
                         "enabled integer)")
            conn.execute("create table addons (id integer primary key, addonID text, "
                         "version text)")
            for addon_id in ["skin.estuary", *self.addons]:
                conn.execute("insert into installed (addonID, enabled) values (?, 1)",
                             (addon_id,))
                conn.execute("insert into addons (addonID, version) values (?, '1.0.0')",
                             (addon_id,))
            conn.commit()
            conn.close()
            return Result()
        if name.endswith("guisettings.xml"):
            target.write_text(self.files["guisettings"], encoding="utf-8")
            return Result()
        if name.endswith("addon_data"):
            (target / "skin.estuary").mkdir(parents=True, exist_ok=True)
            (target / "skin.estuary" / "settings.xml").write_text("<settings/>",
                                                                  encoding="utf-8")
            return Result()
        target.write_text("<xml/>", encoding="utf-8")
        return Result()

    def exec_out_to_file(self, args, target, timeout=120):
        """Produce a real archive for tar, or a tiny PNG for screencap."""
        import tarfile
        from pathlib import Path

        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        if args and args[0] == "tar":
            source = target.parent / "member.txt"
            source.write_text("kodi userdata fixture", encoding="utf-8")
            with tarfile.open(target, "w:gz") as archive:
                archive.add(source, arcname=".kodi/userdata/sources.xml")
            source.unlink()
        else:
            target.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        return self.Result(str(target))



class FakeOperations:
    def installed_names(self, extra_args=""):
        return {"org.xbmc.kodi", "com.netflix.ninja"}


class FakeSnapshot:
    cpu_abilist = "armeabi-v7a,armeabi"
    cpu_abi = "armeabi-v7a"
    api_level = 28
    model_title = "Fire TV Cube (2nd Generation, 2019)"
    display_name = "AFTR"
    model_code = "AFTR"
    fire_os = "Fire OS 7"


class FakeController:
    connected = True

    def __init__(self):
        self.adb = FakeAdb()
        self.operations = FakeOperations()
        self.snapshot = FakeSnapshot()
        self.inventory = None
        self.launched = []

    def connect(self, host="", port=5555, auth_timeout=60, progress=None):
        return True, "Connected"

    def refresh_device(self, progress=None):
        return self.snapshot

    def refresh_inventory(self, progress=None, measure_sizes=False):
        class Inv:
            packages = []

        self.inventory = Inv()
        return self.inventory

    def run_action(self, package, action, force=False):
        self.launched.append((package, action))
        return type("Result", (), {"verified": True,
                                   "verification_detail": "Launch accepted."})()


def make_engine(tmp_path):
    engine = AssistantEngine(
        FakeController(),
        fetch=lambda url: (RELEASES_HTML if "releases" in url else
                           ADDONS_HTML if url.endswith("omega/") else
                           SKIN_HTML))
    engine.download_dir = tmp_path / "downloads"
    engine.backup_dir = tmp_path / "backups"
    engine.screenshot_dir = tmp_path / "shots"
    for folder in (engine.download_dir, engine.backup_dir, engine.screenshot_dir):
        folder.mkdir(parents=True, exist_ok=True)
    return engine


# ------------------------------------------------------------------------- intent
def test_full_instruction_is_understood_as_a_kodi_build():
    interpretation = nlu.interpret(INSTRUCTION)
    assert interpretation.intent == nlu.KODI_BUILD
    assert interpretation.wants_backup is True
    assert interpretation.wants_verify is True
    assert interpretation.wants_update is True
    assert any("Kodi" in line for line in interpretation.understood)


def test_simple_intents():
    assert nlu.interpret("update kodi to the latest stable version").intent == nlu.KODI_UPDATE
    assert nlu.interpret("check kodi version").intent == nlu.KODI_INFO
    assert nlu.interpret("open Netflix").intent == nlu.APP_OPEN
    assert nlu.interpret("open Netflix").package == "com.netflix.ninja"
    assert nlu.interpret("list my installed apps").intent == nlu.APP_INVENTORY
    assert nlu.interpret("check my fire tv cube").intent == nlu.DEVICE_INFO
    assert nlu.interpret("what can you do").intent == nlu.HELP
    assert nlu.interpret("make me a sandwich").intent == nlu.UNKNOWN


def test_unknown_instruction_plans_nothing():
    plan = planner.build(nlu.interpret("make me a sandwich"))
    assert plan.steps == []


# ------------------------------------------------------------------------- plans
def test_kodi_build_plan_shape():
    plan = planner.build(nlu.interpret(INSTRUCTION))
    keys = [step.key for step in plan.steps]
    assert keys[0] == "connect"
    assert keys.index("kodi_backup") < keys.index("kodi_download")
    assert keys.index("kodi_download") < keys.index("kodi_install")
    assert keys.index("skin_install") < keys.index("dependencies") < \
        keys.index("skin_activate")
    assert keys.index("skin_activate") < keys.index("dashboard")
    assert plan.manual_steps == [], "the manager now installs and activates the skin"
    assert [s.key for s in plan.change_steps][:3] == ["kodi_backup", "kodi_download",
                                                     "kodi_install"]
    assert "skin_activate" in [s.key for s in plan.change_steps]
    assert "official" in " ".join(plan.notes).lower()


def test_every_planned_capability_exists():
    plan = planner.build(nlu.interpret(INSTRUCTION))
    for step in plan.steps:
        assert step.capability in AssistantEngine.CAPABILITIES, step.capability


def test_plan_cannot_express_shell_commands():
    """Free text can never reach a shell: unknown or vague input yields no steps."""
    plan = planner.build(nlu.interpret("do a barrel roll"))
    assert plan.steps == []
    assert plan.intent == nlu.UNKNOWN
    # Even a Kodi-flavoured destructive sentence only produces read-only research.
    destructive = planner.build(nlu.interpret("delete everything in the kodi folder"))
    assert destructive.by_phase(CHANGE) == []
    for step in destructive.steps:
        assert step.capability in AssistantEngine.CAPABILITIES


# ---------------------------------------------------------------------- executor
def test_research_is_read_only_and_collects_facts(tmp_path):
    engine = make_engine(tmp_path)
    plan = engine.interpret(INSTRUCTION)
    report = engine.research(plan)

    assert not report.cancelled
    assert report.failed == []
    assert report.find("kodi_detect").data["version"] == "21.3"
    assert report.find("kodi_release").data["update_needed"] is False
    assert report.find("kodi_backup") is None
    assert engine.controller.adb.pushed == []


def test_apply_skips_the_update_when_already_current(tmp_path):
    engine = make_engine(tmp_path)
    plan = engine.interpret(INSTRUCTION)
    research = engine.research(plan)
    report = engine.apply(plan, research.context)

    download = report.find("kodi_download")
    install = report.find("kodi_install")
    assert download.status == "skipped"
    assert install.status == "skipped"
    assert "already the newest stable" in download.detail


def test_manual_step_returns_instructions_not_success(tmp_path):
    """A step the manager genuinely cannot automate must say 'manual', not 'ok'."""
    engine = make_engine(tmp_path)
    plan = planner.build(nlu.interpret("install Tubi"))
    report = engine.run_all(plan)
    manual = report.find("install")
    assert manual is not None
    assert manual.status == "manual"
    assert "Appstore" in manual.detail


def test_activation_is_never_claimed_without_kodis_log(tmp_path, monkeypatch):
    """The activation capability only reports success for a verified load."""
    from app.assistant.model import CHANGE, StepSpec

    engine = make_engine(tmp_path)
    monkeypatch.setattr(
        kodi, "activate_skin",
        lambda *args, **kwargs: kodi.ActivateOutcome(
            skin_id="skin.arctic.zephyr.mod",
            detail="Activation was not confirmed: Kodi still reports skin.xenon.",
            error="Kodi still reports skin.xenon."))
    step = StepSpec("skin_activate", "Activate the skin", "kodi.skin_activate", CHANGE,
                    parameters={"addon": "skin.arctic.zephyr.mod"})
    status, detail, data = engine._cap_kodi_skin_activate(
        step, {}, lambda *args: None, lambda: False)
    assert status == "failed"
    assert "not confirmed" in detail
    assert data["previous"] == ""

    monkeypatch.setattr(
        kodi, "activate_skin",
        lambda *args, **kwargs: kodi.ActivateOutcome(
            ok=True, verified=True, skin_id="skin.arctic.zephyr.mod",
            previous="skin.xenon", detail="skin.arctic.zephyr.mod is active."))
    status, detail, data = engine._cap_kodi_skin_activate(
        step, {}, lambda *args: None, lambda: False)
    assert status == "ok"
    assert data["active"] == "skin.arctic.zephyr.mod"


def test_cancellation_stops_before_a_step(tmp_path):
    engine = make_engine(tmp_path)
    plan = engine.interpret(INSTRUCTION)
    report = engine._run_phase(plan, RESEARCH, {}, lambda *_: None, lambda: True)
    assert report.cancelled is True
    assert report.outcomes[-1].status == "cancelled"


def test_failed_step_stops_the_plan(tmp_path):
    engine = make_engine(tmp_path)
    plan = planner.build(nlu.interpret("update kodi to the latest stable version"))

    def broken(step, context, emit, stop):
        raise RuntimeError("simulated failure")

    engine._cap_kodi_detect = broken  # type: ignore[assignment]
    report = engine.run_all(plan)
    assert report.failed
    assert all(o.key != "kodi_release" for o in report.outcomes)


def test_report_is_json_serialisable(tmp_path):
    import json

    engine = make_engine(tmp_path)
    plan = engine.interpret("check kodi version")
    report = engine.run_all(plan)
    payload = {"intent": report.plan.intent,
               "steps": [o.key for o in report.outcomes],
               "headline": report.headline()}
    assert json.dumps(payload)
    assert report.find("kodi_detect").status == "ok"


def test_app_open_validates_the_package(tmp_path):
    engine = make_engine(tmp_path)
    plan = planner.build(nlu.interpret("open Netflix"))
    report = engine.run_all(plan)
    assert report.find("open").status == "ok"
    assert engine.controller.launched == [("com.netflix.ninja", "open")]


# --------------------------------------------------------------- sideload intent
def test_sideload_phrasings_are_understood():
    assert nlu.interpret("install Stremio").intent == nlu.SIDELOAD_INSTALL
    assert nlu.interpret("install Stremio").app_key == "stremio"
    assert nlu.interpret("install Pluto TV").app_key == "pluto"
    assert nlu.interpret("show the ten featured streaming applications").intent == \
        nlu.SIDELOAD_LIST
    assert nlu.interpret("check whether Plex needs updating").intent == nlu.SIDELOAD_UPDATE
    assert nlu.interpret("update my streaming applications").intent == nlu.SIDELOAD_UPDATE
    assert nlu.interpret("show available Kodi skins").intent == nlu.KODI_SKINS
    assert nlu.interpret("show compatible Stremio add-ons").intent == nlu.STREMIO_ADDONS
    assert nlu.interpret("set up the best Kodi dashboard with a skin").intent == \
        nlu.KODI_BUILD


def test_new_streaming_names_are_recognised():
    assert nlu.interpret("install VLC").app_key == "vlc"
    assert nlu.interpret("install SmartTube").app_key == "smarttube"
    assert nlu.interpret("show Jellyfin add-ons").intent == nlu.SIDELOAD_ADDONS
    assert nlu.interpret("install TiviMate").app_key == "tivimate"
    assert nlu.interpret("install MX Player").app_key == "mxplayer"
    assert nlu.interpret("install VLC").intent == nlu.SIDELOAD_INSTALL


def test_capability_filters_select_the_right_applications():
    torrents = nlu.interpret("show applications that support torrent playback")
    assert torrents.intent == nlu.SIDELOAD_LIST
    assert torrents.capability_filter == "supports_torrent"

    downloads = nlu.interpret("show applications that support downloads")
    assert downloads.capability_filter == "supports_downloads"

    live = nlu.interpret("which applications support live tv")
    assert live.capability_filter == "supports_live_tv"

    from app import streaming
    entries = streaming.default_entries()
    assert [e.key for e in streaming.entries_with(entries, "supports_torrent")] == ["stremio"]
    assert "vlc" in [e.key for e in streaming.entries_with(entries, "supports_downloads")]
    assert "tivimate" in [e.key for e in streaming.entries_with(entries, "supports_live_tv")]


def test_setup_phrasings_plan_a_read_only_review():
    for sentence in ("set up Stremio", "prepare the selected application",
                     "install recommended components for vlc"):
        interpretation = nlu.interpret(sentence)
        assert interpretation.intent == nlu.SIDELOAD_SETUP, sentence
    plan = planner.build(nlu.interpret("set up Stremio"))
    assert [step.key for step in plan.steps] == ["connect", "catalog", "setup"]
    assert plan.change_steps == [], "the assistant never installs without approval"
    assert plan.steps[-1].parameters["key"] == "stremio"


def test_setup_capability_reports_the_plan(tmp_path):
    engine = make_engine(tmp_path)
    report = engine.run_all(planner.build(nlu.interpret("set up Stremio")))
    step = report.find("setup")
    assert step.status == "ok"
    assert "Stremio" in step.detail
    assert step.data["installable"] >= 0
    assert "torrent" in step.detail.lower()


def test_install_plan_uses_the_change_gate():
    plan = planner.build(nlu.interpret("install Stremio"))
    assert [s.key for s in plan.steps] == ["connect", "catalog", "install", "summary"]
    assert [s.key for s in plan.change_steps] == ["install"]
    assert plan.change_steps[0].parameters["key"] == "stremio"


def test_catalog_capability_reports_the_eleven_apps(tmp_path):
    engine = make_engine(tmp_path)
    plan = planner.build(nlu.interpret("show the ten featured streaming applications"))
    report = engine.run_all(plan)
    detail = report.find("catalog").detail
    for name in ("Stremio", "Kodi", "Tubi", "Pluto TV", "Plex",
                 "VLC", "SmartTube", "Jellyfin", "TiviMate", "MX Player",
                 "NOVA Video Player"):
        assert name in detail


def test_store_only_install_becomes_a_manual_step(tmp_path):
    engine = make_engine(tmp_path)
    plan = planner.build(nlu.interpret("install Tubi"))
    report = engine.run_all(plan)
    install = report.find("install")
    assert install.status == "manual"
    assert "Appstore" in install.detail


def test_addons_capability_is_truthful(tmp_path):
    """A store-only application must never claim add-on support."""
    engine = make_engine(tmp_path)
    kodi = engine.run_all(planner.build(nlu.interpret("show Kodi add-ons")))
    assert kodi.find("kodi_addons") is not None
    tubi = engine.run_all(planner.build(nlu.interpret("show Tubi add-ons")))
    assert tubi.find("addons").data["supported"] is False


def test_stremio_addons_go_to_the_stremio_inventory(tmp_path):
    """Stremio's own add-ons are a different question from SIDELOAD's catalog."""
    plan = planner.build(nlu.interpret("show Stremio add-ons"))
    assert plan.intent == nlu.STREMIO_ADDONS
    assert [step.key for step in plan.steps] == ["connect", "stremio_status",
                                                 "stremio_inventory", "summary"]
    assert nlu.interpret("install Stremio").intent == nlu.SIDELOAD_INSTALL


def test_kodi_skins_capability_lists_official_skins(tmp_path):
    engine = make_engine(tmp_path)
    report = engine.run_all(planner.build(nlu.interpret("show available Kodi skins")))
    step = report.find("kodi_skins")
    assert step.status == "ok"
    assert "skin.arctic.zephyr.mod" in step.data["available"]


def test_clean_my_fire_tv_intents_and_stremio_split():
    clean = nlu.interpret("clean my fire tv")
    assert clean.intent == nlu.DEVICE_CLEAN
    assert clean.capability_filter == "recommended"

    bloat = nlu.interpret("remove bloatware from my cube")
    assert bloat.intent == nlu.DEVICE_CLEAN
    assert bloat.capability_filter == "bloatware"

    paid = nlu.interpret("remove paid services")
    assert paid.intent == nlu.DEVICE_CLEAN
    assert paid.capability_filter == "paid_services"

    # Stremio cleanup must still go to Stremio, never DEVICE_CLEAN.
    assert nlu.interpret("prepare stremio cleanup").intent == nlu.STREMIO_CLEANUP

    plan = planner.build(clean)
    assert [s.key for s in plan.steps] == [
        "connect", "inventory", "clean_preview", "clean_apply", "summary"
    ]
    for step in plan.steps:
        assert step.capability in AssistantEngine.CAPABILITIES


def test_optimizer_nlu_and_plans():
    fix = nlu.interpret("fix my buffering")
    assert fix.intent == nlu.OPTIMIZER_FIX_BUFFERING
    fix_plan = planner.build(fix)
    for step in fix_plan.steps:
        assert step.capability in AssistantEngine.CAPABILITIES

    vpn = nlu.interpret("check vpn status")
    assert vpn.intent == nlu.OPTIMIZER_VPN
    vpn_plan = planner.build(vpn)
    for step in vpn_plan.steps:
        assert step.capability in AssistantEngine.CAPABILITIES

    spd = nlu.interpret("run a speed test")
    assert spd.intent == nlu.OPTIMIZER_NETWORK
    spd_plan = planner.build(spd)
    for step in spd_plan.steps:
        assert step.capability in AssistantEngine.CAPABILITIES
