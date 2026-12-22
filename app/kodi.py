"""Kodi domain support: detection, official release research, backup, verification.

Every fact comes from the device itself or from the official Kodi mirrors
(``mirrors.kodi.tv``).  Nothing here guesses: a version, a skin or a file that
cannot be confirmed is reported as unknown instead of being invented.

The parsers are pure functions so they can be tested without a device or a
network connection; the device helpers take an existing :class:`AdbClient`.
"""

from __future__ import annotations

import gzip
import io
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000

KODI_PACKAGE = "org.xbmc.kodi"
KODI_FILES = "/sdcard/Android/data/org.xbmc.kodi/files"
KODI_HOME = KODI_FILES + "/.kodi"
ADDONS_DIR = KODI_HOME + "/addons"
GUISETTINGS = KODI_HOME + "/userdata/guisettings.xml"
KODI_LOG = KODI_HOME + "/temp/kodi.log"
ADDONS_DB = KODI_HOME + "/userdata/Database/Addons33.db"
DOWNLOAD_REMOTE = "/sdcard/Download"
XBMC_ENV_FILE = "/sdcard/xbmc_env.properties"
RELOCATED_KODI_FILES = "/storage/emulated/0/KodiData"

RELEASES_URL = "https://mirrors.kodi.tv/releases/android/{arch}/"
ADDONS_URL = "https://mirrors.kodi.tv/addons/{branch}/{addon}/"
ADDONS_INDEX = "https://mirrors.kodi.tv/addons/{branch}/"

USER_AGENT = "FireTVCubeManager/1.1 (+official-mirror)"

#: Kodi branch directory name by major version.
BRANCHES = {17: "krypton", 18: "leia", 19: "matrix", 20: "nexus", 21: "omega",
            22: "piers"}

#: GUI API level shipped by each Kodi major release.
GUI_API = {18: "5.14.0", 19: "5.15.0", 20: "5.16.0", 21: "5.17.0", 22: "5.18.0"}

#: Skins that are genuinely published in Kodi's own add-on repository, in the
#: order this application prefers them.  A skin that is not in the official
#: repository for the installed branch is never offered.
SKIN_PREFERENCE = (
    "skin.arctic.zephyr.mod",   # Arctic: Zephyr - Reloaded (most widely used)
    "skin.aeon.nox.silvo",      # Aeon Nox: Silvo
    "skin.ftv",                 # Fire TV-inspired layout
    "skin.copacetic",           # Modern sleek showcase skin
    "skin.amber",               # Lightweight & fast for Fire TV hardware
    "skin.aeon.tajo",           # Feature-rich Aeon fork with clear views
    "skin.mimic.lr",            # Clean minimal dark skin
    "skin.xperience1080",       # Modern tile-based 1080p dashboard
    "skin.confluence",          # Classic Kodi layout, very lightweight
    "skin.bello.10",            # Elegant media hub with crisp typography
    "skin.quartz",              # Fast minimalist media center skin
    "skin.metropolis",          # High-contrast modern widescreen skin
    "skin.unity",               # Clean bright/dark customizable layout
    "skin.transparency",        # Full fanart-driven backdrop showcase
    "skin.estuary",             # Kodi default
    "skin.estouchy",            # Kodi touch default
)

SKIN_TITLES = {
    "skin.arctic.zephyr.mod": "Arctic: Zephyr - Reloaded",
    "skin.aeon.nox.silvo": "Aeon Nox: Silvo",
    "skin.ftv": "fTV",
    "skin.copacetic": "Copacetic",
    "skin.amber": "Amber",
    "skin.aeon.tajo": "Aeon Tajo",
    "skin.mimic.lr": "Mimic-LR",
    "skin.xperience1080": "Xperience1080",
    "skin.confluence": "Confluence",
    "skin.bello.10": "Bello 10",
    "skin.quartz": "Quartz",
    "skin.metropolis": "Metropolis",
    "skin.unity": "Unity",
    "skin.transparency": "Transparency!",
    "skin.estuary": "Estuary (Kodi default)",
    "skin.estouchy": "Estouchy",
}

SKIN_DESCRIPTIONS = {
    "skin.arctic.zephyr.mod": "Clean minimalist Netflix/Apple TV look with rich widgets & fanart",
    "skin.aeon.nox.silvo": "Classic customizable powerhouse with submenus, posters & clearlogos",
    "skin.ftv": "Fire TV-inspired horizontal streaming hub, built for remote D-pad",
    "skin.copacetic": "Sleek modern showcase focused on full-screen artwork & crisp typography",
    "skin.amber": "Ultra-lightweight & super fast on Fire TV hardware, clean shelves",
    "skin.aeon.tajo": "Modern Aeon fork with bold layouts, live TV & widget support",
    "skin.mimic.lr": "Minimalist dark skin with fast scrolling and customizable home menu",
    "skin.xperience1080": "Modern tile-based 1080p dashboard inspired by streaming boxes",
    "skin.confluence": "Classic Kodi horizontal menu — very fast and familiar",
    "skin.bello.10": "Polished media hub with clean horizontal cards and subtle animations",
    "skin.quartz": "Fast, uncluttered minimalist skin tuned for low-memory devices",
    "skin.metropolis": "High-contrast retro-modern layout with rich media info panels",
    "skin.unity": "Clean customizable skin offering both light and dark color themes",
    "skin.transparency": "Full fanart-driven backdrop showcase with classic vertical menu",
    "skin.estuary": "Official built-in Kodi default skin",
    "skin.estouchy": "Official built-in touch-screen Kodi skin",
}

_APK_RE = re.compile(
    r"kodi-(?P<version>\d+\.\d+(?:\.\d+)?)-(?P<name>[A-Za-z]+?)"
    r"(?:_(?P<stage>alpha|beta|rc)\d*(?:\.\d+)?)?"
    r"(?:Android)?-(?P<abi>armeabi-v7a|arm64-v8a|x86)\.apk",
    re.IGNORECASE,
)
_SKIN_DIR_RE = re.compile(r'href="(skin\.[a-z0-9._\-]+)/"')
#: Any add-on package in a repository index, not just skins: a skin-only pattern
#: made every other add-on "not published" even when it was right there.
_PACKAGE_ZIP_RE = re.compile(
    r'href="(?P<file>[A-Za-z0-9._\-]+-(?P<version>\d[\d.]*)\.zip)"')
_GUI_RE = re.compile(r'<import\s+addon="xbmc\.gui"[^>]*version="([^"]+)"')
_IMPORT_RE = re.compile(r'<import\s+addon="(?!xbmc\.gui)([^"]+)"[^>]*version="([^"]+)"')
_SKIN_SETTING_RE = re.compile(
    r'<setting[^>]*id="lookandfeel\.skin"[^>]*>([^<]+)</setting>', re.IGNORECASE)


# --------------------------------------------------------------------- versions
def version_tuple(text: str) -> Tuple[int, ...]:
    """``"21.3"`` -> ``(21, 3)``; tolerant of junk."""
    parts: List[int] = []
    for chunk in re.split(r"[._]", (text or "").strip()):
        match = re.match(r"\d+", chunk)
        if match:
            parts.append(int(match.group()))
    return tuple(parts) or (0,)


def compare_versions(left: str, right: str) -> int:
    """-1, 0 or 1 comparing two dotted versions."""
    a, b = version_tuple(left), version_tuple(right)
    width = max(len(a), len(b))
    a += (0,) * (width - len(a))
    b += (0,) * (width - len(b))
    return (a > b) - (a < b)


def major_of(version: str) -> int:
    parts = version_tuple(version)
    return parts[0] if parts else 0


def branch_for(version: str) -> str:
    return BRANCHES.get(major_of(version), "")


def gui_api_for(version: str) -> str:
    return GUI_API.get(major_of(version), "")


def arch_for_abis(abis: Sequence[str]) -> Tuple[str, str]:
    """Map reported ABIs to (mirror directory, APK ABI directory name)."""
    lowered = [a.strip().lower() for a in abis or []]
    if any("arm64" in a for a in lowered):
        return "arm64", "arm64-v8a"
    if any("armeabi" in a for a in lowered):
        return "arm", "armeabi-v7a"
    if any("x86_64" in a for a in lowered):
        return "x86_64", "x86_64"
    if any(a == "x86" for a in lowered):
        return "x86", "x86"
    return "arm", "armeabi-v7a"


# ------------------------------------------------------------------------- fetch
def http_text(url: str, timeout: float = 30) -> str:
    """Fetch a small text document from an official mirror."""
    if not url.lower().startswith("https://mirrors.kodi.tv/"):
        raise ValueError(f"Refusing to fetch from an unapproved host: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def http_download(url: str, target: Path, timeout: float = 600,
                  attempts: int = 3) -> Tuple[bool, str]:
    """Download a file, refusing anything outside the official Kodi mirror.

    ``mirrors.kodi.tv`` resolves to a pool of mirrors and one of them can present
    an expired certificate; a retry lands on a different mirror, so a single bad
    host does not fail the whole install.
    """
    if not url.lower().startswith("https://mirrors.kodi.tv/"):
        return False, f"Refusing to download from an unapproved host: {url}"
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    last_error = ""
    for attempt in range(1, max(1, attempts) + 1):
        try:
            request = urllib.request.Request(url,
                                             headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response, \
                    open(target, "wb") as handle:
                while True:
                    chunk = response.read(1 << 20)
                    if not chunk:
                        break
                    handle.write(chunk)
            if target.exists() and target.stat().st_size > 0:
                return True, ""
            last_error = "the download was empty"
        except (urllib.error.URLError, OSError) as exc:
            last_error = str(exc)
            if target.exists():
                target.unlink(missing_ok=True)
        if attempt < attempts:
            time.sleep(1.5 * attempt)
    if "certificate" in last_error.lower() or "CERTIFICATE" in last_error:
        ok, curl_error = http_download_with_curl(url, target, timeout)
        if ok:
            return True, ""
        last_error += f"; {curl_error}"
    return False, (f"Download failed after {attempts} attempt(s): {last_error}")


def http_download_with_curl(url: str, target: Path, timeout: float = 600) -> Tuple[bool, str]:
    """Fallback transport: the OS curl, which validates against the system store.

    Some mirrors present an incomplete chain that Python's bundled roots reject
    while Windows accepts it.  Transport security is still enforced (https only,
    certificate checked by Schannel); only the verifier changes.
    """
    if not url.lower().startswith("https://mirrors.kodi.tv/"):
        return False, f"Refusing to download from an unapproved host: {url}"
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if not curl:
        return False, "curl is not available as a fallback."
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [curl, "--fail", "--location", "--silent", "--show-error",
         "--proto", "=https", "--max-time", str(int(timeout)),
         "--output", str(target), url],
        capture_output=True, text=True, timeout=timeout + 30,
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0)
    if result.returncode != 0 or not target.exists() or target.stat().st_size == 0:
        if target.exists() and target.stat().st_size == 0:
            target.unlink(missing_ok=True)
        return False, (f"curl fallback failed ({result.returncode}): "
                       f"{(result.stderr or '').strip()[:200]}")
    return True, ""


