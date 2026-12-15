# Release notes — 1.6.1 (SIDELOAD: NOVA Video Player)

**Previous releases preserved:** 1.6.0 (`dist-1.6.0/`), 1.5.0 (`dist-1.5.0/`), 1.4.0
(`dist-1.4.0/`), 1.3.0, 1.2.0, 1.1.0, 1.0.1, 1.0.0. This release extends the existing
application; nothing was rebuilt or replaced.

## What was added

* **Eleventh SIDELOAD entry — NOVA Video Player** (`org.courville.nova`), in
  `app/streaming.py::DEFAULTS`. NOVA is an open-source Android TV player for local,
  USB and network (SMB, UPnP, FTP/SFTP, WebDAV) video with artwork, subtitle
  download and optional Trakt sync.
* **Per-component research rows** for NOVA, each with its own verification date
  (2026-12-15): playback engine, network sources, subtitle download, online
  artwork (The Movie Database) and optional Trakt sync.
* **Capability facts** in `streaming.KNOWN_CAPS`: local/network media, downloaded
  video and subtitles. Add-ons and skins stay `False`, because NOVA has neither.
* **Talk to Manager**: `"install NOVA"` resolves to the catalog key `nova`
  (`nlu.STREAMING_NAMES`).

## What changed

* **`CATALOG_VERSION` 2 → 3.** `load_catalog()` appends any default entry missing
  from a saved file and rewrites the file at version 3. Local edits, custom
  `source_url` values and `checked` dates are preserved; the upgrade runs once.
* **No fixed card count in the interface.** The Sideload heading, the assistant
  intent title and the plan summary no longer say "ten applications", so the next
  entry cannot make a sentence wrong.
* **Download posture unchanged.** NOVA uses `resolution: "html_asset"` against its
  official GitHub releases page; only `github.com` / `objects.githubusercontent.com`
  (already on `ALLOWED_HOSTS`) are read, no host was added. When GitHub does not
  expose the asset link, the card reports that honestly and points at
  INSTALL CUSTOM APK — it never invents a URL.

## Tests

* `tests/test_sideload.py` — eleven default entries, the NOVA facts, NOVA component
  rows, and a new regression that upgrades a saved version-2 catalog containing a
  locally edited entry (append once, keep the edit, no second upgrade).
* `tests/test_gui_layout.py` — `SIDELOAD_KEYS` includes `nova`; eleven cards,
  eleven buttons, add-ons disabled for NOVA, skins/themes enabled because it has
  real appearance settings, INSTALL enabled and OPEN STORE disabled.
* `tests/test_assistant.py` — the catalog capability report includes NOVA.
* `tests/conftest.py` — `load_catalog()` now reads and writes a private temporary
  catalog during tests, so an automated run cannot upgrade a real user's
  `%LOCALAPPDATA%\FireTVCubeManager\catalog\streaming-apps.json`.

## Verified environment

* Windows, Python `3.15.2`, `pytest 9.2.0`, `PyInstaller 6.22.3`.
* GitHub Actions CI runs the same suite on `windows-latest` with Python 3.12 and
  3.13; the changes use only the standard library and no new dependency.
* Layout remains responsive at 1024x768: the grid is two columns with wrapping
  rows, so an eleventh card adds a row rather than changing the column width.
