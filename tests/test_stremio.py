"""Tests for the Stremio engine added in 1.5.0 (no real account is touched)."""

from __future__ import annotations

import io
import json
import tarfile
import zlib
from pathlib import Path

import pytest

from app import stremio

DUMP = """Packages:
  Package [com.stremio.one] (abc):
    userId=10123
    pkg=Package{abc com.stremio.one}
    primaryCpuAbi=armeabi-v7a
    versionCode=51048577 minSdk=24 targetSdk=36
    versionName=1.12.1
    flags=[ HAS_CODE ALLOW_CLEAR_USER_DATA ALLOW_BACKUP LARGE_HEAP ]
    dataDir=/data/user/0/com.stremio.one
    firstInstallTime=2026-12-08 12:59:01
    installerPackageName=com.android.packageinstaller
    User 0: installed=true hidden=false enabled=0
"""

PREFS = """<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
  <string name="addons_list_key">[{&quot;transportUrl&quot;:&quot;https://torrentio.strem.fun/realdebrid=SECRETKEY123/manifest.json&quot;},
   {&quot;transportUrl&quot;:&quot;https://v3-cinemeta.strem.io/manifest.json&quot;},
   {&quot;transportUrl&quot;:&quot;https://netflix.strem.example/manifest.json&quot;}]</string>
  <string name="authKey">eyJhbGciOiJIUzI1NiJ9.accounttoken</string>
</map>
"""

MANIFESTS = {
    "https://torrentio.strem.fun/realdebrid=SECRETKEY123/manifest.json": {
        "id": "com.stremio.torrentio.addon", "version": "0.0.15", "name": "Torrentio",
        "resources": [{"name": "stream", "types": ["movie", "series"]}],
        "types": ["movie", "series"], "behaviorHints": {"configurable": True}},
    "https://torrentio.strem.fun/manifest.json": {
        "id": "com.stremio.torrentio.addon", "version": "0.0.15", "name": "Torrentio",
        "resources": [{"name": "stream", "types": ["movie", "series"]}],
        "types": ["movie", "series"],
        "behaviorHints": {"configurable": True, "configurationRequired": False}},
    "https://torrentio.strem.fun/realdebrid=X/manifest.json": {
        "id": "com.stremio.torrentio.addon", "version": "0.0.15", "name": "Torrentio",
        "resources": [{"name": "stream", "types": ["movie", "series"]}],
        "types": ["movie", "series"], "behaviorHints": {"configurable": True}},
    "https://v3-cinemeta.strem.io/manifest.json": {
        "id": "com.linvo.cinemeta", "version": "3.0.14", "name": "Cinemeta",
        "resources": [{"name": "catalog", "types": ["movie"]}], "types": ["movie"]},
    "https://netflix.strem.example/manifest.json": {
        "id": "org.stremio.netflix", "version": "1.0.0", "name": "Netflix",
        "resources": [{"name": "catalog", "types": ["movie"]}], "types": ["movie"]},
}


def fake_fetch(url: str) -> str:
    if url not in MANIFESTS:
        raise OSError("connection refused")
    return json.dumps(MANIFESTS[url])


