# Kodi management — repair notes (1.4.0)

This release fixes the Kodi workflow rather than adding a second one. Everything
runs through the existing engine (`app/kodi.py`), the existing capability
whitelist (`AssistantEngine.CAPABILITIES`) and the existing approval dialogs.

## What was actually wrong

Found by reading the device and Kodi's own files, not by reading the code:

| # | Root cause | Evidence |
|---|------------|----------|
| 1 | The skin was **never installed**. 1.3.0 stopped at "copy the zip to /sdcard/Download, then install it in Kodi by hand". | `skin.arctic.zephyr.mod` is absent from `.kodi/addons`; the active skin is `skin.xenon`; the 54,520,278-byte zip sits in `/sdcard/Download` (2026-12-13 09:55) |
| 2 | There was **no add-on management at all** — no discovery, no installation, no enabled-state reading. | `kodi.py` had skins, releases and a backup; nothing read `Addons33.db` |
| 3 | Activation could not be **verified by the manager**; it could only be checked after a human did it. | the old plan ended in a `manual` step and then guessed from `guisettings.xml` |
| 4 | The backup **crashed the whole workflow** when the `tar` stream was cut short: `EOFError` was not caught. Reproduced live on this device. | `EOFError: Compressed file ended before the end-of-stream marker was reached` in `backup_userdata` |
| 5 | The torrent engine **Elementum was labelled "subtitles"**, because it also exposes a subtitle module and the classifier looked at that first. | live probe: `plugin.video.elementum: kind=subtitles` |
| 6 | The assistant's plan encoded "skin installation is manual" as the permanent contract, and the tests asserted it. | `test_kodi_build_plan_shape` required `skin_verify` and a manual `skin_install` |

## How the repair works

### Skin installation (real, not staged)

`kodi.install_skin(client, zip, kodi_version=...)`:

1. reads `addon.xml` out of the package and refuses anything that is not a skin;
2. checks `xbmc.gui` against the installed Kodi branch (AZR 3.0.3 needs 5.16.0,
   Kodi 21.3 provides 5.17.0);
3. unpacks the zip on the PC with a zip-slip guard;
4. **stops Kodi** (`am force-stop`), pushes the folder into `.kodi/addons/`,
   re-reads `addon.xml` from the device to prove it arrived;
5. starts Kodi and waits for its database to register the add-on, reporting
   `enabled` only when Kodi itself says so.

The device has no `unzip` and no `busybox`, and no JSON-RPC listener on 8080/9090,
so unpacking on the PC and pushing the tree is the only supported path here.

### Skin activation, verified from Kodi's log

Kodi logs, at INFO level:

```
info <general>:   load skin from: /storage/.../.kodi/addons/skin.xenon/ (version: 3.2.2)
info <general>:   skin loaded...
```

`kodi.activate_skin` therefore:

