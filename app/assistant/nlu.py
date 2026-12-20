"""Deterministic natural-language understanding for device instructions.

This is the interpreter that always works: no network, no key, no model file.
It turns a sentence into one of a small set of intents plus explicit flags, and
it says which parts of the sentence it recognised instead of pretending to
understand the rest.  An optional AI model may later *confirm* the choice, but
it can never invent an intent outside :data:`INTENTS`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from ..catalog import KNOWN_PACKAGES, KNOWN_USER_APPS

KODI_BUILD = "kodi.build"
KODI_UPDATE = "kodi.update"
KODI_INFO = "kodi.info"
KODI_SKINS = "kodi.skins"
KODI_ADDONS = "kodi.addons"
STREMIO_STATUS = "stremio.status"
STREMIO_ADDONS = "stremio.addons"
STREMIO_TORRENTIO = "stremio.torrentio"
STREMIO_CLEANUP = "stremio.cleanup"
SIDELOAD_LIST = "sideload.list"
SIDELOAD_INSTALL = "sideload.install"
SIDELOAD_UPDATE = "sideload.update"
SIDELOAD_ADDONS = "sideload.addons"
SIDELOAD_SETUP = "sideload.setup"
APP_OPEN = "app.open"
APP_INVENTORY = "app.inventory"
DEVICE_INFO = "device.info"
DEVICE_CLEAN = "device.clean"
OPTIMIZER_FIX_BUFFERING = "optimizer.fix_buffering"
OPTIMIZER_VPN = "optimizer.vpn"
OPTIMIZER_NETWORK = "optimizer.network"
HELP = "help"
UNKNOWN = "unknown"

INTENTS = (KODI_BUILD, KODI_UPDATE, KODI_INFO, KODI_SKINS, KODI_ADDONS,
           STREMIO_STATUS, STREMIO_ADDONS, STREMIO_TORRENTIO, STREMIO_CLEANUP,
           SIDELOAD_LIST, SIDELOAD_INSTALL, SIDELOAD_UPDATE, SIDELOAD_ADDONS,
           SIDELOAD_SETUP, APP_OPEN, APP_INVENTORY, DEVICE_INFO, DEVICE_CLEAN,
           OPTIMIZER_FIX_BUFFERING, OPTIMIZER_VPN, OPTIMIZER_NETWORK,
           HELP, UNKNOWN)

INTENT_TITLES = {
    KODI_BUILD: "Prepare a complete Kodi dashboard (skin, menus, official add-ons)",
    KODI_UPDATE: "Update Kodi to the newest stable version",
    KODI_INFO: "Report the installed Kodi version and state",
    KODI_SKINS: "List skins available from the official Kodi repository",
    KODI_ADDONS: "List the Kodi add-ons installed on the device, by category",
    STREMIO_STATUS: "Read the installed Stremio and report it",
    STREMIO_ADDONS: "List the Stremio add-ons and their payment model",
    STREMIO_TORRENTIO: "Verify the Torrentio add-on and its configuration",
    STREMIO_CLEANUP: "Prepare a paid add-on removal list and verify the result",
    SIDELOAD_LIST: "Show the featured streaming applications",
    SIDELOAD_INSTALL: "Install a featured streaming application",
    SIDELOAD_UPDATE: "Check and update installed streaming applications",
    SIDELOAD_ADDONS: "Show add-ons, skins and configuration for an application",
    SIDELOAD_SETUP: "Prepare a supported configuration for an application",
    APP_OPEN: "Launch an application on the Fire TV Cube",
    APP_INVENTORY: "Inspect the installed applications",
    DEVICE_INFO: "Report the connected Fire TV Cube",
    DEVICE_CLEAN: "Clean bloatware, ads, telemetry or paid services on the Fire TV Cube",
    OPTIMIZER_FIX_BUFFERING: "Run Fix My Buffering / RAM boost on the Fire TV Cube",
    OPTIMIZER_VPN: "Check VPN tunnel status, DNS servers and router gateway",
    OPTIMIZER_NETWORK: "Run Fire TV ping test, speed test and video readiness check",
    HELP: "Explain what Fire TV Cube Manager can do",
    UNKNOWN: "Instruction not understood",
}

_WORD = re.compile(r"[a-z0-9']+")

KODI_TERMS = {"kodi", "xbmc"}
BUILD_TERMS = {"dashboard", "build", "skin", "skins", "theme", "addon", "addons",
               "add-on", "add-ons", "menu", "menus", "widget", "widgets", "movies",
               "movie", "tv", "shows", "television", "artwork", "posters", "poster",
               "favourites", "favorites", "search", "streaming"}
UPDATE_TERMS = {"update", "updates", "updating", "updated", "upgrade", "latest",
                "newest", "newer", "stable"}
INFO_TERMS = {"check", "version", "installed", "install", "state", "status"}
BACKUP_TERMS = {"backup", "back", "recoverable", "restore", "snapshot", "preserve"}
VERIFY_TERMS = {"verify", "confirm", "working", "functioning", "test", "prove"}
OPEN_TERMS = {"open", "launch", "start", "run"}
APP_TERMS = {"apps", "applications", "inventory", "packages", "list"}
DEVICE_TERMS = {"device", "connected", "connection", "cube", "storage",
                "status", "memory", "model", "identify"}
HELP_TERMS = {"help", "commands", "capabilities"}
SIDELOAD_TERMS = {"stremio", "tubi", "pluto", "plex", "sideload", "streaming",
                  "featured", "vlc", "smarttube", "jellyfin", "tivimate", "mx",
                  "top", "ten"}
ADDON_TERMS = {"addon", "addons", "add-on", "add-ons", "plugin", "plugins"}
SHOW_TERMS = {"show", "list", "available", "browse", "which", "what"}
SETUP_TERMS = {"setup", "prepare", "configure", "recommended", "components",
               "dependency", "dependencies"}
CAPABILITY_FILTERS = {
    "supports_torrent": {"torrent", "torrents", "magnet"},
    "supports_downloads": {"downloads", "download", "downloaded", "offline"},
    "supports_live_tv": {"live", "iptv", "channels"},
    "supports_local_media": {"local", "network", "share", "files"},
}

STREAMING_NAMES = {
    "stremio": "stremio",
    "kodi": "kodi",
    "tubi": "tubi",
    "pluto": "pluto",
    "plex": "plex",
    "vlc": "vlc",
    "smarttube": "smarttube",
    "jellyfin": "jellyfin",
    "tivimate": "tivimate",
    "mx": "mxplayer",
    "mxplayer": "mxplayer",
    "nova": "nova",
}


def find_streaming_app(words: set) -> str:
    """Return the catalog key named in the sentence, or an empty string."""
    for name, key in STREAMING_NAMES.items():
        if name in words:
            return key
    return ""


@dataclass
class Interpretation:
    intent: str = UNKNOWN
    confidence: float = 0.0
    raw: str = ""
    package: str = ""
    app_label: str = ""
    app_key: str = ""
    wants_backup: bool = False
    wants_verify: bool = False
    wants_update: bool = False
    wants_skin: bool = False
    capability_filter: str = ""
    understood: List[str] = field(default_factory=list)
    unmatched: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.intent != UNKNOWN


def normalise(text: str) -> List[str]:
    return _WORD.findall((text or "").lower())


def _hits(words: set, vocabulary: set) -> List[str]:
    return sorted(words & vocabulary)


def _find_app(text: str) -> tuple:
    """Return ``(package, label)`` for a named application in the sentence."""
    lowered = (text or "").lower()
    candidates = {}
    candidates.update(KNOWN_USER_APPS)
    candidates.update(KNOWN_PACKAGES)
    best = ("", "")
    best_length = 0
    for package, known in candidates.items():
        label = (known.name or "").lower()
        if label and len(label) >= 3 and re.search(rf"\b{re.escape(label)}\b", lowered):
            if len(label) > best_length:
                best, best_length = (package, known.name), len(label)
    return best


def interpret(text: str) -> Interpretation:
    """Classify a sentence.  Never raises; unknown input returns ``UNKNOWN``."""
    raw = (text or "").strip()
    words = normalise(raw)
    word_set = set(words)
    result = Interpretation(raw=raw)

    kodi = _hits(word_set, KODI_TERMS)
    build = _hits(word_set, BUILD_TERMS)
    update = _hits(word_set, UPDATE_TERMS)
    backup = _hits(word_set, BACKUP_TERMS)
    verify = _hits(word_set, VERIFY_TERMS)
    open_terms = _hits(word_set, OPEN_TERMS)
    apps = _hits(word_set, APP_TERMS)
    device = _hits(word_set, DEVICE_TERMS)

    result.wants_backup = bool(backup)
    result.wants_verify = bool(verify)
    result.wants_update = bool(update)
    result.wants_skin = bool(word_set & {"skin", "skins", "dashboard", "theme", "build"})
    result.app_key = find_streaming_app(word_set)
    addon_words = [w for w in word_set if w.startswith("addon")]
    if not addon_words and {"add", "ons"} <= word_set:
        addon_words = ["addon"]
    show_words = _hits(word_set, SHOW_TERMS)
    sideload_words = _hits(word_set, SIDELOAD_TERMS)
    skin_words = word_set & {"skin", "skins", "theme", "themes"}
    dashboard_words = word_set & {"dashboard", "build", "menu", "menus", "widget",
                                  "widgets", "movies", "live", "tv"}
    filter_field = ""
    for field_name, vocabulary in CAPABILITY_FILTERS.items():
        if word_set & vocabulary:
            filter_field = field_name
            break
    setup_words = _hits(word_set, SETUP_TERMS) or ({"set", "up"} <= word_set)

    stremio_words = word_set & {"stremio", "torrentio"}
    debrid_words = word_set & {"real-debrid", "realdebrid", "alldebrid", "premiumize",
                               "debrid"}
    # Installing, updating or setting up the application itself stays a SIDELOAD job;
    # the Stremio intents are about the app's *add-ons*, Torrentio and configuration.
    app_action = bool(word_set & {"install", "uninstall", "reinstall", "update",
                                  "upgrade", "store", "appstore"}) \
        or {"set", "up"} <= word_set
    if (stremio_words or (debrid_words and word_set & {"configured", "check", "checking",
                                                       "using", "remove", "paid"})) \
            and not (app_action and "torrentio" not in word_set):
        if "torrentio" in word_set:
            result.intent = STREMIO_TORRENTIO
            result.confidence = 0.92
            result.understood.append("Torrentio verification was requested")
            return result
        action_words = word_set & {"cleanup", "clean", "remove", "prepare", "after"}
        if action_words or (debrid_words and word_set & {"configured", "check",
                                                          "checking", "using", "remove"}):
            result.intent = STREMIO_CLEANUP
            result.confidence = 0.88
            result.understood.append("A paid add-on / paid service review was requested")
            return result
        if addon_words or word_set & {"addons", "add-on", "free", "paid", "paid-only"}:
            result.intent = STREMIO_ADDONS
            result.confidence = 0.9
            result.understood.append("The Stremio add-on list was requested")
            if word_set & {"free"}:
                result.understood.append("Only free add-ons were requested")
                filter_field = "free"
            elif word_set & {"paid", "paid-only"}:
                result.understood.append("Only paid add-ons were requested")
                filter_field = "paid"
            result.capability_filter = filter_field
            return result
        result.intent = STREMIO_STATUS
        result.confidence = 0.9
        result.understood.append("Stremio status was requested")
        return result

    if kodi:
        if skin_words and show_words and not dashboard_words:
            result.intent = KODI_SKINS
            result.confidence = 0.9
            result.understood.append("Available official Kodi skins were requested")
            return result
        if addon_words and not skin_words and not dashboard_words:
            result.intent = KODI_ADDONS
            result.confidence = 0.86
            result.understood.append("The Kodi add-ons on the device were requested")
            return result
        if build or result.wants_skin:
            result.intent = KODI_BUILD
            result.confidence = 0.94
        elif update or (word_set & {"install", "installing"}):
            result.intent = KODI_UPDATE
            result.confidence = 0.88
        else:
            result.intent = KODI_INFO
            result.confidence = 0.8
        result.understood.append("Kodi (org.xbmc.kodi) is the subject")
        if update:
            result.understood.append(
                "Latest stable version requested: " + ", ".join(update))
        if build:
            result.understood.append("A dashboard/skin/build was requested: "
                                     + ", ".join(build[:8]))
        if backup:
            result.understood.append("A recoverable backup was requested")
        if verify:
            result.understood.append("The result must be verified")
        return result

    if sideload_words or filter_field or (
            setup_words and word_set & {"application", "applications", "selected"}):
        label = result.app_key.title() if result.app_key else "the featured applications"
        if setup_words and not addon_words:
            result.intent = SIDELOAD_SETUP
            result.confidence = 0.86
            result.understood.append(
                f"A guided configuration for {label} was requested")
            if result.app_key:
                result.package = result.app_key
                result.app_label = result.app_key.title()
            return result
        if addon_words:
            result.intent = SIDELOAD_ADDONS
            result.confidence = 0.88
            result.understood.append(f"Add-on support for {label} was requested")
            return result
        if update:
            result.intent = SIDELOAD_UPDATE
            result.confidence = 0.9
            result.understood.append(f"An update check for {label} was requested")
            return result
        if filter_field and not result.app_key:
            result.intent = SIDELOAD_LIST
            result.capability_filter = filter_field
            result.confidence = 0.84
            result.understood.append(
                "Applications were filtered by capability: " + filter_field)
            return result
        if word_set & {"install", "installing", "add", "get", "sideload"}:
            result.intent = SIDELOAD_INSTALL
            result.confidence = 0.9
            result.understood.append(f"Installation of {label} was requested")
            if result.app_key:
                result.package = result.app_key
                result.app_label = result.app_key.title()
            return result
        if result.app_key:
            result.intent = SIDELOAD_INSTALL
            result.confidence = 0.55
            result.understood.append(f"{label} was named without a clear verb")
            result.package = result.app_key
            return result
        result.intent = SIDELOAD_LIST
        result.confidence = 0.85
        result.understood.append("The featured streaming catalog was requested")
        return result

    if open_terms:
        package, label = _find_app(raw)
        if package:
            result.intent = APP_OPEN
            result.package = package
            result.app_label = label
            result.confidence = 0.85
            result.understood.append(f"Application to open: {label} ({package})")
            return result

    if apps:
        result.intent = APP_INVENTORY
        result.confidence = 0.75
        result.understood.append("Installed applications are the subject")
        return result

    if "buffering" in word_set or ("boost" in word_set and "ram" in word_set):
        result.intent = OPTIMIZER_FIX_BUFFERING
        result.confidence = 0.92
        result.understood.append("Fix My Buffering / RAM boost was requested")
        return result

    if "vpn" in word_set or ("dns" in word_set and word_set & {"check", "leak", "status"}):
        result.intent = OPTIMIZER_VPN
        result.confidence = 0.9
        result.understood.append("VPN and DNS status check was requested")
        return result

    if ({"speed", "test"} <= word_set) or ({"ping", "test"} <= word_set) or (
            word_set & {"ping", "latency"} and word_set & {"check", "run", "test", "network"}):
        result.intent = OPTIMIZER_NETWORK
        result.confidence = 0.9
        result.understood.append("Network speed / ping diagnostics were requested")
        return result

    clean_words = word_set & {
        "clean", "cleanup", "debloat", "bloat", "bloatware", "telemetry",
        "optimize", "optimise", "speed", "boost", "caches", "cache",
    }
    paid_remove = bool(word_set & {"paid", "subscription", "subscriptions"}) and bool(
        word_set & {"remove", "disable", "clean", "cleanup", "strip"}
    )
    if clean_words or paid_remove:
        result.intent = DEVICE_CLEAN
        result.confidence = 0.88
        if paid_remove and not (word_set & {"bloat", "bloatware", "telemetry", "full"}):
            preset = "paid_services"
            result.understood.append("Paid streaming service cleanup was requested")
        elif "telemetry" in word_set or "tracking" in word_set or "ads" in word_set:
            preset = "telemetry"
            result.understood.append("Telemetry and ad cleanup was requested")
        elif "bloat" in word_set or "bloatware" in word_set:
            preset = "bloatware"
            result.understood.append("Amazon bloatware cleanup was requested")
        elif "full" in word_set or "everything" in word_set:
            preset = "full_clean"
            result.understood.append("Full Fire TV clean and speed boost was requested")
        elif word_set & {"cache", "caches", "maintenance"} and not (
                word_set & {"fire", "cube", "bloat", "bloatware"}):
            preset = "maintenance"
            result.understood.append("Quick cache and background maintenance was requested")
        else:
            preset = "recommended"
            result.understood.append("Recommended Fire TV clean was requested")
        result.capability_filter = preset
        return result

    if device:
        result.intent = DEVICE_INFO
        result.confidence = 0.7
        result.understood.append("The connected Fire TV Cube is the subject")
        return result

    if word_set & HELP_TERMS and len(words) <= 10:
        result.intent = HELP
        result.confidence = 0.6
        return result

    if {"what", "can", "you"} <= word_set and len(words) <= 10:
        result.intent = HELP
        result.confidence = 0.7
        return result

    result.unmatched = [w for w in words if len(w) > 3][:10]
    return result


def describe(intent: str) -> str:
    return INTENT_TITLES.get(intent, INTENT_TITLES[UNKNOWN])

