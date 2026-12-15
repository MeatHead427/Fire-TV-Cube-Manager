"""SIDELOAD catalog: featured streaming applications, resolution and safety.

Design rules
------------
* Nothing here invents a download link.  An application declares an *official
  source* and a *resolution strategy*; the newest compatible version is worked
  out when the catalog is refreshed, not baked into the code.
* Every package is validated after download (package id, ABI, minimum API,
  signature block) before the user is asked to approve an install.
* Applications that are distributed only through a store are reported as such.
  The manager then opens the store listing on the television instead of
  pretending there is an APK to fetch.
* Add-ons and skins are declared per application as *capabilities*.  An
  application that has no add-ons gets a clear message, never a fake button.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import kodi, paths
from .apkmeta import ApkInfo, inspect_apk

log = logging.getLogger(__name__)

GREEN = "green"
BLUE = "blue"
YELLOW = "yellow"
RED = "red"
GRAY = "gray"

STATUS_LABELS = {
    GREEN: "Installed and verified",
    BLUE: "Available for installation",
    YELLOW: "Configuration required",
    RED: "Installation or verification failed",
    GRAY: "Unsupported or unavailable",
}

CATALOG_FILE = paths.ROOT / "catalog" / "streaming-apps.json"
#: 2 = ten applications (1.3.0); 3 = eleven applications (1.6.1, NOVA Video
#: Player).  A saved file from an older install is upgraded in place: existing
#: entries keep any local edits, and new entries are appended.
CATALOG_VERSION = 3

USER_AGENT = "FireTVCubeManager/1.3 (+official-sources)"

#: Hosts this module may read. Everything else is refused, so a catalog entry
#: cannot be pointed at an arbitrary server without editing this list.
ALLOWED_HOSTS = (
    "stremio.com", "www.stremio.com", "dl.strem.io",
    "mirrors.kodi.tv",
    "tubitv.com", "www.tubitv.com",
    "pluto.tv", "www.pluto.tv",
    "plex.tv", "www.plex.tv",
    "get.videolan.org",
    "github.com", "objects.githubusercontent.com",
    "repo.jellyfin.org",
    "f-droid.org",
)


def http_text(url: str, timeout: float = 30) -> str:
    """Read an official page (https only, allow-listed hosts)."""
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    if not url.lower().startswith("https://") or host not in ALLOWED_HOSTS:
        raise ValueError(f"Refusing to read an unapproved URL: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


# ---------------------------------------------------------------------- entries
@dataclass
class AppEntry:
    """One featured application, as data (refreshable without a rebuild)."""

    key: str
    name: str
    package: str
    tagline: str
    description: str
    content: List[str] = field(default_factory=list)
    vendor: str = ""
    resolution: str = "manual"          # kodi_mirror | html_asset | appstore | manual
    source_url: str = ""
    source_label: str = ""
    checked: str = ""                   # ISO date of the research
    supports_addons: bool = False
    supports_skins: bool = False
    supports_settings: bool = False
    supports_torrent: bool = False
    supports_downloads: bool = False
    supports_local_media: bool = False
    supports_live_tv: bool = False
    supports_subtitles: bool = False
    addon_kind: str = ""                # kodi_repository | stremio_manifest | ""
    account: str = "none"               # none | optional | required
    package_aliases: List[str] = field(default_factory=list)
    components: List[Dict[str, object]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def content_text(self) -> str:
        return ", ".join(self.content)

    @property
    def addon_support_text(self) -> str:
        if not self.supports_addons:
            return "No external add-ons"
        if self.addon_kind == "kodi_repository":
            return "Add-on repositories (official)"
        if self.addon_kind == "stremio_manifest":
            return "Manifest-based add-ons"
        return "Yes"

    @property
    def skin_support_text(self) -> str:
        if self.supports_skins:
            return "Full skins (Kodi)"
        if self.supports_settings:
            return "Built-in appearance settings"
        return "No theming"

    def to_dict(self) -> Dict[str, object]:
        return {
            "key": self.key, "name": self.name, "package": self.package,
            "tagline": self.tagline, "description": self.description,
            "content": list(self.content), "vendor": self.vendor,
            "resolution": self.resolution, "source_url": self.source_url,
            "source_label": self.source_label, "checked": self.checked,
            "supports_addons": self.supports_addons,
            "supports_skins": self.supports_skins,
            "supports_settings": self.supports_settings,
            "supports_torrent": self.supports_torrent,
            "supports_downloads": self.supports_downloads,
            "supports_local_media": self.supports_local_media,
            "supports_live_tv": self.supports_live_tv,
            "supports_subtitles": self.supports_subtitles,
            "addon_kind": self.addon_kind, "account": self.account,
            "package_aliases": list(self.package_aliases),
            "components": [dict(item) for item in self.components],
            "notes": list(self.notes),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "AppEntry":
        return cls(
            key=str(data.get("key", "")),
            name=str(data.get("name", "")),
            package=str(data.get("package", "")),
            tagline=str(data.get("tagline", "")),
            description=str(data.get("description", "")),
            content=[str(item) for item in data.get("content", [])],
            vendor=str(data.get("vendor", "")),
            resolution=str(data.get("resolution", "manual")),
            source_url=str(data.get("source_url", "")),
            source_label=str(data.get("source_label", "")),
            checked=str(data.get("checked", "")),
            supports_addons=bool(data.get("supports_addons", False)),
            supports_skins=bool(data.get("supports_skins", False)),
            supports_settings=bool(data.get("supports_settings", False)),
            supports_torrent=bool(data.get("supports_torrent", False)),
            supports_downloads=bool(data.get("supports_downloads", False)),
            supports_local_media=bool(data.get("supports_local_media", False)),
            supports_live_tv=bool(data.get("supports_live_tv", False)),
            supports_subtitles=bool(data.get("supports_subtitles", False)),
            addon_kind=str(data.get("addon_kind", "")),
            account=str(data.get("account", "none")),
            package_aliases=[str(item) for item in data.get("package_aliases", [])],
            components=[dict(item) for item in data.get("components", [])
                        if isinstance(item, dict)],
            notes=[str(item) for item in data.get("notes", [])],
        )


DEFAULTS: List[Dict[str, object]] = [
    {
        "key": "stremio",
        "name": "Stremio",
        "package": "com.stremio.one",
        "tagline": "Movies, series and media discovery with add-on catalogs",
        "description": (
            "Stremio presents catalogue, metadata and subtitle sources as add-ons. "
            "The Android TV build plays the sources your own add-ons provide, "
            "including torrent-based workflows you configure yourself."),
        "content": ["Movies", "TV series", "Discovery", "Add-on catalogs"],
        "vendor": "Stremio",
        "resolution": "html_asset",
        "source_url": "https://www.stremio.com/downloads",
        "source_label": "stremio.com official downloads (Android TV section)",
        "checked": "2026-12-13",
        "supports_addons": True,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "stremio_manifest",
        "account": "optional",
        "notes": [
            "The official Android TV page lists separate ARM / ARM64 / x86 APKs; "
            "this Cube needs the 32-bit ARM build.",
            "The Android TV build has no custom-skin mechanism, only its own "
            "appearance settings.",
        ],
    },
    {
        "key": "kodi",
        "name": "Kodi",
        "package": "org.xbmc.kodi",
        "tagline": "Fully customisable entertainment dashboard",
        "description": (
            "Kodi is the dashboard: skins, menus, widgets, metadata, live TV and "
            "repository add-ons. This card reuses the Kodi engine already in the "
            "application (version check, backup, skin verification)."),
        "content": ["Movies", "TV series", "Live TV", "Music", "Add-ons", "Skins"],
        "vendor": "XBMC Foundation",
        "resolution": "kodi_mirror",
        "source_url": "https://mirrors.kodi.tv/releases/android/",
        "source_label": "mirrors.kodi.tv official releases",
        "checked": "2026-12-13",
        "supports_addons": True,
        "supports_skins": True,
        "supports_settings": True,
        "addon_kind": "kodi_repository",
        "account": "none",
        "notes": [
            "Stable builds only; alpha/beta/rc are never offered.",
            "Skins come from Kodi's own add-on repository for the installed branch.",
        ],
    },
    {
        "key": "tubi",
        "name": "Tubi",
        "package": "com.tubitv",
        "tagline": "Free movies and television with ads",
        "description": (
            "Tubi is a free, ad-supported film and series service. It is "
            "distributed through app stores; the manager opens the Fire TV "
            "Appstore listing or installs an APK file you supply."),
        "content": ["Free movies", "TV series", "Live news"],
        "vendor": "Tubi, Inc.",
        "resolution": "appstore",
        "source_url": "https://tubitv.com/",
        "source_label": "tubitv.com (Fire TV Appstore listing)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": False,
        "addon_kind": "",
        "account": "optional",
        "notes": [
            "The developer publishes no APK file; the Appstore listing is the "
            "supported route.",
            "Watchlists live inside the app and cannot be managed over ADB.",
        ],
    },
    {
        "key": "pluto",
        "name": "Pluto TV",
        "package": "tv.pluto.android",
        "tagline": "Free live television channels on demand",
        "description": (
            "Pluto TV offers free, ad-supported live channels. It is distributed "
            "through app stores; the manager opens the store listing on the "
            "television or installs an APK you supply."),
        "content": ["Live TV", "Free movies", "On-demand channels"],
        "vendor": "Pluto Inc.",
        "resolution": "appstore",
        "source_url": "https://pluto.tv/",
        "source_label": "pluto.tv (Fire TV Appstore listing)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": False,
        "addon_kind": "",
        "account": "optional",
        "notes": [
            "Favourites are stored in the app; there is no add-on or theme system.",
        ],
    },
    {
        "key": "plex",
        "name": "Plex",
        "package": "com.plexapp.android",
        "tagline": "Personal media libraries, free streaming and live TV",
        "description": (
            "The Plex client for Android TV connects to your own media server or "
            "the free Plex catalogue. Sign-in is required for a library; server "
            "plug-ins are a server feature, not an app add-on."),
        "content": ["Personal libraries", "Free movies", "Live TV", "Music"],
        "vendor": "Plex, Inc.",
        "resolution": "appstore",
        "source_url": "https://www.plex.tv/media-server-downloads/",
        "source_label": "plex.tv downloads (client app is store-distributed)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "required",
        "notes": [
            "Plex plug-ins belong to the media server, so they are not offered as "
            "Fire TV app add-ons.",
            "Sign-in happens in the app; the manager never asks for credentials.",
        ],
    },
    {
        "key": "vlc",
        "name": "VLC for Android",
        "package": "org.videolan.vlc",
        "tagline": "Plays almost any file, local or on your network",
        "description": (
            "VLC plays downloaded films and episodes, network shares, SMB/UPnP "
            "servers and almost every codec without extra components. It has no "
            "add-on or skin system; configuration is subtitle, audio and playback "
            "settings inside the app."),
        "content": ["Local video", "Network shares", "Downloads", "Subtitles"],
        "vendor": "VideoLAN",
        "resolution": "html_asset",
        "source_url": "https://get.videolan.org/vlc-android/last/",
        "source_label": "get.videolan.org official Android builds",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "none",
        "package_aliases": [],
        "components": [
            {"name": "Playback engine", "category": "Required components",
             "version": "bundled",
             "description": "Bundled libVLC; no external codec pack is needed.",
             "compatible": "Yes", "status": "included", "source": "app",
             "dependencies": [], "verified": "2026-12-13", "action": "none"},
            {"name": "Subtitle download", "category": "Subtitles",
             "version": "built in",
             "description": "OpenSubtitles lookup from inside the player.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
            {"name": "Network browsing", "category": "Streaming sources",
             "version": "built in",
             "description": "SMB, UPnP and FTP discovery for local servers.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
        ],
        "notes": [
            "The official site publishes separate ARM / ARM64 / x86 APKs; this Cube "
            "needs the armeabi-v7a build.",
            "VLC has no add-ons and no skins. Anything else would be invented.",
        ],
    },
    {
        "key": "smarttube",
        "name": "SmartTube",
        "package": "com.liskovsoft.smarttubetv.beta",
        "tagline": "YouTube on the television without ads, remote friendly",
        "description": (
            "SmartTube is a maintained YouTube client for Android TV with ad "
            "skipping, SponsorBlock, codec choice and playback settings. It needs "
            "no Google services, which suits Fire OS."),
        "content": ["YouTube", "Streaming integration", "Subtitles"],
        "vendor": "yuliskov (open source)",
        "resolution": "html_asset",
        "source_url": "https://github.com/yuliskov/SmartTube/releases",
        "source_label": "GitHub releases (SmartTube official)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "optional",
        "package_aliases": ["com.liskovsoft.smarttubetv",
                            "com.liskovsoft.smarttubetv.beta"],
        "components": [
            {"name": "Playback engine", "category": "Required components",
             "version": "bundled", "description": "ExoPlayer/Media3 is built in.",
             "compatible": "Yes", "status": "included", "source": "app",
             "dependencies": [], "verified": "2026-12-13", "action": "none"},
            {"name": "SponsorBlock", "category": "Recommended components",
             "version": "built in", "description": "Skips sponsor segments in videos.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
            {"name": "Sign in to YouTube", "category": "Configuration",
             "version": "optional",
             "description": "Needed for subscriptions and history.",
             "compatible": "Yes", "status": "settings", "source": "on the television",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
        ],
        "notes": [
            "Stable and beta builds are separate assets; the manager prefers the "
            "stable asset and never the arm64 build on this Cube.",
            "Package ids differ between stable and beta channels; both are accepted.",
        ],
    },
    {
        "key": "jellyfin",
        "name": "Jellyfin",
        "package": "org.jellyfin.androidtv",
        "tagline": "Your own film and television library, self-hosted",
        "description": (
            "The Jellyfin Android TV client plays your own server library with "
            "artwork, subtitles and live TV, with no subscription and no tracking. "
            "It needs a server address, and it has no add-on store."),
        "content": ["Media library", "Live TV", "Subtitles"],
        "vendor": "Jellyfin project (open source)",
        "resolution": "html_asset",
        "source_url": "https://github.com/jellyfin/jellyfin-androidtv/releases",
        "source_label": "GitHub releases (Jellyfin Android TV)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "required",
        "package_aliases": ["org.jellyfin.androidtv"],
        "components": [
            {"name": "Jellyfin server", "category": "Required components",
             "version": "your server",
             "description": "The app is a client; a server must run on your network "
                            "or be reachable remotely.",
             "compatible": "Yes", "status": "manual", "source": "jellyfin.org",
             "dependencies": [], "verified": "2026-12-13", "action": "manual"},
            {"name": "Server address and sign-in", "category": "Configuration",
             "version": "\u2014",
             "description": "Enter the server URL on the television, then sign in.",
             "compatible": "Yes", "status": "settings",
             "source": "on the television",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
            {"name": "Subtitle profile", "category": "Subtitles",
             "version": "built in",
             "description": "Server-side and embedded subtitle selection.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
        ],
        "notes": [
            "repo.jellyfin.org blocks scripted listing, so the GitHub release page is "
            "read instead; if no asset link is visible use INSTALL CUSTOM APK.",
            "No skins and no add-ons: Jellyfin plugins are server-side.",
        ],
    },
    {
        "key": "tivimate",
        "name": "TiviMate",
        "package": "ar.tvplayer.tv",
        "tagline": "IPTV player for live channels with a guide",
        "description": (
            "TiviMate plays your own IPTV playlist and EPG on Android TV with a "
            "remote-friendly channel list, favourite groups and recording. You "
            "supply the playlist; the app has no add-on store."),
        "content": ["Live TV", "EPG guide", "Recording", "Subtitles"],
        "vendor": "TiviMate",
        "resolution": "appstore",
        "source_url": "https://tivimate.com/",
        "source_label": "Google Play (no direct APK published)",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "optional",
        "package_aliases": ["ar.tvplayer.tv"],
        "components": [
            {"name": "IPTV playlist", "category": "Required components",
             "version": "yours",
             "description": "An M3U playlist or Xtream account from your provider.",
             "compatible": "Yes", "status": "manual", "source": "your provider",
             "dependencies": [], "verified": "2026-12-13", "action": "manual"},
            {"name": "EPG source", "category": "Recommended components",
             "version": "yours",
             "description": "XMLTV guide URL supplied by your provider.",
             "compatible": "Yes", "status": "settings", "source": "your provider",
             "dependencies": ["IPTV playlist"], "verified": "2026-12-13",
             "action": "settings"},
        ],
        "notes": [
            "Distributed through Google Play, so the manager offers an "
            "install-from-file path and store guidance rather than an unofficial APK.",
        ],
    },
    {
        "key": "mxplayer",
        "name": "MX Player",
        "package": "com.mxtech.videoplayer.ad",
        "tagline": "Local and downloaded video with subtitle support",
        "description": (
            "MX Player plays local and downloaded films and episodes, network "
            "streams and subtitles, with hardware decoding tuned for low-power "
            "boxes. No add-ons, no skins."),
        "content": ["Local video", "Downloads", "Network streams", "Subtitles"],
        "vendor": "MX Media",
        "resolution": "appstore",
        "source_url": "https://mxplayer.com/",
        "source_label": "Google Play / Fire TV Appstore",
        "checked": "2026-12-13",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "optional",
        "package_aliases": ["com.mxtech.videoplayer.ad",
                            "com.mxtech.videoplayer.pro"],
        "components": [
            {"name": "Hardware decoder", "category": "Required components",
             "version": "built in",
             "description": "HW+ decoding for 1080p on this class of hardware.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
            {"name": "Subtitle files", "category": "Subtitles",
             "version": "yours",
             "description": "SRT/ASS loaded beside the video or from a network share.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-13", "action": "settings"},
        ],
        "notes": [
            "Store-distributed; the manager opens the listing or installs a file you "
            "provide.",
        ],
    },
    {
        "key": "nova",
        "name": "NOVA Video Player",
        "package": "org.courville.nova",
        "tagline": "Open-source player for your own films, network shares and USB drives",
        "description": (
            "NOVA is an open-source video player built for Android TV. It plays "
            "video from USB storage, SMB/UPnP shares and FTP/SFTP/WebDAV servers, "
            "builds one library with artwork, and downloads subtitles. It has no "
            "add-on store and no skin engine; configuration is its own playback "
            "settings."),
        "content": ["Local video", "Network shares", "USB storage", "Subtitles",
                    "Media library"],
        "vendor": "NOVA Video Player (open source, Apache-2.0)",
        "resolution": "html_asset",
        "source_url": "https://github.com/nova-video-player/aos-AVP/releases",
        "source_label": "GitHub releases (NOVA official, per-ABI APKs)",
        "checked": "2026-12-15",
        "supports_addons": False,
        "supports_skins": False,
        "supports_settings": True,
        "addon_kind": "",
        "account": "optional",
        "package_aliases": ["org.courville.nova"],
        "components": [
            {"name": "Playback engine", "category": "Required components",
             "version": "bundled",
             "description": "Hardware-accelerated decoding of MKV, MP4, AVI and "
                            "similar containers.",
             "compatible": "Yes", "status": "included", "source": "app",
             "dependencies": [], "verified": "2026-12-15", "action": "none"},
            {"name": "Network sources", "category": "Streaming sources",
             "version": "built in",
             "description": "SMB, UPnP, FTP/SFTP and WebDAV shares on your own "
                            "network.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-15", "action": "settings"},
            {"name": "Subtitle download", "category": "Subtitles",
             "version": "built in",
             "description": "Searches for a matching subtitle and loads SRT, SUB, "
                            "ASS or SMI files.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-15", "action": "settings"},
            {"name": "Online artwork", "category": "Metadata",
             "version": "built in",
             "description": "Posters and descriptions are fetched from The Movie "
                            "Database; NFO files are read when present.",
             "compatible": "Yes", "status": "settings", "source": "app settings",
             "dependencies": [], "verified": "2026-12-15", "action": "settings"},
            {"name": "Trakt sync", "category": "Configuration",
             "version": "optional",
             "description": "Optional account that tracks what has been watched; "
                            "the player works without it.",
             "compatible": "Yes", "status": "manual", "source": "on the television",
             "dependencies": [], "verified": "2026-12-15", "action": "manual"},
        ],
        "notes": [
            "The release publishes separate arm64-v8a, armeabi-v7a, x86 and x86_64 "
            "assets; this Cube needs the armeabi-v7a build.",
            "GitHub renders its asset list with JavaScript, so if the card cannot "
            "list an APK, download the armeabi-v7a asset and use INSTALL CUSTOM APK.",
            "No add-ons and no skins: NOVA is a player, and its own settings are the "
            "only configuration.",
        ],
    },
]


# ---------------------------------------------------------------------- catalog
#: Playback/feature facts that belong to the application itself rather than to a
#: download. Merged into every entry so the JSON stays short and readable.
KNOWN_CAPS: Dict[str, Dict[str, bool]] = {
    "stremio": {"supports_torrent": True, "supports_local_media": True,
                "supports_subtitles": True},
    "kodi": {"supports_local_media": True, "supports_downloads": True,
             "supports_subtitles": True, "supports_live_tv": True},
    "tubi": {"supports_subtitles": True},
    "pluto": {"supports_live_tv": True, "supports_subtitles": True},
    "plex": {"supports_live_tv": True, "supports_subtitles": True},
    "vlc": {"supports_local_media": True, "supports_downloads": True,
            "supports_subtitles": True},
    "smarttube": {"supports_subtitles": True},
    "jellyfin": {"supports_local_media": True, "supports_subtitles": True,
                 "supports_live_tv": True},
    "tivimate": {"supports_live_tv": True, "supports_subtitles": True},
    "mxplayer": {"supports_local_media": True, "supports_downloads": True,
                 "supports_subtitles": True},
    "nova": {"supports_local_media": True, "supports_downloads": True,
             "supports_subtitles": True},
}

CAPABILITY_LABELS = {
    "supports_torrent": "Torrent playback",
    "supports_downloads": "Downloaded video",
    "supports_local_media": "Local / network media",
    "supports_live_tv": "Live television",
    "supports_subtitles": "Subtitles",
    "supports_addons": "Add-ons",
    "supports_skins": "Skins",
    "supports_settings": "Appearance settings",
}


def _merge_known_caps(entry: "AppEntry") -> "AppEntry":
    for field_name, value in KNOWN_CAPS.get(entry.key, {}).items():
        if value and not getattr(entry, field_name, False):
            setattr(entry, field_name, True)
    return entry


def capability_list(entry: "AppEntry") -> List[str]:
    """Human-readable capabilities this application really has."""
    return [label for field_name, label in CAPABILITY_LABELS.items()
            if getattr(entry, field_name, False)]


def entries_with(entries: Iterable["AppEntry"], capability: str) -> List["AppEntry"]:
    return [entry for entry in entries if getattr(entry, capability, False)]


def default_entries() -> List[AppEntry]:
    return [_merge_known_caps(AppEntry.from_dict(item)) for item in DEFAULTS]


def load_catalog(path: Path = CATALOG_FILE,
                 write_if_missing: bool = True) -> Tuple[List[AppEntry], str]:
    """Read the refreshable catalog, falling back to the embedded defaults."""
    path = Path(path)
    if not path.exists():
        entries = default_entries()
        if write_if_missing:
            try:
                save_catalog(entries, path)
            except OSError as exc:  # pragma: no cover - read-only folder
                log.warning("Could not write the catalog file: %s", exc)
        return entries, "embedded defaults"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("entries", raw) if isinstance(raw, dict) else raw
        version = int(raw.get("catalog_version", 1)) if isinstance(raw, dict) else 1
        entries = [AppEntry.from_dict(item) for item in items if isinstance(item, dict)]
        entries = [_merge_known_caps(e) for e in entries if e.key and e.package]
        if not entries:
            return default_entries(), "file was empty; defaults used"
        present = {entry.key for entry in entries}
        added = [entry for entry in default_entries() if entry.key not in present]
        if added or version < CATALOG_VERSION:
            merged = entries + added
            source = str(path)
            if write_if_missing:
                try:
                    save_catalog(merged, path)
                    source += f" (upgraded to catalog v{CATALOG_VERSION}"
                    source += f", {len(added)} new entr{'y' if len(added) == 1 else 'ies'})" \
                        if added else ")"
                except OSError as exc:  # pragma: no cover - read-only folder
                    log.warning("Could not upgrade the catalog file: %s", exc)
                    source += " (upgrade not written)"
            return merged, source
        return entries, str(path)
    except (OSError, ValueError) as exc:
        log.warning("Catalog file unreadable (%s); defaults used", exc)
        return default_entries(), f"file unreadable ({exc}); defaults used"


def save_catalog(entries: Sequence[AppEntry], path: Path = CATALOG_FILE) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "catalog_version": CATALOG_VERSION,
        "generated": _dt.date.today().isoformat(),
        "entries": [entry.to_dict() for entry in entries],
    }
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


# ------------------------------------------------------------------ device state
def detect_installed(adb) -> Dict[str, str]:
    """Return ``{package: versionName}`` for the packages present on the device."""
    versions: Dict[str, str] = {}
    listing = adb.shell("pm list packages", timeout=60)
    if not listing.ok:
        return versions
    installed = {line.strip().replace("package:", "")
                 for line in listing.stdout.splitlines()
                 if line.strip().startswith("package:")}
    for package in installed:
        dump = adb.shell(f"dumpsys package {package}", timeout=45)
        match = re.search(r"versionName=([^\s\r\n]+)", dump.stdout or "")
        versions[package] = match.group(1).strip() if match else "unknown"
    return versions


def status_for(entry: AppEntry, installed_version: Optional[str],
               latest_version: str = "", update_needed: bool = False,
               failed: bool = False) -> Tuple[str, str]:
    """Colour + sentence describing what the card should show."""
    if failed:
        return RED, "Last operation failed"
    if installed_version:
        if update_needed and latest_version:
            return YELLOW, f"Update available: {latest_version}"
        if entry.account in ("required", "optional") and entry.key != "kodi":
            return YELLOW, f"Installed {installed_version}; sign-in may be required"
        return GREEN, f"Installed and verified ({installed_version})"
    if entry.resolution == "appstore":
        return BLUE, "Not installed; available from the Fire TV Appstore"
    return BLUE, "Not installed; official download available"


# --------------------------------------------------------------------- resolving
@dataclass
class Resolution:
    ok: bool = False
    kind: str = ""
    version: str = ""
    url: str = ""
    filename: str = ""
    note: str = ""
    reason: str = ""

    @property
    def summary(self) -> str:
        if self.ok:
            return f"{self.filename} (version {self.version}) from the {self.kind}"
        return self.reason


_APK_HREF = re.compile(r'href=["\']([^"\']+?\.apk)["\']', re.IGNORECASE)
_VERSION_IN_NAME = re.compile(r"\d+\.\d+(?:\.\d+)?")
_PRERELEASE = re.compile(r"(alpha|beta|rc)", re.IGNORECASE)


def _arch_of(filename: str) -> str:
    name = filename.lower()
    if "arm64" in name or "aarch64" in name:
        return "arm64"
    if re.search(r"(^|[^a-z])arm([^a-z]|$)|armeabi", name):
        return "arm"
    if "x86_64" in name or "x64" in name:
        return "x86_64"
    if re.search(r"(^|[^a-z])x86([^a-z]|$)", name):
        return "x86"
    return "universal"


def wanted_arches(abis: Sequence[str]) -> List[str]:
    lowered = [a.lower() for a in abis or []]
    if any("arm64" in a for a in lowered):
        return ["arm64", "universal"]
    if any("armeabi" in a for a in lowered):
        return ["arm", "universal"]
    if any("x86_64" in a for a in lowered):
        return ["x86_64", "universal"]
    if any(a == "x86" for a in lowered):
        return ["x86", "universal"]
    return ["arm", "universal"]


def parse_apk_links(html: str, base_url: str) -> List[Tuple[str, str, str]]:
    """``[(absolute_url, filename, version)]`` from an official download page."""
    from urllib.parse import urljoin, urlparse

    found: List[Tuple[str, str, str]] = []
    seen = set()
    for match in _APK_HREF.finditer(html or ""):
        raw = match.group(1)
        absolute = urljoin(base_url, raw)
        filename = Path(urlparse(absolute).path).name or raw
        if filename in seen:
            continue
        seen.add(filename)
        version_match = _VERSION_IN_NAME.search(filename)
        found.append((absolute, filename,
                      version_match.group(0) if version_match else ""))
    return found


def pick_apk(links: Sequence[Tuple[str, str, str]],
             abis: Sequence[str]) -> Optional[Tuple[str, str, str]]:
    """Newest stable build matching the device architecture."""
    wanted = wanted_arches(abis)
    candidates = [link for link in links
                  if _arch_of(link[1]) in wanted and link[2]]
    if not candidates:
        return None
    stable = [link for link in candidates if not _PRERELEASE.search(link[1])]
    pool = stable or candidates
    pool.sort(key=lambda link: kodi.version_tuple(link[2]), reverse=True)
    return pool[0]


def resolve_latest(entry: AppEntry, abis: Sequence[str],
                   fetch: Optional[Callable[[str], str]] = None,
                   installed_version: str = "") -> Resolution:
    """Work out the newest compatible package for one catalog entry."""
    fetch = fetch or http_text
    if entry.resolution == "kodi_mirror":
        assessment = kodi.assess_update(installed_version or "0", abis, fetch=fetch)
        if assessment.error:
            return Resolution(kind="Kodi mirror", reason=assessment.error)
        if assessment.release is None:
            return Resolution(kind="Kodi mirror", reason="No stable build was found.")
        return Resolution(True, "Kodi mirror", assessment.latest_stable,
                          assessment.release.url, assessment.release.filename,
                          note=assessment.note)

    if entry.resolution == "html_asset":
        try:
            html = fetch(entry.source_url)
        except (urllib.error.URLError, ValueError, OSError) as exc:
            return Resolution(kind="official page",
                              reason=f"The official page could not be read ({exc}).")
        links = parse_apk_links(html, entry.source_url)
        if not links:
            return Resolution(
                kind="official page",
                reason=("The official page did not expose a direct APK link, so no "
                        "download is offered. Open the page, then use "
                        "INSTALL FROM FILE."))
        chosen = pick_apk(links, abis)
        if chosen is None:
            return Resolution(
                kind="official page",
                reason=("No APK on the official page matches this device's "
                        "architecture (" + ", ".join(abis) + ")."))
        url, filename, version = chosen
        return Resolution(True, "official page", version, url, filename)

    if entry.resolution == "appstore":
        return Resolution(
            kind="app store",
            reason=(f"{entry.name} is distributed through the Fire TV Appstore. "
                    "Use OPEN STORE to jump to the listing on the television, or "
                    "supply an APK file and use INSTALL FROM FILE."))

    return Resolution(kind="manual",
                      reason="This application needs a package file you provide.")


def download(url: str, target: Path, timeout: float = 600) -> Tuple[bool, str]:
    """Download a package from an https URL discovered on an official page."""
    if not url.lower().startswith("https://"):
        return False, f"Refusing a non-https download: {url}"
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=timeout) as response, \
                open(target, "wb") as handle:
            while True:
                chunk = response.read(1 << 20)
                if not chunk:
                    break
                handle.write(chunk)
        if target.stat().st_size < 100_000:
            return False, "The download was too small to be a real package."
        return True, ""
    except (urllib.error.URLError, OSError) as exc:
        return False, f"Download failed: {exc}"


def device_abis(adb, snapshot=None) -> List[str]:
    if snapshot is not None and getattr(snapshot, "cpu_abilist", ""):
        return [p.strip() for p in snapshot.cpu_abilist.split(",") if p.strip()]
    value = adb.getprop("ro.product.cpu.abilist") or adb.getprop("ro.product.cpu.abi") or ""
    return [p.strip() for p in value.split(",") if p.strip()]


def device_api(adb, snapshot=None) -> int:
    if snapshot is not None and getattr(snapshot, "api_level", 0):
        return int(snapshot.api_level)
    raw = adb.getprop("ro.build.version.sdk")
    return int(raw) if raw.isdigit() else 0


# ------------------------------------------------------------------- validation
def validate_download(path: Path, expected_package: str, api_level: int,
                      supported_abis: Sequence[str],
                      aliases: Sequence[str] = ()) -> Tuple[bool, List[str], ApkInfo]:
    """Check a package before anybody is asked to approve installing it."""
    info = inspect_apk(Path(path))
    problems: List[str] = []
    accepted = {expected_package, *aliases} - {""}
    if info.error:
        problems.append(info.error)
    if expected_package and info.package and info.package not in accepted:
        problems.append(f"the package id is '{info.package}', not '{expected_package}'")
    if not info.package:
        problems.append("the package id could not be read from the manifest")
    if info.min_sdk and api_level and info.min_sdk > api_level:
        problems.append(f"it requires Android API {info.min_sdk}, this device is API {api_level}")
    if info.has_native_libs and info.abis and supported_abis:
        if not set(info.abis) & set(supported_abis):
            problems.append("its native libraries are " + ", ".join(info.abis)
                            + " but the device supports " + ", ".join(supported_abis))
    if not info.signature_files:
        problems.append("no signature block was found (Android will refuse it)")
    return (not problems), problems, info


def storage_problem(free_bytes: Optional[int], apk_bytes: int,
                    margin_bytes: int = 150 * 1024 * 1024) -> str:
    if not free_bytes:
        return ""
    if free_bytes < apk_bytes + margin_bytes:
        return (f"Only {free_bytes / 1e9:.2f} GB is free; this needs about "
                f"{(apk_bytes + margin_bytes) / 1e9:.2f} GB.")
    return ""


# ------------------------------------------------------------------ store links
def store_link(package: str) -> str:
    """Amazon Appstore deep link understood by Fire OS."""
    return f"amzn://apps/android?p={package}"


# ------------------------------------------------------------------- capability
@dataclass
class Capability:
    supported: bool
    title: str
    message: str
    actions: List[str] = field(default_factory=list)


def addon_capability(entry: AppEntry) -> Capability:
    """What add-on management means for this application (never invented)."""
    if not entry.supports_addons:
        return Capability(False, "Add-ons",
                          "Application does not support external add-ons.")
    if entry.addon_kind == "kodi_repository":
        return Capability(
            True, "Add-ons",
            "Kodi add-ons come from repositories. This manager lists what is "
            "installed and prepares official additions; installing a repository "
            "add-on happens inside Kodi, which is then verified here.",
            ["Show installed add-ons", "Show official content add-ons",
             "Install official add-ons inside Kodi (guided)"])
    return Capability(
        True, "Add-ons",
        "Stremio add-ons are installed by adding a manifest URL inside the app "
        "(Add-ons \u2192 Community). The manager can open that screen and store "
        "the manifest addresses you choose; it does not bundle or recommend any "
        "third-party source.",
        ["Show how add-ons work", "Store an add-on manifest address",
         "Open the add-on screen in the app"])


def skin_capability(entry: AppEntry) -> Capability:
    if entry.supports_skins:
        return Capability(
            True, "Skins",
            "Kodi skins are installed from the official add-on repository for the "
            "installed Kodi branch, then activated. Activation is verified by "
            "reading guisettings.xml from the device.",
            ["Browse official skins", "Download and stage a skin",
             "Verify the active skin"])
    if entry.supports_settings:
        return Capability(
            False, "Skins / themes",
            "This application has no custom-skin mechanism. It exposes its own "
            "appearance settings inside the app (for example playback, subtitle "
            "and interface preferences).")
    return Capability(False, "Skins / themes",
                      "This application does not support skins or themes.")


def declared_permissions(path: Path) -> List[str]:
    """Permissions declared in the APK manifest (best effort, read-only)."""
    import zipfile

    from .apkmeta import parse_axml

    try:
        with zipfile.ZipFile(Path(path)) as archive:
            elements = parse_axml(archive.read("AndroidManifest.xml"))
    except Exception:  # noqa: BLE001 - a broken manifest is reported elsewhere
        return []
    names = []
    for element, attrs in elements:
        if element in ("uses-permission", "uses-permission-sdk-23"):
            name = attrs.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return sorted(set(names))


# ------------------------------------------------------------------- operations
def open_store(adb, package: str) -> Tuple[bool, str]:
    """Ask the television to show the Appstore page for a package."""
    result = adb.shell(
        f'am start -a android.intent.action.VIEW -d "{store_link(package)}"', timeout=45)
    text = (result.stdout + result.stderr).lower()
    ok = result.ok and "error" not in text and "unable" not in text
    return ok, ("The television was asked to open the Appstore listing."
                if ok else f"The store listing could not be opened: {result.summary(200)}")


def launch(adb, package: str) -> Tuple[bool, str]:
    result = adb.shell(
        f"monkey -p {package} -c android.intent.category.LAUNCHER 1", timeout=45)
    text = (result.stdout or "") + (result.stderr or "")
    if "Events injected" in text:
        return True, "Launch request accepted by the device."
    return False, "The device did not confirm the launch."


def installed_version(adb, package: str) -> str:
    listing = adb.shell(f"pm list packages {package}", timeout=45)
    if f"package:{package}" not in (listing.stdout or ""):
        return ""
    dump = adb.shell(f"dumpsys package {package}", timeout=45)
    match = re.search(r"versionName=([^\s\r\n]+)", dump.stdout or "")
    return match.group(1).strip() if match else "unknown"


def installed_for(entry: AppEntry, versions: Dict[str, str]) -> Tuple[str, str]:
    """``(package, version)`` for whichever accepted package id is present."""
    for package in [entry.package, *entry.package_aliases]:
        if package in versions:
            return package, versions[package]
    return entry.package, ""


def read_version(adb, entry: AppEntry) -> Tuple[str, str]:
    """Ask the device which of the accepted package ids is installed, and its version."""
    for package in [entry.package, *entry.package_aliases]:
        version = installed_version(adb, package)
        if version:
            return package, version
    return entry.package, ""

# ------------------------------------------------------------------ components
COMPONENT_CATEGORIES = ("Required components", "Recommended add-ons",
                        "Streaming sources", "Skins", "Themes", "Subtitles",
                        "Metadata", "Playback settings", "Download settings",
                        "Configuration", "Live TV", "Media library")

#: Stremio add-ons are remote manifests the account holds, not files on the box.
#: These are offered as guidance with an explicit "not installed by this manager"
#: status rather than a fake install button.
STREMIO_COMPONENTS: List[Dict[str, object]] = [
    {"name": "Cinemeta", "category": "Metadata", "version": "official",
     "description": "Film and series catalogues and artwork; installed by default.",
     "compatible": "Yes", "status": "included", "source": "stremio.com",
     "dependencies": [], "verified": "2026-12-13", "action": "none"},
    {"name": "OpenSubtitles v3", "category": "Subtitles", "version": "official",
     "description": "Subtitle provider from the Stremio add-on catalogue.",
     "compatible": "Yes", "status": "manual", "source": "Stremio add-on catalogue",
     "dependencies": [], "verified": "2026-12-13", "action": "manual"},
    {"name": "Torrent source add-on", "category": "Streaming sources",
     "version": "your choice",
     "description": "Stremio plays torrents through whichever streaming add-on "
                    "your account installs. The manager does not ship or pick one.",
     "compatible": "Yes", "status": "manual", "source": "Stremio add-on catalogue",
     "dependencies": ["Cinemeta"], "verified": "2026-12-13", "action": "manual"},
    {"name": "Local files folder", "category": "Playback settings", "version": "built in",
     "description": "Stremio can play video already on the device or on a share.",
     "compatible": "Yes", "status": "settings", "source": "app settings",
     "dependencies": [], "verified": "2026-12-13", "action": "settings"},
    {"name": "Account sign-in", "category": "Configuration", "version": "optional",
     "description": "Add-ons are held per Stremio account; sign in on the television "
                    "to sync the library and the add-on list.",
     "compatible": "Yes", "status": "manual", "source": "on the television",
     "dependencies": [], "verified": "2026-12-13", "action": "manual"},
]


def components_for(entry: AppEntry) -> List[Dict[str, object]]:
    """The add-on/skin/configuration rows this application actually supports."""
    if entry.key == "stremio":
        return [dict(item) for item in STREMIO_COMPONENTS]
    return [dict(item) for item in entry.components]


def components_by_category(entry: AppEntry) -> List[Tuple[str, List[Dict[str, object]]]]:
    rows = components_for(entry)
    ordered: List[Tuple[str, List[Dict[str, object]]]] = []
    for category in COMPONENT_CATEGORIES:
        matching = [row for row in rows if str(row.get("category", "")) == category]
        if matching:
            ordered.append((category, matching))
    known = [name for name, _ in ordered]
    for row in rows:  # anything an entry labels differently still shows up
        category = str(row.get("category", "")) or "Other"
        if category not in known:
            known.append(category)
            ordered.append((category, [item for item in rows
                                       if str(item.get("category", "")) == category]))
    return ordered


# ----------------------------------------------------------------- cached state
@dataclass
class CatalogState:
    """What the last refresh managed to prove, and when."""

    refreshed: str = ""                       # ISO timestamp, local time
    results: Dict[str, Dict[str, object]] = field(default_factory=dict)

    def age_hours(self, now: Optional[_dt.datetime] = None) -> Optional[float]:
        if not self.refreshed:
            return None
        try:
            stamp = _dt.datetime.fromisoformat(self.refreshed)
        except ValueError:
            return None
        now = now or _dt.datetime.now()
        return (now - stamp).total_seconds() / 3600.0

    def for_entry(self, entry: AppEntry) -> Dict[str, object]:
        return dict(self.results.get(entry.key, {}))

    def stamp_label(self) -> str:
        if not self.refreshed:
            return "never"
        return self.refreshed.replace("T", " ")

    def to_dict(self) -> Dict[str, object]:
        return {"refreshed": self.refreshed, "results": self.results}


#: Where the refresh result is cached.  It lives in the private application
#: folder (``%LOCALAPPDATA%\FireTVCubeManager``) so it survives restarts and is
#: never written next to the executable.
DEFAULT_STATE_FILE = Path(paths.ROOT) / "catalog-state.json"


def state_path() -> Path:
    return DEFAULT_STATE_FILE


def load_state(path: Optional[Path] = None) -> CatalogState:
    target = Path(path) if path else state_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CatalogState()
    if not isinstance(raw, dict):
        return CatalogState()
    results = raw.get("results")
    clean: Dict[str, Dict[str, object]] = {}
    if isinstance(results, dict):
        for key, value in results.items():
            if isinstance(value, dict):
                clean[str(key)] = {str(k): v for k, v in value.items()}
    return CatalogState(str(raw.get("refreshed", "")), clean)


def save_state(state: CatalogState, path: Optional[Path] = None) -> Path:
    target = Path(path) if path else state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state.to_dict(), indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


def state_is_stale(state: CatalogState, hours: float = 6.0,
                   now: Optional[_dt.datetime] = None) -> bool:
    age = state.age_hours(now)
    return age is None or age >= hours

# ------------------------------------------------------------------ setup plans
@dataclass
class SetupStep:
    title: str
    detail: str
    kind: str = "info"      # install | settings | manual | info | verify
    blocking: bool = False

    def line(self) -> str:
        return f"[{self.kind}] {self.title} - {self.detail}"


@dataclass
class SetupPlan:
    key: str
    name: str
    installed: str
    latest: str
    steps: List[SetupStep] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def installs(self) -> List[SetupStep]:
        return [step for step in self.steps if step.kind == "install"]

    def blockers(self) -> List[SetupStep]:
        return [step for step in self.steps if step.blocking]

    def summary(self) -> str:
        count = len(self.installs())
        return (f"{self.name}: {count} component(s) can be installed by this "
                f"manager, {len(self.steps) - count} step(s) happen on the television.")


def plan_setup(entry: AppEntry, installed: str = "", latest: str = "",
               components: Optional[Sequence[Dict[str, object]]] = None,
               kodi_extras: Optional[Sequence[Dict[str, object]]] = None) -> SetupPlan:
    """Propose a light, reliable configuration.  Nothing is executed here."""
    plan = SetupPlan(entry.key, entry.name, installed, latest)
    if not installed:
        plan.steps.append(SetupStep(
            "Install the application",
            "No compatible package is installed yet. Install it first, then the "
            "steps below become meaningful.",
            "install", blocking=True))
    elif latest and installed != latest:
        plan.steps.append(SetupStep(
            "Update the application",
            f"Installed {installed}, newest compatible build is {latest}.",
            "install"))
    else:
        plan.steps.append(SetupStep(
            "Application is current",
            f"Installed version {installed or 'unknown'} needs no update.",
            "verify"))

    rows = list(components if components is not None else components_for(entry))
    if kodi_extras:
        rows = rows + [dict(item) for item in kodi_extras]
    for row in rows:
        status = str(row.get("status", ""))
        name = str(row.get("name", "component"))
        category = str(row.get("category", ""))
        description = str(row.get("description", ""))
        if status in ("included", "installed"):
            continue
        if category == "Required components" and status == "manual":
            plan.steps.append(SetupStep(name, description, "manual", blocking=True))
            continue
        if status == "settings":
            plan.steps.append(SetupStep(f"Configure {name}", description, "settings"))
        elif status == "available":
            plan.steps.append(SetupStep(
                f"Install {name}",
                f"{description} Source: {row.get('source', 'unknown')}.",
                "install"))
        elif status == "manual":
            plan.steps.append(SetupStep(
                f"Add {name}", f"{description} Added on the television.", "manual"))

    if entry.key == "kodi":
        plan.warnings.append(
            "A Kodi skin counts as installed only after Kodi reports it enabled; "
            "copying the zip is not installation.")
    if entry.supports_torrent:
        plan.warnings.append(
            "Torrent playback depends on a streaming source you choose; the "
            "manager never bundles or endorses one.")
    if entry.account == "required":
        plan.warnings.append("Sign-in is required on the television first.")
    plan.steps = plan.steps[:12]
    return plan


# --END--

