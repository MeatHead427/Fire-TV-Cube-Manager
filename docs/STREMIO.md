# Stremio and Torrentio — how the manager handles them (1.5.0)

Stremio is **already installed** on the Cube. Nothing in this release reinstalls it,
clears its data, signs it out or changes a subscription. The manager verifies, reports
and prepares changes; it never fakes a result.

## What the device actually allows

Verified on the Cube (AFTR / raven, Fire OS 7, Android 9 / API 28):

| Fact | Value | How it was read |
|------|-------|-----------------|
| Package | `com.stremio.one` | `pm list packages` |
| Version | **1.12.1** (versionCode 51048577) | `dumpsys package` |
| SDKs | minSdk **24**, targetSdk 36 → compatible with API 28 | `dumpsys package` |
| ABI | armeabi-v7a | `primaryCpuAbi` |
| Enabled | yes | `User 0: enabled=0` |
| Backup | **ALLOW_BACKUP is set** | `flags=[…]` |
| TV activity | `com.stremio.one/com.stremio.tv.MainActivity` | `cmd package resolve-activity` |
| Installer | com.android.packageinstaller, first installed 2026-12-08 | `dumpsys package` |
| `run-as` (debug access) | **refused**: "package not debuggable" | `run-as com.stremio.one ls` |
| External data dir | does not exist | `ls /sdcard/Android/data/com.stremio.one` |

Consequences, stated plainly:

* The add-on list is **not readable** from the device by ordinary means. It lives in
  the app's private storage (`/data/user/0/com.stremio.one`, not debuggable) and in
  the Stremio **account**, which has no supported API for this application.
* The one supported way to read it is an **Android backup the owner approves on the
  television** (`adb backup … com.stremio.one`). The manager asks for it, parses the
  preferences inside, and never touches the account itself.
* Removing an add-on, or a debrid key inside Torrentio, is an **account-wide** change.
  The manager prepares and verifies the list; the removal happens in Stremio's own
  add-on screen. There is no supported API to do it from the PC, and this release does
  not pretend otherwise.

## Torrentio

Verified against the live service and the real manifest
(`https://torrentio.strem.fun/manifest.json`):

* id `com.stremio.torrentio.addon`, **version 0.0.15**, name Torrentio;
* resource `stream`, types movie / series / anime / other;
* `behaviorHints.configurationRequired = false` → a **free configuration exists**;
* debrid providers are listed as *support* (Real-Debrid, Premiumize, AllDebrid,
  DebridLink, EasyDebrid, Offcloud, TorBox, Put.io, HighWay) — an add-on that merely
  *supports* them is **not** called paid-only.

The configuration segment of the installed URL is parsed for debrid tokens
(`realdebrid=`, `alldebrid=`, `premiumize=`, `debridlink=`, `easydebrid=`,
`offcloud=`, `torbox=`, `putio=`, `highway=`). A key is **always redacted** before it
is displayed, logged or written to a report.

Torrentio is never removed, never replaced and never "fixed" by installing something
else. The Kodi Elementum add-on is a different system and is untouched.

## Payment model of an add-on

| Category | Meaning |
|----------|---------|
| `free` | no paid requirement detected in its manifest or URL |
| `optional-paid` | works free **and** a paid debrid integration is currently configured |
| `paid-only` | its only purpose is a subscription service (Netflix, Disney+, Prime Video, HBO Max, Apple TV+, Paramount+, Peacock, Hulu…) |
| `core` | Stremio itself needs it (Cinemeta, local files, OpenSubtitles) — never offered |
| `unknown` | its manifest could not be read — **never** offered for removal |

A removal list contains only `paid-only` entries; `unknown` and `core` entries are
reported separately and left alone.

## The MANAGE STREMIO page

Sidebar → **Manage Stremio**. Cards, in order:

1. **STREMIO STATUS** — VERIFY STREMIO (package, version, running state, backup
   support), LAUNCH STREMIO (asks first), BACK UP (APPROVE ON TV), and the recovery
   level of the newest backup.
2. **STREMIO ADD-ONS** — filter ALL / FREE / PAID / TORRENT / UNKNOWN and VERIFY
   ADD-ONS. Without an approved backup the page says the list is not readable instead
   of showing an empty "success".
3. **TORRENTIO STATUS** — VERIFY TORRENTIO and CONFIGURE GUIDANCE (the exact steps for
   a free configuration and for clearing a debrid key).
4. **PAID ADD-ON CLEANUP** — REVIEW PAID ADD-ONS (shows the list, warns that it is
   account-wide, requires an explicit acknowledgement), CHECK CONFIGURATION and
   EXPORT DIAGNOSTIC REPORT.

Everything runs off the UI thread; buttons that start something on the television ask
first; nothing is labelled successful until the device or the service answered.

## Where things are stored

Under the application data directory (`%LOCALAPPDATA%\FireTVCubeManager`):

```
backups\stremio\stremio-YYYYmmdd-HHMMSS.ab           Android backup (owner approved)
reports\stremio\stremio-report-YYYYmmdd-HHMMSS.json  redacted diagnostic report
logs\stremio\                                        reserved for diagnostics
```

### Recovery levels

| Level | Meaning |
|-------|---------|
| FULLY SUPPORTED | not achievable here: the account configuration is not local |
| PARTIALLY SUPPORTED | the prefs copy is on the PC, so add-on URLs can be re-entered by hand |
| MANUAL ONLY | the backup worked but contains no add-on URLs, or Android refused it |
| UNAVAILABLE | nothing could be copied |

The page shows which of these applies and **offers no Restore button**, because the
manager cannot restore an account state.

## Guided procedure (when nothing is readable)

1. On the Cube press **BACK UP** in the manager and accept the Android prompt.
2. Run **VERIFY ADD-ONS** and **VERIFY TORRENTIO**.
3. Review the paid list (**REVIEW PAID ADD-ONS**) and acknowledge it.
4. In Stremio → Add-ons remove exactly the listed add-ons (or open Torrentio →
   Configure and clear its debrid key to keep Torrentio but drop the paid service).
5. Return to the manager and press **VERIFY STREMIO** and **VERIFY TORRENTIO** again.

## Talk to Manager

| You say | Intent | What actually runs |
|---------|--------|--------------------|
| "check stremio" | `stremio.status` | package read + running state |
| "verify torrentio" | `stremio.torrentio` | inventory + Torrentio manifest and config |
| "show my stremio add-ons" | `stremio.addons` | inventory from the approved backup |
| "show free stremio add-ons" | `stremio.addons` (filter `free`) | filtered inventory |
| "find paid stremio add-ons" | `stremio.addons` (filter `paid`) | filtered inventory |
| "prepare stremio cleanup" | `stremio.cleanup` | plan + Torrentio check + report, **no change** |
| "check whether real-debrid is configured" | `stremio.cleanup` | Torrentio config inspection |
| "verify stremio after cleanup" | `stremio.cleanup` | re-reads the inventory and Torrentio |

The cleanup capability refuses to report success: without `approved` it returns the
list with "no change was made", and with approval it still says the removal happens in
Stremio, because no supported API exists.

## Known limitations

* Account-synchronised add-ons cannot be deleted or edited from the PC; no supported
  API exists. The manager prepares and verifies.
* Playback is **not** tested by this release. A successful add-on install is not
  playback proof.
* Add-on lists are only readable after an approved backup; a refused prompt leaves the
  inventory unknown, which the page states.
* Debrid keys are never requested, stored or shown, so the manager cannot confirm a key
  is valid — only whether the installed URL contains one.

