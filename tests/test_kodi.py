"""Tests for the Kodi domain module: mirror parsing, version logic, skins."""

from __future__ import annotations

import zipfile

from app import kodi

RELEASES_HTML = """
<a href="kodi-22.0-Piers_rc2-armeabi-v7a.apk">kodi-22.0-Piers_rc2-armeabi-v7a.apk</a>
<a href="kodi-21.3-Omega-armeabi-v7a.apk">kodi-21.3-Omega-armeabi-v7a.apk</a>
<a href="kodi-21.2-Omega-armeabi-v7a.apk">kodi-21.2-Omega-armeabi-v7a.apk</a>
<a href="kodi-20.5-Nexus-armeabi-v7a.apk">kodi-20.5-Nexus-armeabi-v7a.apk</a>
"""

ADDONS_HTML = """
<a href="skin.arctic.zephyr.mod/">skin.arctic.zephyr.mod/</a>
<a href="skin.aeon.nox.silvo/">skin.aeon.nox.silvo/</a>
<a href="plugin.video.youtube/">plugin.video.youtube/</a>
"""

SKIN_HTML = """
<a href="skin.arctic.zephyr.mod-3.0.1.zip">old</a>
<a href="skin.arctic.zephyr.mod-3.0.3.zip">new</a>
"""

GUISETTINGS = """
<settings version="2">
  <setting id="lookandfeel.skin" default="true">skin.estuary</setting>
  <setting id="lookandfeel.skinzoom" default="true">0</setting>
</settings>
"""


def test_parse_release_listing_separates_stable_from_prerelease():
    releases = kodi.parse_release_listing(RELEASES_HTML, "arm")
    assert releases[0].version == "22.0"
    assert releases[0].prerelease is True
    stable = kodi.latest_stable(releases)
    assert stable is not None
    assert stable.version == "21.3"
    assert stable.filename == "kodi-21.3-Omega-armeabi-v7a.apk"
    assert stable.url.startswith("https://mirrors.kodi.tv/releases/android/arm/")


def test_assess_update_does_not_offer_a_release_candidate():
    assessment = kodi.assess_update("21.3", ["armeabi-v7a", "armeabi"],
                                    fetch=lambda url: RELEASES_HTML)
    assert assessment.error == ""
    assert assessment.latest_stable == "21.3"
    assert assessment.update_needed is False
    assert "Pre-release" in assessment.note
    assert "already the newest stable" in assessment.summary


def test_assess_update_detects_an_older_install():
    assessment = kodi.assess_update("21.2", ["armeabi-v7a"],
                                    fetch=lambda url: RELEASES_HTML)
    assert assessment.update_needed is True
    assert assessment.release is not None
    assert assessment.release.filename.endswith("21.3-Omega-armeabi-v7a.apk")


def test_assess_update_reports_mirror_failure_instead_of_guessing():
    def broken(_url):
        raise OSError("network unreachable")

    assessment = kodi.assess_update("21.3", ["armeabi-v7a"], fetch=broken)
    assert assessment.update_needed is False
    assert "could not be read" in assessment.error


def test_arch_selection_matches_the_device():
    assert kodi.arch_for_abis(["arm64-v8a", "armeabi-v7a"]) == ("arm64", "arm64-v8a")
    assert kodi.arch_for_abis(["armeabi-v7a", "armeabi"]) == ("arm", "armeabi-v7a")
    assert kodi.arch_for_abis([]) == ("arm", "armeabi-v7a")


def test_branch_and_gui_levels():
    assert kodi.branch_for("21.3") == "omega"
    assert kodi.branch_for("22.0") == "piers"
    assert kodi.gui_api_for("21.3") == "5.17.0"
    assert kodi.gui_api_for("99.0") == ""


def test_version_comparison():
    assert kodi.compare_versions("21.3", "21.3") == 0
    assert kodi.compare_versions("21.2", "21.3") == -1
    assert kodi.compare_versions("22.0", "21.3") == 1


def test_skin_index_and_preference_order():
    assert kodi.parse_skin_index(ADDONS_HTML) == ["skin.aeon.nox.silvo",
                                                  "skin.arctic.zephyr.mod"]

    def fetch(url):
        if url.endswith("omega/"):
            return ADDONS_HTML
        if "skin.arctic.zephyr.mod" in url:
            return SKIN_HTML
        raise AssertionError(f"unexpected fetch {url}")

    package, error = kodi.find_official_skin("omega", fetch=fetch)
    assert error == ""
    assert package is not None
    assert package.addon_id == "skin.arctic.zephyr.mod"
    assert package.version == "3.0.3"


def test_skin_missing_from_repo_is_reported(tmp_path):
    def fetch(url):
        return "<a href=\"skin.estuary/\">skin.estuary/</a>"

    package, error = kodi.find_official_skin("omega", fetch=fetch)
    assert package is None
    assert "official repository" in error


def make_skin(tmp_path, gui="5.17.0"):
    target = tmp_path / "skin.arctic.zephyr.mod-3.0.3.zip"
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<addon id="skin.arctic.zephyr.mod" name="Arctic: Zephyr - Reloaded" '
        f'version="3.0.3" provider-name="jurialmunkey">\n'
        f'  <requires><import addon="xbmc.gui" version="{gui}"/>'
        '<import addon="script.skinshortcuts" version="0.4.0"/></requires>\n'
        '</addon>\n')
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("skin.arctic.zephyr.mod/addon.xml", manifest)
        archive.writestr("skin.arctic.zephyr.mod/1080i/Home.xml", "<window/>")
    return target


def test_skin_manifest_compatibility(tmp_path):
    path = make_skin(tmp_path)
    manifest = kodi.inspect_skin_zip(path)
    assert manifest.error == ""
    assert manifest.addon_id == "skin.arctic.zephyr.mod"
    assert manifest.requires_gui == "5.17.0"
    assert manifest.file_count == 2
    ok, reason = manifest.compatible_with("21.3")
    assert ok, reason
    too_new = kodi.SkinManifest(addon_id="x", requires_gui="5.99.0")
    ok, reason = too_new.compatible_with("21.3")
    assert not ok and "5.99.0" in reason


def test_active_skin_is_read_from_guisettings():
    assert kodi.parse_active_skin(GUISETTINGS) == "skin.estuary"
    assert kodi.parse_active_skin("<settings></settings>") == ""


def test_download_refuses_untrusted_hosts(tmp_path):
    ok, error = kodi.http_download("https://example.com/evil.apk",
                                   tmp_path / "evil.apk")
    assert not ok
    assert "unapproved host" in error
