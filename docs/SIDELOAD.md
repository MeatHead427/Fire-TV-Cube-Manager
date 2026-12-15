# SIDELOAD — featured streaming applications (1.6.1)

## The eleven cards

| Application | Package | Content | Add-ons | Skins | Distribution |
| --- | --- | --- | --- | --- | --- |
| Stremio | `com.stremio.one` | Movies, series, torrent playback, add-on catalogs | Yes — manifest based | No (appearance settings only) | Android TV APK on stremio.com |
| Kodi | `org.xbmc.kodi` | Dashboard, live TV, add-ons, skins, local files | Yes — official repositories | **Yes** — official repository, activation verified | mirrors.kodi.tv |
| Tubi | `com.tubitv` | Free movies, series, live news | No | No | Fire TV Appstore |
| Pluto TV | `tv.pluto.android` | Free live TV, on-demand channels | No | No | Fire TV Appstore |
| Plex | `com.plexapp.android` | Personal libraries, free catalogue, live TV | No (plug-ins are a *server* feature) | No (appearance settings only) | Fire TV Appstore |
| VLC for Android | `org.videolan.vlc` | Local and network video, downloads, subtitles | No | No | get.videolan.org (per-ABI APKs) |
| SmartTube | `com.liskovsoft.smarttubetv.beta` | YouTube without Google services, SponsorBlock | No | No | GitHub releases (stable / beta) |
| Jellyfin | `org.jellyfin.androidtv` | Self-hosted library, live TV, subtitles | No (plugins are server-side) | No | GitHub releases |
| TiviMate | `ar.tvplayer.tv` | IPTV live television, EPG, recording | No | No | Google Play (store only) |
| MX Player | `com.mxtech.videoplayer.ad` | Local and downloaded video, network streams | No | No | Google Play / Fire TV Appstore |
| NOVA Video Player | `org.courville.nova` | Local, USB and network video, subtitles, artwork | No | No (its own playback settings) | GitHub releases (per-ABI APKs) |

Research values are stored with the date they were checked (`checked: 2026-12-13`,
and `2026-12-15` for NOVA).

Why these five additions: each is maintained, runs on Android 9 with 32-bit ARM,
works with a remote, and covers a requirement the first five did not — local and
network playback (VLC, MX Player), downloads (VLC, MX Player), a self-hosted
library (Jellyfin), IPTV (TiviMate) and a Google-free YouTube client (SmartTube).
Abandoned or piracy-oriented candidates were rejected rather than listed.

NOVA (1.6.1) is the second open-source player: it is the one entry that reads
SMB/UPnP/FTP/SFTP/WebDAV shares and USB storage into a single library, and its
per-ABI APKs are published by the project itself. It has no add-on store and no
skin engine, so the card disables **ADD-ONS** instead of inventing rows.

## Automatic refresh, then manual refresh

1. The saved catalog is read first, so eleven cards appear immediately.
2. A background pass re-checks each entry against its declared official source
   (Kodi mirror, Stremio page, VLC directory, SmartTube, Jellyfin and NOVA GitHub
   release pages). Store-only applications are counted, not fetched.
3. The status line reads **CATALOG UPDATING**, then **CATALOG UPDATED** with the
   timestamp from `%LOCALAPPDATA%\FireTVCubeManager\catalog-state.json`.
4. A failed pass keeps everything proven earlier: **CACHED · <timestamp>
   (refresh failed)**, the version cell shows `(cached)`, and REFRESH CATALOG
   retries. A temporary website failure never empties the catalog.

The GUI thread never performs a fetch; results arrive through the dispatcher.

## Add-ons / skins / configuration panel

Every card has an expandable **ADD-ONS / SKINS / CONFIGURATION** section filled
from the catalog data, so rows exist only where the application really has them:
required components, recommended add-ons, streaming sources, skins, themes,
subtitles, metadata, playback settings, download settings, configuration, live
TV and media library. Each row carries name, version, description, compatibility,
status, source, dependencies and its own verification date, with only the actions
that make sense (`CONFIGURE`, `VIEW DETAILS`, `INSTALL`).

Applications without an add-on system show their real settings and say so:
*"No add-ons, skins or configuration are exposed by this application."*

## SET UP APPLICATION

The prominent button builds a plan from the installed version and the cached
catalog, shows it, and asks for approval before installing or updating the
package. Component steps are guided on the television. The plan is capped at
twelve steps and prefers the lightest reliable configuration; existing settings
are never rewritten from Windows.

## What the manager actually does

* **Detection** — the real installed version comes from `dumpsys package`, and
  accepted package ids are checked per entry (SmartTube changes id by channel).
* **Resolution** — at refresh time, not compiled in:
  * Kodi → the official mirror, stable builds only, ABI matched (`armeabi-v7a`).
  * Stremio → the official Android TV section, ARM APK, never `rc` over stable.
  * VLC → `get.videolan.org/vlc-android/last/`, the `armeabi-v7a` build of four.
  * SmartTube / Jellyfin / NOVA → GitHub release pages, stable 32-bit asset
    preferred (`armeabi-v7a`). If GitHub does not expose the asset link, the card
    reports that instead of inventing a URL and points at INSTALL CUSTOM APK.
  * Tubi / Pluto / Plex / TiviMate / MX Player → **OPEN STORE** with an Appstore
    deep link instead of a pretend APK.
* **Validation** — package id(s), minimum API, native ABIs and the signature
  block are checked before any approval dialog appears.
* **Install** — `adb install -r`; the version is read back afterwards, and a
  mismatch is reported as **not verified**.
* **Uninstall** — `pm uninstall --user 0` on the package that is actually
  installed, so `pm install-existing` restores it.

## Refreshing the catalog without rebuilding

`%LOCALAPPDATA%\FireTVCubeManager\catalog\streaming-apps.json` holds the catalog.
Edit it (add an application, change a source URL, update `checked`) and press
**REFRESH CATALOG**; no rebuild is needed. A file written by an older release is
upgraded in place: existing entries keep local edits and any missing default entry
is appended once. Version 3 (1.6.1) appends NOVA Video Player to the ten entries
saved by 1.6.0, then rewrites the file at version 3 so the next start is a no-op.

## Custom APK

**INSTALL CUSTOM APK** inspects the file you choose: package, version, minimum API,
architectures, size, SHA-256, declared permissions and compatibility problems.
Nothing is installed until you tick the approval box, and the result is verified
against the package manager afterwards.

## Talking to it

| Say | What runs |
| --- | --- |
| "install Stremio" | catalog read → official resolve → validate → **approval** → install → verify |
| "install NOVA" | the same path for the second open-source player |
| "install Pluto TV" | same, but ends as a manual OPEN STORE step |
| "show the ten featured streaming applications" | read-only catalog + device state |
| "show applications that support torrent playback" | the same, filtered to Stremio |
| "show applications that support downloads" / "… live tv" | filtered read-only catalog |
| "check whether Plex needs updating" | update check across installed apps |
| "update my streaming applications" | the same, for every installed entry |
| "show compatible Stremio add-ons" | capability explanation (no install) |
| "show available Kodi skins" | official skin list for the installed Kodi branch |
| "set up Stremio" | read-only setup plan (install step still needs approval) |
| "install recommended components for vlc" | the same plan for VLC |

Every device-changing step still passes through the existing plan → approval →
executor pipeline; SIDELOAD adds capabilities to it, not a second installer.
