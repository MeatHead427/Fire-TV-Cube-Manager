# Release notes — 1.2.0 (Sideload)

**Previous release preserved:** 1.1.0 (`dist-1.1.0/`), 1.0.1 (`dist-1.0.1/`), 1.0.0
(`dist/`). Recovery checkpoint before any change:
`_checkpoints\FireTVCubeManager-1.1.0-20261213-110133`.

## Added

* **SIDELOAD** sidebar tab with five featured streaming applications (Stremio,
  Kodi, Tubi, Pluto TV, Plex) displayed as cards.
* Per-card status: green installed/verified, blue available, yellow configuration
  or update needed, red failed, gray unsupported — computed from the device.
* Capability-gated actions: INSTALL, UPDATE, OPEN STORE, OPEN, CONFIGURE,
  ADD-ONS, SKINS / THEMES, UNINSTALL, VIEW DETAILS.
* Official-source resolution at refresh time (no hardcoded versions or URLs):
  * Kodi → mirrors.kodi.tv, stable only, ABI matched;
  * Stremio → official Android TV page, ARM build for this 32-bit Cube;
  * Tubi / Pluto / Plex → store-distributed, so an Appstore deep link is offered.
* APK validation before approval: package id, minimum API, native ABIs, signature
  block presence, plus the file size and SHA-256 in the summary.
* INSTALL CUSTOM APK: inspect, declared permissions, compatibility, approval,
  install, verify.
* Refreshable catalog file so the five entries can be updated without a rebuild.
* Talk to Manager: `sideload.list`, `sideload.install`, `sideload.update`,
  `sideload.addons`, `kodi.skins` — all through the existing approval pipeline.

## Changed

* `build_exe.cmd` writes `dist-<version>/` so a working release is never overwritten.
* Version 1.2.0.

## Fixed during this release

* `tests/test_gui_layout.py` was missing `from tkinter import ttk`, which broke the
  approval-gate helper. Fixed.

## Not done (and deliberately so)

* No application was installed on the real Cube: that needs your approval in the
  app. Use SIDELOAD → card → INSTALL and approve the dialog.
* Stremio add-on installation stays inside Stremio; the manager explains and
  records, it does not inject manifests.
* No third-party repository, catalogue or scraper is bundled or recommended.
