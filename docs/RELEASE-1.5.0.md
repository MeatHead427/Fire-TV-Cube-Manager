# Release notes — 1.5.0 (Stremio, Torrentio, free add-ons, paid cleanup)

**Previous releases preserved:** 1.4.0 (`dist-1.4.0/`), 1.3.0, 1.2.0, 1.1.0, 1.0.1,
1.0.0. This release extends the existing application; nothing was rebuilt or replaced.

## Why this release exists

Stremio was installed on the Cube but the manager knew nothing about it. The owner
wants it verified, Torrentio kept, free add-ons preserved and paid-only add-ons
reviewed — without touching subscriptions or account billing.

## What was verified on the real device

| Fact | Value | Status |
|------|-------|--------|
| Package | `com.stremio.one` | VERIFIED |
| Version | 1.12.1 (versionCode 51048577), minSdk 24, targetSdk 36 | VERIFIED |
| Architecture | armeabi-v7a, enabled | VERIFIED |
| TV activity | `com.stremio.one/com.stremio.tv.MainActivity` | VERIFIED |
| Android backup | allowed (`ALLOW_BACKUP`) | VERIFIED |
| `run-as` access | refused (not debuggable) → private data unreadable | VERIFIED |
| Torrentio service | id `com.stremio.torrentio.addon`, version **0.0.15**, resource `stream`, `configurationRequired:false` → **free configuration exists** | VERIFIED |
| Torrentio on the account | not determinable without an approved backup | UNKNOWN |
| Paid debrid integration | not determinable without the add-on URL | UNKNOWN |
| Launch of Stremio | not started in this session (the television was in use) | NOT TESTED |

## What was added

* `app/stremio.py` — detection, Android-backup parsing, add-on inventory, payment
  classification, Torrentio verification, cleanup planning, redacted reports.
* **MANAGE STREMIO** page: STREMIO STATUS, STREMIO ADD-ONS (ALL/FREE/PAID/TORRENT/
  UNKNOWN), TORRENTIO STATUS, PAID ADD-ON CLEANUP, plus diagnostics and report export.
* Capabilities: `stremio.status`, `stremio.launch`, `stremio.backup`,
  `stremio.inventory`, `stremio.torrentio`, `stremio.cleanup`, `stremio.report`.
* Talk to Manager intents: "check stremio", "verify torrentio", "show my stremio
  add-ons", "show free stremio add-ons", "find paid stremio add-ons", "prepare stremio
  cleanup", "check whether real-debrid is configured", "verify stremio after cleanup".
* 30 focused tests for the Stremio engine (detection, backup, inventory, Torrentio,
  classification, cleanup, redaction, capability approval, report), plus a GUI test for
  the new page and assistant integration tests.

## Safety rules this release enforces

* Stremio is never reinstalled, cleared or signed out.
* Torrentio is never removed, replaced or "fixed" with another add-on.
* Removal lists contain **only** verified `paid-only` add-ons; `unknown` and `core`
  add-ons are never offered.
* The cleanup capability never reports success: unapproved it says "no change was
  made"; approved it still says the removal happens in Stremio, because no supported
  API exists to delete account add-ons from the PC.
* Debrid keys and account tokens are redacted in every string the application prints,
  logs or writes.
* No subscription, billing account or external provider account is touched.

## Not done (deliberately)

* No account add-on was removed: the removal needs the owner at the television and the
  inventory needs an approved backup first.
* No debrid configuration was changed.
* Playback was not tested.

See `docs/STREMIO.md` for the full procedure and limits.
