"""Tests for the SIDELOAD catalog: resolution, validation and capability gating.

No network and no device: the official page is a fixture and the installer is
exercised through the assistant's simulated device in test_assistant.py.
"""

from __future__ import annotations

import json
import zipfile

from app import streaming

STREMIO_PAGE = """
<a href="/androidtv/v1.10.4/arm/stremio-tv-1.10.4-arm.apk">ARM</a>
<a href="/androidtv/v1.10.4/arm64/stremio-tv-1.10.4-arm64.apk">ARM64</a>
<a href="/androidtv/v1.10.4/x86/stremio-tv-1.10.4-x86.apk">x86</a>
<a href="/androidtv/v1.10.0-rc.18/arm/stremio-tv-1.10.0-rc.18-arm.apk">rc</a>
"""


def test_catalog_has_nineteen_featured_applications():
    entries = streaming.default_entries()
    assert [e.key for e in entries] == [
        "stremio", "kodi", "tubi", "pluto", "plex",
        "vlc", "smarttube", "jellyfin", "tivimate", "mxplayer", "nova",
        "bapl", "ipvanish", "unlinked", "apktime", "flixvision",
        "fluidplayer", "movieboxtv", "cineplus"]
    assert streaming.CATALOG_VERSION == 4
    for entry in entries:
        assert entry.package and entry.source_url and entry.checked
        assert entry.description
        assert entry.checked.startswith("20"), "every entry carries a verified date"


def test_new_entries_declare_real_capabilities():
    entries = {e.key: e for e in streaming.default_entries()}
    assert entries["vlc"].supports_local_media is True
    assert entries["vlc"].supports_addons is False
    assert entries["smarttube"].resolution == "html_asset"
    assert entries["smarttube"].package == "com.liskovsoft.smarttubetv.beta"
    assert "com.liskovsoft.smarttubetv" in entries["smarttube"].package_aliases
    assert entries["tivimate"].resolution == "appstore"
    assert entries["mxplayer"].supports_downloads is True
    assert entries["jellyfin"].account == "required"
    assert entries["nova"].resolution == "html_asset"
    assert entries["nova"].package == "org.courville.nova"
    assert entries["nova"].supports_local_media is True
    assert entries["nova"].supports_subtitles is True
    assert entries["nova"].supports_addons is False
    assert entries["nova"].supports_skins is False
    torrent_capable = [e.key for e in streaming.entries_with(
        streaming.default_entries(), "supports_torrent")]
    assert torrent_capable == ["stremio"]


def test_components_only_exist_where_supported():
    entries = {e.key: e for e in streaming.default_entries()}
    for key in ("tubi", "pluto", "plex"):
        assert streaming.components_for(entries[key]) == []
        assert streaming.components_by_category(entries[key]) == []
    stremio_groups = streaming.components_by_category(entries["stremio"])
    assert [name for name, _ in stremio_groups] == ["Streaming sources", "Subtitles",
                                                    "Metadata", "Playback settings",
                                                    "Configuration"]
    assert all(row["source"] for _name, rows in stremio_groups for row in rows)
    for key in ("vlc", "smarttube", "jellyfin", "tivimate", "mxplayer", "nova"):
        groups = streaming.components_by_category(entries[key])
        assert groups, f"{key} should expose its real options"
        for _name, rows in groups:
            for row in rows:
                for field in ("name", "category", "status", "source", "verified"):
                    assert row.get(field), f"{key} row is missing {field}"
                assert row.get("action") in ("none", "settings", "manual", "install")


def test_catalog_round_trips_through_json(tmp_path):
    path = tmp_path / "catalog.json"
    entries = streaming.default_entries()
    streaming.save_catalog(entries, path)
    loaded, source = streaming.load_catalog(path)
    assert str(path) == source
    assert [e.key for e in loaded] == [e.key for e in entries]
    assert loaded[0].supports_addons is True
    assert loaded[2].supports_addons is False
    assert loaded[5].supports_local_media is True, "capabilities survive the file"
    assert len(loaded[6].package_aliases) == 2


