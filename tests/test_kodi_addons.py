"""Tests for the Kodi add-on/skin engine added in 1.4.0.

These run without a device: the parsers are pure, and the install/activation
flows are exercised against a small fake ADB client whose kodi.log and Addons DB
are real files on disk.
"""

from __future__ import annotations

import shutil
import sqlite3
import time
import zipfile
from pathlib import Path

from app import kodi

SKIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<addon id="skin.arctic.zephyr.mod" name="Arctic Zephyr - Reloaded" version="3.0.3"
       provider-name="jurialmunkey">
  <requires>
    <import addon="xbmc.gui" version="5.16.0"/>
    <import addon="script.module.jurialmunkey" version="1.0.0"/>
    <import addon="script.skinshortcuts" version="1.0.0" optional="true"/>
  </requires>
  <extension point="xbmc.gui.skin" debugging="false"/>
  <extension point="xbmc.addon.metadata">
    <description lang="en_GB">Modified version of Arctic Zephyr.</description>
  </extension>
</addon>
"""

TORRENT_XML = """<addon id="plugin.video.elementum" name="Elementum" version="0.1.70">
  <requires><import addon="script.module.elementum" version="1.0.0"/></requires>
  <extension point="xbmc.python.pluginsource"><provides>video</provides></extension>
</addon>"""

REPO_XML = """<addon id="repository.xbmc.org" name="Kodi Add-on repository"
       version="1.0.0"><extension point="xbmc.addon.repository"/></addon>"""

SUBS_XML = """<addon id="service.subtitles.opensubtitles" name="OpenSubtitles"
       version="1.0.0"><extension point="xbmc.subtitle.module"/></addon>"""

LOADED_LOG = (
    "2026-12-13 10:56:59.020 T:8571    info <general>:   load skin from: "
    "/storage/emulated/0/Android/data/org.xbmc.kodi/files/.kodi/addons/"
    "skin.xenon/ (version: 3.2.2)\n"
    "2026-12-13 10:56:59.932 T:8571    info <general>:   skin loaded...\n"
)

GUISETTINGS_XML = """<?xml version="1.0"?>
<settings version="2">
    <setting id="lookandfeel.skin" default="true">skin.xenon</setting>
    <setting id="lookandfeel.skinzoom" default="true">0</setting>
