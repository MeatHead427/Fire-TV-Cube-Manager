# Release notes — 1.3.0 (Ten-app SIDELOAD catalog, automatic refresh, setup plans)

**Previous releases preserved:** 1.2.0 (`dist-1.2.0/`), 1.1.0 (`dist-1.1.0/`),
1.0.1 (`dist-1.0.1/`), 1.0.0.

## What this release adds

### Ten applications, chosen from current research

| # | Application | Package | Fits | Verified |
|---|-------------|---------|------|----------|
| 1 | Stremio | `com.stremio.one` | torrent playback, add-on catalogues, subtitles | 2026-12-13 |
| 2 | Kodi | `org.xbmc.kodi` | library, add-ons, skins, live TV, downloads | 2026-12-13 |
| 3 | Tubi | `com.tubitv` | free films and series | 2026-12-13 |
| 4 | Pluto TV | `tv.pluto.android` | live television | 2026-12-13 |
| 5 | Plex | `com.plexapp.android` | media library, live TV | 2026-12-13 |
| 6 | VLC for Android | `org.videolan.vlc` | local and network playback, downloads, subtitles | 2026-12-13 |
| 7 | SmartTube | `com.liskovsoft.smarttubetv.beta` | YouTube without Google services | 2026-12-13 |
| 8 | Jellyfin | `org.jellyfin.androidtv` | self-hosted library, live TV | 2026-12-13 |
| 9 | TiviMate | `ar.tvplayer.tv` | IPTV live television with a guide | 2026-12-13 |
| 10 | MX Player | `com.mxtech.videoplayer.ad` | local and downloaded video | 2026-12-13 |

Why these five new entries: each is actively maintained, runs on Android 9 with
32-bit ARM, works with a remote, and covers a requirement the first five did not
(local/network playback, downloads, self-hosted library, IPTV, YouTube).
Candidates that are abandoned, piracy-oriented or arm64-only were rejected; the
catalog notes say so instead of hiding the decision.

### Automatic catalog refresh

* The saved catalog is read first, so the page is populated immediately.
* A background pass then re-checks every entry with a direct source: Kodi mirror,
  Stremio's official page, VLC's official directory, the SmartTube and Jellyfin
  GitHub release pages. Store-only applications are counted, not fetched.
* The status line reads **CATALOG UPDATING**, then **CATALOG UPDATED** with the
  real timestamp from `catalog-state.json`.
* A failed refresh never erases what was proven earlier: the cached version is
  shown, the label becomes **CACHED · <timestamp> (refresh failed)**, and the
  version cell is marked `(cached)`. The next refresh can be manual.
* Nothing on the network runs on the UI thread; the Tk loop only receives the
  finished result through the existing dispatcher.

### Per-application add-ons / skins / configuration panel

Each card has an expandable **ADD-ONS / SKINS / CONFIGURATION** section. It is
filled from the catalog data, so a row exists only where the application really
has something:

* Required components, recommended add-ons, streaming sources, skins, themes,
  subtitles, metadata, playback settings, download settings, configuration,
  live TV, media library.
* Every row shows name, version, description, compatibility, status, source,
  dependencies and its own verification date.
* Actions follow the row: `CONFIGURE` for settings, `VIEW DETAILS` for steps that
  happen on the television, `INSTALL` only where the manager can install.
* Applications with no add-on system show their real settings and say plainly
  that there are no add-ons (Tubi, Pluto TV, Plex, VLC, SmartTube, Jellyfin,
  TiviMate, MX Player).
* Stremio rows are labelled as account add-ons: the manager will not pretend to
  install an add-on that lives in a Stremio account.

### SET UP APPLICATION

A prominent button on every card builds a plan from the real device state and
the cached catalog: install or update the package, then the settings and
television-side steps in order. Nothing runs until the plan is approved with the
existing approval dialog. The plan is capped at twelve steps and prefers the
lightest reliable configuration.

### Talk to Manager

New and extended intents, all inside plan → approval → executor:

* `sideload.list` — now ten applications, and with a capability filter:
  "show applications that support torrent playback", "… downloads", "… live tv".
* `sideload.setup` — "set up Stremio", "install recommended components for vlc",
  "set up the selected application". Read-only: it reports the plan and never
  installs on its own.
* New application names are understood: VLC, SmartTube, Jellyfin, TiviMate,
  MX Player.

### Compatibility fixes found on the way

* Multi-architecture sources are handled honestly: VLC's page publishes four
  APKs, the manager picks `armeabi-v7a`; SmartTube's release page publishes
  stable, beta, arm64, x86 and universal assets, and the stable 32-bit asset
  wins over a newer beta.
* Some applications change package id between channels (SmartTube). Accepted ids
  are declared per entry, validated, used for detection, and used for a
  reversible uninstall.

## Fixed during this release

* **Startup crash in the packaged build.** 1.3.0's first build exited with
  `AttributeError: module 'app.paths' has no attribute 'data_dir'` while the
  SIDELOAD page was constructed, so the window never appeared. The cache path is
  now the module constant `streaming.DEFAULT_STATE_FILE`, built from
  `paths.ROOT`. It was found by launching the built EXE and reading
  `%LOCALAPPDATA%\FireTVCubeManager\logs\firetv-manager.log`, not by the test
  suite — the suite redirects that path to a temp folder, which had hidden it. A
  test now asserts the constant's real location, which the redirection cannot mask.
* A catalog file written by 1.2.0 (five entries) is upgraded in place instead of
  silently keeping the old list.

## Not verified in this release

* No application was installed on the physical Cube in this session; the install
  path is exercised against the simulated device only.
* The automatic refresh was tested with a stubbed resolver. Live fetches were
  performed by hand against VLC's directory and the SmartTube release page; the
  packaged EXE's SIDELOAD page was not screenshotted.
* Jellyfin's `repo.jellyfin.org` blocks scripted listing, so its GitHub release
  page is read instead. If no asset link is visible the card says to use
  INSTALL CUSTOM APK.
