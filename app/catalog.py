"""Reference knowledge about Fire TV packages and model codes.

This module is deliberately a *hint* layer.  Every entry is either a well-known
Amazon/Android package id or a model code that the device reports itself.  When a
package is not listed here the application says so instead of inventing details.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

CRITICAL = "critical"
HIGH = "high"
MEDIUM = "medium"
LOW = "low"


# --------------------------------------------------------------------- models
@dataclass(frozen=True)
class ModelInfo:
    marketing_name: str
    generation: str
    codename: str = ""


MODEL_CODES: Dict[str, ModelInfo] = {
    "AFTGAZL": ModelInfo("Fire TV Cube (3rd Generation, 2022)", "3rd generation", "gazelle"),
    "AFTR": ModelInfo("Fire TV Cube (2nd Generation, 2019)", "2nd generation", "raven"),
    "AFTA": ModelInfo("Fire TV Cube (2nd Generation, 2019)", "2nd generation", "raven"),
    "AFTFA": ModelInfo("Fire TV Cube (1st Generation, 2018)", "1st generation", "cube"),
    # Other Fire TV family members are listed only so the dashboard can label a
    # device correctly if one is ever connected; they are not Cube models.
    "AFTMM": ModelInfo("Fire TV Stick 4K (2018)", "Fire TV Stick", "mantis"),
    "AFTKA": ModelInfo("Fire TV Stick 4K Max (2021)", "Fire TV Stick", "mustang"),
    "AFTKRT": ModelInfo("Fire TV Stick 4K Max (2nd Gen, 2023)", "Fire TV Stick", "karat"),
    "AFTKM": ModelInfo("Fire TV Stick 4K (2nd Gen, 2023)", "Fire TV Stick", "kramer"),
    "AFTSSS": ModelInfo("Fire TV Stick Lite (2020)", "Fire TV Stick", "sheldon"),
    "AFTSS": ModelInfo("Fire TV Stick (3rd Gen, 2020)", "Fire TV Stick", "sheldonp"),
    "AFTT": ModelInfo("Fire TV Stick (2nd Gen, 2016)", "Fire TV Stick", "tank"),
    "AFTN": ModelInfo("Fire TV (3rd Gen Pendant, 2017)", "Fire TV", "needle"),
    "AFTB": ModelInfo("Fire TV (1st Gen, 2014)", "Fire TV", "bueller"),
}

#: Fire OS -> Android API level, used only to sanity check what the device says.
FIRE_OS_ANDROID: Dict[str, str] = {
    "Fire OS 6": "Android 7.1 (API 25)",
    "Fire OS 7": "Android 9 (API 28)",
    "Fire OS 8": "Android 11 (API 30)",
}


def describe_model(model_code: str, device_codename: str = "") -> Optional[ModelInfo]:
    """Look up a friendly model name from the reported model code or codename."""
    code = (model_code or "").strip().upper()
    if code in MODEL_CODES:
        return MODEL_CODES[code]
    codename = (device_codename or "").strip().lower()
    if codename:
        for info in MODEL_CODES.values():
            if info.codename == codename:
                return info
    return None


# ------------------------------------------------------------------ packages
@dataclass(frozen=True)
class KnownPackage:
    """What we know about one package id, independent of any single device."""

    name: str
    category: str
    risk: str
    note: str = ""
    vendor: str = "Amazon"


KNOWN_PACKAGES: Dict[str, KnownPackage] = {}
KNOWN_USER_APPS: Dict[str, KnownPackage] = {}


def _amazon(name: str, category: str, risk: str, note: str = "") -> KnownPackage:
    return KnownPackage(name, category, risk, note, vendor="Amazon")


def _android(name: str, category: str, risk: str, note: str = "") -> KnownPackage:
    return KnownPackage(name, category, risk, note, vendor="Android")


def _third(name: str, category: str, risk: str, note: str = "") -> KnownPackage:
    return KnownPackage(name, category, risk, note, vendor="Third-party")
KNOWN_PACKAGES.update({
    # ---- Android platform --------------------------------------------------
    "android": _android("Android System Framework", "System Framework", CRITICAL,
                        "The Android runtime itself."),
    "com.android.systemui": _android("System UI", "System Framework", CRITICAL),
    "com.android.settings": _android("Android Settings", "Settings", CRITICAL),
    "com.android.packageinstaller": _android(
        "Package Installer", "Package Management", CRITICAL,
        "Required to install or uninstall any app."),
    "com.android.permissioncontroller": _android(
        "Permission Controller", "System Framework", CRITICAL),
    "com.android.providers.settings": _android(
        "Settings Provider", "System Framework", CRITICAL),
    "com.android.providers.media": _android("Media Provider", "System Framework", HIGH),
    "com.android.providers.downloads": _android(
        "Download Manager", "System Framework", HIGH),
    "com.android.providers.contacts": _android(
        "Contacts Provider", "System Framework", HIGH),
    "com.android.providers.telephony": _android(
        "Telephony Provider", "System Framework", HIGH),
    "com.android.providers.calendar": _android(
        "Calendar Provider", "System Framework", MEDIUM),
    "com.android.bluetooth": _android(
        "Bluetooth", "Network & Connectivity", CRITICAL,
        "Bluetooth stack used by Fire TV remotes, speakers and gamepads."),
    "com.android.nfc": _android("NFC Service", "Network & Connectivity", HIGH),
    "com.android.keychain": _android("Key Chain", "System Framework", CRITICAL),
    "com.android.shell": _android(
        "Shell (ADB)", "Development", CRITICAL,
        "The shell ADB talks to. Removing it ends remote management."),
    "com.android.certinstaller": _android(
        "Certificate Installer", "System Framework", CRITICAL),
    "com.android.defcontainer": _android(
        "Package Optimiser", "Package Management", CRITICAL),
    "com.android.externalstorage": _android(
        "External Storage", "System Framework", HIGH),
    "com.android.documentsui": _android("Files", "System Framework", MEDIUM),
    "com.android.managedprovisioning": _android(
        "Work Profile Setup", "Device Setup", HIGH),
    "com.android.vpndialogs": _android("VPN Dialog", "Network & Connectivity", HIGH),
    "com.android.inputmethod.latin": _android(
        "Android Keyboard", "Remote & Input", HIGH),
    "com.android.location.fused": _android(
        "Fused Location", "System Framework", HIGH),
    "com.android.captiveportallogin": _android(
        "Captive Portal Login", "Network & Connectivity", MEDIUM),
    "com.android.backupconfirm": _android(
        "Backup Confirmation", "System Framework", MEDIUM),
    "com.android.dreams.basic": _android("Basic Daydreams", "Screensaver", LOW),
    "com.android.printspooler": _android("Print Spooler", "System Framework", LOW),
    "com.android.printservice.recommendation": _android(
        "Print Service Recommendation", "System Framework", LOW),
    "com.android.wallpaperbackup": _android(
        "Wallpaper Backup", "System Framework", LOW),
    "com.android.mtp": _android("MTP Host", "System Framework", MEDIUM),
    "com.android.bookmarkprovider": _android(
        "Bookmark Provider", "System Framework", LOW),
    "com.android.cts.ctsshim": _android("CTS Shim", "Diagnostics & Logging", LOW),
    "com.android.cts.priv.ctsshim": _android(
        "CTS Privileged Shim", "Diagnostics & Logging", LOW),
})

#: Popular apps that are frequently sideloaded or installed from the Appstore.
#: These are ordinary user applications: low risk, normal uninstall.
KNOWN_USER_APPS.update({
    "com.netflix.ninja": _third("Netflix", "Media & Streaming", LOW),
    "com.disney.disneyplus": _third("Disney+", "Media & Streaming", LOW),
    "com.hulu.livingroomplus": _third("Hulu", "Media & Streaming", LOW),
    "com.hulu.plus": _third("Hulu", "Media & Streaming", LOW),
    "com.hulu.plus.firetv": _third("Hulu (Fire TV)", "Media & Streaming", LOW),
    "com.google.android.youtube.tv": _third("YouTube", "Media & Streaming", LOW),
    "com.google.android.youtube.tvmusic": _third("YouTube Music", "Media & Streaming", LOW),
    "com.google.android.youtube.tvunplugged": _third("YouTube TV", "Media & Streaming", LOW),
    "com.spotify.tv.android": _third("Spotify", "Media & Streaming", LOW),
    "com.plexapp.android": _third("Plex", "Media & Streaming", LOW),
    "com.peacocktv.peacockandroid": _third("Peacock", "Media & Streaming", LOW),
    "com.wbd.stream": _third("Max", "Media & Streaming", LOW),
    "com.hbo.hbonow": _third("HBO", "Media & Streaming", LOW),
    "com.apple.atve.amazon.appletv": _third("Apple TV", "Media & Streaming", LOW),
    "com.apple.atve.androidtv.appletv": _third("Apple TV+", "Media & Streaming", LOW),
    "tv.twitch.android.app": _third("Twitch", "Media & Streaming", LOW),
    "com.crunchyroll.crunchyroid": _third("Crunchyroll", "Media & Streaming", LOW),
    "com.tubitv": _third("Tubi", "Media & Streaming", LOW),
    "com.paramount.android.pplus": _third("Paramount+", "Media & Streaming", LOW),
    "com.paramount.paramountplus": _third("Paramount+", "Media & Streaming", LOW),
    "com.cbs.ott": _third("Paramount+ (CBS)", "Media & Streaming", LOW),
    "com.bydeluxe.d3.android.program.starz": _third("Starz", "Media & Streaming", LOW),
    "com.starz.starzplay.firetv": _third("Starz (Fire TV)", "Media & Streaming", LOW),
    "com.showtime.calypso": _third("Showtime", "Media & Streaming", LOW),
    "com.showtime.standalone": _third("Showtime Anytime", "Media & Streaming", LOW),
    "com.espn.score_center": _third("ESPN", "Media & Streaming", LOW),
    "com.espn.gtv": _third("ESPN (TV)", "Media & Streaming", LOW),
    "com.discovery.discoveryplus.firetv": _third("Discovery+", "Media & Streaming", LOW),
    "com.discovery.dplus": _third("Discovery+", "Media & Streaming", LOW),
    "com.amcplus.amcnetworks": _third("AMC+", "Media & Streaming", LOW),
    "com.mgm.epix.firetv": _third("MGM+", "Media & Streaming", LOW),
    "com.fubo.firetv.screen": _third("Fubo", "Media & Streaming", LOW),
    "com.sling": _third("Sling TV", "Media & Streaming", LOW),
    "com.siriusxm.firetv": _third("SiriusXM", "Media & Streaming", LOW),
    "org.xbmc.kodi": _third("Kodi", "Media & Streaming", LOW),
    "com.stremio.one": _third("Stremio", "Media & Streaming", LOW),
    "org.videolan.vlc": _third("VLC for Android", "Media & Streaming", LOW),
    "org.courville.nova": _third("NOVA Video Player", "Media & Streaming", LOW),
    "org.jellyfin.androidtv": _third("Jellyfin", "Media & Streaming", LOW),
    "com.liskovsoft.smarttubetv": _third("SmartTube", "Media & Streaming", LOW),
    "com.liskovsoft.smarttubetv.beta": _third("SmartTube Beta", "Media & Streaming", LOW),
    "com.esaba.downloader": _third("Downloader", "Sideloading & Tools", LOW),
    "io.github.visnkmr.bapl": _third(
        "Background Apps and Process List", "Utilities", LOW,
        "Lists and stops running background apps on Fire TV."),
    "com.ixolit.ipvanish": _third("IPVanish VPN", "Network & VPN", LOW),
    "com.ipvanish.vpn": _third("IPVanish VPN", "Network & VPN", LOW),
    "link.unlinked": _third("Unlinked", "Sideloading & Tools", LOW),
    "com.apktime.apktime": _third("APKTime", "Sideloading & Tools", LOW),
    "flix.com.vision": _third("FLIX VISION", "Media & Streaming", LOW),
    "com.player.bear": _third("Fluid Video Player", "Media & Streaming", LOW),
    "com.community.mbox.tv": _third("MovieBoxTV", "Media & Streaming", LOW),
    "com.booking.okrtravel": _third("CinePlus", "Media & Streaming", LOW),
})

#: Categories whose packages must never be removed in bulk.
PROTECTED_CATEGORIES = frozenset({
    "Launcher & Home", "System Framework", "Settings", "Package Management",
    "Account & Sign-in", "Network & Connectivity", "Remote & Input",
    "Updates & Services", "DRM & Playback", "Device Setup", "Development",
    "Voice & Alexa", "Accessibility",
})

CATEGORY_ORDER = (
    "Launcher & Home", "System Framework", "Settings", "Package Management",
    "Account & Sign-in", "Network & Connectivity", "Remote & Input", "Voice & Alexa",
    "Updates & Services", "DRM & Playback", "Device Setup", "Accessibility",
    "Media & Streaming", "Shopping & Ads", "Screensaver", "Background Service",
    "Diagnostics & Logging", "Development", "Third-party App", "Uncategorised",
)


def lookup(package: str) -> Optional[KnownPackage]:
    """Known metadata for a package id, or ``None`` when we have no reference."""
    return KNOWN_PACKAGES.get(package) or KNOWN_USER_APPS.get(package)


# ------------------------------------------------------- Amazon Fire TV apps
KNOWN_PACKAGES.update({
    "com.amazon.tv.launcher": _amazon(
        "Fire TV Home", "Launcher & Home", CRITICAL,
        "The Fire TV home screen itself. Disabling it leaves the device without a launcher."),
    "com.amazon.tv.settings": _amazon(
        "Fire TV Settings", "Settings", CRITICAL,
        "Device settings. Without it Fire TV options cannot be changed."),
    "com.amazon.tv.settings.v2": _amazon(
        "Fire TV Settings (v2)", "Settings", CRITICAL,
        "Device settings on newer Fire OS builds."),
    "com.amazon.device.settings": _amazon(
        "Device Settings Provider", "Settings", HIGH,
        "Stores Fire TV device settings."),
    "com.amazon.venezia": _amazon(
        "Amazon Appstore", "Package Management", CRITICAL,
        "Installs and updates apps on Fire TV."),
    "com.amazon.device.software.ota": _amazon(
        "System Updates (OTA)", "Updates & Services", CRITICAL,
        "Downloads and applies Fire OS updates."),
    "com.amazon.device.software.ota.override": _amazon(
        "System Updates (override)", "Updates & Services", HIGH),
    "com.amazon.tv.forcedotaupdater.v2": _amazon(
        "Forced OTA Updater", "Updates & Services", HIGH),
    "com.amazon.identity": _amazon(
        "Amazon Account Services", "Account & Sign-in", CRITICAL,
        "Amazon sign-in used by the launcher, Prime Video and the Appstore."),
    "com.amazon.dcp": _amazon(
        "Amazon Device Messaging & DRM", "DRM & Playback", CRITICAL,
        "Registration, push messaging and protected playback support."),
    "com.amazon.device.messaging": _amazon(
        "Amazon Device Messaging (ADM)", "Background Service", HIGH),
    "com.amazon.tv.ottssocomponent": _amazon(
        "Single Sign-On Component", "Account & Sign-in", HIGH),
    "com.amazon.tcomm": _amazon(
        "Amazon Inter-process Transport", "Background Service", HIGH),
    "com.amazon.webview": _amazon(
        "Amazon WebView", "System Framework", HIGH,
        "Renders web content inside many Fire TV apps."),
    "com.amazon.tv.notificationcenter": _amazon(
        "Notification Center", "System Framework", HIGH),
    "com.amazon.dialservice": _amazon(
        "DIAL Service (casting)", "Network & Connectivity", HIGH,
        "Lets phone apps discover and launch apps on the TV."),
    # ---- Amazon: remote, input, voice --------------------------------------
    "com.amazon.tv.ime": _amazon(
        "Fire TV Keyboard", "Remote & Input", CRITICAL,
        "On-screen keyboard. Removing it breaks text entry everywhere."),
    "com.amazon.storm.lightning.services": _amazon(
        "Fire TV Remote Service", "Remote & Input", CRITICAL,
        "Handles the physical remote control."),
    "com.amazon.storm.lightning.tutorial": _amazon(
        "Remote Tutorial", "Remote & Input", LOW),
    "com.amazon.ceviche": _amazon(
        "Alexa Voice Component", "Voice & Alexa", HIGH),
    "com.amazon.vizzini": _amazon(
        "Alexa Language Understanding", "Voice & Alexa", HIGH),
    # ---- Amazon: media and optional apps ----------------------------------
    "com.amazon.amazonvideo.livingroom": _amazon(
        "Prime Video", "Media & Streaming", MEDIUM, "Streaming app."),
    "com.amazon.avod": _amazon(
        "Prime Video (mobile client)", "Media & Streaming", MEDIUM),
    "com.amazon.avod.thirdpartyclient": _amazon(
        "Prime Video Third-party Client", "Media & Streaming", MEDIUM),
    "com.amazon.ftv.screensaver": _amazon(
        "Amazon Photos Screensaver", "Screensaver", LOW),
    "com.amazon.tv.ftvambient": _amazon(
        "Ambient Experience", "Screensaver", LOW),
    "com.amazon.shoptv.firetv.client": _amazon(
        "Amazon Shopping (TV)", "Shopping & Ads", LOW),
    "com.amazon.shoptv.client": _amazon(
        "Amazon ShopTV Client", "Shopping & Ads", LOW),
    "com.amazon.alexashopping": _amazon(
        "Alexa Shopping", "Shopping & Ads", LOW),
    "com.amazon.kso.blackbird": _amazon(
        "Amazon Special Offers / Ads", "Shopping & Ads", LOW,
        "Promotional lock-screen and banner offers."),
    "com.amazon.sneakpeek": _amazon(
        "Amazon Sneak Peek", "Shopping & Ads", LOW,
        "Auto-playing promotional video previews."),
    "com.amazon.ftvads.deeplinking": _amazon(
        "Fire TV Ads Deep Linking", "Shopping & Ads", LOW),
    "com.amazon.media.recommendations": _amazon(
        "Amazon Media Recommendations", "Shopping & Ads", LOW),
    "com.amazon.recess": _amazon(
        "Amazon Recess (Promotions)", "Shopping & Ads", LOW),
    "com.amazon.hedwig": _amazon(
        "Amazon Hedwig Feeds", "Shopping & Ads", LOW),
    "com.amazon.ags.app": _amazon(
        "Amazon GameCircle", "Shopping & Ads", LOW),
    # ---- Amazon: optional bloat / screensavers / onboarding ----------------
    "com.amazon.bueller.photos": _amazon(
        "Amazon Photos (Fire TV)", "Screensaver", LOW),
    "com.amazon.bueller.music": _amazon(
        "Amazon Music (Legacy TV)", "Media & Streaming", LOW),
    "com.amazon.mp3": _amazon(
        "Amazon Music", "Media & Streaming", LOW),
    "com.amazon.tv.fss": _amazon(
        "Fire TV Screensaver Feed", "Screensaver", LOW),
    "com.amazon.ftv.xpicker": _amazon(
        "Screensaver Picker", "Screensaver", LOW),
    "com.amazon.tv.ooberesource": _amazon(
        "OOBE Onboarding Resources", "Background Service", LOW),
    "com.amazon.tmm.tutorial": _amazon(
        "Fire TV Help Tutorial", "Background Service", LOW),
    "com.amazon.tv.releasenotes": _amazon(
        "Fire OS Release Notes", "Background Service", LOW),
    "com.amazon.tv.legal.notices": _amazon(
        "Legal Notices Viewer", "Background Service", LOW),
    "com.amazon.ods.kindleconnect": _amazon(
        "Kindle Connect", "Background Service", LOW),
    "com.amazon.minitv.android.app": _amazon(
        "Amazon miniTV", "Media & Streaming", LOW),
    "com.amazon.imdb.tv.android.app": _amazon(
        "Amazon Freevee / IMDb TV", "Media & Streaming", LOW),
    "com.amazon.whisperlink.core.android": _amazon(
        "Whisperlink Background Discovery", "Background Service", MEDIUM),
    # ---- Amazon: protected playback / equipment control --------------------
    "com.amazon.firebat": _amazon(
        "Prime Video Playback Engine", "DRM & Playback", CRITICAL,
        "Load-bearing playback dependency; disabling can break Prime Video and DRM."),
    "com.amazon.client.metrics.api": _amazon(
        "Equipment Control Metrics API", "System Framework", HIGH,
        "Used by Fire TV Cube IR/CEC equipment control for soundbars and TVs."),
    # ---- Amazon: diagnostics & telemetry ----------------------------------
    "com.amazon.device.crashmanager": _amazon(
        "Crash Manager", "Diagnostics & Logging", LOW),
    "com.amazon.device.logmanager": _amazon(
        "Log Manager", "Diagnostics & Logging", LOW),
    "com.amazon.device.metrics": _amazon(
        "Device Metrics Collector", "Diagnostics & Logging", LOW),
    "com.amazon.client.metrics": _amazon(
        "Client Metrics Service", "Diagnostics & Logging", LOW),
    "com.amazon.tv.fw.metrics": _amazon(
        "Firmware Metrics Reporter", "Diagnostics & Logging", LOW),
    "com.amazon.logan": _amazon(
        "Amazon Logan Telemetry", "Diagnostics & Logging", LOW),
    "com.amazon.tv.acr": _amazon(
        "Automatic Content Recognition (ACR)", "Diagnostics & Logging", LOW,
        "Tracks viewing habits across HDMI and apps for targeted ads."),
    "com.amazon.hybridadidservice": _amazon(
        "Advertising ID Service", "Diagnostics & Logging", LOW),
    "com.amazon.tv.developer.dataservice": _amazon(
        "Developer Data Telemetry", "Diagnostics & Logging", LOW),
    "com.amazon.device.sale.service": _amazon(
        "Device Sale Telemetry", "Diagnostics & Logging", LOW),
})


# ------------------------------------------------ cleaner / debloat groups
#: Safe telemetry, tracking and ad-pipeline packages curated from open-source
#: Fire TV debloat lists (firestrip, firetv-safe-debloat, tv-tweak, XDA).
#: Excludes ``com.amazon.client.metrics.api`` (IR/CEC equipment control) and
#: ``com.amazon.firebat`` (Prime Video / DRM engine).
TELEMETRY_AD_PACKAGES: frozenset[str] = frozenset({
    "com.amazon.device.crashmanager",
    "com.amazon.device.logmanager",
    "com.amazon.device.metrics",
    "com.amazon.client.metrics",
    "com.amazon.tv.fw.metrics",
    "com.amazon.logan",
    "com.amazon.tv.acr",
    "com.amazon.hybridadidservice",
    "com.amazon.tv.developer.dataservice",
    "com.amazon.device.sale.service",
    "com.amazon.kso.blackbird",
    "com.amazon.sneakpeek",
    "com.amazon.ftvads.deeplinking",
    "com.amazon.media.recommendations",
    "com.amazon.recess",
    "com.amazon.hedwig",
})

#: Optional Amazon bloatware, shopping, tutorials and promotional preinstalls.
BLOATWARE_PACKAGES: frozenset[str] = frozenset({
    "com.amazon.shoptv.firetv.client",
    "com.amazon.shoptv.client",
    "com.amazon.alexashopping",
    "com.amazon.ags.app",
    "com.amazon.bueller.photos",
    "com.amazon.bueller.music",
    "com.amazon.tv.fss",
    "com.amazon.ftv.xpicker",
    "com.amazon.tv.ooberesource",
    "com.amazon.tmm.tutorial",
    "com.amazon.storm.lightning.tutorial",
    "com.amazon.tv.releasenotes",
    "com.amazon.tv.legal.notices",
    "com.amazon.ods.kindleconnect",
    "com.amazon.minitv.android.app",
    "com.amazon.imdb.tv.android.app",
    "com.amazon.ftv.screensaver",
    "com.amazon.tv.ftvambient",
    "com.amazon.whisperlink.core.android",
    "com.android.dreams.basic",
    "com.android.printspooler",
    "com.android.printservice.recommendation",
    "com.android.cts.ctsshim",
    "com.android.cts.priv.ctsshim",
})

#: Subscription / paid streaming services (user chooses whether to disable/remove).
PAID_SERVICE_PACKAGES: frozenset[str] = frozenset({
    "com.netflix.ninja",
    "com.disney.disneyplus",
    "com.hulu.livingroomplus",
    "com.hulu.plus",
    "com.hulu.plus.firetv",
    "com.wbd.stream",
    "com.hbo.hbonow",
    "com.peacocktv.peacockandroid",
    "com.paramount.android.pplus",
    "com.paramount.paramountplus",
    "com.cbs.ott",
    "com.apple.atve.amazon.appletv",
    "com.apple.atve.androidtv.appletv",
    "com.bydeluxe.d3.android.program.starz",
    "com.starz.starzplay.firetv",
    "com.showtime.calypso",
    "com.showtime.standalone",
    "com.espn.score_center",
    "com.espn.gtv",
    "com.discovery.discoveryplus.firetv",
    "com.discovery.dplus",
    "com.amcplus.amcnetworks",
    "com.mgm.epix.firetv",
    "com.fubo.firetv.screen",
    "com.sling",
    "com.google.android.youtube.tvunplugged",
    "com.google.android.youtube.tvmusic",
    "com.spotify.tv.android",
    "com.siriusxm.firetv",
    "com.crunchyroll.crunchyroid",
    "com.amazon.amazonvideo.livingroom",
    "com.amazon.avod",
    "com.amazon.avod.thirdpartyclient",
    "com.amazon.mp3",
})
