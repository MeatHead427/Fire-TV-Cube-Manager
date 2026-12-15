# Release notes — 1.4.0 (Kodi skin, add-on and dependency repair)

**Previous releases preserved:** 1.3.0 (`dist-1.3.0/`), 1.2.0 (`dist-1.2.0/`),
1.1.0 (`dist-1.1.0/`), 1.0.1 (`dist-1.0.1/`), 1.0.0.

## Why this release exists

1.3.0 could research a Kodi skin, download it and copy the zip to the device — but
it could not install, activate or verify one, and it had no add-on management at
all. On the Cube the Arctic: Zephyr zip had been sitting in `/sdcard/Download`
since 09:55 with `skin.arctic.zephyr.mod` **not installed** and `skin.xenon` still
active. This release makes the manager do the work it claimed to support.

## Root causes repaired

| # | Defect | Fix |
|---|--------|-----|
| 1 | Skin installation was a manual step at the television; the zip was only staged | `install_skin` unpacks on the PC, stops Kodi, pushes the tree into `.kodi/addons/`, re-reads `addon.xml` from the device, starts Kodi and waits for the database to register it |
| 2 | No add-on discovery, installation or state reading | `parse_addon_xml`/`classify_addon`, `read_enabled_map`/`read_versions_map` over a pulled `Addons33.db`, `install_addon_package`, `uninstall_addon` |
| 3 | Activation could not be verified | `activate_skin` rewrites `lookandfeel.skin`, restarts Kodi and requires `load skin from: …/<id>/` **and** `skin loaded` in the new part of `kodi.log`; otherwise it restores the settings automatically |
| 4 | A truncated `tar` backup crashed the whole workflow (`EOFError` uncaught) | `backup_userdata` catches `EOFError` and falls back to a directory copy; `backup_recovery_point` is the new fast, verified recovery point |
| 5 | **Package links were matched with a skin-only regex**, so *every* non-skin add-on was reported as "not published" (this is why `plugin.video.youtube` looked missing) | `_PACKAGE_ZIP_RE` matches any add-on package |
| 6 | Elementum (torrent engine that also exposes a subtitle module) was classified as "subtitles" | torrent identity is checked before the generic subtitle module |
| 7 | A skin with unmet dependencies was installed but Kodi kept it disabled, and activation then failed | `ensure_dependencies` installs only the declared, missing dependencies from Kodi's official repository; `activate_skin` refuses to start when any are still missing |
| 8 | Reading `Addons33.db` while Kodi writes it could return an almost empty snapshot ("video: none") | `read_db_snapshot` retries until two reads agree and says which snapshot it used |

## What Kenneth can do now

* **SIDELOAD → Kodi → MANAGE KODI** (or CONFIGURE on the Kodi card) opens the Kodi
  manager: SKINS, ADD-ONS and DASHBOARD tabs, with CLOSE and RESTORE PREVIOUS
  SETTINGS always visible in the footer.
* **SKINS**: install, install dependencies, activate (with automatic rollback),
  restore the previous settings file, view details.
* **ADD-ONS**: search, filter by category, install any official add-on by id,
  remove, view details; each row shows version and the enabled state Kodi reports.
* **DASHBOARD**: lists the enabled video, torrent, live-TV, subtitle and metadata
  sources and which menu each one could feed.
* **Talk to Manager**: `kodi.build` now installs → resolves dependencies →
  activates → verifies → reports the dashboard; `kodi.addons` lists the device's
  add-ons by category; `kodi.skin_install`, `kodi.skin_activate`,
  `kodi.skin_restore`, `kodi.addon_install`, `kodi.addon_remove`,
  `kodi.dependencies` and `kodi.dashboard` are all in the capability whitelist.

## Safety

* A recovery point (settings, add-on database, `addon_data`) is taken and verified
  before any skin change; a point without a readable database is refused.
* `guisettings.xml` is backed up separately before activation; the previous file is
  restored automatically when the new skin does not load.
* Only packages published in Kodi's official repository are installed.
* Third-party repositories on the device are read, never modified.
* Uninstalling an add-on deletes its folder and leaves `addon_data` in place.

## Verification in this release

See `docs/KODI.md` for the evidence table and `DEVELOPMENT-HANDOFF.md` for the
exact commands, log paths and screenshots. Short version:

* Engine: `44 passed` for the Kodi engine + assistant plan tests, `24 passed` for the
  assistant, `20 passed` for the whole GUI layout file (including the new Kodi manager
  dialog and the MANAGE KODI card); the 1.3.0 full suite was `158 passed` before the
  last two GUI tests were added, and a combined rerun after them is the one open item.
* Live device: Kodi 21.3 on AFTR/raven; recovery point created and read back; skin
  installed (598 files) and registered; dependencies resolved from the official
  repository; activation **verified from `kodi.log`** (`Kodi loaded
  skin.arctic.zephyr.mod`); `plugin.video.youtube 7.4.4` installed and enabled;
  screenshot captured.
* Remaining limitation: menu and widget *layouts* belong to the skin, so the manager
  reports the sources and leaves the layout to the skin's own settings. Playback was
  not exercised.
