# Fire TV Cube Manager

<p><img src="assets/app_icon.png" alt="Fire TV Cube Manager icon" width="96"></p>

[![Release](https://img.shields.io/github/v/release/MeatHead427/Fire-TV-Cube-Manager?style=flat-square)](https://github.com/MeatHead427/Fire-TV-Cube-Manager/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Platform: Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square)](https://github.com/MeatHead427/Fire-TV-Cube-Manager/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square)](pyproject.toml)
[![Support on Ko-fi](https://img.shields.io/badge/Support-Ko--fi-FF5E5B?style=flat-square&logo=ko-fi&logoColor=white)](https://ko-fi.com/meathead427)

A Windows desktop application that connects to your own Amazon Fire TV Cube and lets you
inspect, manage, organise and safely clean it up — without typing ADB commands.

**Project Developer:** Kenneth S. ([MeatHead427](https://github.com/MeatHead427))  
**GitHub Handle:** [MeatHead427](https://github.com/MeatHead427)  
**Support / Donate:** [Ko-fi (meathead427)](https://ko-fi.com/meathead427)  
**Version:** 1.7.8 (Kodi Skin Activation, Log Rotation & Transitive Dependencies Fix)  
**License:** [MIT](LICENSE) — open source and free to fork, modify, and contribute  
**Built for:** Windows 10 / 11 · Python 3.10+ (stdlib only) · ADB (Android SDK Platform Tools)

---

## 0.0 What is new in 1.7.8 — Kodi Skin Activation & Dependency Fix

Fixes the skin activation failures on Kodi 21 (Omega) / Fire OS 8 where a skin installed
cleanly but reported `Kodi reports 'no skin' instead of 'skin.<name>'`:

* **Strip stale `default="true"` in `guisettings.xml` (`app/kodi.py`):** Rewrites
  `<setting id="lookandfeel.skin">` without `default="true"` so Kodi 21 honors the
  selected skin instead of silently falling back to `skin.estuary`.
* **Fix `kodi.log` rotation detection:** Archives `kodi.log` to `kodi.old.log` while Kodi
  is stopped and adds a first-line (`head -n 1`) rotation check so verification always
  reads the fresh launch log even when its byte size is equal to or larger than the old
  log. Also breaks early if Kodi finishes booting into a different skin.
* **Batch-enable disabled skins & dependencies:** Updates `skin_id` and all installed
  non-builtin dependencies together in one `Addons33.db` transaction while Kodi is
  stopped, using an integer `disabledReason` (`0`/`1`) and clearing stale `-wal`/`-shm`/
  `-journal` files.
* **Transitive dependency resolution:** `ensure_dependencies()` now recursively installs
  missing transitive dependencies from the official Kodi repository in a single batch
  (skipping virtual `xbmc.*` / `kodi.*` built-ins) and restarts Kodi once.

---

## 0.0a What was new in 1.7.7 — Fire OS 8 Kodi Scoped Storage Fix

Fixes the `Permission denied` errors when reading, backing up, or pushing Kodi skins and
add-ons on **Fire OS 8 (Android 11 / API 30)** devices (such as Fire TV Stick 4K Max 2nd Gen):

* **Automatic `xbmc_env.properties` redirect (`app/kodi.py`):** Detects when Fire OS 8
  Scoped Storage blocks `/sdcard/Android/data/org.xbmc.kodi/files/.kodi/` and configures
  Kodi's official reversible redirect (`xbmc.data=/storage/emulated/0/KodiData` +
  `MANAGE_EXTERNAL_STORAGE` appop) so both Kodi and ADB have full read/write access.
  Original data inside `/sdcard/Android/data/org.xbmc.kodi` is never deleted.
* **Dynamic Kodi paths everywhere:** Every Kodi helper (`detect`, backups, skins, add-ons,
  `guisettings.xml`, `Addons33.db`, `kodi.log`, `dashboard_facts`, and push queue) now
  resolves the active Kodi data directory automatically.
* **Kodi Manager UI fixes:** Adds an **`ENABLE FIRE OS 8 KODI ACCESS`** button when
  Scoped Storage blocking is detected, and replaces the misleading `"unknown version ·
  The package does not declare a GUI version."` subtitle on uninstalled skins with
  `"Official Kodi Omega repo · Ready to install for Kodi 21.3"`.

---

## 0.0a What was new in 1.7.6 — One-Button Clone Fire TV

Adds a one-button **Clone Fire TV** workflow (available directly from the **Dashboard**
and **Device Tools**) so you can program multiple Amazon Fire TV Sticks and Fire TV Cubes
to match a single source ("Master") device:

* **Auto-discover LAN Fire TVs:** Click **`SCAN NETWORK FOR OTHER FIRE TVs`** inside the
  Clone dialog to find and connect Fire TVs on your Wi-Fi/LAN (automatically skipping any
  non-Amazon Android device and alerting you if a TV still needs approval).
* **One-click multi-device cloning (`app/cloner.py`):** Captures once from your source
  device and applies to every checked target:
  1. Sideloaded apps (pulls single or split APKs, validates target ABI/API, skips same or
     newer builds already installed).
  2. Auto-Update & Sideload Protection settings (`app/cleaner.py`).
  3. Performance & display tweaks (animations, sleep & screensaver timeouts).
  4. Safe disabled bloatware & telemetry state (re-classified per target; never touches
     protected `risk.RED` packages).
  5. Active official Kodi skin (when Kodi is installed).
* **Live progress log & per-device summary:** Every action streams live and reports
  exact installed/skipped/failed/verified counts per Fire TV.

---

## 0.0a What was new in 1.7.5 — Auto-Update & Sideload Protection Toggles

Adds reversible **Auto-Updates** and **Sideload Protection** controls on **Clean & Optimize**
— with both single-device and **all connected Fire TVs** apply buttons:

* **Disable Auto-Updates toggle:** Sets `global.ota_disable_automatic_update=1`, turns
  off automatic app offloading (`secure.dyno_auto_app_offload_threshold=0`), and restricts
  background execution (`RUN_IN_BACKGROUND` / `RUN_ANY_IN_BACKGROUND` → `ignore`) on
  installed Amazon OTA packages without attempting unsafe `pm disable-user` on protected
  system packages.
* **Unblock Sideloaded Apps toggle:** Ensures `secure.install_non_market_apps=1`, turns
  off `package_verifier_enable` and `verifier_verify_adb_installs`, and grants
  `REQUEST_INSTALL_PACKAGES` (`allow`) to installed sideloading installers (`Downloader`,
  `Unlinked`, `APKTime`, `Kodi`, `Stremio`).
* **Multi-device apply:** **`APPLY TO ALL CONNECTED FIRE TVs`** automatically filters to
  authorized Amazon Fire TV devices (`AFT*` / `Amazon`) so phones or other USB Android
  devices are never touched, and reports exact per-command verification.
* **Honest Router / DNS OTA Blocklist guide:** Lists Amazon's OTA domains plus the
  on-TV **Appstore → Automatic Updates → OFF** setting for full network-level blocking.

---

## 0.0a What was new in 1.7.4 — Firestick Sideloaded Apps & Manual Update Check

Adds the sideloaded apps discovered on the connected **Fire TV Stick 4K Max 2nd Gen**
(`AFTKRT`, Fire OS 8.1.8.6) and introduces a strictly manual, one-at-a-time update
workflow:

* **8 new catalog entries (Catalog v4, 19 apps total):** **Background Apps and Process
  List** (`github_release` live check), **IPVanish VPN** (`direct_apk`, supporting both
  `com.ixolit.ipvanish` and `com.ipvanish.vpn`), **Unlinked**, **APKTime** (noted as
  upstream-retired), **FLIX VISION**, **Fluid Video Player**, **MovieBoxTV**, and
  **CinePlus**, with real friendly names across **Installed Apps**, **Manage Sideloaded**,
  **Dashboard**, and **TV Optimizer**.
* **Manual `CHECK FOR UPDATES` button:** Available in **Manage Sideloaded** (and linked
  right next to **`REFRESH`** on the **Dashboard** as **`CHECK SIDELOADED UPDATES`**).
  Scanning never checks or installs updates automatically.
* **One-at-a-time `UPDATE SELECTED APP`:** Updates strictly the single selected app after
  explicit confirmation — pulling from official sources (`kodi_mirror`, `github_release`,
  `html_asset` with GitHub API fallback, `direct_apk`) or letting you pick a validated
  local `.apk` / `.xapk` / `.apkm` / `.apks` file for manual-only apps.
* **Fire OS 8 cleanup:** Filters out `com.amazon.tv.*.overlay.*` localisation overlays
  from **Manage Sideloaded**, and fixes two bugs in `stremio_page.py` (`package_aliases`
  lookup and `streaming.download`).

---

## 0.0a What was new in 1.7.3 — Custom Firestick-on-Fire Icon

Replaces the default executable/window icon across the entire application with a custom
**Firestick on fire** icon:

* **Embedded multi-resolution Windows icon (`assets/app_icon.ico`)**: 16×16 through
  256×256 icon baked into the standalone executable, Start Menu shortcut, Desktop
  shortcut, and Windows Apps & Features entry, with automatic Explorer icon-cache refresh.
* **In-app branding (`assets/app_icon.png` & `assets/app_icon_40.png`)**: applied to the
  main window title bar, Windows taskbar (via explicit `AppUserModelID`), all dialogs, and
  the sidebar header — while staying 100% Python standard library at runtime.
* **Installer attribution**: aligned the `installer/install.ps1` publisher banner with
  `Kenneth S. (MeatHead427)`.

---

## 0.0a What was new in 1.7.2 — Top Working Kodi Skins, 1-Click Update Queue & Push to TV

Upgrades **Manage Sideloaded** and **Kodi Manager** so you can pick from the full list of
working official Kodi skins (14+ official `mirrors.kodi.tv` skins including **Arctic:
Zephyr - Reloaded**, **Aeon Nox: Silvo**, **fTV**, **Copacetic**, **Amber**, **Aeon
Tajo**, **Mimic-LR**, **Xperience1080**, **Confluence**, **Bello 10**, **Quartz**,
**Metropolis**, **Unity**, and **Transparency!**), add them to the update queue with one
click, and push everything to the Fire TV Cube with one **`PUSH UPDATE TO TV`** click:

* **1-Click Queue:** Double-click any skin or click **`+ ADD SKIN TO UPDATE`** (also
  works for sideloaded catalog app updates like Kodi, Stremio, SmartTube, VLC, NOVA,
  and Jellyfin).
* **1-Click Push to TV:** Automatically backs up `guisettings.xml`, downloads official
  skin zips, installs & verifies each skin, pulls missing official dependencies, activates
  the last queued skin, and verifies `skin loaded` in `kodi.log` (rolling back on failure).
* **Live Progress Log:** Inline log shows every download, push, dependency, and verify step.

---

## 0.0a What was new in 1.7.1 — Manage Sideloaded Apps

Upgrades **Manage Stremio** under **Apps & Streaming** to **Manage Sideloaded** (with live
app count once the Fire TV Cube is scanned):

* **Manage any sideloaded app:** Automatically lists detected sideloaded packages (with a
  toggle for **All User Apps** and search) once the device is scanned.
* **Per-app controls:** Launch, Force Stop (with VPN/whitelist warning), reversible
  Disable/Enable, Uninstall, **Back Up APK** (`adb pull` into `%LOCALAPPDATA%\FireTVCubeManager\backups\apks`),
  Whitelist toggle, Pin to Quick-Launch Dock, double-click details dossier, and quick
  access to **Kodi Manager** when Kodi is installed.
* **All Stremio deep tools preserved:** `STREMIO STATUS`, `STREMIO ADD-ONS`,
  `TORRENTIO STATUS`, and `PAID ADD-ON CLEANUP` remain directly underneath.

---

## 0.0a What was new in 1.7.0 — TV Optimizer, XAPK Bundles & Modern UI

Integrates the remote-ADB equivalents of **TROYPOINT TV Optimizer** directly into the
Windows desktop manager — working around Amazon's block on local loopback ADB inside Fire OS
while staying 100% Python standard library and keeping every safety guarantee.

* **New `TV Optimizer` page** (under **Clean & Optimize**): 1-click **Fix My Buffering**,
  buffering diagnosis & health score (0–100), live RAM/storage/Wi-Fi/foreground app
  telemetry, VPN tunnel & DNS check, Fire TV ping tests, bounded LAN speed test with video
  format readiness (`4K HDR`, `4K SDR`, `1080p`, `720p`), LAN scanner, router admin link,
  **App Whitelist** (auto-protects VPN clients), and **Scheduled Maintenance**.
* **Storage `/sdcard` scanner**: find and safely delete leftover `.apk`, `.xapk`, `.zip`
  and large files from `/sdcard/Download`, `Downloader`, `Movies`, and `Documents` with
  strict path validation and deletion verification.
* **XAPK / APKM / APKS bundle installer**: inspect split APKs/OBBs and install via
  `adb install-multiple` with automatic ABI filtering for your Fire TV Cube.
* **UI Modernization**: refreshed dark palette with emerald/cyan accents, `Card` accent
  bars, `MeterRow` telemetry bars, header **VPN status pill** + disconnect alerts,
  Dashboard **TV Optimizer Quick Strip**, customizable **Favorite Apps Quick-Launch Dock**,
  Quick ADB command chips in **Device Tools**, and `Safety tier` column in **Clean Review**.
* **Talk to Manager**: understands `"fix my buffering"`, `"boost ram"`, `"check vpn"`, and
  `"speed test"`.

Details: [docs/RELEASE-1.7.0.md](docs/RELEASE-1.7.0.md)

---

## 0.0b What was new in 1.6.1 — SIDELOAD: NOVA Video Player (eleven applications)

The **Sideload** catalog gains a second open-source player, so the tab now shows
**eleven** applications. NOVA Video Player (`org.courville.nova`) plays your own
films and episodes from USB storage, SMB/UPnP shares and FTP/SFTP/WebDAV servers,
builds one library with artwork, and downloads subtitles.

| Application | What it adds | Add-ons | Skins | Source |
| --- | --- | --- | --- | --- |
| NOVA Video Player | local, USB and network playback, subtitles, artwork | no | no (its own playback settings) | GitHub releases (per-ABI APKs) |

What actually changed:

* `CATALOG_VERSION` is now **3**. An existing
  `%LOCALAPPDATA%\FireTVCubeManager\catalog\streaming-apps.json` written by 1.6.0
  (version 2, ten entries) is upgraded in place: local edits are kept and only the
  new entry is appended. The upgrade runs once and rewrites the file at version 3.
* **NOVA is described truthfully.** It has no add-on store and no skin engine, so
  **ADD-ONS** stays disabled and **SKINS / THEMES** explains that only its own
  playback settings exist. The card lists its real components (playback engine,
  network sources, subtitle download, online artwork, optional Trakt sync) with the
  date each was verified.
* **INSTALL / UPDATE stay available** because the project publishes official
  per-ABI APKs; the notes name the `armeabi-v7a` asset this Cube needs. If the
  GitHub page does not expose the asset link, the card says to use
  **INSTALL CUSTOM APK** instead of inventing a URL.
* **Talk to Manager** understands *"install NOVA"*, and the catalog listing is no
  longer described as "ten applications".
* **The page heading no longer claims a fixed number of cards**, so the next
  addition cannot make the interface wrong.
* **Tests** cover eleven cards, the in-place catalog upgrade (including a locally
  edited entry), NOVA's capability gating, and an isolated catalog file so an
  automated run never rewrites a real user's catalog.

Details: [docs/RELEASE-1.6.1.md](docs/RELEASE-1.6.1.md)

---

## 0.1 What is new in 1.6.0 — Clean My Fire TV, Performance Tweaks, Virtual Remote & Bug Fixes

* **Clean My Fire TV dropdown menu** (Dashboard and **Clean & Optimize**): select from 7 automated routines — *Recommended Clean (Bloatware + Ads + Telemetry + Caches)*, *Remove Amazon Bloatware Only*, *Strip Telemetry, Tracking & Ads Only*, *Remove Paid Streaming Services*, *Full Clean*, *Quick Maintenance*, or *Undo Clean — Restore Disabled Packages*.
* **Interactive review & safety guarantees**: `CleanReviewDialog` lets you untick any app (such as a paid streaming service you want to keep), exports an automatic pre-clean inventory snapshot, uses reversible `pm disable-user --user 0` / `pm enable`, verifies every change, measures before/after free space, and logs every change to Change History. Protected `risk.RED` components (`com.amazon.tv.launcher`, `com.amazon.firebat`, `com.amazon.tv.ime`, `com.android.shell`, `com.amazon.client.metrics.api`, etc.) are never modified.
* **Performance & Display Tweaks** (**Clean & Optimize**): read, apply, verify, and restore default UI animation scales (`1.0x` / `0.5x` / `0.0x`), device sleep timeout, and screensaver/ambient timeout.
* **Virtual Remote, Text Input, Screenshot & Reboot** (**Device Tools**): D-pad, Back/Home/Menu, media/volume/wake/sleep buttons, escaped text input (`input text`), `screencap -p` into `%LOCALAPPDATA%\FireTVCubeManager\screenshots\`, and confirmed device reboot.
* **Talk to Manager**: understands `"clean my fire tv"`, `"remove bloatware"`, `"remove paid services"`, `"optimize fire tv"`, while keeping `"prepare stremio cleanup"` routed to Stremio.
* **Interface & Code Audit Fixes**: grouped 4-section sidebar with distinct icons, dark-themed dropdown menus (`TCombobox`), color-coded `risk_*` rows and `KNOWN BLOATWARE & ADS` / `PAID STREAMING SERVICES` filters on **Installed Apps**, plus 20+ backend and UI fixes (including `Controller.shell()`, `app_window` imports, `StremioPage` table rows, `ManagerPage` post-run state, `KodiManagerDialog` closure binding, `discovery` ARP probing, `kodi.CREATE_NO_WINDOW`, and `history` thread locking).

Details: [docs/RELEASE-1.6.0.md](docs/RELEASE-1.6.0.md)

---

## 0.2 What is new in 1.5.0 — Stremio, Torrentio and paid add-on review

Stremio (1.12.1) was already on the Cube; this release makes it manageable from the PC
without reinstalling it, clearing it or signing it out.

* **MANAGE STREMIO page** (sidebar): status, add-on inventory with ALL / FREE / PAID /
  TORRENT / UNKNOWN filters, Torrentio status, paid add-on review, diagnostics and a
  redacted report export.
* **Torrentio verified** against the live service: `com.stremio.torrentio.addon`
  0.0.15, resource `stream`, `configurationRequired:false` → a free configuration
  exists. Torrentio is never removed or replaced.
* **Add-on payment model** is read from each manifest, not guessed: `free`,
  `optional-paid` (works free, a debrid key happens to be configured), `paid-only`
  (subscription services), `core` (Stremio needs it) and `unknown`. Only `paid-only`
  add-ons can ever be proposed for removal.
* **Honest about the account**: Stremio's add-ons live in the app's private storage and
  in the Stremio account. `run-as` is refused by Android, so the manager reads them
  only from a backup the owner approves on the television, and it never claims to
  restore account state (no Restore button).
* **No secrets**: debrid keys and account tokens are redacted in everything the app
  displays, logs or writes.
* **Talk to Manager**: "check stremio", "verify torrentio", "show my stremio add-ons",
  "show free stremio add-ons", "find paid stremio add-ons", "prepare stremio cleanup",
  "check whether real-debrid is configured", "verify stremio after cleanup".
* **Kodi is untouched**: no skin, database, Elementum or YouTube change.

Details: [docs/STREMIO.md](docs/STREMIO.md) · [docs/RELEASE-1.5.0.md](docs/RELEASE-1.5.0.md)

---

## 0.3 What is new in 1.4.0 — Kodi actually installs, activates and verifies

Until now the Kodi skin was researched, downloaded and **copied to
`/sdcard/Download`** — and that was all. On the Cube, Arctic: Zephyr sat there as a
zip while `skin.xenon` stayed active. This release makes the manager do the work:

* **Install** — the package is unpacked on the PC, copied into Kodi's add-ons
  folder while Kodi is stopped, and read back from the device to prove it arrived.
* **Dependencies** — only the packages the skin declares, and only from Kodi's
  official repository; the official YouTube add-on is installable again (a
  skin-only link pattern had made every non-skin add-on look unavailable).
* **Activate** — `lookandfeel.skin` is rewritten, Kodi is restarted, and success
  requires `load skin from: …/<skin>/` **and** `skin loaded` in Kodi's own log.
  If that does not appear, the previous settings file is restored automatically.
* **Recovery point** — settings, `Addons33.db` and `addon_data` are copied and
  verified before anything changes; a point without a readable database is refused.
* **Add-ons** — discovery by real category (video, torrent, live TV, subtitles,
  metadata, skins, repositories), installation, removal, and the enabled state
  read from Kodi's database.
* **UI** — SIDELOAD → Kodi → **MANAGE KODI**: SKINS / ADD-ONS / DASHBOARD tabs with
  INSTALL SKIN, INSTALL DEPENDENCIES, ACTIVATE SKIN, RESTORE PREVIOUS SETTINGS,
  INSTALL OFFICIAL ADD-ON, REMOVE; the footer is packed before the body, so CLOSE
  and RESTORE never disappear.
* **Talk to Manager** — *"set up the best Kodi dashboard with a skin"* now installs,
  resolves dependencies, activates and verifies; *"show Kodi add-ons"* lists them by
  category.

Details: [docs/KODI.md](docs/KODI.md) · [docs/RELEASE-1.4.0.md](docs/RELEASE-1.4.0.md)

---

## 0.4 What is new in 1.3.0 — SIDELOAD, ten applications

The **Sideload** tab now shows ten applications, each with its real state on your
Cube, and refreshes itself when the page opens.

| Application | What it adds | Add-ons | Skins | Source |
| --- | --- | --- | --- | --- |
| Stremio | torrent playback, add-on catalogs | manifest add-ons | appearance settings only | stremio.com Android TV APK |
| Kodi | dashboard, library, live TV | official repositories | **official skins** | mirrors.kodi.tv |
| Tubi | free films and series | no | no | Fire TV Appstore |
| Pluto TV | live television | no | no | Fire TV Appstore |
| Plex | media library, live TV | no (server plug-ins are not app add-ons) | appearance settings only | Fire TV Appstore |
| VLC for Android | local and network playback, downloads | no | no | get.videolan.org (per-ABI APKs) |
| SmartTube | YouTube without Google services | no | no | GitHub releases |
| Jellyfin | self-hosted library, live TV | no (server-side plugins) | no | GitHub releases |
| TiviMate | IPTV live television | no | no | Google Play (store only) |
| MX Player | local and downloaded video | no | no | Google Play / Appstore |

**Automatic catalog refresh.** The saved catalog appears immediately; a background
pass then re-checks every official source and the status line moves from
**CATALOG UPDATING** to **CATALOG UPDATED** with a real timestamp. If the network
fails you keep the cached catalog, labelled **CACHED · <timestamp> (refresh
failed)** — a failed website never empties the list.

**Add-ons / skins / configuration panel.** Each card expands into the categories
that application genuinely supports (required components, recommended add-ons,
streaming sources, skins, themes, subtitles, metadata, playback settings, download
settings, configuration, live TV, media library). Every row shows name, version,
description, compatibility, status, source, dependencies and the date it was
verified — and only the actions that are real.

**SET UP APPLICATION.** A prominent button on every card: it inspects the
installed version, lists the steps, and asks for approval before installing or
updating the package. Nothing else is changed from Windows.

Talk to Manager understands the new catalog: *"show the ten streaming apps"*,
*"show applications that support torrent playback"*, *"show applications that
support downloads"*, *"set up Stremio"*, *"install recommended components for
vlc"*, *"show Jellyfin add-ons"*.

Details: [docs/SIDELOAD.md](docs/SIDELOAD.md) · [docs/RELEASE-1.3.0.md](docs/RELEASE-1.3.0.md)

---

## 0.5 What was new in 1.2.0 — SIDELOAD

A second sidebar tab, **Sideload**, shows five featured streaming applications as
cards with their real state on your Cube:

| Application | Add-ons | Skins | Source |
| --- | --- | --- | --- |
| Stremio | manifest add-ons | appearance settings only | stremio.com Android TV APK |
| Kodi | official repositories | **official skins** | mirrors.kodi.tv |
| Tubi | no | no | Fire TV Appstore |
| Pluto TV | no | no | Fire TV Appstore |
| Plex | no (server plug-ins are not app add-ons) | appearance settings only | Fire TV Appstore |

Each card reports name, content types, installed version, compatibility, source,
add-on support, skin support and the date the research was checked, and offers
only the actions that are real: **INSTALL / UPDATE / OPEN STORE / OPEN /
CONFIGURE / ADD-ONS / SKINS / UNINSTALL / VIEW DETAILS**.

Every install is resolved from the official source at refresh time, validated
(package id, architecture, minimum API, signature block), approved by you in a
dialog, installed through ADB, and then verified from the package manager.

There is also **INSTALL CUSTOM APK** (inspect, review permissions and
compatibility, approve, install, verify) and the whole catalog can be invoked
from Talk to Manager — *"install Stremio"*, *"update my streaming applications"*,
*"show available Kodi skins"*.

Details: [docs/SIDELOAD.md](docs/SIDELOAD.md)

---

## 0.6 What is new in 1.1.0 — TALK TO MANAGER

The first item in the sidebar is now **Talk to Manager**: type an instruction, or press
**SPEAK** and talk, and the manager performs it through its own ADB engine.

1. It interprets the sentence locally (`app/assistant/nlu.py`).
2. It builds a typed plan (`app/assistant/planner.py`).
3. It runs the **read-only** research and shows the facts it found.
4. It waits for your approval in a real confirmation dialog.
5. It executes only approved, whitelisted capabilities.
6. It re-reads the device and reports what actually happened.

Supported requests include: check the device, list installed apps, open an app, check
Kodi, update Kodi to the newest **stable** build, and prepare a Kodi dashboard (skin
research, download, staging, install instructions, verification).

Speech recognition uses the Windows speech engine, locally, with no package install and
no cloud service. If no microphone or recogniser is present the page says so and typing
keeps working.

Full details, including the honest limits, are in
[docs/TALK-TO-MANAGER.md](docs/TALK-TO-MANAGER.md).

---

## 1. Installation & Running

### Option A — Windows Installer (Recommended)
1. Download **`Fire-TV-Cube-Manager-v1.7.7-Windows-Installer.zip`** from the
   [Releases page](https://github.com/MeatHead427/Fire-TV-Cube-Manager/releases).
2. Extract the archive and double-click **`Install.cmd`**.
3. The installer copies the app to `%LOCALAPPDATA%\Programs\Fire TV Cube Manager`,
   creates Start Menu and Desktop shortcuts, registers a standard Windows **Apps & Features**
   uninstaller (`Uninstall.cmd`), and can automatically download official Android SDK
   Platform Tools (`adb.exe`) if ADB is not already installed.

### Option B — Portable Single-File Executable
1. Download **`Fire-TV-Cube-Manager-v1.7.7-Windows-Portable.exe`** from
   [Releases](https://github.com/MeatHead427/Fire-TV-Cube-Manager/releases).
2. Double-click it to run directly with zero installation.

### Option C — Run from Source / Contribute
1. Clone the repository:
   ```bash
   git clone https://github.com/MeatHead427/Fire-TV-Cube-Manager.git
   cd Fire-TV-Cube-Manager
   ```
2. Double-click **`run.cmd`** (or run `python main.py`). The app uses **only the Python
   standard library** — no `pip install` packages are required to run it.
3. To build a standalone Windows executable yourself, run **`build_exe.cmd`**
   (requires `pyinstaller`).

---

## 2. Enabling Developer Mode & Connecting (Fire TV Cube & Fire TV Stick)

Amazon hides Developer Options by default on Fire OS 7 and Fire OS 8. Follow these steps once on your **Fire TV Cube** or **Fire TV Stick** (including Lite, HD, 4K, and 4K Max models):

### Step 1 — Unlock Developer Mode
1. On your Fire TV remote, open **Settings** (gear icon) → **My Fire TV** *(labeled **Device & Software** on some Fire TV sets)* → **About**.
2. Highlight the top row showing your device name (**Fire TV Cube**, **Fire TV Stick**, **Fire TV Stick 4K**, or **Fire TV Stick 4K Max**).
3. Press the **Select** (center circle) button **7 times quickly** until the screen displays **"No need, you are already a developer."**

### Step 2 — Enable ADB Debugging (and Optional Unknown Apps)
1. Press **Back** once to return to **My Fire TV** — **Developer Options** now appears in the menu.
2. Open **Developer Options** and turn **ADB Debugging** **ON**.
3. *(Optional for TV-side APK installers)* Under **Install unknown apps** (or **Apps from Unknown Sources** on older Fire OS), allow any downloader app you install directly on the TV. *(Sideloading directly from this Windows PC over ADB works immediately as soon as **ADB Debugging** is **ON**.)*

### Step 3 — Find Your Fire TV's IP Address *(Optional — Auto-Discovery Works Too)*
1. Open **Settings → My Fire TV → About → Network** (or highlight your Wi-Fi network under **Settings → Network** and press **Play/Pause**).
2. Note the **IP Address** (for example `192.168.1.50`). Make sure your Windows PC and Fire TV device are on the **same Wi-Fi / LAN network** (not a guest Wi-Fi with client isolation).

### Step 4 — Connect & Approve on Your TV
1. In Fire TV Cube Manager, click **FIND MY FIRE TV** to scan your local subnet (or click **ENTER ADDRESS MANUALLY** and enter the IP address).
2. Select your device and click **CONNECT TO SELECTED**.
3. Watch your television screen for the prompt **“Allow USB debugging?”** — tick **Always allow from this computer** and choose **Allow** / **OK**.

> **Troubleshooting:** If the prompt does not appear or ADB reports connection refused, toggle **ADB Debugging** **OFF** and back **ON** inside **Developer Options**, then confirm your PC and Fire TV are on the same router/subnet.

The connection indicator turns **green** once your Fire TV answers.

| Indicator | Meaning |
|---|---|
| 🟢 Green | Connected and authorised — the device answered a real ADB command |
| 🟡 Yellow | Connecting, or waiting for you to approve the prompt on the TV |
| 🔴 Red | Disconnected or not authorised |

If your Fire TV has never had Developer Options enabled, the main Dashboard keeps the
Developer Mode checklist displayed right beside the **Connection** buttons until you
connect (and **DEVELOPER MODE GUIDE** stays available anytime).

---

## 3. What each screen does

### Dashboard
Connection state, model, Fire OS version, storage, RAM, uptime, IP address and network
details, plus one-click access to every other screen. Anything the device does not report
is shown as *Not reported* rather than being guessed.

### Device Information
Every property read from the device: model code, generation, codename, Android API level,
build fingerprint, CPU architecture, memory, storage, interfaces, Wi-Fi signal, masked
serial number. The bottom card lists exactly which measurements the device refused to
provide.

### Installed Apps
The complete package inventory: user apps, Amazon apps, system apps, sideloaded apps,
disabled apps and packages removed for the current user.

* Search by application name or package id.
* Filter: **ALL / USER-INSTALLED / AMAZON / SYSTEM / SIDELOADED / DISABLED /
  POTENTIALLY REMOVABLE / PROTECTED SYSTEM COMPONENTS**.
* Click any column heading to sort.
* Tick packages with the checkboxes, or use **SELECT ALL USER APPLICATIONS**
  (protected components are never selected automatically).
* Double-click a package for its full dossier, risk explanation and available actions.

Names shown with **≈** are derived from the package id, because Fire OS does not expose
application labels over ADB — the honest alternative to inventing names.

### Safety classes
| Colour | Meaning |
|---|---|
| 🟢 GREEN | Ordinary user application. Normal uninstall; reinstall from the Appstore or your APK. |
| 🟡 YELLOW | System or optional component. Only reversible actions are offered: disable, remove for user 0, restore. |
| 🔴 RED | Protected component (boot, launcher, settings, input, networking, accounts, DRM, ADB). No removal action exists. |
| ⚪ GRAY | Not enough information to judge. Nothing is offered. |

Classification uses the install path, package flags, installer, enabled state, the
reference catalogue and how well the Fire OS version is understood — never “adb allowed
it, so it must be safe”.

### Interface Cleanup
An honest feature matrix for your Fire OS version: what Amazon allows (disabling apps to
hide tiles, reducing background activity, opening settings) and what it does not
(replacing the launcher, removing recommendations, startup behaviour). Every tool here is
reversible.

### Storage
Total/used/available space, applications sorted by size, cache sizes where the device
reports them, and a safe **CLEAN CACHES** action (`pm trim-caches`). Application data is
never cleared.

### Device Tools
APK inspection and installation (package name, version, minimum Android version, CPU
architectures, signature files, compatibility warnings), launching an app, read-only
diagnostics, and an advanced ADB console that asks for confirmation before anything that
could modify the device.

### Change History
Every attempted change with the exact command, exit code, the device's answer, the
verification result and the recovery options. Export to CSV/JSON, and restore or
re-enable a package where the device still supports it.

---

## 4. What this application deliberately does not do

* No root, no `su`, no modified system partitions.
* No disabling of ADB signature verification, no bypassing of package signatures.
* No bypassing of Amazon security, DRM or licensing.
* No removal of advertising that Fire OS protects.
* No clearing of application data, personal files or streaming downloads.
* No automatic selection or bulk removal of protected components.
* No claim that a package was removed until the device has been re-read and confirms it.


---

## 5. Where your data lives

Everything is written to `%LOCALAPPDATA%\FireTVCubeManager`:

| Folder / file | Contents |
|---|---|
| `history.db` | SQLite change history (every command, result and verification) |
| `inventories\` | Package inventory snapshots (JSON) taken before changes |
| `exports\` | CSV/JSON change-history exports |
| `logs\firetv-manager.log` | Rotating diagnostic log (1 MB × 3) |
| `settings.json` | Window size, adb path, last device address |

A package inventory is a list of installed packages — it is **not** a full device backup
and cannot restore application data.

---

## 6. Troubleshooting

**“adb.exe was not found.”**
Run **`Install.cmd`** to let the installer download official Android Platform Tools, or open
**Settings → Android Debug Bridge**, press **DETECT AUTOMATICALLY**, or browse to your
`platform-tools\adb.exe` and press **SAVE & TEST**.

**Discovery finds nothing.**
Make sure *ADB Debugging* is on. Some routers isolate wireless clients (AP isolation);
in that case use **ENTER ADDRESS MANUALLY** with the IP shown on the TV.

**The status stays yellow (“Awaiting authorization”).**
The TV is showing the permission dialog. Point the remote at the screen and choose
**Allow** — the prompt disappears after a while and the request must be repeated.

**“no devices/emulators found” or the connection drops.**
Fire OS closes ADB when the Cube sleeps. Wake it with the remote and press **CONNECT**
again (the monitor notices the drop and reports it).

**A change reported “not verified”.**
The command was sent but the device did not confirm the new state. Open **Change History**
for the exact command, exit code and the device's reply; nothing is ever reported as
removed unless the device was re-read.

**The application closes with an error.**
The message is in `%LOCALAPPDATA%\FireTVCubeManager\logs\firetv-manager.log`.

**Every page looks empty.**
Build 1.0.0 had a layout defect where the page container received no height. It is fixed in
1.0.1 and guarded: 600 ms after start-up the application measures its own content area and,
if it is smaller than 80 × 200 pixels, reports *“Layout problem”* instead of showing a
silent blank window. If you ever see that message, the log line
`Layout problem: the content area is only WxH` identifies the cause immediately.

---

## 7. Change log

### 1.6.1 — SIDELOAD: NOVA Video Player (current)
* **Added:** an eleventh SIDELOAD entry, **NOVA Video Player** (`org.courville.nova`),
  an open-source Android TV player for local, USB and network (SMB/UPnP/FTP/SFTP/
  WebDAV) video, with artwork, subtitle download and optional Trakt sync.
* **Changed:** `CATALOG_VERSION` 2 → 3, so an existing `streaming-apps.json` is
  upgraded in place and the new entry is appended once; local edits survive.
* **Changed:** the Sideload heading no longer names a fixed card count, and the
  Talk to Manager titles/summaries no longer claim "ten applications".
* **Tests:** eleven cards, the v2 → v3 upgrade (with a locally edited entry),
  NOVA capability gating, and an isolated catalog path so the suite never rewrites
  a real `%LOCALAPPDATA%` catalog.

### 1.0.1 — GUI repair
* **Fixed:** the main content area collapsed to 1 pixel, so every page appeared blank even
  though the sidebar, toolbar and status bar rendered. The row weight of the main frame
  belonged to the (empty) busy strip at row 1 instead of the page container at row 2.
* **Fixed:** the Change History page squeezed its detail and snapshot cards out of view;
  it now uses the same scrolling body with fixed-height tables as the other pages.
* **Added:** a start-up layout self-check that reports a collapsed content area instead of
  failing silently. The check waits until the window is actually mapped and retries a few
  times, so the first paint cannot trigger a false alarm.
* **Added:** empty-state messages (“No history available yet…”, “No inventory snapshots
  yet…”) so an empty database can never look like a blank page.
* **Added:** horizontal scrolling in every table, so no column (for example Risk) can be
  clipped on a narrow window.
* **Added:** `dumpsys diskstats` support for the Fire OS 7 parallel-array layout
  (`Package Names` / `App Sizes` / `App Data Sizes` / `Cache Sizes`), verified against the
  user's Cube — per-application sizes now populate the Storage screen.
* **Added:** model code `AFTR` (reported by the user's Cube) alongside the existing codes.
* **Improved:** 63 automated tests, including GUI regression tests that assert mapped,
  non-zero-size content on all eight pages.

### 1.0.0 — first release
Initial application: discovery, device dashboard, complete package inventory, risk
classification, safe removal with confirmation and verification, interface cleanup,
storage tools, APK tools, change history and settings.

---

## 8. For maintenance (developer notes)

```
main.py                     entry point (DPI awareness, settings, history, window)
app/paths.py                private data folders
app/settings.py             JSON settings + rotating log
app/adbutil.py              adb discovery and command runner (never builds a shell string)
app/discovery.py            ipconfig/ARP parsing, TCP probe of port 5555, mDNS
app/deviceinfo.py           getprop/meminfo/df/ip/wifi parsers + DeviceSnapshot
app/packages.py             pm/dumpsys parsers + PackageInfo + InventoryResult
app/catalog.py              reference knowledge (model codes, known packages)
app/cleaner.py              Clean My Fire TV presets, performance tweaks & remote keys
app/risk.py                 GREEN/YELLOW/RED/GRAY classification engine
app/operations.py           execution + verification + history recording
app/apkmeta.py              binary AndroidManifest (AXML) reader + APK installer
app/history.py              SQLite change history, inventory and CSV/JSON export
app/controller.py           connection lifecycle, refresh, discovery, operations
app/assistant/              Talk to Manager: nlu, planner, executor, ai
app/kodi.py                 Kodi detection, official release/skin research, backup
app/stremio.py              Stremio detection, backup parsing, Torrentio & redaction
app/voice.py                local Windows speech recognition
app/ui/...                  theme, widgets, window and the 11 application pages
assets/                     custom Firestick-on-fire app icons (.ico and .png)
installer/                  Windows per-user installer & uninstaller
tests/                      212+ tests: parsers, classifier, cleaner, AXML, history,
                            Kodi/Stremio, assistant workflow and real GUI layout
```

Verify the build at any time:

```
python -m pytest tests -q
```

The GUI tests open a real Tk window, run the event loop and assert that the content
container has a usable size and that representative controls on **every** page are mapped
and sized. A page that exists but is invisible therefore fails the suite — which is
exactly how the 1-pixel content-area defect of build 1.0.0 was caught.

Design rules enforced in code:

1. `AdbClient` always passes an argument list, never a hand-built shell string, and
   suppresses console windows.
2. The classifier refuses RED packages even if the interface asks (defence in depth).
3. `DeviceOperations` re-reads `pm list packages` / `-d` after every change; a result is
   only "verified" when the device agrees.
4. A batch stops immediately if the device stops answering `echo ready`.
5. Nothing writes to `/system`, no `su`, no `pm clear`, no signature bypass.

---

## 9. Contributing, License & Credits

* **License:** Released under the [MIT License](LICENSE). Anyone is free to use, fork,
  modify, and distribute this project.
* **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, test
  guidelines, and safety rules, and [SECURITY.md](SECURITY.md) for our privacy/security model.
* **Support the Project:** If Fire TV Cube Manager saved you time, tips are welcome on [Ko-fi](https://ko-fi.com/meathead427).
* **Project Developer & Maintainer:** Kenneth S. ([MeatHead427](https://github.com/MeatHead427))
  — built with Python, Tkinter/ttk, and the Android SDK Platform Tools for Windows.
