# Running the acceptance test yourself (2 minutes)

The automated suites prove the workflow against a simulated device. This procedure
proves it against **your** Cube, through the application's own interface.

## 1. Launch

```bat
run.cmd
```

or `dist-1.1.0\Fire TV Cube Manager\Fire TV Cube Manager.exe`.

## 2. Open Talk to Manager

It is the first sidebar item. Wait until the header shows **Connected and
authorized**. If it says disconnected, press **CONNECT** (the address is remembered
from earlier sessions).

## 3. Paste the instruction

Copy this into the box and press **SEND INSTRUCTION** (or `Ctrl+Enter`):

> Connect to my Amazon Fire TV Cube. Check whether Kodi is installed. Update Kodi to
> the latest compatible stable version if an update is needed. Research and select the
> best currently working, compatible Kodi entertainment dashboard. I want a complete
> Kodi build that includes a modern, attractive skin, movies, TV shows, live
> television, favorites, search, artwork and posters, integrated streaming add-ons,
> working menus and widgets and easy Fire TV remote navigation. Choose a
> well-maintained configuration that works properly on my second-generation Fire TV
> Cube. Preserve my existing Kodi settings and create a recoverable backup before
> changing anything. Ask for my approval before making changes. Install and configure
> the selected components. Verify that the dashboard is installed, activated, and
> functioning.

## 4. Watch the read-only research

The plan table fills in: connection, Kodi detection, release research, skin research,
official add-on report. Nothing on the device changes yet.

## 5. Approve

**APPROVE** opens a confirmation dialog listing every step that will change something.
Tick *"I approve these changes on my Fire TV Cube"*, then **Approve and run**.

What the manager then does by itself:

* streams `.kodi/userdata` into `%LOCALAPPDATA%\FireTVCubeManager\backups\*.tar.gz`
  and reads the archive back to prove it is complete;
* downloads the newest **stable** Kodi build **only if** it is newer than yours
  (21.3 is currently the newest stable, so this is skipped and said so);
* downloads the skin from the official repository, checks `xbmc.gui` compatibility,
  and copies it to `/sdcard/Download/` with the size verified.

## 6. The one manual step

Kodi only installs add-ons from its own interface, so the conversation shows
**ACTION NEEDED AT THE TELEVISION** with the exact remote steps. On the TV:

1. Kodi → **Settings ⚙ → Add-ons → Install from repository → Kodi Add-on repository →
   Look and feel → Skin → Arctic: Zephyr - Reloaded → Install**.
2. **Settings → Interface → Skin → Arctic: Zephyr - Reloaded** → *Yes* to keep.

Then press **VERIFY MANUAL STEP** in the application. It re-reads
`userdata/guisettings.xml` from the device; the step only turns green when Kodi
reports that skin as active. If Kodi is still running, close and reopen it first —
Kodi writes that file on exit, and the application tells you so.

## 7. Test the microphone

Press **SPEAK**, say *"check my fire tv cube"*, and confirm the transcript appears in
the box (editable) before you send it. If Windows has no microphone or recogniser the
button stays disabled and the reason is shown — typing is unaffected.

## What is deliberately not automated

* Installing a skin from inside Kodi (no supported remote API).
* Installing third-party streaming add-ons. Only Kodi's official repository is used;
  the repositories already on your device are never touched.
