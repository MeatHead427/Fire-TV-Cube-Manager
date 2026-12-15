# Release notes — 1.6.0 (Clean My Fire TV, Optimizer & Code Audit)

**Previous releases preserved:** 1.5.0 (`dist-1.5.0/`), 1.4.0 (`dist-1.4.0/`), 1.3.0, 1.2.0,
1.1.0, 1.0.1, 1.0.0. This release extends the existing application; nothing was rebuilt or
replaced.

## What was added

* **`app/cleaner.py`** — automated Fire TV cleanup presets, performance tweaks engine
  (read, apply, verify read-back, restore defaults), and validated virtual remote keymap
  (`REMOTE_KEYS`).
* **`app/catalog.py`** — curated open-source Fire TV telemetry/ad (`TELEMETRY_AD_PACKAGES`),
  bloatware (`BLOATWARE_PACKAGES`), and paid streaming service (`PAID_SERVICE_PACKAGES`)
  package lists (from `firestrip`, `firetv-safe-debloat`, `tv-tweak`, `Fire-Stick-Debloat`,
  `adbLink`, `TDUK`, and XDA), while explicitly protecting load-bearing packages like
  `com.amazon.firebat` (`CRITICAL`) and `com.amazon.client.metrics.api` (`HIGH`).
* **Clean My Fire TV dropdown menu** on **Dashboard** and **Clean & Optimize** (`cleanup_page.py`):
  1. *Recommended Clean (Bloatware + Ads + Telemetry + Caches)*
  2. *Remove Amazon Bloatware Only*
  3. *Strip Telemetry, Tracking & Ads Only*
  4. *Remove Paid Streaming Services*
  5. *Full Clean (Bloatware + Paid Services + Caches + Speed Boost)*
  6. *Quick Maintenance (Trim Caches + Stop Background Apps)*
  7. *Undo Clean — Restore Disabled Packages*
* **Interactive review (`CleanReviewDialog`)**: pre-ticks matching packages, lets you untick
  any service you want to keep, exports a pre-clean inventory snapshot, executes reversible
  `pm disable-user --user 0` / `pm enable` + `pm trim-caches` + optional UI speed boost,
  measures before/after storage, and logs every change to Change History.
* **Performance & Display Tweaks** on **Clean & Optimize**: UI animation scale (`1.0x`, `0.5x`,
  `0.0x`), device sleep timeout, and screensaver/ambient timeout with read-back verification.
* **Virtual Remote & TV Controls** on **Device Tools**: D-pad, Back/Home/Menu, media/volume/
  wake/sleep keys, escaped text entry (`input text`), `screencap -p` screenshot capture into
  `%LOCALAPPDATA%\FireTVCubeManager\screenshots\`, and confirmed device reboot.
* **Talk to Manager**: new `device.clean` intent (`"clean my fire tv"`, `"remove bloatware"`,
  `"remove paid services"`, `"optimize fire tv"`) while keeping Stremio cleanup routed to
  `stremio.cleanup`.
* **Installed Apps**: added `KNOWN BLOATWARE & ADS` and `PAID STREAMING SERVICES` filters,
  color-coded `risk_*` rows, and persistent checkbox selection across filter/search changes.

## Coding & UI issues fixed

* Added missing `Controller.shell()` used by `CleanupPage.open_device_settings` and
  `ToolsPage.run_command`.
* Fixed missing `ask_confirm` and `ACTION_LABELS` imports in `app/ui/app_window.py`,
  `CREATE_NO_WINDOW` in `app/kodi.py`, `Iterable` in `app/ui/widgets.py`, and `List` in
  `app/ui/pages/cleanup_page.py`.
* Fixed `StremioPage.render_addons()` missing `"iid"` on table rows.
* Fixed `ManagerPage._after_run()` leaving `send_button` permanently disabled after a run.
* Fixed `KodiManagerDialog.render_skins()` loop-closure bug on `ACTIVATE SKIN` and
  `INSTALL DEPENDENCIES`.
* Fixed `CleanupPage.preview_state()` passing a `list` instead of a string to `show_info`.
* Fixed `discovery.scan_network()` skipping ARP-cached IPs when probing ADB port 5555.
* Fixed `voice._STATUS_SCRIPT` missing `param([string]$OutFile = "")` and multi-entry
  `RECOGNIZER=` / `SOUND=` parsing.
* Fixed `operations._uninstall()` reporting `uninstall-user` / `revert-updates` actions,
  added `pm enable` fallback in `_enable()`, and added `HistoryStore` locking around all
  SQLite reads/closes.
* Fixed `apkmeta.inspect_apk()` handling `AxmlError`, `streaming.state_is_stale(..., now=...)`,
  `ScrollFrame` mousewheel tracking, dark-themed `TCombobox` dropdown styling, grouped
  4-section sidebar with distinct icons, and two-row action buttons on Sideload cards.
* Fixed `build_exe.cmd` to use `%TEMP%\FireTVCubeManager-build-%VERSION%` so OneDrive
  reparse-point locks inside `build\` cannot block PyInstaller `--clean`.

## Build & test evidence

* **AST audit** across `app/**/*.py`: 0 syntax errors, 0 undefined runtime/annotation names.
* **Full regression suite** (`python.exe -m pytest tests -q`): **212 passed in 128.08s**.
* **Standalone Windows EXE**:
  * Path: `dist-1.6.0\Fire TV Cube Manager\Fire TV Cube Manager.exe`
  * Size: `3,326,518` bytes
  * SHA-256: `2F122B12723ACF3047CB712581E9AC183CDA89159B578D9CCCB620C902CE92B9`
  * Launch test: started cleanly (`HasExited = False`), window title `"Fire TV Cube Manager  1.6.0"`, closed cleanly with no errors logged.