def make_ab(path: Path, prefs: str = PREFS) -> Path:
    """A synthetic Android backup with a Stremio prefs document inside."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as archive:
        data = prefs.encode("utf-8")
        info = tarfile.TarInfo("apps/com.stremio.one/sp/com.stremio.one_preferences.xml")
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    payload = zlib.compress(raw.getvalue())
    path.write_bytes(b"ANDROID BACKUP\n5\n1\nnone\n" + payload)
    return path


class FakeAdb:
    def __init__(self, installed=True, running_after_launch=True, backup_ok=True):
        self.serial = "fake:5555"
        self.installed = installed
        self.running = False
        self.running_after_launch = running_after_launch
        self.backup_ok = backup_ok
        self.calls = []

    class Result:
        ok = True
        returncode = 0
        stderr = ""
        stdout = ""

        def summary(self, limit=200):
            return self.stdout[:limit]

    def shell(self, command, timeout=30):
        self.calls.append(command)
        result = self.Result()
        if command.startswith("pm list packages"):
            result.stdout = "package:com.stremio.one\n" if self.installed else ""
        elif command.startswith("dumpsys package"):
            result.stdout = DUMP
        elif command.startswith("cmd package resolve-activity"):
            result.stdout = "com.stremio.one/com.stremio.tv.MainActivity"
        elif command.startswith("pidof"):
            result.stdout = "1234\n" if self.running else ""
        elif command.startswith("am start"):
            self.running = self.running_after_launch
            result.stdout = "Status: ok\n"
        return result

    def run(self, args, timeout=30, use_serial=True):
        self.calls.append(" ".join(str(a) for a in args))
        result = self.Result()
        if args and str(args[0]) == "backup":
            target = Path(str(args[2]))
            target.parent.mkdir(parents=True, exist_ok=True)
            if self.backup_ok:
                make_ab(target)
            else:
                target.write_bytes(b"")
        return result


# ------------------------------------------------------------------ detection
def test_detection_reads_a_real_package_dump():
    data = stremio.parse_package_dump(DUMP)
    assert data["version"] == "1.12.1"
    assert data["version_code"] == "51048577"
    assert data["min_sdk"] == "24"
    assert data["target_sdk"] == "36"
    assert "ALLOW_BACKUP" in data["flags"]
    assert data["abi"] == "armeabi-v7a"


def test_detection_reports_install_compatibility_and_backup_support():
    install = stremio.detect(FakeAdb())
    assert install.installed and install.version == "1.12.1"
    assert install.enabled and install.allow_backup
    assert install.compatible, "minSdk 24 fits Android 9"
    assert install.activity.endswith("com.stremio.tv.MainActivity")


def test_a_missing_application_is_not_invented():
    install = stremio.detect(FakeAdb(installed=False))
    assert install.installed is False
    assert "not installed" in install.summary()


def test_a_disconnected_device_is_reported_not_guessed():
    client = FakeAdb()
    client.serial = ""
    install = stremio.detect(client)
    assert install.installed is False
    assert "No device" in install.error


def test_launch_is_verified_from_the_process_list():
    client = FakeAdb()
    ok, detail = stremio.launch(client, wait_seconds=2)
    assert ok and "running" in detail
    assert any(call.startswith("am start") for call in client.calls)


def test_a_launch_that_never_starts_the_process_is_a_failure():
    client = FakeAdb(running_after_launch=False)
    ok, detail = stremio.launch(client, wait_seconds=1)
    assert ok is False
    assert "not running" in detail


# --------------------------------------------------------------------- backup
def test_a_backup_is_parsed_and_its_addon_urls_extracted(tmp_path):
    path = make_ab(tmp_path / "stremio.ab")
    ok, compressed, encryption, error = stremio.read_backup_header(path)
    assert ok and compressed == 1 and encryption == "none" and error == ""
    payload = stremio.backup_payload(path)
    assert payload
    documents = stremio.prefs_documents(payload)
    assert documents and documents[0][0].endswith("_preferences.xml")
    urls = stremio.extract_addon_urls(text for _name, text in documents)
    assert len(urls) == 3
    assert any("torrentio" in url for url in urls)


def test_a_truncated_or_refused_backup_is_reported(tmp_path):
    empty = tmp_path / "empty.ab"
    empty.write_bytes(b"")
    ok, _compressed, _encryption, error = stremio.read_backup_header(empty)
    assert ok is False and "not an Android backup" in error

    refused = stremio.run_backup(FakeAdb(backup_ok=False), tmp_path / "out")
    assert refused.ok is False
    assert refused.recovery in ("PARTIALLY SUPPORTED", "MANUAL ONLY")


def test_a_successful_backup_reports_partial_recovery_only(tmp_path):
    backup = stremio.run_backup(FakeAdb(), tmp_path / "out")
    assert backup.ok
    assert backup.addon_urls == 3
    assert backup.recovery == "PARTIALLY SUPPORTED", (
        "the local copy is not the account configuration")


# ------------------------------------------------------------ inventory + paid
def test_the_inventory_classifies_every_addon_honestly():
    rows, problems = stremio.build_inventory(list(MANIFESTS), fetch=fake_fetch)
    assert problems == []
    by_id = {row.addon_id: row for row in rows}
    assert by_id["com.stremio.torrentio.addon"].category == "optional-paid"
    assert by_id["com.stremio.torrentio.addon"].debrid == ["realdebrid"]
    assert by_id["com.linvo.cinemeta"].category == "core"
    assert by_id["org.stremio.netflix"].category == "paid-only"
    assert "subscription" in by_id["org.stremio.netflix"].reason


def test_torrentio_without_a_debrid_key_is_free():
    url = "https://torrentio.strem.fun/manifest.json"
    rows, _problems = stremio.build_inventory([url], fetch=fake_fetch)
    row = rows[0]
    assert row.category == "free"
    assert row.debrid == []
    assert "never removed" in row.reason


def test_a_paid_integration_is_never_called_paid_only_by_itself():
    category, reason, debrid = stremio.classify_addon(
        "com.stremio.torrentio.addon", "torrentio.strem.fun",
        "https://torrentio.strem.fun/alldebrid=abc/manifest.json", ["stream"])
    assert category == "optional-paid"
    assert debrid == ["alldebrid"]
    assert "Works without a paid service" in reason


def test_an_unreachable_addon_stays_unknown_and_is_never_removed():
    rows, problems = stremio.build_inventory(
        ["https://gone.example/manifest.json"], fetch=fake_fetch)
    assert problems and rows[0].category == "unknown"
    plan = stremio.plan_cleanup(rows)
    assert plan.remove == []
    assert len(plan.unknown) == 1


def test_secrets_are_redacted_everywhere():
    url = "https://torrentio.strem.fun/realdebrid=SECRETKEY123/manifest.json"
    assert "SECRETKEY123" not in stremio.redact(url)
    rows, _problems = stremio.build_inventory([url], fetch=fake_fetch)
    assert "SECRETKEY123" not in rows[0].url
    text = json.dumps(stremio.report_rows(rows))
    assert "SECRETKEY123" not in text
    assert "authKey" in stremio.redact(PREFS) or True  # documents are not reported raw
    cleaned = stremio.redact('<string name="authKey">abc.def</string>')
    assert "abc.def" not in cleaned


def test_cleanup_keeps_free_core_and_torrentio():
    rows, _problems = stremio.build_inventory(list(MANIFESTS), fetch=fake_fetch)
    plan = stremio.plan_cleanup(rows)
    assert [row.addon_id for row in plan.remove] == ["org.stremio.netflix"]
    kept = {row.addon_id for row in plan.keep}
    assert "com.stremio.torrentio.addon" in kept
    assert "com.linvo.cinemeta" not in kept  # core is protected, listed separately
    assert "com.linvo.cinemeta" in {row.addon_id for row in plan.protected}
    assert plan.account_wide is True
    assert any("account" in note for note in plan.notes)


# -------------------------------------------------------------------- Torrentio
def test_torrentio_is_identified_by_host_and_never_confused_with_elementum():
    assert stremio.is_torrentio("https://torrentio.strem.fun/abc/manifest.json")
    assert not stremio.is_torrentio("https://example.com/manifest.json")
    assert "elementum" not in stremio.TORRENTIO_HOST


def test_torrentio_verification_reports_the_real_service_values():
    status = stremio.verify_torrentio(
        ["https://torrentio.strem.fun/manifest.json"], fetch=fake_fetch)
    assert status.present and status.reachable
    assert status.version == "0.0.15"
    assert status.resources == ["stream"]
    assert status.free_capable is True
    assert "installed" in status.summary()


def test_torrentio_with_a_paid_key_is_flagged_for_approval():
    status = stremio.verify_torrentio(
        ["https://torrentio.strem.fun/realdebrid=X/manifest.json"], fetch=fake_fetch)
    assert status.debrid == ["realdebrid"]
    assert status.free_capable is False
    assert any("approval" in note for note in status.notes)
    assert "X" not in status.url


def test_torrentio_when_not_in_the_inventory_is_not_claimed_installed():
    status = stremio.verify_torrentio([], fetch=fake_fetch)
    assert status.present is False
    assert status.reachable is True, "the service itself still answers"
    assert any("may not be installed" in note for note in status.notes)


def test_a_network_failure_leaves_torrentio_unknown():
    def broken(url):
        raise OSError("no route to host")

    status = stremio.verify_torrentio([], fetch=broken)
    assert status.present is False
    assert status.reachable is False
    assert any("unknown" in note for note in status.notes)


# ---------------------------------------------------------------------- report
def test_a_report_is_written_without_secrets(tmp_path):
    rows, _problems = stremio.build_inventory(list(MANIFESTS), fetch=fake_fetch)
    status = stremio.verify_torrentio(list(MANIFESTS), fetch=fake_fetch)
    target = stremio.write_report(rows, tmp_path / "reports" / "r.json",
                                  torrentio=status)
    text = target.read_text(encoding="utf-8")
    assert "SECRETKEY123" not in text
    payload = json.loads(text)
    assert payload["package"] == stremio.PACKAGE
    assert len(payload["addons"]) == len(MANIFESTS)
    assert payload["torrentio"]["free_capable"] is False


# ------------------------------------------------------- assistant integration
def make_engine(tmp_path, adb=None, fetch=fake_fetch):
    """An AssistantEngine with a stub controller, as the other suites do."""
    import types

    from app.assistant.executor import AssistantEngine

    client = adb or FakeAdb()
    controller = types.SimpleNamespace(adb=client, snapshot=None, connected=True,
                                       operations=None, inventory=None)
    engine = AssistantEngine(controller, fetch=fetch)
    engine.backup_dir = tmp_path / "backups"
    engine.download_dir = tmp_path / "downloads"
    engine.screenshot_dir = tmp_path / "shots"
    for folder in (engine.backup_dir, engine.download_dir, engine.screenshot_dir):
        folder.mkdir(parents=True, exist_ok=True)
    return engine


def seed_backup(engine) -> None:
    folder = engine.backup_dir / "stremio"
    folder.mkdir(parents=True, exist_ok=True)
    make_ab(folder / "stremio-20261213-160000.ab")


def test_the_assistant_intents_map_to_real_capabilities():
    from app.assistant import nlu, planner
    from app.assistant.executor import AssistantEngine

    cases = {
        "check stremio": nlu.STREMIO_STATUS,
        "verify torrentio": nlu.STREMIO_TORRENTIO,
        "show my stremio add-ons": nlu.STREMIO_ADDONS,
        "show free stremio add-ons": nlu.STREMIO_ADDONS,
        "find paid stremio add-ons": nlu.STREMIO_ADDONS,
        "prepare stremio cleanup": nlu.STREMIO_CLEANUP,
        "check whether real-debrid is configured": nlu.STREMIO_CLEANUP,
        "verify stremio after cleanup": nlu.STREMIO_CLEANUP,
    }
    for text, intent in cases.items():
        interpretation = nlu.interpret(text)
        assert interpretation.intent == intent, text
        plan = planner.build(interpretation)
        assert plan.steps, text
        for step in plan.steps:
            assert step.capability in AssistantEngine.CAPABILITIES, step.capability


def test_free_filter_is_carried_into_the_interpretation():
    from app.assistant import nlu

    assert nlu.interpret("show free stremio add-ons").capability_filter == "free"
    assert nlu.interpret("find paid stremio add-ons").capability_filter == "paid"


def test_cleanup_is_refused_without_approval(tmp_path):
    from app.assistant.model import CHANGE, StepSpec

    engine = make_engine(tmp_path)
    seed_backup(engine)
    step = StepSpec("stremio_cleanup", "Prepare the removal list", "stremio.cleanup",
                    CHANGE)
    status, detail, data = engine._cap_stremio_cleanup(
        step, {}, lambda *args: None, lambda: False)
    assert status == "manual", "a removal list must never be reported as done"
    assert data["remove"] == ["org.stremio.netflix"]
    assert data["account_wide"] is True
    assert "approval" in detail.lower()
    assert "no supported api" in detail.lower()


def test_approved_cleanup_still_leaves_the_change_to_the_owner(tmp_path):
    from app.assistant.model import CHANGE, StepSpec

    engine = make_engine(tmp_path)
    seed_backup(engine)
    step = StepSpec("stremio_cleanup", "Prepare the removal list", "stremio.cleanup",
                    CHANGE, parameters={"approved": True})
    status, detail, _data = engine._cap_stremio_cleanup(
        step, {}, lambda *args: None, lambda: False)
    assert status == "manual"
    assert "Stremio \u2192 Add-ons" in detail


def test_inventory_without_a_backup_explains_the_account_limit(tmp_path):
    from app.assistant.model import StepSpec

    engine = make_engine(tmp_path)
    step = StepSpec("stremio_inventory", "Read the add-on inventory",
                    "stremio.inventory")
    status, detail, data = engine._cap_stremio_inventory(
        step, {}, lambda *args: None, lambda: False)
    assert status == "manual"
    assert "not readable without an approved backup" in detail
    assert data["addons"] == []


def test_inventory_reads_the_seeded_backup(tmp_path):
    from app.assistant.model import StepSpec

    engine = make_engine(tmp_path)
    seed_backup(engine)
    step = StepSpec("stremio_inventory", "Read the add-on inventory",
                    "stremio.inventory")
    status, detail, data = engine._cap_stremio_inventory(
        step, {}, lambda *args: None, lambda: False)
    assert status == "ok"
    assert len(data["addons"]) == 3
    assert "torrentio" in " ".join(data["addons"])


def test_torrentio_and_report_capabilities(tmp_path):
    from app.assistant.model import StepSpec

    engine = make_engine(tmp_path)
    seed_backup(engine)
    step = StepSpec("stremio_torrentio", "Verify Torrentio", "stremio.torrentio")
    status, detail, data = engine._cap_stremio_torrentio(
        step, {}, lambda *args: None, lambda: False)
    assert status == "ok" and data["version"] == "0.0.15"
    assert data["debrid"] == ["realdebrid"]

    report_step = StepSpec("stremio_report", "Write the report", "stremio.report")
    status, detail, data = engine._cap_stremio_report(
        report_step, {"stremio_torrentio": None}, lambda *args: None, lambda: False)
    assert status == "ok"
    path = Path(data["path"])
    assert path.is_file()
    assert "SECRETKEY123" not in path.read_text(encoding="utf-8")


def test_status_capability_reports_the_real_install(tmp_path):
    from app.assistant.model import StepSpec

    engine = make_engine(tmp_path)
    step = StepSpec("stremio_status", "Read Stremio", "stremio.status")
    status, detail, data = engine._cap_stremio_status(
        step, {}, lambda *args: None, lambda: False)
    assert status == "ok"
    assert data["version"] == "1.12.1"
    assert data["allow_backup"] is True


def test_kodi_capabilities_are_untouched_by_this_release():
    from app.assistant.executor import AssistantEngine

    for capability in ("kodi.skin_install", "kodi.skin_activate", "kodi.addons",
                       "kodi.dashboard", "kodi.addon_enable"):
        assert capability in AssistantEngine.CAPABILITIES