# ------------------------------------------------------------------- update plan
@dataclass
class UpdateAssessment:
    installed: str = ""
    latest_stable: str = ""
    update_needed: bool = False
    release: Optional[Release] = None
    arch: str = ""
    abi: str = ""
    note: str = ""
    error: str = ""

    @property
    def summary(self) -> str:
        if self.error:
            return self.error
        if not self.installed:
            return "Kodi is not installed on this device."
        if self.update_needed and self.release:
            return (f"Kodi {self.installed} is installed; the newest stable build "
                    f"for this device is {self.latest_stable}.")
        return f"Kodi {self.installed} is already the newest stable build."


def assess_update(installed: str, abis: Sequence[str],
                  fetch: Callable[[str], str] = http_text) -> UpdateAssessment:
    """Compare the installed version with the newest *stable* mirror build."""
    arch_dir, abi_dir = arch_for_abis(abis)
    assessment = UpdateAssessment(installed=installed, arch=arch_dir, abi=abi_dir)
    url = RELEASES_URL.format(arch=arch_dir)
    try:
        listing = fetch(url)
    except (urllib.error.URLError, ValueError, OSError) as exc:
        assessment.error = (f"The official Kodi mirror could not be read ({exc}). "
                            f"The installed version was left unchanged.")
        return assessment
    releases = parse_release_listing(listing, arch_dir, url)
    if not releases:
        assessment.error = "The mirror listing contained no Android builds."
        return assessment
    stable = latest_stable(releases)
    if stable is None:
        assessment.error = "No stable build was found in the mirror listing."
        return assessment
    assessment.latest_stable = stable.version
    assessment.release = stable
    assessment.update_needed = compare_versions(installed, stable.version) < 0
    if not assessment.update_needed:
        assessment.note = (
            f"Pre-release builds such as {releases[0].version} exist but are not "
            "stable, so they are not offered.")
    return assessment
@dataclass
class Release:
    version: str
    filename: str
    url: str
    arch: str
    prerelease: bool
    stage: str = ""

    @property
    def label(self) -> str:
        if self.prerelease:
            return f"Kodi {self.version} ({self.stage} \u2014 not stable)"
        return f"Kodi {self.version} (stable)"


def parse_release_listing(html: str, arch: str,
                          base_url: str = "") -> List[Release]:
    """Every APK in a mirror index, newest first, stable and pre-release."""
    base = base_url or RELEASES_URL.format(arch=arch)
    releases: List[Release] = []
    for match in _APK_RE.finditer(html or ""):
        filename = match.group(0)
        stage = (match.group("stage") or "").lower()
        releases.append(Release(
            version=match.group("version"),
            filename=filename,
            url=base + filename,
            arch=match.group("abi").lower(),
            prerelease=bool(stage),
            stage=stage or "release",
        ))
    releases.sort(key=lambda r: version_tuple(r.version), reverse=True)
    return releases


def latest_stable(releases: Sequence[Release]) -> Optional[Release]:
    for release in releases:
        if not release.prerelease:
            return release
    return None


# ------------------------------------------------------------------------- skins
@dataclass
class SkinPackage:
    addon_id: str
    version: str
    filename: str
    url: str

    @property
    def title(self) -> str:
        return SKIN_TITLES.get(self.addon_id, self.addon_id)


def parse_skin_index(html: str) -> List[str]:
    """Every ``skin.*`` add-on directory published in an official repository."""
    return sorted(set(_SKIN_DIR_RE.findall(html or "")))


def parse_skin_zips(html: str, addon_id: str, base_url: str) -> List[SkinPackage]:
    """Every published package of ``addon_id``; works for any add-on, not just skins."""
    packages: List[SkinPackage] = []
    for match in _PACKAGE_ZIP_RE.finditer(html or ""):
        filename = match.group("file")
        if not filename.startswith(addon_id + "-"):
            continue
        packages.append(SkinPackage(addon_id=addon_id,
                                    version=match.group("version"),
                                    filename=filename,
                                    url=base_url + filename))
    packages.sort(key=lambda p: version_tuple(p.version), reverse=True)
    return packages


def find_official_skin(branch: str,
                       fetch: Callable[[str], str] = http_text
                       ) -> Tuple[Optional[SkinPackage], str]:
    """Pick the most popular skin that is actually in the official repository."""
    if not branch:
        return None, "The installed Kodi version does not map to a known add-on branch."
    index_url = ADDONS_INDEX.format(branch=branch)
    try:
        index = fetch(index_url)
    except (urllib.error.URLError, ValueError, OSError) as exc:
        return None, f"The official add-on repository could not be read ({exc})."
    available = set(parse_skin_index(index))
    for addon_id in SKIN_PREFERENCE:
        if addon_id not in available:
            continue
        base = ADDONS_URL.format(branch=branch, addon=addon_id)
        try:
            listing = fetch(base)
        except (urllib.error.URLError, ValueError, OSError) as exc:
            return None, f"Could not read the {addon_id} directory ({exc})."
        packages = parse_skin_zips(listing, addon_id, base)
        if packages:
            return packages[0], ""
    return None, ("No preferred skin is published in the official repository for "
                  f"Kodi branch '{branch}'.")


def find_official_addon(addon_id: str, branch: str,
                        fetch: Callable[[str], str] = http_text
                        ) -> Tuple[Optional[SkinPackage], str]:
    """Newest package of one add-on published in the official repository."""
    if not branch:
        return None, "The installed Kodi version does not map to a known add-on branch."
    base = ADDONS_URL.format(branch=branch, addon=addon_id)
    try:
        listing = fetch(base)
    except (urllib.error.URLError, ValueError, OSError) as exc:
        return None, f"The official directory for {addon_id} could not be read ({exc})."
    packages = parse_skin_zips(listing, addon_id, base)
    if not packages:
        return None, (f"{addon_id} is not published in the official repository for "
                      f"Kodi branch '{branch}'.")
    return packages[0], ""


@dataclass
class SkinManifest:
    addon_id: str = ""
    name: str = ""
    requires_gui: str = ""
    dependencies: List[Tuple[str, str]] = field(default_factory=list)
    file_count: int = 0
    error: str = ""

    def compatible_with(self, kodi_version: str) -> Tuple[bool, str]:
        required = gui_api_for(kodi_version)
        if not self.requires_gui:
            return True, "The skin does not declare a GUI version."
        if not required:
            return False, f"Kodi {kodi_version} has no known GUI API level here."
        if compare_versions(self.requires_gui, required) > 0:
            return False, (f"The skin needs xbmc.gui {self.requires_gui} but Kodi "
                           f"{kodi_version} provides {required}.")
        return True, (f"The skin needs xbmc.gui {self.requires_gui}; Kodi "
                      f"{kodi_version} provides {required}.")


def inspect_skin_zip(path: Path) -> SkinManifest:
    """Read a skin package's manifest without unpacking it to disk."""
    manifest = SkinManifest()
    try:
        with zipfile.ZipFile(Path(path)) as archive:
            names = archive.namelist()
            manifest.file_count = len(names)
            entry = next((n for n in names if n.endswith("addon.xml")), "")
            if not entry:
                manifest.error = "The package has no addon.xml."
                return manifest
            text = archive.read(entry).decode("utf-8", "replace")
    except (zipfile.BadZipFile, OSError) as exc:
        manifest.error = f"Not a readable skin package: {exc}"
        return manifest
    addon = re.search(r'<addon[^>]*id="([^"]+)"', text)
    name = re.search(r'<addon[^>]*name="([^"]+)"', text)
    manifest.addon_id = addon.group(1) if addon else ""
    manifest.name = name.group(1) if name else ""
    gui = _GUI_RE.search(text)
    manifest.requires_gui = gui.group(1) if gui else ""
    manifest.dependencies = _IMPORT_RE.findall(text)
    if not manifest.addon_id:
        manifest.error = "The manifest does not declare an add-on id."
    return manifest


def parse_active_skin(xml: str) -> str:
    """The skin Kodi is actually using, read from guisettings.xml."""
    match = _SKIN_SETTING_RE.search(xml or "")
    return match.group(1).strip() if match else ""

# --------------------------------------------------------------- device helpers
@dataclass
class KodiPaths:
    files_dir: str = KODI_FILES
    relocated: bool = False
    permission_denied: bool = False

    @property
    def home(self) -> str:
        return f"{self.files_dir}/.kodi"

    @property
    def addons(self) -> str:
        return f"{self.home}/addons"

    @property
    def guisettings(self) -> str:
        return f"{self.home}/userdata/guisettings.xml"

    @property
    def log(self) -> str:
        return f"{self.home}/temp/kodi.log"

    @property
    def addons_db(self) -> str:
        return f"{self.home}/userdata/Database/Addons33.db"


def parse_xbmc_env_properties(text: str) -> str:
    """Extract ``xbmc.data=<path>`` from an ``xbmc_env.properties`` file."""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        if key.strip() == "xbmc.data":
            cleaned = val.strip().rstrip("/")
            if cleaned.startswith("/"):
                return cleaned
    return ""


def resolve_kodi_paths(client) -> KodiPaths:
    """Resolve the active Kodi data folder (supports Fire OS 8 xbmc_env.properties)."""
    env_res = client.shell(f"cat {XBMC_ENV_FILE} 2>/dev/null", timeout=15)
    custom = parse_xbmc_env_properties(env_res.stdout or "") if env_res.ok else ""
    if custom:
        return KodiPaths(files_dir=custom, relocated=True, permission_denied=False)

    probe = client.shell(f"ls -d {KODI_FILES} 2>&1", timeout=15)
    combined = ((probe.stdout or "") + "\n" + (probe.stderr or "")).lower()
    if "permission denied" in combined:
        return KodiPaths(files_dir=KODI_FILES, relocated=False, permission_denied=True)
    return KodiPaths(files_dir=KODI_FILES, relocated=False, permission_denied=False)