</settings>
"""


# ------------------------------------------------------------------ manifests
def test_skin_manifest_is_read_with_dependencies():
    manifest = kodi.parse_addon_xml(SKIN_XML)
    assert manifest.addon_id == "skin.arctic.zephyr.mod"
    assert manifest.version == "3.0.3"
    assert manifest.kind == "skin"
    assert manifest.requires_gui == "5.16.0"
    assert manifest.dependencies == [("script.module.jurialmunkey", "1.0.0")]
    assert "Arctic Zephyr" in manifest.description


def test_addon_kinds_are_never_confused():
    assert kodi.parse_addon_xml(TORRENT_XML).kind == "torrent"
    assert kodi.parse_addon_xml(REPO_XML).kind == "repository"
    assert kodi.parse_addon_xml(SUBS_XML).kind == "subtitles"
    assert kodi.classify_addon("plugin.video.youtube", ["xbmc.python.pluginsource"],
                              ["video"]) == "video"
    assert kodi.classify_addon("metadata.themoviedb.org.python", [], []) == "metadata"
    assert kodi.classify_addon("skin.estuary", ["xbmc.gui.skin"], []) == "skin"
    # Elementum exposes both a video plugin and a subtitle module; it is a torrent
    # engine first, which is how it must be presented.
    assert kodi.classify_addon(
        "plugin.video.elementum",
        ["xbmc.python.pluginsource", "xbmc.subtitle.module"], ["video"]) == "torrent"


def test_gui_compatibility_uses_the_installed_branch():
    assert kodi.gui_compatible("5.16.0", "21.3")[0] is True
    assert kodi.gui_compatible("5.18.0", "21.3")[0] is False
    assert kodi.gui_compatible("", "21.3")[0] is True


# ---------------------------------------------------------------------- log
def test_skin_load_is_parsed_from_the_real_log_shape():
    report = kodi.parse_skin_load(LOADED_LOG)
    assert report.skin_id == "skin.xenon"
    assert report.loaded is True
    assert report.failure == ""


def test_a_skin_failure_is_not_reported_as_success():
    report = kodi.parse_skin_load(LOADED_LOG
                                  + "error <general>: Failed to load skin\n")
    assert report.loaded is False
    assert "Failed to load skin" in report.failure


def test_no_skin_line_means_unknown_not_success():
    report = kodi.parse_skin_load("info <general>: Starting Kodi (21.3)\n")
    assert report.skin_id == ""
    assert report.loaded is False


# ------------------------------------------------------------------ settings
def test_the_skin_setting_is_rewritten_in_place():
    updated = kodi.set_skin_in_settings(GUISETTINGS_XML, "skin.arctic.zephyr.mod")
    assert kodi.parse_active_skin(updated) == "skin.arctic.zephyr.mod"
    assert "lookandfeel.skinzoom" in updated, "other settings are preserved"


def test_a_missing_skin_setting_is_added():
    updated = kodi.set_skin_in_settings("<settings version=\"2\">\n</settings>",
                                        "skin.test")
    assert kodi.parse_active_skin(updated) == "skin.test"


def test_a_file_that_is_not_settings_is_left_alone():
    assert kodi.set_skin_in_settings("not xml", "skin.test") == "not xml"


# ---------------------------------------------------------------- DB reading
def _make_db(path: Path, rows) -> Path:
    conn = sqlite3.connect(path)
    conn.execute("drop table if exists installed")
    conn.execute("drop table if exists addons")
    conn.execute("create table installed (id integer primary key, addonID text, "
                 "enabled integer)")
    conn.execute("create table addons (id integer primary key, addonID text, "
                 "version text)")
    for addon_id, enabled, version in rows:
        conn.execute("insert into installed (addonID, enabled) values (?, ?)",
                     (addon_id, enabled))
        conn.execute("insert into addons (addonID, version) values (?, ?)",
                     (addon_id, version))
    conn.commit()
    conn.close()
    return path


def test_enabled_and_version_maps_come_from_kodis_own_database(tmp_path):
    db = _make_db(tmp_path / "Addons33.db",
                  [("skin.xenon", 1, "3.2.2"), ("plugin.video.youtube", 0, "7.4.4")])
    assert kodi.read_enabled_map(db) == {"skin.xenon": True,
                                         "plugin.video.youtube": False}
    assert kodi.read_versions_map(db)["skin.xenon"] == "3.2.2"


def test_newest_version_wins_when_the_database_lists_several(tmp_path):
    db = _make_db(tmp_path / "Addons33.db",
                  [("plugin.video.youtube", 1, "6.8.0"),
                   ("plugin.video.youtube", 1, "7.4.4")])
    assert kodi.read_versions_map(db)["plugin.video.youtube"] == "7.4.4"


# ------------------------------------------------------------- zip handling
def _skin_zip(path: Path, addon_id: str = "skin.arctic.zephyr.mod") -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{addon_id}/addon.xml", SKIN_XML)
        archive.writestr(f"{addon_id}/xml/Home.xml", "<window/>")
        archive.writestr(f"{addon_id}/media/icon.png", "x" * 32)
    return path


def test_a_package_is_unpacked_into_its_own_folder(tmp_path):
    archive = _skin_zip(tmp_path / "skin.zip")
    folder, error = kodi.extract_addon_zip(archive, tmp_path / "stage")
    assert error == ""
    assert folder is not None and (folder / "addon.xml").is_file()
    assert (folder / "xml" / "Home.xml").is_file()


def test_an_unsafe_path_is_refused(tmp_path):
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("../../escape.txt", "x")
        handle.writestr("skin.x/addon.xml", SKIN_XML)
    folder, error = kodi.extract_addon_zip(archive, tmp_path / "stage")
    assert folder is None
    assert "unsafe" in error


def test_the_manifest_inside_a_package_is_read(tmp_path):
    manifest = kodi.inspect_addon_zip(_skin_zip(tmp_path / "skin.zip"))
    assert manifest.addon_id == "skin.arctic.zephyr.mod"
    assert manifest.kind == "skin"
    assert manifest.version == "3.0.3"


# ------------------------------------------------------ install flow (fake adb)
class FakeAdb:
    """Just enough of AdbClient for the install/activation code paths."""

    def __init__(self, device_dir: Path):
        self.device = device_dir
        self.serial = "fake:5555"
        self.calls = []
        self.running = True
        self.addons = ""

    def _path(self, remote: str) -> Path:
        return self.device / remote.replace(
            "/sdcard/Android/data/org.xbmc.kodi/files/", "")

    def shell(self, command: str, timeout: float = 30):
        self.calls.append(command)

        class Result:
            ok = True
            stdout = ""
            stderr = ""
            returncode = 0

            def summary(self, limit=200):
                return self.stdout[:limit]

        result = Result()
        if command.startswith("pidof"):
            result.stdout = "1234\n" if self.running else ""
        elif command.startswith("am force-stop"):
            self.running = False
        elif command.startswith("monkey"):
            self.running = True
            result.stdout = "Events injected: 1\n"
            self._advance_log()
        elif command.startswith("mv -f "):
            parts = command.split()
            if len(parts) >= 4:
                src = self._path(parts[2])
                dst = self._path(parts[3])
                if src.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
        elif command.startswith("head -n 1 "):
            parts = command.split()
            target = self._path(parts[3]) if len(parts) >= 4 else \
                self.device / ".kodi" / "temp" / "kodi.log"
            if target.exists():
                lines = target.read_text(encoding="utf-8").splitlines()
                result.stdout = (lines[0] + "\n") if lines else ""
        elif command.startswith("wc -c"):
            parts = command.split()
            target = self._path(parts[2]) if len(parts) > 2 else \
                self.device / ".kodi" / "temp" / "kodi.log"
            result.stdout = (f"{target.stat().st_size} x\n"
                             if target.exists() else "0 x\n")
        elif command.startswith("tail -c"):
            log = self.device / ".kodi" / "temp" / "kodi.log"
            text = log.read_text(encoding="utf-8") if log.exists() else ""
            offset = 0
            cap = 262144
            for part in command.split():
                if part.startswith("+") and part[1:].isdigit():
                    offset = max(0, int(part[1:]) - 1)
                elif part.isdigit():
                    cap = int(part)
            text = text[offset:]
            result.stdout = text[-cap:] if cap else text
        elif command.startswith("cat"):
            parts = command.split()
            source = self._path(parts[1])
            if ">" in parts:
                target = self._path(parts[parts.index(">") + 1])
                if source.exists():
                    shutil.copyfile(source, target)
                    result.stdout = ""
                else:
                    result.ok = False
                    result.returncode = 1
            elif not source.exists():
                result.ok = False
                result.returncode = 1
            else:
                result.stdout = source.read_text(encoding="utf-8")
        elif command.startswith("ls"):
            result.stdout = self.addons
        return result

    def run(self, args, timeout: float = 30, use_serial: bool = True):
        self.calls.append(" ".join(str(a) for a in args))

        class Result:
            ok = True
            returncode = 0
            stdout = "1 file pushed"
            stderr = ""

            def summary(self, limit=200):
                return self.stdout[:limit]

        if str(args[0]) == "push" and len(args) >= 3:
            source = Path(str(args[1]))
            destination = self._path(str(args[2]))
            if source.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
                shutil.copytree(source, destination / source.name,
                                dirs_exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
        return Result()

    def pull(self, remote: str, local: Path, timeout: float = 60):
        self.calls.append(f"pull {remote}")

        class Result:
            returncode = 0
            stderr = ""
            ok = True

        source = self._path(remote)
        if source.is_dir():
            shutil.copytree(source, local, dirs_exist_ok=True)
        elif source.exists():
            shutil.copyfile(source, local)
        return Result()

    def exec_out_to_file(self, args, target, timeout=120):
        """Emulate a cut-short tar stream so the fallback path is exercised."""
        Path(target).write_bytes(b"\x1f\x8b\x08\x00 truncated")

        class Result:
            returncode = 0
            stderr = ""

        return Result()

    def _advance_log(self) -> None:
        log = self.device / ".kodi" / "temp" / "kodi.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        skin = "skin.arctic.zephyr.mod" if (
            self.device / ".kodi" / "addons" / "skin.arctic.zephyr.mod").exists() \
            else "skin.xenon"
        log.write_text(
            "2026-12-13 12:00:00.000 T:1    info <general>: Starting Kodi (21.3)\n"
            "2026-12-13 12:00:02.000 T:1    info <general>:   load skin from: "
            "/storage/emulated/0/Android/data/org.xbmc.kodi/files/.kodi/addons/"
            f"{skin}/ (version: 3.0.3)\n"
            "2026-12-13 12:00:02.900 T:1    info <general>:   skin loaded...\n",
            encoding="utf-8")


def _device(tmp_path: Path) -> Path:
    root = tmp_path / "device"
    (root / ".kodi" / "addons" / "skin.xenon").mkdir(parents=True)
    (root / ".kodi" / "addons" / "skin.xenon" / "addon.xml").write_text(
        SKIN_XML.replace("skin.arctic.zephyr.mod", "skin.xenon")
        .replace("3.0.3", "3.2.2"), encoding="utf-8")
    (root / ".kodi" / "userdata" / "Database").mkdir(parents=True)
    _make_db(root / ".kodi" / "userdata" / "Database" / "Addons33.db",
             [("skin.xenon", 1, "3.2.2"),
              ("script.module.jurialmunkey", 1, "0.2.35")])
    (root / ".kodi" / "userdata" / "guisettings.xml").write_text(GUISETTINGS_XML,
                                                                encoding="utf-8")
    (root / ".kodi" / "temp").mkdir(parents=True)
    return root


def test_a_snapshot_returns_a_small_database_without_waiting(tmp_path):
    device = _device(tmp_path)
    client = FakeAdb(device)
    started = time.time()
    enabled, _versions, note = kodi.read_db_snapshot(client, tmp_path / "work")
    assert enabled.get("skin.xenon") is True
    assert time.time() - started < 1.5, "a consistent read must not be retried"
    assert "consistent" in note or "stable" in note


def test_a_snapshot_reports_an_empty_database_as_unreadable(tmp_path):
    device = _device(tmp_path)
    (device / ".kodi" / "userdata" / "Database" / "Addons33.db").unlink()
    enabled, _versions, note = kodi.read_db_snapshot(FakeAdb(device),
                                                     tmp_path / "work", attempts=1)
    assert enabled == {}
    assert "empty" in note


def test_a_disabled_addon_can_be_enabled_and_is_read_back(tmp_path):
    device = _device(tmp_path)
    _make_db(device / ".kodi" / "userdata" / "Database" / "Addons33.db",
             [("skin.arctic.zephyr.mod", 0, "3.0.3"),
              ("script.module.jurialmunkey", 1, "0.2.35")])
    client = FakeAdb(device)
    ok, message = kodi.set_addon_enabled(client, "skin.arctic.zephyr.mod", True,
                                         tmp_path / "work")
    assert ok, message
    database = client._path(kodi.ADDONS_DB)
    assert kodi.read_enabled_map(database)["skin.arctic.zephyr.mod"] is True


def test_enabling_an_addon_that_is_not_installed_is_refused(tmp_path):
    device = _device(tmp_path)
    ok, message = kodi.set_addon_enabled(FakeAdb(device), "skin.not.there", True,
                                         tmp_path / "work")
    assert ok is False
    assert "not installed" in message


def test_downloads_refuse_hosts_outside_the_official_mirror(tmp_path):
    ok, message = kodi.http_download("https://example.com/kodi.apk", tmp_path / "x.apk")
    assert ok is False and "unapproved host" in message
    ok, message = kodi.http_download_with_curl("http://mirrors.kodi.tv/x.zip",
                                               tmp_path / "y.zip")
    assert ok is False and "unapproved host" in message


def test_any_addon_package_is_found_not_just_skins():
    """Regression: a skin-only link pattern made every other add-on 'unpublished'."""
    listing = """
    <a href="plugin.video.youtube-7.4.4.zip">y</a>
    <a href="script.globalsearch-9.0.7.zip">g</a>
    <a href="skin.arctic.zephyr.mod-3.0.3.zip">s</a>
    """
    base = "https://mirrors.kodi.tv/addons/omega/plugin.video.youtube/"
    packages = kodi.parse_skin_zips(listing, "plugin.video.youtube", base)
    assert [p.version for p in packages] == ["7.4.4"]
    assert packages[0].url.endswith("plugin.video.youtube-7.4.4.zip")
    scripts = kodi.parse_skin_zips(listing, "script.globalsearch", base)
    assert scripts and scripts[0].version == "9.0.7"


def test_missing_dependencies_are_named():
    manifest = kodi.parse_addon_xml(SKIN_XML)
    assert kodi.missing_dependencies(manifest, {}) == ["script.module.jurialmunkey"]
    assert kodi.missing_dependencies(
        manifest, {"script.module.jurialmunkey": True}) == []


def test_dependencies_are_installed_from_the_official_repository(tmp_path):
    device = _device(tmp_path)
    client = FakeAdb(device)
    archive = tmp_path / "dep.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("script.globalsearch/addon.xml",
                        '<addon id="script.globalsearch" name="Global Search" '
                        'version="9.0.7"><extension point="xbmc.python.script"/>'
                        "</addon>")
    manifest = kodi.AddonManifest(addon_id="skin.test", kind="skin",
                                  dependencies=[("script.globalsearch", "5.0.0")])

    def fake_fetch(url):
        assert "script.globalsearch" in url
        return '<a href="script.globalsearch-9.0.7.zip">z</a>'

    original = kodi.http_download
    kodi.http_download = lambda url, target, timeout=600: (
        shutil.copyfile(archive, target), (True, ""))[1]
    try:
        report = kodi.ensure_dependencies(
            client, manifest, "omega", fetch=fake_fetch,
            download_dir=tmp_path / "dl", workdir=tmp_path / "work",
            kodi_version="21.3", register_timeout=1)
    finally:
        kodi.http_download = original
    assert report.installed and report.installed[0][0] == "script.globalsearch"
    assert (device / ".kodi" / "addons" / "script.globalsearch"
            / "addon.xml").is_file()
    assert report.required == ["script.globalsearch"]


def test_activation_refuses_when_dependencies_are_missing(tmp_path):
    device = _device(tmp_path)
    (device / ".kodi" / "addons" / "skin.arctic.zephyr.mod").mkdir()
    xml = SKIN_XML.replace("script.module.jurialmunkey", "script.embuary.helper")
    (device / ".kodi" / "addons" / "skin.arctic.zephyr.mod" / "addon.xml").write_text(
        xml, encoding="utf-8")
    client = FakeAdb(device)
    outcome = kodi.activate_skin(client, "skin.arctic.zephyr.mod",
                                 backup_dir=tmp_path / "bk")
    assert outcome.ok is False
    assert "dependencies are missing" in outcome.error
    assert "script.embuary.helper" in outcome.error
    # Nothing may be stopped or rewritten when the check fails this early.
    assert not any(call.startswith("am force-stop") for call in client.calls)


def test_a_recovery_point_needs_settings_and_a_database(tmp_path):
    device = _device(tmp_path)
    (device / ".kodi" / "userdata" / "addon_data" / "skin.estuary").mkdir(parents=True)
    (device / ".kodi" / "userdata" / "addon_data" / "skin.estuary"
     / "settings.xml").write_text("<settings/>", encoding="utf-8")
    client = FakeAdb(device)
    point = kodi.backup_recovery_point(client, tmp_path / "backups")
    assert point.ok, point.detail
    assert (Path(point.path) / "userdata" / "guisettings.xml").is_file()
    assert (Path(point.path) / "userdata" / "Database" / "Addons33.db").is_file()
    assert (Path(point.path) / "userdata" / "addon_data" / "skin.estuary"
            / "settings.xml").is_file()
    assert "skin.xenon" in point.detail


def test_a_recovery_point_without_a_usable_database_is_refused(tmp_path):
    device = _device(tmp_path)
    (device / ".kodi" / "userdata" / "Database" / "Addons33.db").unlink()
    point = kodi.backup_recovery_point(FakeAdb(device), tmp_path / "backups")
    assert point.ok is False
    assert "would not restore add-ons" in point.detail


def test_a_truncated_tar_backup_falls_back_instead_of_raising(tmp_path, monkeypatch):
    device = _device(tmp_path)
    client = FakeAdb(device)

    def truncated(args, target, timeout=120):
        Path(target).write_bytes(b"\x1f\x8b\x08\x00 truncated")
        return type("Result", (), {"returncode": 0, "stderr": ""})()

    monkeypatch.setattr(client, "exec_out_to_file", truncated)
    backup = kodi.backup_userdata(client, tmp_path / "backups")
    assert backup.ok is True, backup.detail
    assert "directory copy" in backup.detail


def test_a_skin_package_is_installed_and_kodi_registers_it(tmp_path):
    device = _device(tmp_path)
    client = FakeAdb(device)
    outcome = kodi.install_skin(client, _skin_zip(tmp_path / "skin.zip"),
                                kodi_version="21.3", workdir=tmp_path / "work", register_timeout=1)
    assert outcome.addon_id == "skin.arctic.zephyr.mod"
    assert outcome.ok
    assert (device / ".kodi" / "addons" / "skin.arctic.zephyr.mod"
            / "addon.xml").is_file()
    assert any(call.startswith("am force-stop") for call in client.calls)
    assert any(call.startswith("push") for call in client.calls)


def test_activation_takes_a_settings_backup_before_changing_anything(tmp_path):
    device = _device(tmp_path)
    client = FakeAdb(device)
    outcome = kodi.activate_skin(client, "skin.xenon", backup_dir=tmp_path / "bk")
    assert outcome.backup is not None and outcome.backup.exists()
    assert "lookandfeel.skin" in outcome.backup.read_text(encoding="utf-8")


def test_activation_refuses_an_addon_that_is_not_a_skin(tmp_path):
    device = _device(tmp_path)
    (device / ".kodi" / "addons" / "plugin.video.elementum").mkdir()
    (device / ".kodi" / "addons" / "plugin.video.elementum" / "addon.xml").write_text(
        TORRENT_XML, encoding="utf-8")
    outcome = kodi.activate_skin(FakeAdb(device), "plugin.video.elementum",
                                 backup_dir=tmp_path / "bk")
    assert outcome.ok is False
    assert "not a skin" in outcome.error


def test_an_addon_package_is_installed_without_touching_settings(tmp_path):
    device = _device(tmp_path)
    client = FakeAdb(device)
    archive = tmp_path / "elementum.zip"
    with zipfile.ZipFile(archive, "w") as handle:
        handle.writestr("plugin.video.elementum/addon.xml", TORRENT_XML)
        handle.writestr("plugin.video.elementum/addon.py", "print('hi')")
    outcome = kodi.install_addon_package(client, archive, kodi_version="21.3",
                                         workdir=tmp_path / "work", register_timeout=1)
    assert outcome.ok
    assert outcome.addon_id == "plugin.video.elementum"
    assert (device / ".kodi" / "addons" / "plugin.video.elementum"
            / "addon.py").is_file()
    assert (device / ".kodi" / "userdata" / "guisettings.xml").read_text(
        encoding="utf-8") == GUISETTINGS_XML


def test_expanded_skin_catalog_and_preview():
    assert "skin.arctic.zephyr.mod" in kodi.SKIN_PREFERENCE
    assert "skin.aeon.nox.silvo" in kodi.SKIN_PREFERENCE
    assert "skin.ftv" in kodi.SKIN_PREFERENCE
    assert "skin.copacetic" in kodi.SKIN_PREFERENCE
    assert "skin.amber" in kodi.SKIN_PREFERENCE
    assert len(kodi.SKIN_PREFERENCE) >= 14
    for sid in kodi.SKIN_PREFERENCE:
        assert sid in kodi.SKIN_TITLES
        assert sid in kodi.SKIN_DESCRIPTIONS
    preview = kodi.preview_working_skins("omega")
    assert len(preview) >= 14
    assert all(row["branch"] == "omega" for row in preview)


def test_list_working_skins_online_and_offline(tmp_path):
    device = _device(tmp_path)

    class KodiInstalledAdb(FakeAdb):
        def shell(self, command: str, timeout: float = 30):
            if command.startswith("pm list packages org.xbmc.kodi"):
                return type("R", (), {"ok": True, "stdout": "package:org.xbmc.kodi\n",
                                      "stderr": "", "returncode": 0,
                                      "summary": lambda self, n=200: self.stdout[:n]})()
            if command.startswith("dumpsys package org.xbmc.kodi"):
                return type("R", (), {"ok": True, "stdout": "versionName=21.3\nversionCode=21030000\n",
                                      "stderr": "", "returncode": 0,
                                      "summary": lambda self, n=200: self.stdout[:n]})()
            return super().shell(command, timeout=timeout)

    client = KodiInstalledAdb(device)
    client.addons = "skin.xenon\n"

    def fake_fetch(url):
        if url.endswith("/addons/omega/"):
            return (
                '<a href="skin.arctic.zephyr.mod/">x</a>'
                '<a href="skin.ftv/">x</a>'
                '<a href="skin.amber/">x</a>'
            )
        return ""

    install, branch, rows = kodi.list_working_skins(client, fetch=fake_fetch)
    assert install.installed is True
    assert branch == "omega"
    ids = {r["addon"] for r in rows}
    assert {"skin.arctic.zephyr.mod", "skin.ftv", "skin.amber", "skin.xenon"} <= ids

    def offline_fetch(_url):
        raise OSError("network down")

    _inst2, _br2, offline_rows = kodi.list_working_skins(client, fetch=offline_fetch)
    assert len(offline_rows) >= 14
    assert any("offline" in r["repo_status"].lower() for r in offline_rows)


def test_push_skin_update_queue_end_to_end(tmp_path, monkeypatch):
    device = _device(tmp_path)
    # Real Kodi guisettings.xml is well over 200 bytes (write_guisettings checks >= 200).
    (device / ".kodi" / "userdata" / "guisettings.xml").write_text(
        GUISETTINGS_XML.replace("</settings>", (" " * 260) + "</settings>"),
        encoding="utf-8",
    )
    class AppendingLogAdb(FakeAdb):
        def _advance_log(self) -> None:
            log = self.device / ".kodi" / "temp" / "kodi.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            skin = "skin.arctic.zephyr.mod" if (
                self.device / ".kodi" / "addons" / "skin.arctic.zephyr.mod").exists() \
                else "skin.xenon"
            entry = (
                "2026-12-13 12:00:00.000 T:1    info <general>: Starting Kodi (21.3)\n"
                "2026-12-13 12:00:02.000 T:1    info <general>:   load skin from: "
                "/storage/emulated/0/Android/data/org.xbmc.kodi/files/.kodi/addons/"
                f"{skin}/ (version: 3.0.3)\n"
                "2026-12-13 12:00:02.900 T:1    info <general>:   skin loaded...\n"
            )
            with open(log, "a", encoding="utf-8") as handle:
                handle.write(entry)

    client = AppendingLogAdb(device)
    monkeypatch.setattr(kodi.time, "sleep", lambda _s: None)
    dl_dir = tmp_path / "dl"
    bk_dir = tmp_path / "bk"

    def fake_fetch(url):
        if "skin.arctic.zephyr.mod" in url:
            return '<a href="skin.arctic.zephyr.mod-3.0.3.zip">zip</a>'
        return ""

    def fake_download(url, target: Path):
        with zipfile.ZipFile(target, "w") as zf:
            zf.writestr("skin.arctic.zephyr.mod/addon.xml", SKIN_XML)
            zf.writestr("skin.arctic.zephyr.mod/1080i/Home.xml", "<window/>")
        return True, ""

    notes = []
    report = kodi.push_skin_update_queue(
        client,
        ["skin.arctic.zephyr.mod"],
        activate_skin_id="skin.arctic.zephyr.mod",
        kodi_version="21.3",
        branch="omega",
        download_dir=dl_dir,
        backup_dir=bk_dir,
        fetch=fake_fetch,
        download=fake_download,
        progress=notes.append,
        register_timeout=1,
    )
    assert report.ok is True, report.summary() + " | " + " | ".join(report.log_lines)
    assert report.installed == [("skin.arctic.zephyr.mod", "3.0.3")]
    assert report.backup_path is not None and report.backup_path.exists()
    assert report.activated_skin == "skin.arctic.zephyr.mod"
    assert report.activation_verified is True
    assert any("Activated and verified" in n for n in notes)


def test_parse_xbmc_env_properties_and_resolve_paths():
    from app.adbutil import AdbResult

    def _fr(stdout="", stderr="", returncode=0):
        return AdbResult(["adb"], returncode, stdout, stderr)

    assert kodi.parse_xbmc_env_properties(
        "# comment\nxbmc.data=/storage/emulated/0/KodiData/\n"
    ) == "/storage/emulated/0/KodiData"
    assert kodi.parse_xbmc_env_properties("other.key=foo") == ""
    assert kodi.parse_xbmc_env_properties("xbmc.data=relative/path") == ""

    class PathFakeAdb:
        def __init__(self, env_text="", ls_out="", ls_err="", ls_ok=True):
            self.env_text = env_text
            self.ls_out = ls_out
            self.ls_err = ls_err
            self.ls_ok = ls_ok

        def shell(self, cmd, timeout=15):
            if "xbmc_env.properties" in cmd:
                return _fr(stdout=self.env_text, returncode=0)
            if f"ls -d {kodi.KODI_FILES}" in cmd:
                return _fr(stdout=self.ls_out, stderr=self.ls_err,
                           returncode=0 if self.ls_ok else 1)
            return _fr(stdout="", returncode=0)

    # Fire OS 7 default
    kp_default = kodi.resolve_kodi_paths(PathFakeAdb(ls_out=kodi.KODI_FILES + "\n"))
    assert kp_default.files_dir == kodi.KODI_FILES
    assert kp_default.relocated is False
    assert kp_default.permission_denied is False

    # Fire OS 8 Scoped Storage blocked
    kp_blocked = kodi.resolve_kodi_paths(
        PathFakeAdb(ls_err=f"ls: {kodi.KODI_FILES}: Permission denied\n", ls_ok=False)
    )
    assert kp_blocked.permission_denied is True
    assert kp_blocked.relocated is False

    # Fire OS 8 relocated via xbmc_env.properties
    kp_reloc = kodi.resolve_kodi_paths(
        PathFakeAdb(env_text="xbmc.data=/storage/emulated/0/KodiData\n")
    )
    assert kp_reloc.relocated is True
    assert kp_reloc.permission_denied is False
    assert kp_reloc.addons == "/storage/emulated/0/KodiData/.kodi/addons"
    assert kp_reloc.guisettings == "/storage/emulated/0/KodiData/.kodi/userdata/guisettings.xml"


def test_setup_scoped_storage_redirect_and_guisettings_backup(tmp_path, monkeypatch):
    from app.adbutil import AdbResult

    def _fr(stdout="", stderr="", returncode=0):
        return AdbResult(["adb"], returncode, stdout, stderr)

    monkeypatch.setattr(kodi.time, "sleep", lambda _s: None)
    monkeypatch.setattr(kodi, "stop_kodi", lambda _c: (True, "stopped"))
    monkeypatch.setattr(kodi, "start_kodi", lambda _c: (True, "started"))

    class Fos8Adb:
        def __init__(self):
            self.env_content = ""
            self.appops = []
            self.cmds = []
            self.pulled = []

        def shell(self, cmd, timeout=15):
            self.cmds.append(cmd)
            if "appops set" in cmd:
                self.appops.append(cmd)
                return _fr(stdout="", returncode=0)
            if cmd.startswith(f"cat {kodi.XBMC_ENV_FILE}"):
                return _fr(stdout=self.env_content, returncode=0)
            if cmd.startswith(f"ls -d {kodi.KODI_FILES}"):
                return _fr(stderr="Permission denied", returncode=1)
            if "guisettings.xml" in cmd and cmd.startswith("ls -s"):
                return _fr(stdout="33172 guisettings.xml\n", returncode=0)
            if cmd.startswith(f"ls -d {kodi.RELOCATED_KODI_FILES}/.kodi/addons"):
                return _fr(stdout=f"{kodi.RELOCATED_KODI_FILES}/.kodi/addons\n", returncode=0)
            return _fr(stdout="", returncode=0)

        def run(self, args, timeout=30):
            if args and args[0] == "push" and args[2] == kodi.XBMC_ENV_FILE:
                self.env_content = Path(args[1]).read_text(encoding="utf-8")
                return _fr(stdout="1 file pushed", returncode=0)
            return _fr(stdout="", returncode=0)

        def pull(self, remote, local, timeout=120):
            self.pulled.append(remote)
            Path(local).write_text("<settings version=\"2\"></settings>", encoding="utf-8")
            return _fr(stdout="1 file pulled", returncode=0)

    client = Fos8Adb()
    ok, msg = kodi.setup_scoped_storage_redirect(client, wait_seconds=2.0)
    assert ok is True, msg
    assert any("MANAGE_EXTERNAL_STORAGE allow" in c for c in client.appops)
    assert f"xbmc.data={kodi.RELOCATED_KODI_FILES}" in client.env_content

    kp = kodi.resolve_kodi_paths(client)
    assert kp.relocated is True and kp.permission_denied is False

    bp, bmsg = kodi.guisettings_backup(client, tmp_path)
    assert bp is not None and bp.exists(), bmsg
    assert client.pulled == [f"{kodi.RELOCATED_KODI_FILES}/.kodi/userdata/guisettings.xml"]


def test_set_skin_in_settings_strips_default_true():
    updated = kodi.set_skin_in_settings(GUISETTINGS_XML, "skin.ftv")
    assert '<setting id="lookandfeel.skin">skin.ftv</setting>' in updated
    assert 'id="lookandfeel.skin" default="true"' not in updated
    assert kodi.parse_active_skin(updated) == "skin.ftv"
    assert "lookandfeel.skinzoom" in updated


def test_activate_skin_handles_log_rotation_with_same_or_larger_size(tmp_path, monkeypatch):
    device = _device(tmp_path)
    skin_dir = device / ".kodi" / "addons" / "skin.arctic.zephyr.mod"
    skin_dir.mkdir(parents=True, exist_ok=True)
    (skin_dir / "addon.xml").write_text(SKIN_XML, encoding="utf-8")
    _make_db(
        device / ".kodi" / "userdata" / "Database" / "Addons33.db",
        [
            ("skin.xenon", 1, "3.2.2"),
            ("skin.arctic.zephyr.mod", 1, "3.0.3"),
            ("script.module.jurialmunkey", 1, "0.2.35"),
        ],
    )
    gs = device / ".kodi" / "userdata" / "guisettings.xml"
    gs.write_text(
        GUISETTINGS_XML.replace("</settings>", (" " * 260) + "</settings>"),
        encoding="utf-8",
    )
    log = device / ".kodi" / "temp" / "kodi.log"
    old_content = (
        "2026-12-22 06:38:00.000 T:1    info <general>: Starting Kodi (21.3)\n"
        + (" " * 120) + "\n"
        "2026-12-22 06:38:02.000 T:1    info <general>:   load skin from: "
        "/storage/emulated/0/KodiData/.kodi/addons/skin.xenon/ (version: 3.2.2)\n"
        "2026-12-22 06:38:02.900 T:1    info <general>:   skin loaded...\n"
    )
    log.write_text(old_content, encoding="utf-8")

    # Test both when `mv -f` is a no-op (exercises head -n 1 fallback) and same/larger size.
    class RotatingLogAdb(FakeAdb):
        def shell(self, command: str, timeout: float = 30):
            if command.startswith("mv -f "):
                return type("R", (), {
                    "ok": True, "stdout": "", "stderr": "", "returncode": 0,
                    "summary": lambda self, n=200: "",
                })()
            if command.startswith("head -n 1 "):
                text = log.read_text(encoding="utf-8") if log.exists() else ""
                first = text.splitlines()[0] + "\n" if text.splitlines() else ""
                return type("R", (), {
                    "ok": True, "stdout": first, "stderr": "", "returncode": 0,
                    "summary": lambda self, n=200: self.stdout[:n],
                })()
            return super().shell(command, timeout=timeout)

        def _advance_log(self) -> None:
            new_content = (
                "2026-12-22 06:45:00.000 T:9    info <general>: Starting Kodi (21.3)\n"
                + (" " * 240) + "\n"
                "2026-12-22 06:45:02.000 T:9    info <general>:   load skin from: "
                "/storage/emulated/0/KodiData/.kodi/addons/skin.arctic.zephyr.mod/ "
                "(version: 3.0.3)\n"
                "2026-12-22 06:45:02.900 T:9    info <general>:   skin loaded...\n"
            )
            assert len(new_content.encode("utf-8")) > len(old_content.encode("utf-8"))
            log.write_text(new_content, encoding="utf-8")

    monkeypatch.setattr(kodi.time, "sleep", lambda _s: None)
    client = RotatingLogAdb(device)
    outcome = kodi.activate_skin(client, "skin.arctic.zephyr.mod",
                                 backup_dir=tmp_path / "bk", wait_seconds=30)
    assert outcome.ok is True, outcome.detail
    assert outcome.verified is True, outcome.detail
    live_gs = gs.read_text(encoding="utf-8")
    assert '<setting id="lookandfeel.skin">skin.arctic.zephyr.mod</setting>' in live_gs
    assert 'default="true"' not in live_gs.split("lookandfeel.skinzoom")[0]


def test_activate_skin_enables_disabled_skin_and_dependencies(tmp_path, monkeypatch):
    device = _device(tmp_path)
    skin_dir = device / ".kodi" / "addons" / "skin.arctic.zephyr.mod"
    skin_dir.mkdir(parents=True, exist_ok=True)
    (skin_dir / "addon.xml").write_text(SKIN_XML, encoding="utf-8")
    dep_dir = device / ".kodi" / "addons" / "script.module.jurialmunkey"
    dep_dir.mkdir(parents=True, exist_ok=True)
    (dep_dir / "addon.xml").write_text(
        '<addon id="script.module.jurialmunkey" name="JM" version="0.2.35">'
        '<requires><import addon="xbmc.python" version="3.0.0"/></requires>'
        '<extension point="xbmc.python.module"/></addon>',
        encoding="utf-8",
    )
    db_path = device / ".kodi" / "userdata" / "Database" / "Addons33.db"
    conn = sqlite3.connect(db_path)
    conn.execute("drop table if exists installed")
    conn.execute(
        "create table installed (id integer primary key, addonID text unique, "
        "enabled integer, disabledReason integer not null default 0)"
    )
    conn.executemany(
        "insert into installed (addonID, enabled, disabledReason) values (?, ?, ?)",
        [
            ("skin.xenon", 1, 0),
            ("skin.arctic.zephyr.mod", 0, 1),
            ("script.module.jurialmunkey", 0, 1),
        ],
    )
    conn.commit()
    conn.close()
    (device / ".kodi" / "userdata" / "guisettings.xml").write_text(
        GUISETTINGS_XML.replace("</settings>", (" " * 260) + "</settings>"),
        encoding="utf-8",
    )
    monkeypatch.setattr(kodi.time, "sleep", lambda _s: None)
    client = FakeAdb(device)
    outcome = kodi.activate_skin(client, "skin.arctic.zephyr.mod",
                                 backup_dir=tmp_path / "bk", wait_seconds=30)
    assert outcome.ok is True, outcome.detail
    conn = sqlite3.connect(db_path)
    try:
        rows = {
            r[0]: (r[1], r[2])
            for r in conn.execute(
                "select addonID, enabled, disabledReason from installed"
            ).fetchall()
        }
    finally:
        conn.close()
    assert rows["skin.arctic.zephyr.mod"] == (1, 0)
    assert rows["script.module.jurialmunkey"] == (1, 0)


def test_ensure_dependencies_installs_transitive_and_skips_builtins(tmp_path, monkeypatch):
    device = _device(tmp_path)
    client = FakeAdb(device)
    dep1_zip = tmp_path / "dep1.zip"
    with zipfile.ZipFile(dep1_zip, "w") as zf:
        zf.writestr(
            "script.skinshortcuts/addon.xml",
            '<addon id="script.skinshortcuts" name="Skin Shortcuts" version="2.0.3">'
            '<requires>'
            '<import addon="xbmc.python" version="3.0.0"/>'
            '<import addon="script.module.simpleeval" version="0.9.10"/>'
            '</requires>'
            '<extension point="xbmc.python.script"/></addon>',
        )
    dep2_zip = tmp_path / "dep2.zip"
    with zipfile.ZipFile(dep2_zip, "w") as zf:
        zf.writestr(
            "script.module.simpleeval/addon.xml",
            '<addon id="script.module.simpleeval" name="simpleeval" version="0.9.13">'
            '<requires><import addon="xbmc.python" version="3.0.0"/></requires>'
            '<extension point="xbmc.python.module"/></addon>',
        )
    manifest = kodi.AddonManifest(
        addon_id="skin.test",
        kind="skin",
        dependencies=[("xbmc.python", "3.0.0"), ("script.skinshortcuts", "2.0.0")],
    )

    def fake_fetch(url):
        if "script.skinshortcuts" in url:
            return '<a href="script.skinshortcuts-2.0.3.zip">z</a>'
        if "script.module.simpleeval" in url:
            return '<a href="script.module.simpleeval-0.9.13.zip">z</a>'
        raise AssertionError(f"Unexpected fetch (builtin?): {url}")

    def fake_download(url, target):
        src = dep1_zip if "skinshortcuts" in url else dep2_zip
        shutil.copyfile(src, target)
        return True, ""

    monkeypatch.setattr(kodi, "http_download", fake_download)
    monkeypatch.setattr(kodi.time, "sleep", lambda _s: None)
    report = kodi.ensure_dependencies(
        client, manifest, "omega",
        fetch=fake_fetch,
        download_dir=tmp_path / "dl",
        workdir=tmp_path / "work",
        kodi_version="21.3",
        register_timeout=1,
    )
    installed_ids = [aid for aid, _v in report.installed]
    assert "script.skinshortcuts" in installed_ids
    assert "script.module.simpleeval" in installed_ids
    assert "xbmc.python" not in report.required
    assert (device / ".kodi" / "addons" / "script.skinshortcuts" / "addon.xml").is_file()
    assert (device / ".kodi" / "addons" / "script.module.simpleeval" / "addon.xml").is_file()
    # Batch install stops Kodi once instead of once per dependency.
    stop_calls = [c for c in client.calls if c.startswith("am force-stop")]
    assert len(stop_calls) == 1