1. copies `guisettings.xml` to `%LOCALAPPDATA%\FireTVCubeManager\backups\`
   (never overwriting an earlier copy) — **refuses to continue without it**;
2. stops Kodi, rewrites `lookandfeel.skin`, writes the file back with
   `cat tmp > guisettings.xml` so the app keeps ownership of its own file;
3. starts Kodi and reads only the **new** part of `kodi.log` (byte offset, with
   rotation detection), requiring both `load skin from: …/<id>/` and
   `skin loaded`, and failing on any skin error line;
4. if the skin does not load, restores the backed-up settings, restarts Kodi and
   says so (`rolled_back`).

### Add-ons: discovery, state and installation

* `read_enabled_map` / `read_versions_map` read a **copy** of Kodi's
  `Addons33.db` (schema `installed(id, addonID, enabled, …)` and
  `addons(id, metadata, addonID, version, …)`).
* `parse_addon_xml` / `classify_addon` classify each add-on from its declared
  extension points: `skin`, `video`, `audio`, `live-tv`, `torrent`, `subtitles`,
  `metadata`, `artwork`, `repository`, `script`, `service`, `module`, `resource`.
  A skin is never offered as a video source, and a torrent engine keeps its
  identity even when it also provides subtitles.
* `install_addon_package` uses the same unpack → stop → push → start → wait for
  registration sequence, and never touches `guisettings.xml`.
* `uninstall_addon` deletes the folder only, leaving `addon_data` in place.

### Recovery point

`backup_recovery_point` copies exactly what a skin/menu/add-on change can affect:

* `userdata/guisettings.xml` (skin, skin-settings, all UI settings)
* `userdata/profiles.xml`, `userdata/sources.xml`
* `userdata/Database/Addons33.db` (which add-ons are installed and enabled)
* `userdata/addon_data` (per-add-on settings, including the skin-shortcuts menus)

It verifies the copy: the settings must declare a skin, the database must open and
list add-ons. A recovery point without a usable database is refused, because it
could not restore the add-ons.

`backup_userdata` (the old full `tar` stream) is kept for archival and now:
catches `EOFError`, and **falls back to a directory copy over `adb pull`** when the
stream is truncated, so a backup attempt can no longer crash the workflow.

## Live verification on the Cube (2026-12-13)

Device: AFTR / raven, Fire OS 7, Android 9 (API 28), armeabi-v7a, Kodi 21.3.

| Step | Result | Evidence |
|------|--------|----------|
| Read-only probe through the engine | Kodi 21.3, active `skin.xenon`, 252 add-ons (all enabled), Elementum 1.1.114a | `_live1.txt` |
| Recovery point | **ok**: 5 of 5 paths, 65,263,965 bytes, `Addons33.db` lists 252 add-ons, `addon_data` 1,229 files, settings declare `skin.xenon` | `_live3.txt` line 6-7 |
| Skin install | **ok**: 598 files placed, v3.0.3, Kodi registered it (initially `disabled` because dependencies were missing) | `_live3.txt` line 13-15 |
| First activation attempt | **failed, rolled back**: the skin was disabled for missing dependencies, Kodi loaded the built-in Estuary, the settings were restored to `skin.xenon` | `_live3.txt` line 17-21 |
| Dependency resolution | **ok**: `script.embuary.info 2.0.8`, `script.globalsearch 9.0.7`, `script.embuary.helper 2.0.8` installed from the official repository; all 7 required dependencies satisfied | `_live7.txt`, `_live9.txt` |
| Activation after enabling | **ok, verified**: `Kodi loaded skin.arctic.zephyr.mod`, 31 s, previous skin `skin.xenon`, no rollback | `_live10.txt` line 6-10 |
| Add-on proof | **ok**: `plugin.video.youtube 7.4.4`, 220 files, Kodi reports installed and **enabled** | `_live11.txt` line 1-5 |
| Dashboard facts | video: 8 enabled sources, torrent: `plugin.video.elementum`, live TV: none enabled, metadata: 8 providers; database snapshot stable after two reads | `_live11.txt` line 12-27 |
| Screenshot | `firetv-20261213-125507.png`, 1,138,508 bytes | `_live11.txt` line 29 |

Two failures happened on the way and both were handled by the manager itself, not by
hand: the skin was refused while its dependencies were missing, and the settings
were restored when Kodi could not load it. That is why the final state is a working
skin rather than a broken television.

## Remaining limitations

* Menu and **widget layout** is skin-specific. The manager reports which enabled
  add-ons could feed HOME / MOVIES / TV SHOWS / LIVE TV / SEARCH and leaves the
  layout to the skin's own settings; it does not write skin XML to fake a dashboard.
* Playback was not exercised: no content source was authorised in this session, so
  no video was played. Add-on installation is **not** treated as proof of playback.
* The skin's own settings dialog (Arctic Zephyr options) is still reached on the
  television; the manager opens nothing there.
* `live-tv` shows none because no PVR client is enabled on this device.

## What the manager now offers

| Where | Controls |
|-------|----------|
| SIDELOAD → Kodi card | **MANAGE KODI** (and CONFIGURE opens the same window) |
| Kodi manager → SKINS | INSTALL SKIN, INSTALL DEPENDENCIES, ACTIVATE SKIN, VIEW DETAILS, RESTORE PREVIOUS SETTINGS (footer) |
| Kodi manager → ADD-ONS | search, category filter, INSTALL OFFICIAL ADD-ON, ENABLE / DISABLE, REMOVE, VIEW DETAILS |
| Kodi manager → DASHBOARD | INSPECT DASHBOARD SOURCES: per-category sources and the menu rows they can feed |
| Talk to Manager | `kodi.build`, `kodi.skins`, `kodi.addons`, `kodi.dashboard`, `kodi.skin_install`, `kodi.skin_activate`, `kodi.skin_restore`, `kodi.addon_install`, `kodi.addon_remove`, `kodi.addon_enable`, `kodi.dependencies` |

Every change goes through `ask_confirm` (the install/activate/restore dialogs) and
is cancellable; the Kodi manager shows the outcome of each step in its own log
line, and the window keeps its CLOSE / RESTORE buttons visible because the footer
is packed before the expanding body.