def setup_scoped_storage_redirect(
    client,
    *,
    target_dir: str = RELOCATED_KODI_FILES,
    wait_seconds: float = 25.0,
    progress: Optional[Callable[[str], None]] = None,
) -> Tuple[bool, str]:
    """Configure Kodi's official reversible ``xbmc_env.properties`` redirect.

    Fixes Fire OS 8 (Android 11+) Scoped Storage ``Permission denied`` errors
    on ``/sdcard/Android/data/org.xbmc.kodi/files/.kodi`` without deleting any
    existing Kodi data.
    """
    clean_target = (target_dir or RELOCATED_KODI_FILES).strip().rstrip("/")
    if not clean_target.startswith("/"):
        return False, f"Invalid target directory: {target_dir!r}"

    def note(msg: str) -> None:
        if progress:
            progress(msg)

    note("Stopping Kodi before configuring Fire OS 8 storage redirect\u2026")
    stop_kodi(client)

    note("Granting Kodi MANAGE_EXTERNAL_STORAGE permission\u2026")
    for cmd in (
        f"appops set --uid {KODI_PACKAGE} MANAGE_EXTERNAL_STORAGE allow",
        f"appops set {KODI_PACKAGE} MANAGE_EXTERNAL_STORAGE allow",
        f"appops set {KODI_PACKAGE} READ_EXTERNAL_STORAGE allow",
        f"appops set {KODI_PACKAGE} WRITE_EXTERNAL_STORAGE allow",
    ):
        client.shell(cmd, timeout=15)

    note(f"Creating {clean_target}/.kodi folders\u2026")
    mk = client.shell(
        f"mkdir -p {clean_target}/.kodi/addons "
        f"{clean_target}/.kodi/userdata/Database "
        f"{clean_target}/.kodi/temp",
        timeout=20,
    )
    if not mk.ok:
        return False, f"Could not create {clean_target}/.kodi: {mk.summary(160)}"

    note(f"Writing {XBMC_ENV_FILE} -> {clean_target}\u2026")
    local_env = Path(tempfile.gettempdir()) / f"xbmc_env-{int(time.time())}.properties"
    try:
        local_env.write_text(f"xbmc.data={clean_target}\n", encoding="utf-8")
        pushed = client.run(["push", str(local_env), XBMC_ENV_FILE], timeout=30)
        if pushed.returncode != 0:
            return False, f"Could not push {XBMC_ENV_FILE}: {pushed.stderr.strip()[:200]}"
    finally:
        local_env.unlink(missing_ok=True)

    check = client.shell(f"cat {XBMC_ENV_FILE} 2>/dev/null", timeout=15)
    if parse_xbmc_env_properties(check.stdout or "") != clean_target:
        return False, f"{XBMC_ENV_FILE} did not read back xbmc.data={clean_target}."

    note("Starting Kodi briefly so it initializes userdata at the new path\u2026")
    start_kodi(client)
    deadline = time.time() + max(0.0, wait_seconds)
    while time.time() < deadline:
        gs = client.shell(f"ls -s {clean_target}/.kodi/userdata/guisettings.xml 2>/dev/null", timeout=15)
        if gs.ok and "guisettings.xml" in (gs.stdout or ""):
            break
        time.sleep(2.0)

    addons_check = client.shell(f"ls -d {clean_target}/.kodi/addons 2>&1", timeout=15)
    if "permission denied" in ((addons_check.stdout or "") + (addons_check.stderr or "")).lower():
        return False, f"Permission denied on {clean_target}/.kodi/addons after redirect."
    return (
        True,
        f"Fire OS 8 Kodi storage configured at {clean_target}/.kodi "
        f"(original {KODI_FILES} untouched; delete {XBMC_ENV_FILE} to revert).",
    )


@dataclass
class KodiInstall:
    installed: bool = False
    version_name: str = ""
    version_code: int = 0
    package: str = KODI_PACKAGE
    data_present: bool = False
    running: bool = False
    scoped_storage_blocked: bool = False
    relocated: bool = False
    data_dir: str = ""
    error: str = ""

    @property
    def summary(self) -> str:
        if self.error:
            return self.error
        if not self.installed:
            return "Kodi (org.xbmc.kodi) is not installed on this device."
        extra = "running" if self.running else "not running"
        if self.scoped_storage_blocked:
            return (
                f"Kodi {self.version_name} is installed ({extra}) \u2014 Fire OS 8 "
                f"Scoped Storage blocks {KODI_FILES}. Click ENABLE FIRE OS 8 KODI "
                f"ACCESS or push a skin to configure {RELOCATED_KODI_FILES}."
            )
        if self.relocated and self.data_present:
            data = f"userdata at {self.data_dir}"
        else:
            data = "userdata present" if self.data_present else "no userdata folder yet"
        return f"Kodi {self.version_name} is installed ({extra}, {data})."


def detect(client) -> KodiInstall:
    """Read the installed Kodi version straight from the package manager."""
    install = KodiInstall()
    if not client.serial:
        install.error = "No device is connected."
        return install
    listing = client.shell(f"pm list packages {KODI_PACKAGE}", timeout=45)
    if not listing.ok:
        install.error = f"The package list could not be read: {listing.summary(200)}"
        return install
    names = {line.strip().replace("package:", "")
             for line in listing.stdout.splitlines() if line.strip()}
    if KODI_PACKAGE not in names:
        return install
    install.installed = True
    dump = client.shell(f"dumpsys package {KODI_PACKAGE}", timeout=90)
    text = dump.stdout or ""
    match = re.search(r"versionName=([^\s\r\n]+)", text)
    if match:
        install.version_name = match.group(1).strip()
    code = re.search(r"versionCode=(\d+)", text)
    if code:
        install.version_code = int(code.group(1))
    install.running = bool(client.shell("pidof org.xbmc.kodi", timeout=20).stdout.strip())
    kp = resolve_kodi_paths(client)
    install.scoped_storage_blocked = kp.permission_denied
    install.relocated = kp.relocated
    install.data_dir = kp.home
    if kp.permission_denied:
        install.data_present = False
    else:
        install.data_present = client.shell(f"ls -d {kp.home} 2>/dev/null",
                                            timeout=20).stdout.strip().startswith("/")
    return install


@dataclass
class BackupResult:
    ok: bool
    path: Optional[Path] = None
    bytes_written: int = 0
    entries: int = 0
    detail: str = ""


def backup_userdata(client, destination_dir: Path, timeout: float = 900,
                    allow_pull: bool = True) -> BackupResult:
    """Stream ``.kodi/userdata`` off the device into a verified .tar.gz.

    The archive is opened again afterwards, so a truncated transfer is caught
    instead of being reported as a backup.  If the on-device ``tar`` stream is
    cut short, a directory copy over ``adb pull`` is used instead, because a
    recovery point must be readable rather than merely attempted.
    """
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = destination_dir / f"kodi-userdata-{stamp}.tar.gz"
    if target.exists():  # never overwrite an existing recovery point
        target = destination_dir / f"kodi-userdata-{stamp}-{int(time.time())}.tar.gz"
    kp = resolve_kodi_paths(client)
    result = client.exec_out_to_file(
        ["tar", "-cz", "-C", kp.files_dir, ".kodi/userdata"], target, timeout=timeout)
    failure = ""
    if result.returncode != 0:
        failure = f"Backup command failed: {result.stderr.strip()[:300]}"
    else:
        size = target.stat().st_size if target.exists() else 0
        if size < 200:
            failure = "The archive is empty; Kodi userdata may not exist yet."
        else:
            try:
                entries = 0
                with tarfile.open(target, "r:gz") as archive:
                    for _member in archive:
                        entries += 1
                        if entries > 200000:
                            break
                if entries == 0:
                    failure = "The backup archive is empty."
                else:
                    return BackupResult(True, target, size, entries,
                                        f"{entries} entries saved; the archive was "
                                        "read back intact.")
            except (tarfile.TarError, OSError, EOFError, gzip.BadGzipFile) as exc:
                failure = f"The backup archive could not be read back: {exc}"
    if allow_pull:
        fallback = backup_userdata_by_pull(client, destination_dir, stamp)
        if fallback.ok:
            fallback.detail = (f"tar stream was unusable ({failure}); "
                               f"directory copy used instead. {fallback.detail}")
            return fallback
        failure += f" The directory copy also failed: {fallback.detail}"
    if target.exists() and target.stat().st_size < 200:
        target.unlink(missing_ok=True)
    return BackupResult(False, None, 0, 0, failure)


#: What a skin/menu/add-on change can actually affect.  ``addon_data`` holds the
#: skin-shortcuts menus and every add-on's settings, so it belongs in the
#: recovery point; caches and thumbnails do not.
RECOVERY_PATHS = (
    "userdata/guisettings.xml",
    "userdata/profiles.xml",
    "userdata/sources.xml",
    "userdata/Database/Addons33.db",
    "userdata/addon_data",
)


def backup_recovery_point(client, destination_dir: Path,
                          stamp: str = "") -> BackupResult:
    """Copy the settings, the add-on database and addon_data into a recovery point."""
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    target = destination_dir / f"kodi-recovery-{stamp}"
    if target.exists():
        target = destination_dir / f"kodi-recovery-{stamp}-{int(time.time())}"
    target.mkdir(parents=True, exist_ok=True)
    copied: List[str] = []
    problems: List[str] = []
    kp = resolve_kodi_paths(client)
    for relative in RECOVERY_PATHS:
        source = f"{kp.home}/{relative}"
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        result = client.pull(source, destination, timeout=1800)
        exists = destination.exists()
        ok = exists and result.returncode == 0
        if ok:
            copied.append(relative)
        else:
            problems.append(f"{relative}: {result.stderr.strip()[:120] or 'missing'}")
    settings = target / "userdata" / "guisettings.xml"
    if not settings.is_file():
        return BackupResult(False, None, 0, 0,
                            "guisettings.xml could not be copied: "
                            + "; ".join(problems))
    text = settings.read_text(encoding="utf-8", errors="replace")
    if "<settings" not in text:
        return BackupResult(False, None, 0, 0,
                            "The copied guisettings.xml is not a settings file.")
    if not parse_active_skin(text):
        return BackupResult(False, None, 0, 0,
                            "The copied guisettings.xml does not declare a skin.")
    database = target / "userdata" / "Database" / "Addons33.db"
    if not database.is_file():
        return BackupResult(False, None, 0, 0,
                            "The add-on database could not be copied, so the recovery "
                            "point would not restore add-ons: " + "; ".join(problems))
    addons = 0
    try:
        addons = len(read_enabled_map(database))
    except sqlite3.Error as exc:
        problems.append(f"Addons33.db unreadable: {exc}")
    addon_data = target / "userdata" / "addon_data"
    addon_files = sum(1 for item in addon_data.rglob("*") if item.is_file()) \
        if addon_data.exists() else 0
    size = sum(item.stat().st_size for item in target.rglob("*") if item.is_file())
    detail = (f"{len(copied)} of {len(RECOVERY_PATHS)} paths copied "
              f"({size:,} bytes); guisettings declares "
              f"'{parse_active_skin(text)}', the database lists {addons} add-ons, "
              f"addon_data holds {addon_files} files.")
    if problems:
        detail += " Problems: " + "; ".join(problems)
    if database.is_file() and addons == 0:
        return BackupResult(False, None, size, addon_files,
                            detail + " The add-on database is empty, so the point is "
                            "incomplete.")
    return BackupResult(True, target, size, addon_files + len(copied), detail)


def backup_userdata_by_pull(client, destination_dir: Path,
                            stamp: str = "") -> BackupResult:
    """Copy ``.kodi/userdata`` as a directory tree and verify what arrived."""
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    target = destination_dir / f"kodi-userdata-{stamp}"
    if target.exists():
        target = destination_dir / f"kodi-userdata-{stamp}-{int(time.time())}"
    target.mkdir(parents=True, exist_ok=True)
    kp = resolve_kodi_paths(client)
    result = client.pull(kp.files_dir + "/.kodi/userdata", target, timeout=1800)
    files = [item for item in target.rglob("*") if item.is_file()]
    size = sum(item.stat().st_size for item in files)
    if not files:
        return BackupResult(False, None, 0, 0,
                            f"The directory copy produced no files: "
                            f"{result.stderr.strip()[:200]}")
    settings = [item.name for item in files if item.name == "guisettings.xml"]
    if not settings:
        return BackupResult(False, None, size, len(files),
                            "The copy has no guisettings.xml, so it is not a usable "
                            "recovery point.")
    return BackupResult(True, target, size, len(files),
                        f"{len(files)} files ({size:,} bytes) copied; "
                        "guisettings.xml is present.")


