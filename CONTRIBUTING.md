# Contributing to Fire TV Cube Manager

**Designer:** Kenneth Smith ([MeatHead427](https://github.com/MeatHead427))  
**License:** MIT — forks, improvements, bug fixes, and pull requests are welcome!

---

## Getting Started

1. **Fork and clone** the repository:
   ```bash
   git clone https://github.com/MeatHead427/Fire-TV-Cube-Manager.git
   cd Fire-TV-Cube-Manager
   ```
2. **Install development tools** (only needed for running tests or building the `.exe`; the app itself uses only the Python standard library):
   ```bash
   pip install pytest pyinstaller
   ```
3. **Run the test suite** before and after your changes:
   ```bash
   python -m pytest tests -q
   ```
4. **Launch from source:**
   ```bash
   python main.py
   ```

---

## Core Design & Safety Rules

Every contribution must preserve these guardrails:

1. **No root, no `su`, no `/system` writes.** Everything runs over standard Android Debug Bridge (`adb`) commands.
2. **Never bypass `risk.RED` protections.** Load-bearing Fire OS packages (`com.amazon.tv.launcher`, `com.amazon.tv.ime`, `com.amazon.firebat`, `com.amazon.dcp`, `com.amazon.identity`, `com.android.shell`, `com.amazon.client.metrics.api`, etc.) must stay `RED` and untouchable by automated clean presets.
3. **Reversibility first.** System/Amazon packages are only ever disabled via `pm disable-user --user 0` (restorable via `pm enable`), never wiped with `pm clear` or permanently uninstalled.
4. **Verify from the device.** Operations must re-read device state (`pm list packages`, `settings get`, `kodi.log`, etc.) before reporting success.
5. **Argument lists only.** Always call `AdbClient.run([...])` with an explicit argument list — never interpolate raw user strings into a host shell command.
6. **Redact secrets.** Debrid keys, auth tokens, and API keys must never be printed, logged, or exported unredacted.

---

## Repository Layout

```text
main.py                 Entry point (DPI awareness, settings, history, Tk window)
app/
  adbutil.py            ADB executable discovery & subprocess wrapper
  apkmeta.py            Binary AndroidManifest (AXML) reader & APK validator/installer
  catalog.py            Known Fire TV model codes & categorized package knowledge
  cleaner.py            "Clean My Fire TV" presets, performance tweaks & remote keymap
  controller.py         Connection lifecycle, device refresh, screenshots & remote actions
  deviceinfo.py         Device properties, memory, storage & network parsers
  discovery.py          ARP cache, local subnet TCP:5555 probe & mDNS discovery
  history.py            SQLite change history & JSON/CSV snapshot/export helpers
  kodi.py               Kodi detection, official mirror resolution, skin & add-on manager
  operations.py         Verified package operation execution & history recording
  packages.py           Installed package inventory & diskstats parsers
  paths.py              Per-user data directories (%LOCALAPPDATA%\FireTVCubeManager)
  risk.py               GREEN / YELLOW / RED / GRAY safety classifier
  settings.py           JSON settings & rotating file logger
  streaming.py          Sideload catalog & official release verification
  stremio.py            Stremio detection, backup parsing, Torrentio & redaction
  voice.py              Local offline Windows speech recognition (System.Speech)
  assistant/            Talk to Manager NLU, planner, executor & optional AI classifier
  ui/                   Dark ttk theme, reusable widgets, main window & 11 pages
installer/              Windows installer script (install.ps1)
tests/                  Pytest unit, integration, assistant & live Tk layout suite
```