def test_unreadable_catalog_falls_back_to_defaults(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text("this is not json", encoding="utf-8")
    loaded, source = streaming.load_catalog(path)
    assert len(loaded) == 19
    assert "unreadable" in source


def test_a_saved_version_2_catalog_gains_the_new_entries(tmp_path):
    """A catalog written by 1.6.0 (v2, ten entries) is upgraded in place to v4.

    Existing entries keep local edits; NOVA plus the 8 Firestick 0X6G entries are
    appended once and the file is rewritten at the current version.
    """
    path = tmp_path / "catalog.json"
    legacy_keys = {"stremio", "kodi", "tubi", "pluto", "plex",
                   "vlc", "smarttube", "jellyfin", "tivimate", "mxplayer"}
    older = [e.to_dict() for e in streaming.default_entries() if e.key in legacy_keys]
    older[0]["tagline"] = "edited locally by the owner"
    path.write_text(json.dumps({"catalog_version": 2, "entries": older}),
                    encoding="utf-8")

    loaded, source = streaming.load_catalog(path)
    assert len(loaded) == 19
    assert loaded[0].tagline == "edited locally by the owner"
    assert loaded[10].key == "nova"
    assert loaded[-1].key == "cineplus"
    assert "upgraded to catalog v4" in source and "9 new entries" in source

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["catalog_version"] == 4
    assert [item["key"] for item in saved["entries"]][-1] == "cineplus"

    again, source_again = streaming.load_catalog(path)
    assert len(again) == 19
    assert source_again == str(path), "the upgrade must not run twice"


def test_capabilities_are_truthful():
    entries = {e.key: e for e in streaming.default_entries()}
    assert streaming.addon_capability(entries["stremio"]).supported is True
    assert streaming.skin_capability(entries["stremio"]).supported is False
    assert "no custom-skin" in streaming.skin_capability(entries["stremio"]).message

    assert streaming.skin_capability(entries["kodi"]).supported is True
    assert streaming.addon_capability(entries["kodi"]).supported is True

    for key in ("tubi", "pluto", "plex"):
        capability = streaming.addon_capability(entries[key])
        assert capability.supported is False
        assert capability.message == "Application does not support external add-ons."
        assert capability.actions == []


def test_arch_selection_prefers_the_32_bit_build():
    links = streaming.parse_apk_links(STREMIO_PAGE, "https://www.stremio.com/downloads")
    assert len(links) == 4
    chosen = streaming.pick_apk(links, ["armeabi-v7a", "armeabi"])
    assert chosen is not None
    url, filename, version = chosen
    assert filename.endswith("-arm.apk")
    assert version == "1.10.4"
    assert url.startswith("https://www.stremio.com/androidtv/")

    arm64 = streaming.pick_apk(links, ["arm64-v8a"])
    assert arm64 is not None and arm64[1].endswith("-arm64.apk")


def test_release_candidate_is_not_chosen_over_stable():
    links = [("/r", "app-1.11.0-rc.1-arm.apk", "1.11.0"),
             ("/s", "app-1.10.4-arm.apk", "1.10.4")]
    chosen = streaming.pick_apk(links, ["armeabi-v7a"])
    assert chosen is not None and chosen[1] == "app-1.10.4-arm.apk"


def test_resolve_reports_honestly_when_no_link_exists():
    entry = streaming.AppEntry(key="x", name="X", package="com.x", tagline="",
                               description="", resolution="html_asset",
                               source_url="https://example.test/page")
    resolution = streaming.resolve_latest(entry, ["armeabi-v7a"],
                                          fetch=lambda url: "<html>no apk here</html>")
    assert resolution.ok is False
    assert "INSTALL FROM FILE" in resolution.reason


def test_appstore_apps_are_not_pretended_to_have_an_apk():
    entry = next(e for e in streaming.default_entries() if e.key == "tubi")
    resolution = streaming.resolve_latest(entry, ["armeabi-v7a"])
    assert resolution.ok is False
    assert "Appstore" in resolution.reason


def test_status_colours_match_the_documented_contract():
    entry = streaming.default_entries()[0]
    colour, _ = streaming.status_for(entry, "1.10.4")
    assert colour in (streaming.GREEN, streaming.YELLOW)
    colour, text = streaming.status_for(entry, None)
    assert colour == streaming.BLUE
    colour, text = streaming.status_for(entry, "1.0", "2.0", update_needed=True)
    assert colour == streaming.YELLOW and "2.0" in text
    colour, text = streaming.status_for(entry, None, failed=True)
    assert colour == streaming.RED


def test_store_deep_link_shape():
    assert streaming.store_link("tv.pluto.android") == \
        "amzn://apps/android?p=tv.pluto.android"


def test_validation_rejects_a_wrong_package(tmp_path):
    import importlib.util
    from pathlib import Path as _Path

    spec = importlib.util.spec_from_file_location(
        "_apk_fixture", _Path(__file__).with_name("test_apk.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)          # provides build_manifest()

    apk = tmp_path / "fixture.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", module.build_manifest())
        archive.writestr("META-INF/CERT.RSA", "x")

    ok, problems, info = streaming.validate_download(
        apk, "com.stremio.one", 28, ["armeabi-v7a"])
    assert info.package == "com.example.demo"
    assert not ok
    assert any("com.example.demo" in problem for problem in problems)


def test_storage_gate():
    assert streaming.storage_problem(None, 10) == ""
    assert streaming.storage_problem(10 * 1024 * 1024, 80 * 1024 * 1024) != ""
    assert streaming.storage_problem(4 * 1024 ** 3, 80 * 1024 * 1024) == ""


# --------------------------------------------------------------- new in 1.3.0
def _fixture_apk(tmp_path, package_label="fixture"):
    import importlib.util
    from pathlib import Path as _Path

    spec = importlib.util.spec_from_file_location(
        "_apk_fixture2", _Path(__file__).with_name("test_apk.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    apk = tmp_path / f"{package_label}.apk"
    with zipfile.ZipFile(apk, "w") as archive:
        archive.writestr("AndroidManifest.xml", module.build_manifest())
        archive.writestr("META-INF/CERT.RSA", "x")
    return apk


def test_an_alias_package_id_is_accepted(tmp_path):
    apk = _fixture_apk(tmp_path)
    ok, problems, info = streaming.validate_download(
        apk, "com.other.app", 28, ["armeabi-v7a"],
        aliases=["com.example.demo"])
    assert ok, problems
    ok, problems, info = streaming.validate_download(
        apk, "com.other.app", 28, ["armeabi-v7a"])
    assert not ok and any("com.example.demo" in p for p in problems)


def test_installed_for_matches_an_alias():
    entry = next(e for e in streaming.default_entries() if e.key == "smarttube")
    package, version = streaming.installed_for(
        entry, {"com.liskovsoft.smarttubetv": "32.80"})
    assert package == "com.liskovsoft.smarttubetv"
    assert version == "32.80"
    assert streaming.installed_for(entry, {}) == (entry.package, "")


def test_vlc_and_github_assets_are_picked_for_32_bit_arm():
    vlc_page = """
    <a href="VLC-Android-3.7.1-arm64-v8a.apk">arm64</a>
    <a href="VLC-Android-3.7.1-armeabi-v7a.apk">arm</a>
    <a href="VLC-Android-3.7.1-x86_64.apk">x86_64</a>
    """
    links = streaming.parse_apk_links(vlc_page, "https://get.videolan.org/vlc-android/last/")
    chosen = streaming.pick_apk(links, ["armeabi-v7a", "armeabi"])
    assert chosen is not None
    assert chosen[1].endswith("armeabi-v7a.apk")
    assert chosen[2] == "3.7.1"

    github_page = """
    <a href="/yuliskov/SmartTube/releases/download/32.97/SmartTube_beta_32.97_armeabi-v7a.apk">b</a>
    <a href="/yuliskov/SmartTube/releases/download/32.80/SmartTube_stable_32.80_armeabi-v7a.apk">s</a>
    <a href="/yuliskov/SmartTube/releases/download/32.80/SmartTube_stable_32.80_arm64-v8a.apk">s64</a>
    """
    links = streaming.parse_apk_links(github_page, "https://github.com/yuliskov/SmartTube/releases")
    chosen = streaming.pick_apk(links, ["armeabi-v7a"])
    assert chosen is not None
    assert "stable" in chosen[1] and chosen[1].endswith("armeabi-v7a.apk")
    assert chosen[2] == "32.80"


def test_catalog_state_round_trips_and_ages(tmp_path):
    path = tmp_path / "catalog-state.json"
    state = streaming.CatalogState(
        refreshed="2026-12-13T10:00:00",
        results={"vlc": {"ok": True, "version": "3.7.1", "kind": "official page"}})
    streaming.save_state(state, path)
    loaded = streaming.load_state(path)
    assert loaded.refreshed == "2026-12-13T10:00:00"
    assert loaded.for_entry(streaming.default_entries()[5])["version"] == "3.7.1"
    import datetime as _dt
    later = _dt.datetime(2026, 12, 13, 13, 0, 0)
    assert loaded.age_hours(later) == 3.0
    assert streaming.state_is_stale(loaded, 1.0, later)
    assert not streaming.state_is_stale(loaded, 6.0, later)
    assert streaming.load_state(tmp_path / "absent.json").refreshed == ""


def test_state_path_lives_in_the_private_app_folder():
    """Regression: the packaged app must not depend on a Path helper that exists
    only in a developer's head.  The suite redirects ``state_path`` to a temp
    folder, so this checks the constant the real application uses."""
    from app import paths

    assert streaming.DEFAULT_STATE_FILE.name == "catalog-state.json"
    assert streaming.DEFAULT_STATE_FILE.parent == paths.ROOT
    assert paths.ROOT.name == paths.APP_ID
    assert streaming.state_path().parent.exists()


def test_setup_plan_is_light_and_truthful():
    entries = {e.key: e for e in streaming.default_entries()}
    fresh = streaming.plan_setup(entries["vlc"])
    assert fresh.blockers() and fresh.installs(), "an uninstalled app is a blocker"
    assert any("Install the application" in step.title for step in fresh.steps)

    current = streaming.plan_setup(entries["vlc"], installed="3.7.1", latest="3.7.1")
    installs = current.installs()
    assert not installs, "a current app needs no package change"
    assert any(step.kind == "settings" for step in current.steps)

    update = streaming.plan_setup(entries["stremio"], installed="1.6.0", latest="1.10.4")
    assert [step.title for step in update.installs()] == ["Update the application"]
    assert any("torrent" in warning.lower() for warning in update.warnings)

    stremio = streaming.plan_setup(entries["stremio"])
    assert any("Account" in step.title for step in stremio.steps), "guidance, not install"

    kodi = streaming.plan_setup(entries["kodi"], installed="21.0", latest="21.0")
    assert any("skin counts as installed" in warning for warning in kodi.warnings)
    assert len(kodi.steps) <= 12


def test_store_only_entries_plan_manual_steps_only():
    entries = {e.key: e for e in streaming.default_entries()}
    plan = streaming.plan_setup(entries["tivimate"], installed="5.1.0", latest="")
    assert not [step for step in plan.steps if step.kind == "install"]
    assert any("IPTV playlist" in step.title for step in plan.steps)
    assert any(step.blocking for step in plan.steps)


def test_github_release_direct_apk_and_fallback_resolution():
    entries = {e.key: e for e in streaming.default_entries()}

    # Background Apps and Process List: tag is numeric "65", asset is app-release.apk
    bapl_json = json.dumps({
        "tag_name": "65",
        "assets": [{"name": "app-release.apk",
                    "browser_download_url": "https://github.com/visnkmr/backgroundappslist/releases/download/65/app-release.apk"}],
    })
    res = streaming.resolve_latest(
        entries["bapl"], ["armeabi-v7a"], fetch=lambda _u: bapl_json
    )
    assert res.ok and res.version == "65" and res.filename == "app-release.apk"

    # html_asset falls back to GitHub API when HTML page has no direct APK links
    nova_json = json.dumps({
        "tag_name": "v6.6.16",
        "assets": [
            {"name": "nova-6.6.16-arm64-v8a-release.apk",
             "browser_download_url": "https://github.com/nova-video-player/aos-AVP/releases/download/v6.6.16/nova-6.6.16-arm64-v8a-release.apk"},
            {"name": "nova-6.6.16-armeabi-v7a-release.apk",
             "browser_download_url": "https://github.com/nova-video-player/aos-AVP/releases/download/v6.6.16/nova-6.6.16-armeabi-v7a-release.apk"},
        ],
    })
    calls = []

    def fake_fetch(url):
        calls.append(url)
        if "api.github.com" in url:
            return nova_json
        return "<html>no apk links here</html>"

    nova_res = streaming.resolve_latest(
        entries["nova"], ["armeabi-v7a"], fetch=fake_fetch
    )
    assert nova_res.ok and "armeabi-v7a" in nova_res.filename and nova_res.version == "6.6.16"
    assert any("api.github.com" in u for u in calls)

    # direct_apk (IPVanish VPN)
    ip_res = streaming.resolve_latest(
        entries["ipvanish"], ["armeabi-v7a"],
        head_fn=lambda _u: (200, {"content-length": "57276316", "last-modified": "Thu, 29 Oct 2026"}),
    )
    assert ip_res.ok and ip_res.filename == "IPVanishTV.apk"
    assert "57.3 MB" in ip_res.note


def test_check_sideloaded_updates_states():
    from types import SimpleNamespace

    pkgs = [
        SimpleNamespace(name="io.github.visnkmr.bapl", display_label="Background Apps and Process List",
                        version_name="1.3G23i", version_code=49),
        SimpleNamespace(name="org.xbmc.kodi", display_label="Kodi",
                        version_name="21.3", version_code=2103000),
        SimpleNamespace(name="com.ipvanish.vpn", display_label="IPVanish VPN",
                        version_name="4.1.20.0", version_code=158403),
        SimpleNamespace(name="flix.com.vision", display_label="FLIX VISION",
                        version_name="4.4.0r", version_code=95),
    ]

    def fake_fetch(url):
        if "backgroundappslist" in url:
            return json.dumps({
                "tag_name": "65",
                "assets": [{"name": "app-release.apk",
                            "browser_download_url": "https://github.com/visnkmr/backgroundappslist/releases/download/65/app-release.apk"}],
            })
        if "mirrors.kodi.tv/releases/android/arm/" in url:
            return '<a href="kodi-21.3-Omega-armeabi-v7a.apk">k</a>'
        return ""

    results = streaming.check_sideloaded_updates(
        pkgs, ["armeabi-v7a"],
        fetch=fake_fetch,
        head_fn=lambda _u: (200, {"content-length": "57276316"}),
    )
    assert results["io.github.visnkmr.bapl"].state == "update_available"
    assert "49" in results["io.github.visnkmr.bapl"].status_text
    assert "65" in results["io.github.visnkmr.bapl"].status_text
    assert results["org.xbmc.kodi"].state == "up_to_date"
    assert results["com.ipvanish.vpn"].state == "direct_available"
    assert results["flix.com.vision"].state == "manual"