def installed_skins(client) -> List[str]:
    kp = resolve_kodi_paths(client)
    listing = client.shell(f"ls {kp.addons} 2>/dev/null", timeout=30)
    return sorted({line.strip() for line in listing.stdout.splitlines()
                   if line.strip().startswith("skin.")})


def read_active_skin(client) -> Tuple[str, str]:
    """(skin id, error) taken from guisettings.xml on the device."""
    kp = resolve_kodi_paths(client)
    result = client.shell(f"cat {kp.guisettings} 2>/dev/null", timeout=45)
    if not result.ok or not result.stdout.strip():
        return "", "guisettings.xml could not be read (Kodi may never have started)."
    skin = parse_active_skin(result.stdout)
    if not skin:
        return "", "guisettings.xml does not declare an active skin."
    return skin, ""


def screenshot(client, destination_dir: Path) -> Tuple[Optional[Path], str]:
    """Capture the current TV frame so the user can confirm what Kodi shows."""
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / time.strftime("firetv-%Y%m%d-%H%M%S.png")
    result = client.exec_out_to_file(["screencap", "-p"], target, timeout=120)
    if result.returncode != 0 or not target.exists():
        return None, f"The screenshot could not be captured: {result.stderr.strip()[:200]}"
    header = target.read_bytes()[:8]
    if not header.startswith(b"\x89PNG"):
        return None, "The capture was not a PNG image; the screen may be protected."
    return target, f"Screenshot saved ({target.stat().st_size} bytes)."


# ------------------------------------------------------------- add-on manifests
ADDON_KINDS = ("skin", "video", "audio", "live-tv", "torrent", "subtitles",
               "metadata", "artwork", "repository", "script", "service", "module",
               "resource", "other")

_ADDON_TAG_RE = re.compile(r"<addon\b([^>]*)>(.*?)</addon>", re.S)
_ATTR_RE = re.compile(r'([a-zA-Z_:\-]+)="([^"]*)"')
_EXT_POINT_RE = re.compile(r'<extension\s+[^>]*point="([^"]+)"')
_PROVIDES_RE = re.compile(r"<provides>([^<]*)</provides>", re.S)
_DESCRIPTION_RE = re.compile(r"<description[^>]*>(.*?)</description>", re.S)
_IMPORT_TAG_RE = re.compile(r"<import\s+([^>]*)/?>")
_TOUCHY_IDS = ("elementum", "quasar", "torrent", "acestream", "pulsar")


@dataclass
class AddonManifest:
    """What one ``addon.xml`` really declares."""

    addon_id: str = ""
    name: str = ""
    version: str = ""
    provider: str = ""
    kind: str = "other"
    description: str = ""
    requires_gui: str = ""
    dependencies: List[Tuple[str, str]] = field(default_factory=list)
    error: str = ""

    @property
    def playable(self) -> bool:
        return self.kind in ("video", "torrent", "live-tv")

    def requires(self) -> List[str]:
        return [addon for addon, _version in self.dependencies]


def classify_addon(addon_id: str, points: Sequence[str],
                   provides: Sequence[str]) -> str:
    """Map an add-on's declared extension points to one honest category."""
    text = (addon_id or "").lower()
    points = {point.lower() for point in points}
    provides = {item.strip().lower() for item in provides if item.strip()}
    if "xbmc.gui.skin" in points or text.startswith("skin."):
        return "skin"
    if text.startswith("service.subtitles."):
        return "subtitles"
    if text.startswith("repository.") or "xbmc.addon.repository" in points:
        return "repository"
    if text.startswith("metadata."):
        return "metadata"
    if text.startswith("resource.images") or text.startswith("resource.uisounds"):
        return "artwork"
    if text.startswith("resource."):
        return "resource"
    if text.startswith("inputstream.") or text.startswith("script.module."):
        return "module"
    # A torrent engine may also expose a subtitle module, so its identity wins.
    if any(token in text for token in _TOUCHY_IDS):
        return "torrent"
    if "xbmc.subtitle.module" in points:
        return "subtitles"
    if "kodi.pvrclient" in points or "xbmc.pvrclient" in points:
        return "live-tv"
    if "xbmc.python.pluginsource" in points or "xbmc.python.module" in points:
        if "video" in provides:
            return "video"
        if "audio" in provides:
            return "audio"
        if text.startswith("plugin.video."):
            return "video"
        return "other"
    if "xbmc.service" in points or "xbmc.python.service" in points:
        return "service"
    if "xbmc.python.script" in points:
        return "script"
    return "other"


def _attributes(text: str) -> Dict[str, str]:
    return {key.lower(): value for key, value in _ATTR_RE.findall(text or "")}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\r", " ")).strip()


def parse_addon_xml(text: str) -> AddonManifest:
    """Read the first ``<addon>`` block of an addon.xml."""
    manifest = AddonManifest()
    match = _ADDON_TAG_RE.search(text or "")
    if not match:
        manifest.error = "The file does not contain an <addon> block."
        return manifest
    attrs = _attributes(match.group(1))
    body = match.group(2)
    manifest.addon_id = attrs.get("id", "")
    manifest.name = attrs.get("name", manifest.addon_id)
    manifest.version = attrs.get("version", "")
    manifest.provider = attrs.get("provider-name", "")
    points = _EXT_POINT_RE.findall(body)
    provides_block = _PROVIDES_RE.search(body)
    provides = provides_block.group(1).split(",") if provides_block else []
    manifest.kind = classify_addon(manifest.addon_id, points, provides)
    description = _DESCRIPTION_RE.search(body)
    manifest.description = _clean(description.group(1)) if description else ""
    for import_text in _IMPORT_TAG_RE.findall(body):
        import_attrs = _attributes(import_text)
        addon = import_attrs.get("addon", "")
        if not addon or import_attrs.get("optional", "false").lower() == "true":
            continue
        if addon == "xbmc.gui":
            manifest.requires_gui = import_attrs.get("version", "")
            continue
        manifest.dependencies.append((addon, import_attrs.get("version", "")))
    if not manifest.addon_id:
        manifest.error = "The manifest does not declare an add-on id."
    return manifest


def parse_addons_xml(text: str) -> List[AddonManifest]:
    """Every ``<addon>`` in a repository's ``addons.xml``."""
    manifests: List[AddonManifest] = []
    for match in _ADDON_TAG_RE.finditer(text or ""):
        candidate = "<addon" + match.group(1) + ">" + match.group(2) + "</addon>"
        parsed = parse_addon_xml(candidate)
        if parsed.addon_id:
            manifests.append(parsed)
    return manifests

# ------------------------------------------------------------------ add-on state
@dataclass
class AddonState:
    addon_id: str
    name: str = ""
    version: str = ""
    kind: str = "other"
    installed: bool = False
    enabled: Optional[bool] = None
    dependencies: List[Tuple[str, str]] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    error: str = ""

    def status_text(self) -> str:
        if not self.installed:
            return "not installed"
        if self.enabled is None:
            return "installed (enabled state unknown)"
        return "enabled" if self.enabled else "installed, disabled"


def read_enabled_map(db_path: Path) -> Dict[str, bool]:
    """``{addonID: enabled}`` from a pulled copy of Kodi's Addons DB."""
    conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    try:
        return {str(addon): bool(enabled)
                for addon, enabled in conn.execute(
                    "select addonID, enabled from installed")}
    finally:
        conn.close()


def read_versions_map(db_path: Path) -> Dict[str, str]:
    """``{addonID: newest version}`` from the same DB copy."""
    conn = sqlite3.connect(f"file:{Path(db_path)}?mode=ro", uri=True)
    versions: Dict[str, str] = {}
    try:
        for addon, version in conn.execute("select addonID, version from addons"):
            if not addon:
                continue
            current = versions.get(addon, "")
            if not current or version_tuple(str(version)) > version_tuple(current):
                versions[addon] = str(version or "")
    finally:
        conn.close()
    return versions


# ------------------------------------------------------------- device primitives
def is_running(client) -> bool:
    return bool(client.shell(f"pidof {KODI_PACKAGE}", timeout=20).stdout.strip())


