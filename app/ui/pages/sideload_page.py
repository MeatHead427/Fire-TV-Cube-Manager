"""SIDELOAD: the featured streaming-application catalog.

Each card shows what is really known about an application on this device, and only
offers actions that application actually supports.  Installation goes through the
existing approval dialog and the existing ADB installation engine; nothing is
downloaded from anywhere except the official source declared in the catalog.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Dict, List, Optional

from ... import paths, streaming
from ...apkmeta import inspect_apk, install_apk
from ..theme import COLORS
from ..widgets import Card, ScrollFrame, ask_confirm, async_call, show_error, show_info
from . import BasePage

STATUS_COLOURS = {
    streaming.GREEN: COLORS["green"],
    streaming.BLUE: COLORS["accent"],
    streaming.YELLOW: COLORS["yellow"],
    streaming.RED: COLORS["red"],
    streaming.GRAY: COLORS["text_muted"],
}


def _now_stamp() -> str:
    """Local timestamp written into the catalog cache (seconds precision)."""
    import datetime as _dt
    return _dt.datetime.now().replace(microsecond=0).isoformat()


#: Refreshing the official sources happens once per session, when the page is
#: first shown.  Tests switch this off (see tests/conftest.py) so the suite never
#: touches the network behind the user's back.
AUTO_REFRESH_ON_SHOW = True


class SideloadPage(BasePage):
    """Application catalog with per-application capability gating."""

    title = "Sideload"
    subtitle = "Install and configure streaming applications on the Cube."

    def build(self) -> None:
        theme = self.theme
        self.entries: List[streaming.AppEntry] = []
        self.catalog_source = ""
        self.state: Dict[str, Dict[str, Any]] = {}
        self.catalog_state: streaming.CatalogState = streaming.load_state()
        self._busy_key = ""
        self._custom_path: Optional[Path] = None
        self._auto_refresh_started = False
        self._expanded: Dict[str, bool] = {}
        self._panels: Dict[str, tk.Frame] = {}

        outer = tk.Frame(self, bg=COLORS["bg"])
        outer.pack(fill="both", expand=True, padx=self.page_padding(),
                   pady=(theme.px(6), theme.px(8)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(2, weight=1)

        heading = tk.Frame(outer, bg=COLORS["bg"])
        heading.grid(row=0, column=0, sticky="ew")
        tk.Label(heading, text="SIDELOAD", bg=COLORS["bg"], fg=COLORS["accent"],
                 font=theme.font(10, "bold"), anchor="w").pack(anchor="w")
        tk.Label(heading,
                 text="Featured streaming applications. Only official sources "
                      "are used, only compatible packages are offered, and every "
                      "install needs your approval.",
                 bg=COLORS["bg"], fg=COLORS["text_dim"], font=theme.base,
                 anchor="w", justify="left").pack(anchor="w", fill="x")

        bar = tk.Frame(outer, bg=COLORS["bg"])
        bar.grid(row=1, column=0, sticky="ew", pady=(theme.px(8), theme.px(6)))
        tk.Label(bar, text="Search", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=theme.small).pack(side="left", padx=(0, theme.px(6)))
        self.search_var = tk.StringVar()
        entry = ttk.Entry(bar, textvariable=self.search_var, font=theme.font(11),
                          width=26)
        entry.pack(side="left", padx=(0, theme.px(12)))
        entry.bind("<Return>", lambda _e: self.render())
        self.refresh_button = ttk.Button(bar, text="REFRESH CATALOG",
                                         style="Accent.TButton", command=self.on_refresh)
        self.refresh_button.pack(side="left")
        ttk.Button(bar, text="INSTALL CUSTOM APK", style="TButton",
                   command=self.on_custom_apk).pack(side="left", padx=(theme.px(8), 0))
        self.status_label = tk.Label(bar, text="Loading catalog\u2026", bg=COLORS["bg"],
                                     fg=COLORS["text_muted"], font=theme.small,
                                     anchor="e")
        self.status_label.pack(side="right")

        body = tk.Frame(outer, bg=COLORS["bg"])
        body.grid(row=2, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=1)

        self.scroller = ScrollFrame(body, bg=COLORS["bg"])
        self.scroller.grid(row=0, column=0, sticky="nsew")
        self.grid_frame = self.scroller.body
        self.grid_frame.grid_columnconfigure(0, weight=1, uniform="card")
        self.grid_frame.grid_columnconfigure(1, weight=1, uniform="card")

        log_card = Card(outer, theme, title="Sideload activity", padding=8)
        log_card.grid(row=3, column=0, sticky="ew", pady=(theme.px(8), 0))
        self.log = tk.Text(log_card.body, height=5, wrap="word",
                           bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
                           relief="flat", font=theme.mono, state="disabled")
        self.log.pack(fill="both", expand=True)

        self._load_catalog()
        self.search_var.trace_add("write", lambda *_a: self.render())


    # ------------------------------------------------------------------ support
    def _write_log(self, text: str) -> None:
        try:
            self.log.configure(state="normal")
            self.log.insert("end", text.rstrip() + "\n")
            self.log.configure(state="disabled")
            self.log.see("end")
        except tk.TclError:  # pragma: no cover
            pass
        self.app.set_status(text)

    def _load_catalog(self) -> None:
        self.entries, self.catalog_source = streaming.load_catalog()
        self._write_log(f"Catalog loaded from {self.catalog_source}.")
        self.refresh_states()

    def on_show(self) -> None:
        if not self.entries:
            self._load_catalog()
        if not self._auto_refresh_started:
            self._auto_refresh_started = True
            if AUTO_REFRESH_ON_SHOW:
                self.begin_background_refresh(auto=True)

    def _on_error(self, exc: Exception) -> None:
        self._busy_key = ""
        self._write_log(f"ERROR: {exc}")
        show_error(self, self.theme, "Sideload error", str(exc))

    # --------------------------------------------------------- automatic refresh
    def cached_latest(self, entry: streaming.AppEntry) -> str:
        record = self.catalog_state.for_entry(entry)
        return str(record.get("version", "")) if record.get("ok") else ""

    def begin_background_refresh(self, auto: bool = False) -> None:
        """Read the official sources off the UI thread; the cache stays visible."""
        if getattr(self, "_refreshing", False):
            return
        if not self.entries:
            self._load_catalog()
        self._refreshing = True
        self.status_label.configure(text="CATALOG UPDATING\u2026", fg=COLORS["accent"])
        if self.refresh_button.winfo_exists():
            self.refresh_button.configure(state="disabled")
        adb = self.controller.adb
        abis = streaming.device_abis(adb, self.controller.snapshot) or ["arm"]
        entries = list(self.entries)
        prior = {entry.key: self.state.get(entry.key, {}) for entry in entries}

        def work():
            results: Dict[str, streaming.Resolution] = {}
            for entry in entries:
                if entry.resolution in streaming.RESOLVABLE_STRATEGIES:
                    results[entry.key] = streaming.resolve_latest(
                        entry, abis,
                        installed_version=str(prior.get(entry.key, {}).get("version", "")))
            return results

        def done(results: Dict[str, streaming.Resolution]) -> None:
            self._refreshing = False
            try:
                if self.refresh_button.winfo_exists():
                    self.refresh_button.configure(state="normal")
            except tk.TclError:  # pragma: no cover
                pass
            ok = 0
            for key, resolution in results.items():
                info = self.state.setdefault(key, {})
                info["resolution"] = resolution
                record = self.catalog_state.results.setdefault(key, {})
                if resolution.ok:
                    ok += 1
                    info["latest"] = resolution.version
                    record.update({"ok": True, "version": resolution.version,
                                   "filename": resolution.filename,
                                   "url": resolution.url,
                                   "kind": resolution.kind})
                else:
                    # Keep whatever the cache proved last time; only note the miss.
                    record.update({"ok": bool(record.get("ok")),
                                   "reason": resolution.reason})
                    info["latest"] = str(record.get("version", ""))
                    info["stale"] = True
            store_only = sum(1 for e in entries if e.resolution == "appstore")
            self.catalog_state.refreshed = _now_stamp()
            self.catalog_state.results["_meta"] = {
                "entries": len(entries), "resolved": ok, "store_only": store_only}
            try:
                streaming.save_state(self.catalog_state)
            except OSError as exc:
                self._write_log(f"Catalog cache could not be written: {exc}")
            self.render()
            label = ("CATALOG UPDATED" if ok or store_only else "CATALOG UNCHANGED")
            self.status_label.configure(
                text=f"{label} \u00b7 {self.catalog_state.stamp_label()}",
                fg=COLORS["green"] if ok or store_only else COLORS["yellow"])
            self._write_log(
                f"{label}: {len(entries)} entries, {ok} official download(s) resolved, "
                f"{store_only} store-only, at {self.catalog_state.stamp_label()}."
                + ("  Auto-refresh ran at startup." if auto else ""))

        def failed(exc: Exception) -> None:
            self._refreshing = False
            try:
                if self.refresh_button.winfo_exists():
                    self.refresh_button.configure(state="normal")
            except tk.TclError:  # pragma: no cover
                pass
            stamp = self.catalog_state.stamp_label()
            for entry in self.entries:
                info = self.state.setdefault(entry.key, {})
                if not info.get("latest"):
                    info["latest"] = self.cached_latest(entry) or ""
            self.render()
            self.status_label.configure(
                text=f"CACHED \u00b7 {stamp} (refresh failed)", fg=COLORS["yellow"])
            self._write_log(
                f"Refresh failed ({exc}). Showing the cached catalog from {stamp}; "
                "nothing cached was discarded. Try REFRESH CATALOG again later.")

        async_call(self, work, on_success=done, on_error=failed,
                   dispatcher=self.app.dispatcher)

    # ------------------------------------------------------------- device state
    def refresh_states(self) -> None:
        controller = self.controller
        if not controller.adb.serial:
            for entry in self.entries:
                self.state[entry.key] = {"installed": "", "version": "", "latest": "",
                                         "resolution": None, "failed": False}
            self.render()
            self.status_label.configure(text="Not connected \u2014 status unknown")
            return
        self.status_label.configure(text="Reading installed applications\u2026")

        def work():
            return streaming.detect_installed(controller.adb)

        def done(installed: Dict[str, str]) -> None:
            for entry in self.entries:
                package, version = streaming.installed_for(entry, installed)
                previous = self.state.get(entry.key, {})
                self.state[entry.key] = {
                    "installed": version, "version": version,
                    "package": package,
                    "latest": previous.get("latest") or self.cached_latest(entry),
                    "resolution": previous.get("resolution"),
                    "failed": previous.get("failed", False),
                    "stale": previous.get("stale", False),
                }
            self.render()
            count = sum(1 for s in self.state.values() if s["installed"])
            self.status_label.configure(
                text=f"{count} of {len(self.entries)} featured applications installed")

        async_call(self, work, on_success=done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    # -------------------------------------------------------------------- render
    def visible_entries(self) -> List[streaming.AppEntry]:
        query = (self.search_var.get() if hasattr(self, "search_var") else "").strip().lower()
        if not query:
            return list(self.entries)
        return [e for e in self.entries
                if query in e.name.lower() or query in e.package.lower()
                or query in e.content_text.lower()]

    def render(self) -> None:
        for child in self.grid_frame.winfo_children():
            child.destroy()
        self.buttons: Dict[str, Dict[str, ttk.Button]] = {}
        self._panels = {}
        for index, entry in enumerate(self.visible_entries()):
            card = self._build_card(entry)
            card.grid(row=index // 2, column=index % 2, sticky="nsew",
                      padx=(0, self.theme.px(8)) if index % 2 == 0 else (0, 0),
                      pady=(0, self.theme.px(8)))
        if not self.visible_entries():
            tk.Label(self.grid_frame, text="No application matches that search.",
                     bg=COLORS["bg"], fg=COLORS["text_muted"],
                     font=self.theme.base).grid(row=0, column=0, sticky="w")

    def _build_card(self, entry: streaming.AppEntry) -> tk.Frame:
        theme = self.theme
        info = self.state.get(entry.key, {})
        installed = info.get("installed", "")
        latest = info.get("latest", "")
        update_needed = bool(installed and latest
                             and streaming.kodi.compare_versions(latest, installed) > 0)
        colour, sentence = streaming.status_for(
            entry, installed or None, latest, update_needed, info.get("failed", False))

        card = Card(self.grid_frame, theme, padding=12)
        body = card.body
        head = tk.Frame(body, bg=COLORS["surface"])
        head.pack(fill="x")
        tk.Label(head, text=entry.name, bg=COLORS["surface"], fg=COLORS["text"],
                 font=theme.font(14, "bold"), anchor="w").pack(side="left")
        tk.Label(head, text=sentence, bg=COLORS["surface"], fg=colour,
                 font=theme.font(9, "bold"), anchor="e").pack(side="right")
        tk.Label(body, text=entry.tagline, bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.base, anchor="w",
                 justify="left", wraplength=theme.px(430)).pack(
            anchor="w", fill="x", pady=(theme.px(2), theme.px(6)))

        rows = [
            ("Content", entry.content_text or "\u2014"),
            ("Installed", installed or "not installed"),
            ("Latest", (latest or "not resolved yet") + (" (cached)" if info.get("stale") else "")),
            ("Compatibility", "Android 9 \u2022 armeabi-v7a" if entry.resolution != "appstore"
             else "Android 9 \u2022 from the Fire TV Appstore"),
            ("Capabilities", ", ".join(streaming.capability_list(entry)) or "\u2014"),
            ("Add-ons", entry.addon_support_text),
            ("Skins / themes", entry.skin_support_text),
            ("Last verified", entry.checked or "unknown"),
        ]
        for label, value in rows:
            line = tk.Frame(body, bg=COLORS["surface"])
            line.pack(fill="x")
            tk.Label(line, text=label.upper(), bg=COLORS["surface"],
                     fg=COLORS["text_muted"], font=theme.font(8, "bold"),
                     width=14, anchor="w").pack(side="left")
            tk.Label(line, text=value, bg=COLORS["surface"], fg=COLORS["text_dim"],
                     font=theme.small, anchor="w", justify="left",
                     wraplength=theme.px(320)).pack(side="left", fill="x", expand=True)

        setup_button = ttk.Button(body, text="SET UP APPLICATION", style="Accent.TButton",
                                  command=lambda e=entry: self.on_setup(e))
        setup_button.pack(fill="x", pady=(theme.px(8), theme.px(4)))

        toggle = ttk.Button(
            body, text="ADD-ONS / SKINS / CONFIGURATION \u25be", style="TButton",
            command=lambda e=entry: self.toggle_panel(e))
        toggle.pack(fill="x")
        panel = tk.Frame(body, bg=COLORS["surface_alt"])
        self._panels[entry.key] = panel
        self._fill_components_panel(panel, entry)
        if self._expanded.get(entry.key):
            # Keep the panel open across a re-render (refresh, search, install).
            panel.pack(fill="x", pady=(theme.px(4), 0))
            toggle.configure(text="ADD-ONS / SKINS / CONFIGURATION \u25b4")

        buttons_row1 = tk.Frame(body, bg=COLORS["surface"])
        buttons_row1.pack(fill="x", pady=(theme.px(8), 0))
        buttons_row2 = tk.Frame(body, bg=COLORS["surface"])
        buttons_row2.pack(fill="x", pady=(theme.px(5), 0))
        store: Dict[str, ttk.Button] = {"toggle": toggle}

        def add(row_frame, name: str, text: str, command, enabled: bool,
                style: str = "Ghost.TButton"):
            button = ttk.Button(row_frame, text=text, style=style, command=command)
            button.pack(side="left", padx=(0, theme.px(5)))
            button.configure(state="normal" if enabled else "disabled")
            store[name] = button
            return button

        can_download = entry.resolution in streaming.RESOLVABLE_STRATEGIES
        is_manual = entry.resolution == "manual"
        add(buttons_row1, "install", "INSTALL",
            (lambda e=entry: self.on_custom_apk_for(e)) if is_manual else (lambda e=entry: self.on_install(e)),
            enabled=not installed and (can_download or is_manual), style="Accent.TButton")
        add(buttons_row1, "update", "UPDATE",
            (lambda e=entry: self.on_custom_apk_for(e)) if is_manual else (lambda e=entry: self.on_install(e, update=True)),
            enabled=bool(installed) and (can_download or is_manual))
        add(buttons_row1, "store", "OPEN STORE", lambda e=entry: self.on_open_store(e),
            enabled=not installed and entry.resolution == "appstore", style="TButton")
        add(buttons_row1, "open", "OPEN", lambda e=entry: self.on_open(e),
            enabled=bool(installed))
        add(buttons_row1, "configure", "CONFIGURE", lambda e=entry: self.on_configure(e),
            enabled=bool(installed))
        add(buttons_row2, "addons", "ADD-ONS", lambda e=entry: self.on_addons(e),
            enabled=entry.supports_addons)
        add(buttons_row2, "skins", "SKINS / THEMES", lambda e=entry: self.on_skins(e),
            enabled=entry.supports_skins or entry.supports_settings)
        add(buttons_row2, "uninstall", "UNINSTALL", lambda e=entry: self.on_uninstall(e),
            enabled=bool(installed))
        add(buttons_row2, "details", "VIEW DETAILS", lambda e=entry: self.on_details(e),
            enabled=True, style="TButton")
        if entry.key == "kodi":
            add(buttons_row2, "manage", "MANAGE KODI", lambda e=entry: self.on_manage_kodi(e),
                enabled=True, style="Accent.TButton")
        self.buttons[entry.key] = store
        return card

    # ------------------------------------------------------------------ actions
    def on_refresh(self) -> None:
        entries, source = streaming.load_catalog()
        self.entries, self.catalog_source = entries, source
        self._write_log(f"Manual refresh requested \u00b7 catalog from {source}.")
        self.begin_background_refresh(auto=False)

    def _target_path(self, filename: str) -> Path:
        safe = Path(filename).name or "package.apk"
        return paths.DOWNLOAD_DIR / safe

    def on_install(self, entry: streaming.AppEntry, update: bool = False) -> None:
        if self._busy_key:
            self._write_log("Another sideload operation is still running.")
            return
        adb = self.controller.adb
        if not adb.serial:
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube first.")
            return
        abis = streaming.device_abis(adb, self.controller.snapshot)
        api = streaming.device_api(adb, self.controller.snapshot)
        installed = self.state.get(entry.key, {}).get("version", "")
        self._busy_key = entry.key
        self._write_log(f"{'Updating' if update else 'Installing'} {entry.name}: "
                        "resolving the official package\u2026")

        def work():
            resolution = streaming.resolve_latest(entry, abis,
                                                  installed_version=installed)
            if not resolution.ok:
                return resolution, None, [], None
            target = self._target_path(resolution.filename)
            if not (target.exists() and target.stat().st_size > 100_000):
                ok, error = streaming.download(resolution.url, target)
                if not ok:
                    return streaming.Resolution(reason=error), None, [], None
            valid, problems, info = streaming.validate_download(
                target, entry.package, api, abis, entry.package_aliases)
            return resolution, target, problems, (valid, info)

        def done(payload) -> None:
            self._busy_key = ""
            resolution, target, problems, validation = payload
            if target is None:
                self._write_log(f"{entry.name}: {resolution.reason}")
                show_info(self, self.theme, f"{entry.name}: no download offered",
                          resolution.reason,
                          detail=(f"Official source: {entry.source_url}\n"
                                  f"Checked: {entry.checked}"))
                return
            valid, info = validation
            lines = [
                f"Application:  {entry.name} ({entry.package})",
                f"Package:      {target.name}",
                f"Version:      {info.version_name or 'unknown'}",
                f"Architecture: {', '.join(info.abis) or 'no native libraries'}",
                f"Minimum API:  {info.min_sdk or 'unknown'} (device API {api})",
                f"Size:         {info.size_bytes:,} bytes",
                f"Source:       {resolution.kind} \u2014 {entry.source_url}",
                "",
                "VALIDATION",
            ]
            if valid:
                lines.append("  \u2022 Package id, architecture and signature look correct.")
            else:
                lines.extend(f"  \u2022 {problem}" for problem in problems)
            lines.extend(["", "The install uses `adb install -r`, so existing data "
                              "and sign-in are kept."])
            if not valid:
                show_info(self, self.theme, "Package rejected",
                          "This file failed validation and will not be installed.",
                          detail="\n".join(lines))
                self._write_log(f"{entry.name}: package rejected "
                                f"({'; '.join(problems)}).")
                return
            if not ask_confirm(self, self.theme, f"Install {entry.name}",
                               f"{entry.name} {info.version_name} will be installed on "
                               "the Fire TV Cube.", lines,
                               confirm_text="Install now", danger=False,
                               extra_check="I approve installing this package"):
                self._write_log(f"{entry.name}: installation declined.")
                return

            def install_work():
                return install_apk(adb, target, reinstall=True)

            def install_done(result) -> None:
                package, version = streaming.read_version(adb, entry)
                expected = info.version_name
                if result.verified and version and (not expected or version == expected):
                    self._write_log(
                        f"{entry.name}: installed and verified (version {version}).")
                    self.state.setdefault(entry.key, {})["failed"] = False
                    self.state[entry.key].update({"installed": version,
                                                  "version": version,
                                                  "package": package})
                    show_info(self, self.theme, f"{entry.name} installed",
                              f"The device reports version {version}.",
                              detail=result.command)
                else:
                    self.state.setdefault(entry.key, {})["failed"] = True
                    self._write_log(f"{entry.name}: install NOT verified "
                                    f"(device reports '{version or 'not installed'}').")
                    show_error(self, self.theme, f"{entry.name} was not verified",
                               result.detail, result.output)
                self.refresh_states()

            self._write_log(f"{entry.name}: approved \u2014 pushing the package\u2026")
            async_call(self, install_work, on_success=install_done,
                       on_error=self._on_error, dispatcher=self.app.dispatcher)

        async_call(self, work, on_success=done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    # ------------------------------------------------------ per-app capabilities
    def on_open_store(self, entry: streaming.AppEntry) -> None:
        adb = self.controller.adb
        if not adb.serial:
            show_info(self, self.theme, "Not connected", "Connect first.")
            return

        def done(payload) -> None:
            ok, message = payload
            self._write_log(f"{entry.name}: {message}")
            if not ok:
                show_error(self, self.theme, "Store listing", message,
                           f"Deep link: {streaming.store_link(entry.package)}")
                return
            show_info(self, self.theme, "Appstore opened on the television",
                      f"Use the Fire TV remote to finish installing {entry.name} from the "
                      "Appstore, then press REFRESH CATALOG here.",
                      detail=f"Deep link: {streaming.store_link(entry.package)}")

        async_call(self, lambda: streaming.open_store(adb, entry.package),
                   on_success=done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    def on_open(self, entry: streaming.AppEntry) -> None:
        adb = self.controller.adb
        if not adb.serial:
            show_info(self, self.theme, "Not connected", "Connect first.")
            return

        def done(payload) -> None:
            ok, message = payload
            self._write_log(f"{entry.name}: {message}")
            if not ok:
                show_error(self, self.theme, "Launch failed", message)

        async_call(self, lambda: streaming.launch(adb, entry.package),
                   on_success=done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    def on_configure(self, entry: streaming.AppEntry) -> None:
        if entry.key == "kodi":
            self.on_manage_kodi(entry)
            return
        steps = [f"1. Open {entry.name} on the Fire TV Cube."]
        if entry.account == "required":
            steps.append("2. Sign in on the television with the account you already "
                         "use for this service.")
        elif entry.account == "optional":
            steps.append("2. Optional: sign in if you want your watchlist synced.")
        else:
            steps.append("2. No account is required.")
        steps.append("3. Review the app's own settings for playback and subtitles.")
        steps.append("4. The remote-control layout is the app's own; nothing is "
                     "applied from Windows.")
        if entry.notes:
            steps.append("")
            steps.extend(f"Note: {note}" for note in entry.notes)
        steps.append("")
        steps.append("The manager never asks for your password: sign-in happens on the "
                     "device, inside the app.")
        show_info(self, self.theme, f"Configure {entry.name}",
                  "Guided setup for this application:",
                  detail="\n".join(steps), height=520)

    def on_addons(self, entry: streaming.AppEntry) -> None:
        capability = streaming.addon_capability(entry)
        if not capability.supported:
            show_info(self, self.theme, f"{entry.name}: add-ons", capability.message)
            return
        detail = "\n".join(f"\u2022 {item}" for item in capability.actions)
        detail += ("\n\nOnly official sources are used. No third-party repository, "
                   "catalogue or scraper is bundled or recommended here.")
        show_info(self, self.theme, f"{entry.name}: add-ons",
                  capability.message, detail=detail, height=460)

    def on_skins(self, entry: streaming.AppEntry) -> None:
        capability = streaming.skin_capability(entry)
        detail = "\n".join(f"\u2022 {item}" for item in capability.actions) \
            if capability.actions else ""
        if entry.supports_skins:
            detail += ("\n\nSkin installation and activation is a guided workflow: the "
                       "manager stages the official skin, Kodi installs it, and the "
                       "manager verifies the active skin from guisettings.xml. Ask Talk "
                       "to Manager for \u201cset up the best Kodi dashboard\u201d.")
        else:
            detail += ("\n\nNo protected application files are modified to force "
                       "customisation.")
        show_info(self, self.theme, f"{entry.name}: skins / themes",
                  capability.message, detail=detail, height=460)

    def on_uninstall(self, entry: streaming.AppEntry) -> None:
        adb = self.controller.adb
        if not adb.serial:
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        package = str(self.state.get(entry.key, {}).get("package") or entry.package)
        confirmed = ask_confirm(
            self, self.theme, f"Uninstall {entry.name}",
            f"{entry.name} will be removed for the current user. The package and its "
            "data stay on the device, so it can be restored with `pm install-existing`.",
            [f"Package: {package}",
             f"Installed version: {self.state.get(entry.key, {}).get('version', '?')}",
             "",
             "This is reversible. Nothing else on the device is touched."],
            confirm_text="Uninstall", danger=True,
            extra_check="I want to remove this application for the user")
        if not confirmed:
            self._write_log(f"{entry.name}: uninstall declined.")
            return

        def work():
            return adb.shell(f"pm uninstall --user 0 {package}", timeout=120)

        def done(result) -> None:
            still = streaming.installed_version(adb, package)
            if still:
                self._write_log(f"{entry.name}: still installed (version {still}).")
                show_error(self, self.theme, "Uninstall not confirmed",
                           f"The device still lists {entry.package}.",
                           result.summary(300))
            else:
                self._write_log(f"{entry.name}: removed for user 0 "
                                "(restorable with `pm install-existing`).")
                self.state.setdefault(entry.key, {}).update(
                    {"installed": "", "version": ""})
            self.refresh_states()

        async_call(self, work, on_success=done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    # ------------------------------------------------------------------- details
    def on_details(self, entry: streaming.AppEntry) -> None:
        info = self.state.get(entry.key, {})
        colour, sentence = streaming.status_for(entry, info.get("installed") or None)
        resolution: Optional[streaming.Resolution] = info.get("resolution")
        lines = [
            entry.description, "",
            f"Status:        {sentence}",
            f"Package:       {entry.package}",
            f"Installed:     {info.get('installed') or 'no'}",
            f"Content:       {entry.content_text}",
            f"Vendor:        {entry.vendor or 'unknown'}",
            f"Source:        {entry.source_label}",
            f"Source URL:    {entry.source_url}",
            f"Checked:       {entry.checked}",
            f"Latest known:  {info.get('latest') or 'not resolved yet'}"
            + ("  (cached)" if info.get("stale") else ""),
            f"Capabilities:  {', '.join(streaming.capability_list(entry)) or 'none'}",
            f"Components:    {len(streaming.components_for(entry))} listed",
            f"Add-ons:       {entry.addon_support_text}",
            f"Skins/themes:  {entry.skin_support_text}",
            f"Account:       {entry.account}",
            "",
            "NOTES",
        ]
        lines.extend(f"\u2022 {note}" for note in entry.notes)
        if resolution is not None:
            lines.extend(["", "LATEST RESOLUTION", f"\u2022 {resolution.summary}"])
        show_info(self, self.theme, f"{entry.name} \u2014 details",
                  entry.tagline, detail="\n".join(lines), height=560)

    # ------------------------------------------------------------- kodi manager
    def on_manage_kodi(self, entry: streaming.AppEntry) -> None:
        """Open the real Kodi maintenance window (skins, add-ons, dashboard)."""
        if not self.controller.adb.serial:
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        from .kodi_manager import KodiManagerDialog

        self._write_log("Kodi manager opened.")
        KodiManagerDialog(self, self.app, entry)

    # ------------------------------------------------------------- custom package
    def on_custom_apk_for(self, entry: streaming.AppEntry) -> None:
        self.on_custom_apk(expected_entry=entry)

    def on_custom_apk(self, expected_entry: Optional[streaming.AppEntry] = None) -> None:
        adb = self.controller.adb
        if not adb.serial:
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        title = (
            f"Select APK for {expected_entry.name} ({expected_entry.package})"
            if expected_entry is not None
            else "Select an APK to inspect"
        )
        chosen = filedialog.askopenfilename(
            parent=self, title=title,
            filetypes=[("Android package", "*.apk"), ("All files", "*.*")])
        if not chosen:
            return
        path = Path(chosen)
        snap = self.controller.snapshot
        self._write_log(f"Inspecting custom APK: {path.name}\u2026")

        def inspect_work():
            abis = streaming.device_abis(adb, snap)
            api = streaming.device_api(adb, snap)
            info = inspect_apk(path)
            permissions = streaming.declared_permissions(path)
            problems = list(info.compatibility_issues(api, abis))
            if expected_entry is not None:
                accepted = {expected_entry.package, *expected_entry.package_aliases} - {""}
                if info.package and accepted and info.package not in accepted:
                    problems.insert(
                        0,
                        f"Selected APK is '{info.package}', expected '{expected_entry.package}'."
                    )
            return api, info, permissions, problems

        def inspect_done(payload) -> None:
            api, info, permissions, problems = payload
            if expected_entry is not None:
                accepted = {expected_entry.package, *expected_entry.package_aliases} - {""}
                if info.package and accepted and info.package not in accepted:
                    show_error(
                        self, self.theme, "Wrong application APK",
                        f"Selected APK is '{info.package}', not '{expected_entry.name}' ({expected_entry.package}).",
                    )
                    self._write_log(
                        f"{expected_entry.name}: rejected {path.name} (package {info.package})."
                    )
                    return
            lines = [
                f"File:          {path}",
                f"Package:       {info.package or 'not readable'}",
                f"Version:       {info.version_name or 'unknown'} ({info.version_code})",
                f"Minimum API:   {info.min_sdk or 'unknown'} (device API {api})",
                f"Architectures: {', '.join(info.abis) or 'no native libraries'}",
                f"Size:          {info.size_bytes:,} bytes",
                f"SHA-256:       {info.sha256[:32]}\u2026",
                "",
                "DECLARED PERMISSIONS",
            ]
            lines.extend(f"\u2022 {name}" for name in permissions) if permissions else \
                lines.append("\u2022 none could be read from the manifest")
            lines.extend(["", "COMPATIBILITY"])
            if problems:
                lines.extend(f"\u2022 {problem}" for problem in problems)
            else:
                lines.append("\u2022 No compatibility problem was found for this device.")
            lines.extend(["", "Nothing is installed until you approve it below."])
            self._write_log(f"Custom APK inspected: {path.name}")

            if not ask_confirm(self, self.theme, "Install a custom APK",
                               f"{path.name} will be installed on the Fire TV Cube after "
                               "this approval.", lines,
                               confirm_text="Install package", danger=True,
                               extra_check="I trust this file and want to install it"):
                self._write_log("Custom APK: installation declined.")
                return

            def work():
                return install_apk(adb, path, reinstall=True)

            def done(result) -> None:
                version = streaming.installed_version(adb, result.package or info.package)
                if result.verified and version:
                    self._write_log(f"Custom APK installed: {result.package} {version}.")
                    show_info(self, self.theme, "Custom package installed",
                              f"{result.package} is installed (version {version}).")
                else:
                    self._write_log("Custom APK: install NOT verified.")
                    show_error(self, self.theme, "Custom package not verified",
                               result.detail, result.output)
                self.refresh_states()

            self._write_log("Custom APK: approved \u2014 pushing the package\u2026")
            async_call(self, work, on_success=done, on_error=self._on_error,
                       dispatcher=self.app.dispatcher)

        async_call(self, inspect_work, on_success=inspect_done, on_error=self._on_error,
                   dispatcher=self.app.dispatcher)

    # ------------------------------------------------------------- assistant hook
    # ------------------------------------------------------- component dropdown
    def _fill_components_panel(self, panel: tk.Frame, entry: streaming.AppEntry) -> None:
        """Rows grouped by category, using only what this application supports."""
        theme = self.theme
        inner = tk.Frame(panel, bg=COLORS["surface_alt"])
        inner.pack(fill="x", padx=theme.px(8), pady=theme.px(6))
        groups = streaming.components_by_category(entry)
        if not groups:
            tk.Label(inner, text="No add-ons, skins or configuration are exposed by "
                                 "this application.",
                     bg=COLORS["surface_alt"], fg=COLORS["text_muted"],
                     font=theme.small, anchor="w", justify="left",
                     wraplength=theme.px(420)).pack(anchor="w")
            return
        for category, rows in groups:
            tk.Label(inner, text=category.upper(), bg=COLORS["surface_alt"],
                     fg=COLORS["accent"], font=theme.font(8, "bold"),
                     anchor="w").pack(anchor="w", pady=(theme.px(4), 0))
            for row in rows:
                self._component_row(inner, entry, row)

    def _component_row(self, parent: tk.Frame, entry: streaming.AppEntry,
                       row: Dict[str, object]) -> None:
        theme = self.theme
        line = tk.Frame(parent, bg=COLORS["surface_alt"])
        line.pack(fill="x", pady=(0, theme.px(2)))
        head = tk.Frame(line, bg=COLORS["surface_alt"])
        head.pack(fill="x")
        tk.Label(head, text=str(row.get("name", "component")), bg=COLORS["surface_alt"],
                 fg=COLORS["text"], font=theme.font(9, "bold"), anchor="w").pack(side="left")
        status = str(row.get("status", ""))
        colour = {"included": COLORS["green"], "installed": COLORS["green"],
                  "available": COLORS["accent"], "settings": COLORS["yellow"],
                  "manual": COLORS["text_muted"]}.get(status, COLORS["text_muted"])
        tk.Label(head, text=status or "unknown", bg=COLORS["surface_alt"], fg=colour,
                 font=theme.font(8, "bold")).pack(side="right")
        detail = (f"{row.get('version', '')} \u00b7 {row.get('source', '')} \u00b7 "
                  f"verified {row.get('verified', 'unknown')}")
        tk.Label(line, text=detail, bg=COLORS["surface_alt"], fg=COLORS["text_muted"],
                 font=theme.small, anchor="w").pack(fill="x")
        tk.Label(line, text=str(row.get("description", "")), bg=COLORS["surface_alt"],
                 fg=COLORS["text_dim"], font=theme.small, anchor="w", justify="left",
                 wraplength=theme.px(420)).pack(fill="x")
        dependencies = row.get("dependencies") or []
        if dependencies:
            tk.Label(line, text="needs " + ", ".join(str(item) for item in dependencies),
                     bg=COLORS["surface_alt"], fg=COLORS["text_muted"],
                     font=theme.small, anchor="w").pack(fill="x")
        action = str(row.get("action", "none"))
        if action == "none":
            return
        controls = tk.Frame(line, bg=COLORS["surface_alt"])
        controls.pack(fill="x", pady=(theme.px(2), 0))
        if action == "settings":
            ttk.Button(controls, text="CONFIGURE", style="Ghost.TButton",
                       command=lambda e=entry, r=row: self.on_component(
                           e, r, "configure")).pack(side="left")
        elif action == "manual":
            ttk.Button(controls, text="VIEW DETAILS", style="Ghost.TButton",
                       command=lambda e=entry, r=row: self.on_component(
                           e, r, "details")).pack(side="left")
        elif action == "install":
            ttk.Button(controls, text="INSTALL", style="Ghost.TButton",
                       command=lambda e=entry: self.on_install(e)).pack(side="left")
        ttk.Button(controls, text="WHAT THIS DOES", style="Ghost.TButton",
                   command=lambda e=entry, r=row: self.on_component(
                       e, r, "explain")).pack(side="left", padx=(theme.px(4), 0))

    def toggle_panel(self, entry: streaming.AppEntry) -> None:
        panel = self._panels.get(entry.key)
        if panel is None or not panel.winfo_exists():
            return
        open_now = not self._expanded.get(entry.key, False)
        self._expanded[entry.key] = open_now
        button = self.buttons.get(entry.key, {}).get("toggle")
        if open_now:
            panel.pack(fill="x", pady=(self.theme.px(4), 0))
            if button is not None:
                button.configure(text="ADD-ONS / SKINS / CONFIGURATION \u25b4")
        else:
            panel.pack_forget()
            if button is not None:
                button.configure(text="ADD-ONS / SKINS / CONFIGURATION \u25be")

    def on_component(self, entry: streaming.AppEntry, row: Dict[str, object],
                     action: str) -> None:
        name = str(row.get("name", "component"))
        lines = [
            f"Application:   {entry.name}",
            f"Component:     {name}",
            f"Category:      {row.get('category', '')}",
            f"Version:       {row.get('version', 'unknown')}",
            f"Compatibility: {row.get('compatible', 'unknown')}",
            f"Status:        {row.get('status', 'unknown')}",
            f"Source:        {row.get('source', 'unknown')}",
            f"Verified:      {row.get('verified', 'unknown')}",
            "",
            str(row.get("description", "")),
        ]
        dependencies = row.get("dependencies") or []
        if dependencies:
            lines.extend(["", "DEPENDENCIES", *[f"\u2022 {item}" for item in dependencies]])
        if action == "configure":
            lines.extend([
                "",
                "HOW TO CONFIGURE",
                f"1. Open {entry.name} on the Fire TV Cube.",
                f"2. Go to the settings area that contains {name}.",
                "3. Apply the change there; the manager does not write into the "
                "application's private settings.",
                "",
                "The manager reports only what it can read back from the device.",
            ])
        elif action == "details":
            lines.extend([
                "",
                "This part is added on the television (or on your account), not by "
                "this manager. Nothing is installed that could not be verified.",
            ])
        else:
            lines.extend([
                "",
                "WHAT THIS DOES",
                "The manager installs and removes the application package and reads "
                "what the device reports. Component steps happen inside the "
                "application or on your account unless a row says otherwise.",
            ])
        show_info(self, self.theme, f"{entry.name}: {name}",
                  f"{row.get('category', 'component')} \u00b7 {row.get('status', '')}",
                  detail="\n".join(lines), height=520)

    # ------------------------------------------------------------- guided setup
    def current_plan(self, entry: streaming.AppEntry) -> streaming.SetupPlan:
        info = self.state.get(entry.key, {})
        installed = str(info.get("installed", "") or "")
        latest = str(info.get("latest", "") or "")
        extras: List[Dict[str, object]] = []
        if entry.key == "kodi":
            extras = self._kodi_extras(entry)
        return streaming.plan_setup(entry, installed, latest,
                                    components=streaming.components_for(entry),
                                    kodi_extras=extras)

    def _kodi_extras(self, entry: streaming.AppEntry) -> List[Dict[str, object]]:
        """Kodi-specific rows from the existing engine, when it can be read."""
        rows: List[Dict[str, object]] = []
        checker = getattr(streaming, "kodi_skin_rows", None)
        if callable(checker):  # pragma: no cover - depends on the engine surface
            try:
                rows.extend(checker(entry))
            except Exception:  # noqa: BLE001 - the panel must never break the page
                rows = []
        return rows

    def on_setup(self, entry: streaming.AppEntry) -> None:
        plan = self.current_plan(entry)
        lines = [plan.summary(), ""]
        for step in plan.steps:
            marker = {"install": "INSTALL", "settings": "ON DEVICE",
                      "manual": "ON DEVICE", "verify": "CHECK"}.get(step.kind, "INFO")
            lines.append(f"[{marker}] {step.title}")
            lines.append(f"    {step.detail}")
        if plan.warnings:
            lines.extend(["", "KEEP IN MIND", *[f"\u2022 {item}" for item in plan.warnings]])
        installs = plan.installs()
        lines.extend([
            "",
            "Nothing has been changed yet. The manager will only install or update the "
            "application package; component steps are guided on the television.",
        ])
        self._write_log(f"{entry.name}: setup plan prepared "
                        f"({len(installs)} install step(s), "
                        f"{len(plan.blockers())} blocker(s)).")

        if not installs:
            show_info(self, self.theme, f"Set up {entry.name}",
                      "This application needs no package change.",
                      detail="\n".join(lines), height=560)
            return
        if not ask_confirm(self, self.theme, f"Set up {entry.name}",
                           "Install or update the application package now?", lines,
                           confirm_text="Proceed", danger=False,
                           extra_check="I approve the package install shown above"):
            self._write_log(f"{entry.name}: setup declined.")
            return
        self.on_install(entry,
                        update=bool(self.state.get(entry.key, {}).get("installed")))

    def find(self, key_or_name: str) -> Optional[streaming.AppEntry]:
        needle = (key_or_name or "").strip().lower()
        for entry in self.entries:
            if needle in (entry.key.lower(), entry.name.lower(), entry.package.lower()):
                return entry
        for entry in self.entries:
            if needle and (needle in entry.name.lower() or needle in entry.key.lower()):
                return entry
        return None

# --END--