def _wait_stopped(client, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not is_running(client):
            return True
        time.sleep(1.0)
    return False


def stop_kodi(client) -> Tuple[bool, str]:
    """Stop Kodi so its files can be changed safely."""
    if not is_running(client):
        return True, "Kodi was not running."
    client.shell(f"am force-stop {KODI_PACKAGE}", timeout=60)
    if _wait_stopped(client):
        return True, "Kodi was stopped."
    return False, "Kodi did not stop when asked."


def start_kodi(client) -> Tuple[bool, str]:
    result = client.shell(
        f"monkey -p {KODI_PACKAGE} -c android.intent.category.LAUNCHER 1", timeout=60)
    text = (result.stdout or "") + (result.stderr or "")
    if "Events injected" in text or "Injected" in text:
        return True, "Kodi was asked to start."
    return False, f"The launch request was not accepted: {text.strip()[:200]}"


def log_size(client) -> int:
    kp = resolve_kodi_paths(client)
    text = client.shell(f"wc -c {kp.log} 2>/dev/null", timeout=30).stdout.strip()
    match = re.search(r"(\d+)", text)
    return int(match.group(1)) if match else 0


def log_since(client, offset: int) -> str:
    """Text appended to kodi.log after ``offset`` bytes, capped to a small window.

    Kodi's log grows to several megabytes on this device, and transferring it in
    full on every poll made verification take minutes.  Only the tail can contain
    a skin-load line, so the read is bounded.
    """
    kp = resolve_kodi_paths(client)
    start = max(offset, 0) + 1
    result = client.shell(
        f"tail -c +{start} {kp.log} 2>/dev/null | tail -c 262144", timeout=90)
    return result.stdout or ""


SKIN_LOAD_RE = re.compile(r"load skin from: .*/addons/(skin\.[A-Za-z0-9._\-]+)(?:/|\s|$)")
SKIN_LOADED_RE = re.compile(r"skin loaded", re.IGNORECASE)
SKIN_FAIL_RE = re.compile(
    r"(failed to load skin|skin .*not compatible|incompatible skin|"
    r"unable to load skin|skin .*could not be loaded)", re.IGNORECASE)


@dataclass
class SkinLoadReport:
    skin_id: str = ""
    loaded: bool = False
    failure: str = ""

    def summary(self) -> str:
        if self.failure:
            return f"Kodi reported a skin problem: {self.failure}"
        if self.skin_id and self.loaded:
            return f"Kodi loaded {self.skin_id}."
        if self.skin_id:
            return f"Kodi began loading {self.skin_id} but never confirmed it."
        return "Kodi did not log any skin load."


def parse_skin_load(text: str) -> SkinLoadReport:
    """Interpret the skin lines of a kodi.log fragment (pure, testable)."""
    report = SkinLoadReport()
    matches = list(SKIN_LOAD_RE.finditer(text or ""))
    if matches:
        last = matches[-1]
        report.skin_id = last.group(1)
        report.loaded = bool(SKIN_LOADED_RE.search(text[last.end():]))
    failure = SKIN_FAIL_RE.search(text or "")
    if failure:
        report.failure = _clean(failure.group(0))[:200]
        report.loaded = False
    return report


def verify_skin_active(client, log_offset: int, expected: str) -> Tuple[bool, str]:
    """Confirm from Kodi's own log that ``expected`` is the loaded skin."""
    report = parse_skin_load(log_since(client, log_offset))
    if report.failure:
        return False, report.summary()
    if report.skin_id != expected:
        return False, (f"Kodi reports '{report.skin_id or 'no skin'}' instead of "
                       f"'{expected}'. {report.summary()}")
    if not report.loaded:
        return False, report.summary()
    return True, report.summary()

# --------------------------------------------------------------------- installs
@dataclass
class InstallOutcome:
    ok: bool = False
    addon_id: str = ""
    version: str = ""
    detail: str = ""
    verified: bool = False
    files: int = 0
    enabled: Optional[bool] = None
    error: str = ""

    @property
    def status(self) -> str:
        if not self.ok:
            return "failed"
        return "verified" if self.verified else "installed-unverified"


def inspect_addon_zip(path: Path) -> AddonManifest:
    """Read an add-on package's manifest and file count without unpacking it."""
    try:
        with zipfile.ZipFile(Path(path)) as archive:
            names = archive.namelist()
            entry = next((name for name in names if name.endswith("/addon.xml")
                          or name == "addon.xml"), "")
            if not entry:
                manifest = AddonManifest()
                manifest.error = "The package has no addon.xml."
                return manifest
            text = archive.read(entry).decode("utf-8", "replace")
    except (zipfile.BadZipFile, OSError) as exc:
        manifest = AddonManifest()
        manifest.error = f"Not a readable add-on package: {exc}"
        return manifest
    manifest = parse_addon_xml(text)
    manifest.error = manifest.error if manifest.error else ""
    return manifest


def extract_addon_zip(zip_path: Path, staging_root: Path) -> Tuple[Optional[Path], str]:
    """Unpack a package safely and return the folder that holds its addon.xml."""
    staging_root = Path(staging_root)
    staging_root.mkdir(parents=True, exist_ok=True)
    root = staging_root.resolve()
    try:
        with zipfile.ZipFile(Path(zip_path)) as archive:
            for member in archive.infolist():
                target = (staging_root / member.filename).resolve()
                if not str(target).startswith(str(root)):
                    return None, f"The package contains an unsafe path: {member.filename}"
            archive.extractall(staging_root)
    except (zipfile.BadZipFile, OSError) as exc:
        return None, f"The package could not be unpacked: {exc}"
    candidates = [staging_root] + [item for item in staging_root.iterdir()
                                   if item.is_dir()]
    for candidate in candidates:
        if (candidate / "addon.xml").is_file():
            return candidate, ""
    return None, "The package does not contain an addon.xml at its root or one level in."


def guisettings_backup(client, backup_dir: Path) -> Tuple[Optional[Path], str]:
    """Copy the live guisettings.xml to the PC; never overwrites an earlier copy."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = backup_dir / f"kodi-guisettings-{stamp}.xml"
    if target.exists():
        target = backup_dir / f"kodi-guisettings-{stamp}-{int(time.time())}.xml"
    kp = resolve_kodi_paths(client)
    result = client.pull(kp.guisettings, target, timeout=120)
    if result.returncode != 0 or not target.exists():
        return None, f"guisettings.xml could not be copied: {result.stderr.strip()[:200]}"
    text = target.read_text(encoding="utf-8", errors="replace")
    if "<settings" not in text:
        return None, "The copied guisettings.xml does not look like a settings file."
    return target, f"Saved {target.name} ({len(text):,} characters)."


SKIN_SETTING_RE = re.compile(
    r'(<setting\s+id="lookandfeel\.skin"[^>]*>)([^<]*)(</setting>)')


def set_skin_in_settings(xml: str, skin_id: str) -> str:
    """Rewrite (or add) the ``lookandfeel.skin`` value in guisettings.xml.

    Strips stale attributes such as ``default="true"`` so Kodi 21 honors the
    selected skin instead of falling back to the built-in default.
    """
    replacement = f'<setting id="lookandfeel.skin">{skin_id}</setting>'
    if SKIN_SETTING_RE.search(xml or ""):
        return SKIN_SETTING_RE.sub(lambda _match: replacement, xml, count=1)
    if "</settings>" in (xml or ""):
        return xml.replace("</settings>", f"    {replacement}\n</settings>", 1)
    return xml


def write_guisettings(client, text: str) -> Tuple[bool, str]:
    """Replace guisettings.xml in place, keeping the app's ownership and inode."""
    stamp = int(time.time())
    local = Path(tempfile.gettempdir()) / f"guisettings-{stamp}.xml"
    local.write_text(text, encoding="utf-8")
    kp = resolve_kodi_paths(client)
    remote_tmp = f"{kp.home}/userdata/.guisettings-{stamp}.tmp"
    pushed = client.run(["push", str(local), remote_tmp], timeout=120)
    if pushed.returncode != 0:
        return False, f"The new settings could not be copied: {pushed.stderr.strip()[:200]}"
    try:
        written = client.shell(f"cat {remote_tmp} > {kp.guisettings}", timeout=60)
        if not written.ok:
            return False, f"The settings file could not be replaced: {written.summary(200)}"
    finally:
        client.shell(f"rm -f {remote_tmp}", timeout=30)
        local.unlink(missing_ok=True)
    size = client.shell(f"wc -c {kp.guisettings}", timeout=30).stdout.strip()
    match = re.search(r"(\d+)", size)
    if not match or int(match.group(1)) < 200:
        return False, "guisettings.xml is unexpectedly small after the write."
    return True, "guisettings.xml was replaced."

def gui_compatible(requires_gui: str, kodi_version: str) -> Tuple[bool, str]:
    required = gui_api_for(kodi_version)
    if not requires_gui:
        return True, "The package does not declare a GUI version."
    if not required:
        return False, f"Kodi {kodi_version} has no known GUI API level here."
    if compare_versions(requires_gui, required) > 0:
        return False, (f"It needs xbmc.gui {requires_gui} but Kodi {kodi_version} "
                       f"provides {required}.")
    return True, (f"It needs xbmc.gui {requires_gui}; Kodi {kodi_version} "
                  f"provides {required}.")


def pull_addons_db(client, workdir: Path) -> Optional[Path]:
    """Copy Kodi's Addons DB to the PC so its state can be read safely."""
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    target = workdir / "Addons33.db"
    kp = resolve_kodi_paths(client)
    result = client.pull(kp.addons_db, target, timeout=300)
    if result.returncode != 0 or not target.exists():
        return None
    return target


def read_addon_manifest(client, addon_id: str) -> AddonManifest:
    kp = resolve_kodi_paths(client)
    result = client.shell(f"cat {kp.addons}/{addon_id}/addon.xml 2>/dev/null",
                          timeout=45)
    if not result.stdout.strip():
        manifest = AddonManifest(addon_id=addon_id)
        manifest.error = "The add-on is not on the device (no addon.xml)."
        return manifest
    return parse_addon_xml(result.stdout)


def addon_states(client, workdir: Path,
                 addon_ids: Optional[Sequence[str]] = None) -> List[AddonState]:
    """Installed/enabled state for the named add-ons (or every installed one)."""
    db = pull_addons_db(client, workdir)
    enabled = read_enabled_map(db) if db else {}
    versions = read_versions_map(db) if db else {}
    if addon_ids is None:
        addon_ids = sorted(enabled)
    states: List[AddonState] = []
    for addon_id in addon_ids:
        state = AddonState(addon_id=addon_id, installed=addon_id in enabled,
                           enabled=enabled.get(addon_id),
                           version=versions.get(addon_id, ""))
        states.append(state)
    return states


def _wait_for_addon(client, workdir: Path, addon_id: str,
                    timeout: float = 75.0) -> Optional[bool]:
    """Poll Kodi's DB until it records the add-on; returns its enabled flag."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        db = pull_addons_db(client, workdir)
        if db is not None:
            enabled = read_enabled_map(db)
            if addon_id in enabled:
                return enabled[addon_id]
        time.sleep(4.0)
    return None


def install_addon_package(client, zip_path: Path, *, kodi_version: str = "",
                          workdir: Optional[Path] = None,
                          register_timeout: float = 75.0,
                          restart: bool = True) -> InstallOutcome:
    """Install a package file properly: unpack, place, let Kodi register it."""
    zip_path = Path(zip_path)
    outcome = InstallOutcome()
    manifest = inspect_addon_zip(zip_path)
    if manifest.error:
        outcome.error = manifest.error
        outcome.detail = f"{zip_path.name} was rejected: {manifest.error}"
        return outcome
    outcome.addon_id = manifest.addon_id
    outcome.version = manifest.version
    if manifest.requires_gui and kodi_version:
        compatible, reason = gui_compatible(manifest.requires_gui, kodi_version)
        if not compatible:
            outcome.error = reason
            outcome.detail = f"{manifest.addon_id} is not compatible: {reason}"
            return outcome
    temp_root = Path(tempfile.mkdtemp(prefix="kodi-addon-"))
    try:
        folder, error = extract_addon_zip(zip_path, temp_root)
        if folder is None:
            outcome.error = error
            outcome.detail = error
            return outcome
        files = sum(1 for _item in folder.rglob("*") if _item.is_file())
        outcome.files = files
        if restart:
            stopped, stop_message = stop_kodi(client)
            if not stopped:
                outcome.error = stop_message
                outcome.detail = stop_message
                return outcome
        kp = resolve_kodi_paths(client)
        if kp.permission_denied:
            ok_redir, redir_msg = setup_scoped_storage_redirect(client)
            if not ok_redir:
                outcome.error = redir_msg
                outcome.detail = redir_msg
                return outcome
            kp = resolve_kodi_paths(client)
            if kp.permission_denied:
                outcome.error = ("Fire OS 8 Scoped Storage still blocks Kodi data. "
                                 f"Check {XBMC_ENV_FILE} and MANAGE_EXTERNAL_STORAGE.")
                outcome.detail = outcome.error
                return outcome
            stop_kodi(client)
        client.shell(f"mkdir -p {kp.addons}", timeout=20)
        pushed = client.run(["push", str(folder), kp.addons + "/"], timeout=1800)
        if pushed.returncode != 0:
            outcome.error = f"The files could not be copied: {pushed.stderr.strip()[:200]}"
            outcome.detail = outcome.error
            return outcome
        placed = read_addon_manifest(client, manifest.addon_id)
        if placed.error:
            outcome.error = (f"The files were copied but {manifest.addon_id}/addon.xml "
                             "is not readable on the device.")
            outcome.detail = outcome.error
            return outcome
        outcome.ok = True
        outcome.detail = (f"{files} files placed in {kp.addons}/{manifest.addon_id} "
                          f"(version {placed.version or manifest.version}).")
        if not restart:
            return outcome
        start_kodi(client)
        enabled = _wait_for_addon(client, workdir or temp_root, manifest.addon_id,
                                  timeout=register_timeout)
        outcome.enabled = enabled
        outcome.verified = enabled is not None
        if enabled is None:
            outcome.detail += (" Kodi has not registered it yet; it will appear at the "
                               "next start.")
        elif enabled:
            outcome.detail += " Kodi reports it installed and enabled."
        else:
            outcome.detail += " Kodi reports it installed but disabled."
        return outcome
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)

@dataclass
class ActivateOutcome:
    ok: bool = False
    verified: bool = False
    skin_id: str = ""
    previous: str = ""
    detail: str = ""
    backup: Optional[Path] = None
    rolled_back: bool = False
    log_note: str = ""
    error: str = ""


def install_skin(client, zip_path: Path, *, kodi_version: str = "",
                 workdir: Optional[Path] = None,
                 register_timeout: float = 75.0) -> InstallOutcome:
    """Install a skin package; the caller activates it separately."""
    outcome = install_addon_package(client, zip_path, kodi_version=kodi_version,
                                    workdir=workdir,
                                    register_timeout=register_timeout)
    manifest = inspect_addon_zip(zip_path)
    if outcome.ok and manifest.kind != "skin":
        outcome.ok = False
        outcome.error = (f"{manifest.addon_id or Path(zip_path).name} is not a skin "
                         f"(it declares '{manifest.kind}'), so it was not treated as one.")
        outcome.detail = outcome.error
    return outcome


def restore_guisettings(client, backup: Path) -> Tuple[bool, str]:
    """Put a backed-up guisettings.xml back on the device."""
    backup = Path(backup)
    if not backup.exists():
        return False, f"The backup {backup} does not exist."
    text = backup.read_text(encoding="utf-8", errors="replace")
    if "<settings" not in text:
        return False, "The backup does not look like a guisettings file."
    stopped, message = stop_kodi(client)
    if not stopped:
        return False, message
    ok, write_message = write_guisettings(client, text)
    start_kodi(client)
    return ok, write_message


def uninstall_addon(client, addon_id: str, *, workdir: Path) -> InstallOutcome:
    """Remove an add-on folder; Kodi drops it from its database on next start."""
    outcome = InstallOutcome(addon_id=addon_id)
    if not addon_id or "/" in addon_id:
        outcome.error = "That is not a valid add-on id."
        outcome.detail = outcome.error
        return outcome
    stopped, stop_message = stop_kodi(client)
    if not stopped:
        outcome.error = stop_message
        outcome.detail = stop_message
        return outcome
    kp = resolve_kodi_paths(client)
    removed = client.shell(f"rm -rf {kp.addons}/{addon_id}", timeout=120)
    if not removed.ok:
        outcome.error = f"The add-on folder could not be removed: {removed.summary(200)}"
        outcome.detail = outcome.error
        return outcome
    outcome.ok = True
    outcome.detail = f"{addon_id} was removed from the device."
    start_kodi(client)
    outcome.verified = bool(read_addon_manifest(client, addon_id).error)
    if not outcome.verified:
        outcome.detail += " The files are still present."
    return outcome

# ----------------------------------------------------------------- dependencies
@dataclass
class DependencyReport:
    ok: bool = False
    required: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    installed: List[Tuple[str, str]] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    detail: str = ""

    def summary(self) -> str:
        if not self.required:
            return "This package declares no required dependencies."
        if not self.missing:
            return f"All {len(self.required)} required dependencies are installed."
        return (f"{len(self.missing)} of {len(self.required)} required dependencies "
                "are missing: " + ", ".join(self.missing))


_BUILTIN_ADDON_PREFIXES = ("xbmc.", "kodi.")


def is_builtin_addon(addon_id: str) -> bool:
    """True for Kodi virtual/built-in add-ons that are not installed from a repo."""
    return not addon_id or addon_id.startswith(_BUILTIN_ADDON_PREFIXES)


def missing_dependencies(manifest: AddonManifest,
                         enabled: Dict[str, bool]) -> List[str]:
    """Required non-builtin dependencies that Kodi does not have installed."""
    return [addon for addon in manifest.requires()
            if not is_builtin_addon(addon) and addon not in enabled]


def _collect_installed_dep_ids(client, root_manifest: AddonManifest,
                               installed_map: Dict[str, bool],
                               max_depth: int = 4) -> List[str]:
    """BFS-walk installed non-builtin dependencies of ``root_manifest``."""
    collected: List[str] = []
    seen = {root_manifest.addon_id} if root_manifest.addon_id else set()
    queue: List[Tuple[str, int]] = [
        (dep, 1) for dep in root_manifest.requires()
        if not is_builtin_addon(dep)
    ]
    while queue:
        dep_id, depth = queue.pop(0)
        if dep_id in seen or is_builtin_addon(dep_id):
            continue
        seen.add(dep_id)
        if dep_id not in installed_map:
            continue
        collected.append(dep_id)
        if depth >= max_depth:
            continue
        dep_manifest = read_addon_manifest(client, dep_id)
        if dep_manifest.error:
            continue
        for sub_dep in dep_manifest.requires():
            if sub_dep not in seen and not is_builtin_addon(sub_dep):
                queue.append((sub_dep, depth + 1))
    return collected


def ensure_dependencies(client, manifest: AddonManifest, branch: str, *,
                        fetch: Callable[[str], str] = http_text,
                        download_dir: Optional[Path] = None,
                        workdir: Optional[Path] = None,
                        kodi_version: str = "",
                        register_timeout: float = 75.0,
                        max_addons: int = 30) -> DependencyReport:
    """Install missing direct and transitive dependencies from Kodi's official repo."""
    direct_required = [a for a in manifest.requires() if not is_builtin_addon(a)]
    report = DependencyReport(required=direct_required)
    workdir = Path(workdir or tempfile.gettempdir())
    download_dir = Path(download_dir or workdir)
    download_dir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    db = pull_addons_db(client, workdir)
    enabled = read_enabled_map(db) if db else {}
    report.missing = missing_dependencies(manifest, enabled)

    queue: List[str] = list(direct_required)
    seen = {manifest.addon_id} if manifest.addon_id else set()
    known_installed = set(enabled.keys())
    stopped_for_batch = False
    last_installed_id = ""

    while queue:
        addon_id = queue.pop(0)
        if addon_id in seen or is_builtin_addon(addon_id):
            continue
        seen.add(addon_id)

        if addon_id in known_installed:
            dep_manifest = read_addon_manifest(client, addon_id)
            if not dep_manifest.error:
                for sub_dep in dep_manifest.requires():
                    if sub_dep not in seen and not is_builtin_addon(sub_dep):
                        queue.append(sub_dep)
            continue

        if len(report.installed) >= max_addons:
            report.failed.append(f"{addon_id}: not attempted (limit reached)")
            continue
        package, error = find_official_addon(addon_id, branch, fetch=fetch)
        if package is None:
            report.failed.append(f"{addon_id}: {error}")
            continue
        target = download_dir / package.filename
        if not (target.exists() and target.stat().st_size > 5_000):
            ok, download_error = http_download(package.url, target)
            if not ok:
                report.failed.append(f"{addon_id}: {download_error}")
                continue
        if not stopped_for_batch:
            stopped, stop_message = stop_kodi(client)
            if not stopped:
                report.failed.append(f"{addon_id}: {stop_message}")
                continue
            stopped_for_batch = True
        outcome = install_addon_package(client, target, kodi_version=kodi_version,
                                        workdir=workdir,
                                        register_timeout=register_timeout,
                                        restart=False)
        if outcome.ok:
            report.installed.append((addon_id, outcome.version))
            known_installed.add(addon_id)
            last_installed_id = addon_id
            pkg_manifest = inspect_addon_zip(target)
            if not pkg_manifest.error:
                for sub_dep in pkg_manifest.requires():
                    if sub_dep not in seen and not is_builtin_addon(sub_dep):
                        queue.append(sub_dep)
        else:
            report.failed.append(f"{addon_id}: {outcome.detail or outcome.error}")

    if stopped_for_batch:
        start_kodi(client)
        if last_installed_id:
            _wait_for_addon(client, workdir, last_installed_id,
                            timeout=register_timeout)

    db = pull_addons_db(client, workdir)
    still_missing = missing_dependencies(
        manifest, read_enabled_map(db) if db else {})
    report.missing = still_missing
    report.ok = not still_missing and not report.failed
    parts = [report.summary()]
    if report.installed:
        parts.append("Installed: " + ", ".join(
            f"{addon} {version}" for addon, version in report.installed))
    if report.failed:
        parts.append("Could not install: " + "; ".join(report.failed))
    report.detail = " ".join(parts)
    return report


def read_db_snapshot(client, workdir: Path, attempts: int = 3
                     ) -> Tuple[Dict[str, bool], Dict[str, str], str]:
    """A stable copy of Kodi's add-on database.

    Kodi rewrites ``Addons33.db`` while it runs, so a single ``adb pull`` can
    catch it mid-write and come back **empty**.  Only an empty or changing read is
    retried; a small but consistent database (a test device with two add-ons) is
    returned straight away, because retrying it would waste six seconds per call.
    """
    previous: Optional[Dict[str, bool]] = None
    reads = 0
    for attempt in range(max(1, attempts)):
        db = pull_addons_db(client, workdir)
        if db is None:
            continue
        reads = attempt + 1
        enabled = read_enabled_map(db)
        if enabled and previous is not None and len(enabled) == len(previous):
            return enabled, read_versions_map(db), f"stable after {reads} reads"
        previous = enabled
        if enabled:
            # A non-empty read is believable; one confirming read is enough.
            return enabled, read_versions_map(db), "single consistent read"
        time.sleep(2.0)
    if previous is None or not previous:
        return {}, {}, "the add-on database came back empty"
    return previous, {}, f"only an empty read was possible after {reads} attempt(s)"


def set_addons_enabled(client, addon_ids: Sequence[str], enabled: bool,
                       workdir: Path) -> Tuple[bool, str]:
    """Enable or disable one or more add-ons in one Addons33.db transaction.

    Kodi refuses to load a *disabled* skin (or a skin with disabled required
    dependencies), and it stores ``disabledReason`` as an integer in Kodi 21.
    Stopping Kodi before pulling/replacing the DB and removing stale WAL/SHM/
    journal files guarantees the new state sticks when Kodi restarts.
    """
    targets = list(dict.fromkeys(aid for aid in addon_ids if aid))
    if not targets:
        return True, "No add-ons needed updating."
    workdir = Path(workdir)
    probe_db = pull_addons_db(client, workdir)
    if probe_db is None:
        return False, "Kodi's add-on database could not be read."
    probe_map = read_enabled_map(probe_db)
    present = [aid for aid in targets if aid in probe_map]
    if not present:
        if len(targets) == 1:
            return False, f"{targets[0]} is not installed, so it cannot be enabled."
        return False, "None of the requested add-ons are installed."

    stopped, message = stop_kodi(client)
    if not stopped:
        return False, message

    db = pull_addons_db(client, workdir)
    if db is None:
        return False, "Kodi's add-on database could not be read."
    enabled_val = 1 if enabled else 0
    reason_val = 0 if enabled else 1
    updated: List[str] = []
    conn = sqlite3.connect(db)
    try:
        for aid in targets:
            row = conn.execute("select enabled from installed where addonID = ?",
                               (aid,)).fetchone()
            if row is None:
                continue
            try:
                conn.execute(
                    "update installed set enabled = ?, disabledReason = ? "
                    "where addonID = ?",
                    (enabled_val, reason_val, aid),
                )
            except sqlite3.OperationalError:
                # Older databases have no disabledReason column.
                conn.execute(
                    "update installed set enabled = ? where addonID = ?",
                    (enabled_val, aid),
                )
            updated.append(aid)
        conn.commit()
    finally:
        conn.close()
    if not updated:
        return False, f"{targets[0]} is not installed, so it cannot be enabled."

    local = Path(tempfile.gettempdir()) / f"Addons33-{int(time.time())}.db"
    shutil.copyfile(db, local)
    kp = resolve_kodi_paths(client)
    remote_tmp = f"{kp.home}/userdata/Database/.Addons33-{int(time.time())}.tmp"
    pushed = client.run(["push", str(local), remote_tmp], timeout=300)
    if pushed.returncode != 0:
        local.unlink(missing_ok=True)
        return False, f"The database could not be copied: {pushed.stderr.strip()[:200]}"
    try:
        written = client.shell(f"cat {remote_tmp} > {kp.addons_db}", timeout=120)
        if not written.ok:
            return False, f"The database could not be replaced: {written.summary(200)}"
        client.shell(
            f"rm -f {kp.addons_db}-wal {kp.addons_db}-shm {kp.addons_db}-journal 2>/dev/null",
            timeout=30,
        )
    finally:
        client.shell(f"rm -f {remote_tmp}", timeout=30)
        local.unlink(missing_ok=True)
    start_kodi(client)
    check = pull_addons_db(client, workdir)
    state = read_enabled_map(check) if check else {}
    mismatched = [aid for aid in updated if state.get(aid) is not enabled]
    verb = "enabled" if enabled else "disabled"
    opposite = "disabled" if enabled else "enabled"
    if not mismatched:
        if len(updated) == 1:
            return True, f"{updated[0]} is now {verb} according to Kodi's database."
        return True, f"{len(updated)} add-on(s) are now {verb} according to Kodi's database."
    if len(mismatched) == 1 and len(updated) == 1:
        return False, f"Kodi still reports {mismatched[0]} as {opposite}."
    return False, f"Kodi still reports {len(mismatched)} add-on(s) as {opposite}: {', '.join(mismatched)}."


def set_addon_enabled(client, addon_id: str, enabled: bool,
                      workdir: Path) -> Tuple[bool, str]:
    """Enable or disable an add-on the way Kodi does, with the database safely replaced."""
    return set_addons_enabled(client, [addon_id], enabled, workdir)


def activate_skin(client, skin_id: str, *, backup_dir: Path,
                  wait_seconds: float = 150.0, rollback: bool = True) -> ActivateOutcome:
    """Make ``skin_id`` the active skin and prove it from Kodi's own log."""
    outcome = ActivateOutcome(skin_id=skin_id)
    manifest = read_addon_manifest(client, skin_id)
    if manifest.error or manifest.kind != "skin":
        outcome.error = (manifest.error or
                         f"{skin_id} is not a skin add-on on this device.")
        outcome.detail = outcome.error
        return outcome
    database = pull_addons_db(client, Path(backup_dir))
    installed_map = read_enabled_map(database) if database else {}
    missing = missing_dependencies(manifest, installed_map)
    if missing:
        outcome.error = ("Refusing to activate: required dependencies are missing ("
                         + ", ".join(missing) + "). Install them first, then activate.")
        outcome.detail = outcome.error
        return outcome
    dep_ids = _collect_installed_dep_ids(client, manifest, installed_map)
    to_enable = [aid for aid in ([skin_id] + dep_ids)
                 if installed_map.get(aid) is False]
    if to_enable:
        # Kodi refuses to load a disabled skin or one with disabled required
        # dependencies, so enable all of them in a single transaction first.
        enabled_ok, enable_message = set_addons_enabled(client, to_enable, True,
                                                        Path(backup_dir))
        outcome.detail = enable_message
        if not enabled_ok:
            outcome.error = ("The skin or its dependencies are disabled, and enabling "
                             f"them failed: {enable_message}")
            return outcome
        time.sleep(3.0)
    backup, backup_message = guisettings_backup(client, backup_dir)
    outcome.backup = backup
    if backup is None:
        outcome.error = ("Refusing to change the skin without a readable settings "
                         f"backup: {backup_message}")
        outcome.detail = outcome.error
        return outcome
    stopped, stop_message = stop_kodi(client)
    if not stopped:
        outcome.error = stop_message
        outcome.detail = stop_message
        return outcome
    kp = resolve_kodi_paths(client)
    local_copy = Path(tempfile.gettempdir()) / f"guisettings-live-{int(time.time())}.xml"
    pulled = client.pull(kp.guisettings, local_copy, timeout=120)
    if pulled.returncode != 0 or not local_copy.exists():
        outcome.error = "guisettings.xml could not be read before the change."
        outcome.detail = outcome.error
        return outcome
    original = local_copy.read_text(encoding="utf-8", errors="replace")
    local_copy.unlink(missing_ok=True)
    outcome.previous = parse_active_skin(original)
    has_default_attr = bool(re.search(
        r'<setting\s+id="lookandfeel\.skin"[^>]*default="true"', original))
    if outcome.previous == skin_id and not has_default_attr:
        # Already configured (without default="true") and enabled: confirm it is
        # really loaded instead of rewriting settings for nothing.
        outcome.detail = (f"{skin_id} is already the configured skin; checking that "
                          "Kodi has it loaded.")
        ok, note = verify_skin_active(client, 0, skin_id)
        outcome.verified = ok
        outcome.ok = ok
        outcome.log_note = note
        outcome.detail += " " + note
        if ok:
            start_kodi(client)
            return outcome
        if not rollback:
            outcome.error = note
            return outcome
    updated = set_skin_in_settings(original, skin_id)
    if updated == original and outcome.previous != skin_id:
        outcome.error = "The skin setting could not be written into guisettings.xml."
        outcome.detail = outcome.error
        return outcome
    written, write_message = write_guisettings(client, updated)
    if not written:
        outcome.error = write_message
        outcome.detail = write_message
        return outcome
    # Archive the old log while Kodi is stopped so the new launch starts at byte 0;
    # keep prev_head as a fallback for log rotation even when the new log >= old size.
    prev_head = client.shell(f"head -n 1 {kp.log} 2>/dev/null", timeout=15).stdout.strip()
    client.shell(f"mv -f {kp.log} {kp.home}/temp/kodi.old.log 2>/dev/null", timeout=15)
    offset = log_size(client)
    started, start_message = start_kodi(client)
    if not started:
        outcome.error = start_message
        outcome.detail = start_message
        return outcome
    verified = False
    note = ""
    wrong_skin_polls = 0
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        time.sleep(6.0)
        current = log_size(client)
        if current < offset:      # Kodi rotated kodi.log when it started
            offset = 0
        elif offset > 0 and prev_head:
            new_head = client.shell(
                f"head -n 1 {kp.log} 2>/dev/null", timeout=15).stdout.strip()
            if new_head and new_head != prev_head:
                offset = 0
        chunk = log_since(client, offset)
        report = parse_skin_load(chunk)
        if report.failure:
            note = report.summary()
            break
        if report.skin_id == skin_id and report.loaded:
            note = report.summary()
            verified = True
            break
        if report.skin_id != skin_id:
            note = (f"Kodi reports '{report.skin_id or 'no skin'}' instead of "
                    f"'{skin_id}'. {report.summary()}")
            if report.skin_id and report.loaded:
                wrong_skin_polls += 1
                if wrong_skin_polls >= 2:
                    break
        else:
            note = report.summary()
        if offset == 0 and current:
            # Keep the window small: only the newest lines are re-read.
            offset = max(0, current - 262144)
    outcome.verified = verified
    outcome.log_note = note
    if verified:
        outcome.ok = True
        outcome.detail = (f"{skin_id} is active. {note} Previous skin: "
                          f"{outcome.previous or 'unknown'}.")
        return outcome
    outcome.error = note or "Kodi did not confirm the new skin."
    outcome.detail = f"Activation was not confirmed: {outcome.error}"
    if rollback and outcome.previous:
        restored, restore_message = restore_guisettings(client, backup)
        outcome.rolled_back = restored
        outcome.detail += (f" The previous skin was restored from the backup "
                           f"({restore_message}).")
    return outcome

@dataclass
class DashboardFacts:
    """What exists on the device that a dashboard could actually be built from."""

    active_skin: str = ""
    installed_skins: List[str] = field(default_factory=list)
    enabled_by_kind: Dict[str, List[str]] = field(default_factory=dict)
    inspected: int = 0
    notes: List[str] = field(default_factory=list)

    def sources(self, kind: str) -> List[str]:
        return list(self.enabled_by_kind.get(kind, []))

    def menu_rows(self) -> List[Tuple[str, str]]:
        """The requested menus with the real source that could feed each one."""
        video = self.sources("video") + self.sources("torrent")
        live = self.sources("live-tv")
        rows: List[Tuple[str, str]] = []
        rows.append(("HOME", "widgets come from the skin; candidate sources: "
                     + (", ".join(video[:3]) or "none installed")))
        for menu in ("MOVIES", "TV SHOWS", "SEARCH"):
            rows.append((menu, f"candidate source: {video[0]}" if video
                         else "no enabled video add-on"))
        rows.append(("LIVE TV", f"candidate source: {live[0]}" if live
                     else "no enabled live-TV add-on"))
        rows.append(("FAVORITES", "Kodi favourites (skin menu)"))
        rows.append(("ADD-ONS", "Kodi add-on browser"))
        rows.append(("SETTINGS", "Kodi settings"))
        return rows


DASHBOARD_KINDS = ("video", "torrent", "live-tv", "subtitles", "metadata")


def dashboard_facts(client, workdir: Path, limit: int = 60) -> DashboardFacts:
    """Inspect the device for the add-ons a dashboard could be built on."""
    facts = DashboardFacts()
    enabled, _versions, note = read_db_snapshot(client, workdir)
    if not enabled:
        facts.notes.append(f"Kodi's add-on database could not be read ({note}).")
        return facts
    facts.notes.append(f"Add-on database: {note}.")
    active, _error = read_active_skin(client)
    facts.active_skin = active
    facts.installed_skins = installed_skins(client)
    kp = resolve_kodi_paths(client)
    addon_dir = client.shell(f"ls {kp.addons} 2>/dev/null", timeout=45).stdout
    names = [line.strip() for line in addon_dir.splitlines()
             if line.strip() and not line.strip().startswith("packages")]
    inspected = 0
    for addon_id in names:
        if not enabled.get(addon_id):
            continue
        manifest = read_addon_manifest(client, addon_id)
        inspected += 1
        if manifest.error or manifest.kind not in DASHBOARD_KINDS:
            if inspected >= limit:
                break
            continue
        facts.enabled_by_kind.setdefault(manifest.kind, []).append(addon_id)
        if inspected >= limit:
            break
    facts.inspected = inspected
    if not any(facts.enabled_by_kind.values()):
        facts.notes.append("No enabled video, torrent, live-TV, subtitle or metadata "
                           "add-on was found, so no dashboard source can be wired yet.")
    facts.notes.append("Menu and widget layouts belong to the skin; the manager "
                       "reports the sources and leaves the layout to the skin's own "
                       "settings.")
    return facts


# ------------------------------------------- top working skins & queue push
def preview_working_skins(branch: str = "omega",
                          *, include_defaults: bool = False) -> List[Dict[str, object]]:
    """Build the curated top working skins list without touching network or device."""
    rows: List[Dict[str, object]] = []
    for addon_id in SKIN_PREFERENCE:
        if not include_defaults and addon_id == "skin.estouchy":
            continue
        rows.append({
            "addon": addon_id,
            "title": SKIN_TITLES.get(addon_id, addon_id),
            "description": SKIN_DESCRIPTIONS.get(addon_id, "Official Kodi repository skin"),
            "version": "",
            "installed": False,
            "active": False,
            "compatible": True,
            "reason": f"Official Kodi '{branch}' skin",
            "source": "official Kodi repository",
            "repo_status": "Official Repo" if addon_id != "skin.estuary" else "Built-in Default",
            "branch": branch,
        })
    return rows


def list_working_skins(
    client,
    *,
    fetch: Callable[[str], str] = http_text,
    branch_override: str = "",
) -> Tuple[KodiInstall, str, List[Dict[str, object]]]:
    """Return ``(install, branch, skin_rows)`` verified against official mirror."""
    connected = bool(getattr(client, "serial", None))
    install = detect(client) if connected else KodiInstall()
    branch = branch_override or (branch_for(install.version_name) if install.installed else "") or "omega"

    offline = False
    try:
        index = fetch(ADDONS_INDEX.format(branch=branch))
        available = set(parse_skin_index(index))
    except Exception:  # noqa: BLE001 - offline falls back cleanly to curated list
        available = set(SKIN_PREFERENCE)
        offline = True

    installed: List[str] = []
    active = ""
    if connected and install.installed:
        installed = installed_skins(client)
        active, _err = read_active_skin(client)

    ordered: List[str] = []
    seen = set()
    for addon_id in SKIN_PREFERENCE:
        if addon_id == "skin.estouchy" and addon_id not in installed:
            continue
        if addon_id in available or addon_id in installed or addon_id == "skin.estuary":
            ordered.append(addon_id)
            seen.add(addon_id)
    # Include any extra skins already installed on the device.
    for addon_id in installed:
        if addon_id not in seen:
            ordered.append(addon_id)
            seen.add(addon_id)

    rows: List[Dict[str, object]] = []
    for addon_id in ordered:
        is_installed = addon_id in installed
        version = ""
        compatible = True
        reason = f"Official Kodi '{branch}' skin"
        if connected and install.installed and is_installed:
            manifest = read_addon_manifest(client, addon_id)
            version = manifest.version
            compatible, reason = gui_compatible(manifest.requires_gui, install.version_name)
        elif offline:
            reason = "Cached curated list (mirror unreachable)"
        repo_status = (
            "Built-in Default" if addon_id == "skin.estuary"
            else ("Cached (offline)" if offline else "Working \u00b7 Official Repo")
        )
        rows.append({
            "addon": addon_id,
            "title": SKIN_TITLES.get(addon_id, addon_id),
            "description": SKIN_DESCRIPTIONS.get(addon_id, "Official Kodi repository skin"),
            "version": version,
            "installed": is_installed,
            "active": addon_id == active,
            "compatible": compatible,
            "reason": reason,
            "source": "official Kodi repository",
            "repo_status": repo_status,
            "branch": branch,
        })
    return install, branch, rows


@dataclass
class SkinPushReport:
    ok: bool = False
    installed: List[Tuple[str, str]] = field(default_factory=list)
    dependencies_installed: List[Tuple[str, str]] = field(default_factory=list)
    activated_skin: str = ""
    activation_verified: bool = False
    backup_path: Optional[Path] = None
    errors: List[str] = field(default_factory=list)
    log_lines: List[str] = field(default_factory=list)

    def summary(self) -> str:
        parts: List[str] = []
        if self.installed:
            names = ", ".join(f"{SKIN_TITLES.get(aid, aid)} {ver}".strip() for aid, ver in self.installed)
            parts.append(f"Installed {len(self.installed)} skin(s): {names}")
        if self.dependencies_installed:
            parts.append(f"{len(self.dependencies_installed)} dependency(ies) installed")
        if self.activated_skin:
            state = "verified active" if self.activation_verified else "activation unverified"
            parts.append(f"{SKIN_TITLES.get(self.activated_skin, self.activated_skin)} ({state})")
        if self.errors:
            parts.append(f"{len(self.errors)} error(s)")
        return "; ".join(parts) or "Nothing was pushed."


def push_skin_update_queue(
    client,
    skin_ids: Sequence[str],
    *,
    activate_skin_id: str = "",
    kodi_version: str = "",
    branch: str = "",
    download_dir: Path,
    backup_dir: Path,
    fetch: Callable[[str], str] = http_text,
    download: Callable[[str, Path], Tuple[bool, str]] = http_download,
    progress: Optional[Callable[[str], None]] = None,
    register_timeout: float = 75.0,
) -> SkinPushReport:
    """Download, install, resolve dependencies, and optionally activate queued Kodi skins."""
    report = SkinPushReport()

    def note(message: str) -> None:
        report.log_lines.append(message)
        if progress:
            progress(message)

    unique_ids = list(dict.fromkeys(s.strip() for s in skin_ids if s and s.strip()))
    if not unique_ids:
        report.errors.append("No Kodi skins were queued.")
        note("Nothing to push — queue is empty.")
        return report

    if not kodi_version or not branch:
        install = detect(client)
        if not install.installed:
            msg = install.error or "Kodi (org.xbmc.kodi) is not installed on this Fire TV."
            report.errors.append(msg)
            note(msg)
            return report
        kodi_version = kodi_version or install.version_name
        branch = branch or branch_for(kodi_version)

    if not branch:
        msg = f"Kodi version '{kodi_version}' does not map to an official add-on branch."
        report.errors.append(msg)
        note(msg)
        return report

    download_dir = Path(download_dir)
    backup_dir = Path(backup_dir)
    download_dir.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)

    kp = resolve_kodi_paths(client)
    if kp.permission_denied:
        note(
            f"Fire OS 8 Scoped Storage blocks {KODI_FILES} \u2014 enabling Kodi "
            f"xbmc_env.properties redirect to {RELOCATED_KODI_FILES}\u2026"
        )
        ok_redir, redir_msg = setup_scoped_storage_redirect(client, progress=note)
        if not ok_redir:
            report.errors.append(redir_msg)
            note(f"ERROR: {redir_msg}")
            return report
        note(redir_msg)

    note("Backing up Kodi guisettings.xml before pushing skins\u2026")
    backup_path, backup_msg = guisettings_backup(client, backup_dir)
    if backup_path is not None:
        report.backup_path = backup_path
        note(f"Backup saved: {backup_path.name}")
    else:
        note(f"Backup note: {backup_msg}")

    installed_ids: List[str] = []
    for addon_id in unique_ids:
        title = SKIN_TITLES.get(addon_id, addon_id)
        note(f"Looking up {title} ({addon_id}) in Kodi '{branch}' repo\u2026")
        pkg, err = find_official_addon(addon_id, branch, fetch=fetch)
        if pkg is None:
            report.errors.append(f"{addon_id}: {err}")
            note(f"ERROR: {err}")
            continue

        target = download_dir / pkg.filename
        if not (target.exists() and target.stat().st_size > 50_000):
            note(f"Downloading {pkg.filename}\u2026")
            ok, dl_err = download(pkg.url, target)
            if not ok:
                report.errors.append(f"{addon_id}: {dl_err}")
                note(f"ERROR downloading {pkg.filename}: {dl_err}")
                continue
        else:
            note(f"Using cached {pkg.filename}")

        manifest = inspect_addon_zip(target)
        if manifest.error:
            report.errors.append(f"{addon_id}: {manifest.error}")
            note(f"ERROR inspecting {pkg.filename}: {manifest.error}")
            continue

        note(f"Pushing {title} {pkg.version} to Fire TV Cube\u2026")
        outcome = install_skin(
            client, target, kodi_version=kodi_version, workdir=backup_dir,
            register_timeout=register_timeout,
        )
        if not outcome.ok:
            msg = outcome.detail or outcome.error or "install failed"
            report.errors.append(f"{addon_id}: {msg}")
            note(f"ERROR installing {title}: {msg}")
            continue
        report.installed.append((addon_id, outcome.version or pkg.version))
        installed_ids.append(addon_id)
        note(f"Installed {title} {outcome.version or pkg.version}")

        if manifest.requires():
            note(f"Checking official dependencies for {title}\u2026")
            dep_report = ensure_dependencies(
                client, manifest, branch, fetch=fetch, download_dir=download_dir,
                workdir=backup_dir, kodi_version=kodi_version,
                register_timeout=register_timeout,
            )
            report.dependencies_installed.extend(dep_report.installed)
            if dep_report.installed:
                note("Dependencies installed: " + ", ".join(a for a, _v in dep_report.installed))
            if dep_report.failed:
                note("Dependency note: " + "; ".join(dep_report.failed))

    if activate_skin_id and activate_skin_id in installed_ids:
        title = SKIN_TITLES.get(activate_skin_id, activate_skin_id)
        note(f"Activating {title} and verifying in kodi.log\u2026")
        act = activate_skin(client, activate_skin_id, backup_dir=backup_dir)
        report.activated_skin = activate_skin_id
        report.activation_verified = bool(act.ok and act.verified)
        if report.activation_verified:
            note(f"Activated and verified {title}!")
        else:
            msg = act.detail or act.error or "activation could not be verified"
            report.errors.append(f"activate {activate_skin_id}: {msg}")
            note(f"Activation warning: {msg}")

    report.ok = bool(report.installed) and not report.errors
    return report

# --END--