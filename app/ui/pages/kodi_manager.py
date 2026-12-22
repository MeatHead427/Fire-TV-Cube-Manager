"""Kodi manager dialog: skins, add-ons and dashboard, driven by the real engine.

Everything here calls :mod:`app.kodi`; nothing is faked.  A skin counts as
installed only when its files are on the device and Kodi registers it, and as
active only when Kodi's own log says it loaded that skin.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Callable, Dict, List, Optional

from ... import kodi, paths
from ..theme import COLORS
from ..widgets import (Dialog, ScrollFrame, ask_confirm, ask_string, async_call,
                       show_error, show_info)

KIND_LABELS = {
    "video": "video add-on", "torrent": "torrent engine", "live-tv": "live TV",
    "subtitles": "subtitles", "metadata": "metadata", "skin": "skin",
    "repository": "repository", "service": "service", "script": "script",
    "module": "module", "artwork": "artwork", "resource": "resource",
    "audio": "music add-on", "other": "other",
}


class KodiManagerDialog(Dialog):
    """One window for the whole Kodi maintenance workflow."""

    def __init__(self, parent, app, entry=None):
        super().__init__(parent, app.theme, "Kodi manager", width=980, height=680,
                         resizable=True)
        self.app = app
        self.entry = entry
        self.adb = app.controller.adb
        self.install: Optional[kodi.KodiInstall] = None
        self.skins: List[Dict[str, Any]] = []
        self.addons: List[Dict[str, Any]] = []
        self.active_skin = ""
        self.last_backup: Optional[Path] = None
        self.queued_skins: List[str] = []
        self._busy = False

        top = tk.Frame(self.body, bg=COLORS["bg"])
        top.pack(fill="x")
        self.status = tk.Label(top, text="Reading Kodi\u2026", bg=COLORS["bg"],
                               fg=COLORS["text"], font=self.theme.font(11, "bold"),
                               anchor="w", justify="left",
                               wraplength=self.theme.px(840))
        self.status.pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="REFRESH", command=self.refresh).pack(side="right")
        self.enable_fos8_btn = ttk.Button(
            top, text="ENABLE FIRE OS 8 KODI ACCESS", style="Accent.TButton",
            command=self.on_enable_fos8_storage,
        )

        self.notebook = ttk.Notebook(self.body)
        self.notebook.pack(fill="both", expand=True, pady=(self.theme.px(8), 0))
        self._build_skins_tab()
        self._build_addons_tab()
        self._build_dashboard_tab()

        self.log_label = tk.Label(self.body, text="", bg=COLORS["bg"],
                                  fg=COLORS["text_muted"], font=self.theme.small,
                                  anchor="w", justify="left",
                                  wraplength=self.theme.px(900))
        self.log_label.pack(fill="x", pady=(self.theme.px(6), 0))

        self.add_button("CLOSE", self._on_cancel)
        self.restore_button = ttk.Button(self.footer,
                                         text="RESTORE PREVIOUS SETTINGS",
                                         command=self.on_restore)
        self.restore_button.pack(side="left")
        self.restore_button.configure(state="disabled")
        self.refresh()

    # ------------------------------------------------------------------ tabs
    def _build_skins_tab(self) -> None:
        frame = tk.Frame(self.notebook, bg=COLORS["bg"])
        self.notebook.add(frame, text="  SKINS  ")
        qbar = tk.Frame(frame, bg=COLORS["surface_alt"])
        qbar.pack(fill="x", pady=(0, self.theme.px(6)))
        self.queue_label = tk.Label(
            qbar,
            text="Queue: 0 skin(s) \u2014 click '+ ADD TO UPDATE' on any working skin below",
            bg=COLORS["surface_alt"], fg=COLORS["text_dim"], font=self.theme.small,
            anchor="w", padx=self.theme.px(8), pady=self.theme.px(6),
        )
        self.queue_label.pack(side="left", fill="x", expand=True)
        ttk.Button(qbar, text="CLEAR QUEUE", style="Ghost.TButton",
                   command=self.clear_skin_queue).pack(
            side="right", padx=(self.theme.px(6), self.theme.px(8)), pady=self.theme.px(4))
        self.push_queue_btn = ttk.Button(
            qbar, text="PUSH QUEUED SKINS TO TV (0)", style="Success.TButton",
            command=self.push_queued_skins,
        )
        self.push_queue_btn.pack(side="right", pady=self.theme.px(4))
        self.skin_scroller = ScrollFrame(frame, bg=COLORS["bg"])
        self.skin_scroller.pack(fill="both", expand=True)
        self.skin_list = self.skin_scroller.body

    def _build_addons_tab(self) -> None:
        frame = tk.Frame(self.notebook, bg=COLORS["bg"])
        self.notebook.add(frame, text="  ADD-ONS  ")
        bar = tk.Frame(frame, bg=COLORS["bg"])
        bar.pack(fill="x")
        tk.Label(bar, text="Search", bg=COLORS["bg"], fg=COLORS["text_muted"],
                 font=self.theme.small).pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Entry(bar, textvariable=self.search_var, width=24).pack(side="left",
                                                                    padx=(6, 10))
        tk.Label(bar, text="Category", bg=COLORS["bg"], fg=COLORS["text_muted"],
                 font=self.theme.small).pack(side="left")
        self.kind_var = tk.StringVar(value="all")
        ttk.Combobox(bar, textvariable=self.kind_var, state="readonly", width=15,
                     values=["all"] + [KIND_LABELS[k] for k in kodi.ADDON_KINDS]
                     ).pack(side="left", padx=(6, 10))
        ttk.Button(bar, text="FILTER", command=self.render_addons).pack(side="left")
        ttk.Button(bar, text="INSTALL OFFICIAL ADD-ON", style="Accent.TButton",
                   command=self.on_install_addon).pack(side="right")
        self.addon_scroller = ScrollFrame(frame, bg=COLORS["bg"])
        self.addon_scroller.pack(fill="both", expand=True, pady=(self.theme.px(6), 0))
        self.addon_list = self.addon_scroller.body

    def _build_dashboard_tab(self) -> None:
        frame = tk.Frame(self.notebook, bg=COLORS["bg"])
        self.notebook.add(frame, text="  DASHBOARD  ")
        ttk.Button(frame, text="INSPECT DASHBOARD SOURCES",
                   command=self.on_dashboard).pack(anchor="w")
        self.dashboard_text = tk.Text(frame, wrap="word", height=15,
                                      bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
                                      relief="flat", font=self.theme.mono)
        self.dashboard_text.pack(fill="both", expand=True, pady=(self.theme.px(6), 0))
        self.dashboard_text.insert("end", "Press INSPECT DASHBOARD SOURCES to read the "
                                          "enabled content add-ons and the menus they "
                                          "can feed.\n")
        self.dashboard_text.configure(state="disabled")

    # ---------------------------------------------------------------- helpers
    def _fetch(self) -> Callable[[str], str]:
        assistant = getattr(self.app, "assistant", None)
        return getattr(assistant, "fetch", kodi.http_text)

    def _say(self, text: str) -> None:
        if self.winfo_exists():
            self.log_label.configure(text=text)

    def _fail(self, exc: Exception) -> None:
        self._busy = False
        self._say(f"Error: {exc}")
        if self.winfo_exists():
            show_error(self, self.theme, "Kodi manager", str(exc))

    def _run(self, work, done) -> None:
        if self._busy:
            self._say("Another Kodi operation is still running.")
            return
        self._busy = True
        async_call(self, work, on_success=done, on_error=self._fail,
                   dispatcher=self.app.dispatcher)

    # ------------------------------------------------------------------ state
    def refresh(self) -> None:
        workdir = Path(paths.BACKUP_DIR)

        def work():
            install = kodi.detect(self.adb)
            if not install.installed:
                return install, [], "", []
            branch = kodi.branch_for(install.version_name)
            try:
                index = self._fetch()(kodi.ADDONS_INDEX.format(branch=branch))
                available = kodi.parse_skin_index(index)
            except Exception:  # noqa: BLE001 - offline is not a crash
                available = list(kodi.SKIN_PREFERENCE)
            installed = kodi.installed_skins(self.adb)
            active, _error = kodi.read_active_skin(self.adb)
            ordered = [name for name in kodi.SKIN_PREFERENCE if name in available] \
                or list(kodi.SKIN_PREFERENCE)
            skins: List[Dict[str, Any]] = []
            for addon_id in ordered:
                is_inst = addon_id in installed
                if is_inst:
                    manifest = kodi.read_addon_manifest(self.adb, addon_id)
                    compatible, reason = kodi.gui_compatible(
                        manifest.requires_gui, install.version_name
                    )
                    ver = manifest.version
                else:
                    compatible = True
                    ver = f"Official Kodi {branch.title()} repo"
                    reason = f"Ready to install for Kodi {install.version_name}"
                skins.append({"addon": addon_id,
                              "title": kodi.SKIN_TITLES.get(addon_id, addon_id),
                              "description": kodi.SKIN_DESCRIPTIONS.get(addon_id, ""),
                              "version": ver,
                              "installed": is_inst,
                              "active": addon_id == active,
                              "compatible": compatible, "reason": reason,
                              "source": "official Kodi repository"})
            db = kodi.pull_addons_db(self.adb, workdir)
            enabled = kodi.read_enabled_map(db) if db else {}
            versions = kodi.read_versions_map(db) if db else {}
            kp = kodi.resolve_kodi_paths(self.adb)
            listing = self.adb.shell(f"ls {kp.addons} 2>/dev/null",
                                     timeout=45).stdout
            rows: List[Dict[str, Any]] = []
            for addon_id in sorted({line.strip() for line in listing.splitlines()
                                    if line.strip() and line.strip() in enabled}):
                manifest = kodi.read_addon_manifest(self.adb, addon_id)
                rows.append({"addon": addon_id, "kind": manifest.kind,
                             "version": manifest.version or versions.get(addon_id, ""),
                             "enabled": enabled.get(addon_id),
                             "dependencies": manifest.requires(),
                             "name": manifest.name})
                if len(rows) >= 200:
                    break
            return install, skins, active, rows

        def done(payload) -> None:
            self._busy = False
            install, skins, active, rows = payload
            self.install, self.skins, self.active_skin = install, skins, active
            self.addons = rows
            if not self.winfo_exists():
                return
            self.status.configure(
                text=install.summary + (f"  Active skin: {active}." if active else "")
                + f"  {len(rows)} add-ons installed.")
            if getattr(install, "scoped_storage_blocked", False):
                self.enable_fos8_btn.pack(side="right", padx=(0, self.theme.px(8)))
            else:
                self.enable_fos8_btn.pack_forget()
            self.render_skins()
            self.render_addons()

        self._run(work, done)

    def on_enable_fos8_storage(self) -> None:
        if not ask_confirm(
            self, self.theme, "Enable Fire OS 8 Kodi Access",
            "Configure Kodi to store writable data at /storage/emulated/0/KodiData?",
            [
                "Fire OS 8 (Android 11) blocks ADB from reading or writing inside",
                "/sdcard/Android/data/org.xbmc.kodi/files/.kodi/.",
                "",
                "This applies Kodi's official reversible redirect:",
                "  1. Grants MANAGE_EXTERNAL_STORAGE to org.xbmc.kodi.",
                "  2. Writes xbmc.data=/storage/emulated/0/KodiData to /sdcard/xbmc_env.properties.",
                "  3. Starts Kodi briefly so it creates .kodi/userdata/ and addons/.",
                "",
                "Original data in /sdcard/Android/data/org.xbmc.kodi is NOT deleted.",
                "Deleting /sdcard/xbmc_env.properties reverts immediately.",
            ],
            confirm_text="Enable Kodi Access", danger=False,
        ):
            return
        self._say("Configuring Fire OS 8 Kodi storage redirect\u2026")

        def work():
            return kodi.setup_scoped_storage_redirect(self.adb)

        def done(payload) -> None:
            self._busy = False
            ok, msg = payload
            self._say(msg)
            if ok:
                show_info(self, self.theme, "Fire OS 8 Kodi Access Enabled", msg)
                self.refresh()
            else:
                show_error(self, self.theme, "Could not enable Kodi access", msg)

        self._run(work, done)

    def render_skins(self) -> None:
        for child in self.skin_list.winfo_children():
            child.destroy()
        for skin in self.skins:
            row = tk.Frame(self.skin_list, bg=COLORS["surface"])
            row.pack(fill="x", pady=(0, self.theme.px(4)))
            head = tk.Frame(row, bg=COLORS["surface"])
            head.pack(fill="x", padx=self.theme.px(8), pady=(self.theme.px(6), 0))
            tk.Label(head, text=skin["title"], bg=COLORS["surface"], fg=COLORS["text"],
                     font=self.theme.font(10, "bold")).pack(side="left")
            state = ("ACTIVE" if skin["active"] else
                     "installed" if skin["installed"] else "not installed")
            colour = COLORS["green"] if skin["active"] else (
                COLORS["yellow"] if skin["installed"] else COLORS["text_muted"])
            tk.Label(head, text=state, bg=COLORS["surface"], fg=colour,
                     font=self.theme.font(9, "bold")).pack(side="right")
            desc = skin.get("description") or kodi.SKIN_DESCRIPTIONS.get(skin["addon"], "")
            detail_line = f"{skin['version'] or 'unknown version'} \u00b7 {skin['source']} \u00b7 {skin['reason']}"
            if desc:
                detail_line = f"{desc}\n{detail_line}"
            tk.Label(row, text=detail_line,
                     bg=COLORS["surface"], fg=COLORS["text_dim"],
                     font=self.theme.small, anchor="w", justify="left",
                     wraplength=self.theme.px(880)).pack(fill="x",
                                                         padx=self.theme.px(8))
            controls = tk.Frame(row, bg=COLORS["surface"])
            controls.pack(fill="x", padx=self.theme.px(8),
                          pady=(self.theme.px(4), self.theme.px(6)))
            in_queue = skin["addon"] in self.queued_skins
            ttk.Button(
                controls,
                text="\u2713 QUEUED" if in_queue else "+ ADD TO UPDATE",
                style="Success.TButton" if in_queue else "Accent.TButton",
                command=lambda s=skin: self.toggle_skin_queue(s["addon"]),
            ).pack(side="left", padx=(0, self.theme.px(6)))
            install_button = ttk.Button(controls, text="INSTALL SKIN",
                                        style="Ghost.TButton",
                                        command=lambda s=skin: self.on_install_skin(s))
            install_button.pack(side="left")
            install_button.configure(
                state="normal" if skin["compatible"] and not skin["installed"]
                else "disabled")
            activate = ttk.Button(controls, text="ACTIVATE SKIN",
                                  command=lambda s=skin: self.on_activate(s))
            activate.pack(side="left", padx=(self.theme.px(6), 0))
            activate.configure(
                state="normal" if skin["installed"] and not skin["active"]
                else "disabled")
            deps = ttk.Button(controls, text="INSTALL DEPENDENCIES",
                              style="Ghost.TButton",
                              command=lambda s=skin: self.on_dependencies(s))
            deps.pack(side="left", padx=(self.theme.px(6), 0))
            deps.configure(state="normal" if skin["installed"] else "disabled")
            ttk.Button(controls, text="VIEW DETAILS", style="Ghost.TButton",
                       command=lambda s=skin: show_info(
                           self, self.theme, s["title"],
                           f"{s['version'] or 'unknown'} \u00b7 {s['source']}",
                           detail=(f"{s['reason']}\n\nInstalled: {s['installed']}\n"
                                   f"Active: {s['active']}\n\nActivation is verified "
                                   "from Kodi's own log."))).pack(
                side="left", padx=(self.theme.px(6), 0))
        self._update_queue_label()

    def _update_queue_label(self) -> None:
        if not hasattr(self, "queue_label"):
            return
        n = len(self.queued_skins)
        self.push_queue_btn.configure(text=f"PUSH QUEUED SKINS TO TV ({n})")
        if n == 0:
            self.queue_label.configure(
                text="Queue: 0 skin(s) \u2014 click '+ ADD TO UPDATE' on any working skin below",
                fg=COLORS["text_dim"],
            )
        else:
            names = ", ".join(kodi.SKIN_TITLES.get(sid, sid) for sid in self.queued_skins)
            self.queue_label.configure(
                text=f"Queue ({n}): {names}",
                fg=COLORS["green"],
            )

    def toggle_skin_queue(self, addon_id: str) -> None:
        if addon_id in self.queued_skins:
            self.queued_skins.remove(addon_id)
        else:
            self.queued_skins.append(addon_id)
        self.render_skins()

    def clear_skin_queue(self) -> None:
        self.queued_skins.clear()
        self.render_skins()

    def push_queued_skins(self) -> None:
        if not self.queued_skins:
            show_info(self, self.theme, "Queue is empty",
                      "Click '+ ADD TO UPDATE' on at least one working skin first.")
            return
        skins_to_push = list(self.queued_skins)
        activate_id = skins_to_push[-1]

        def work():
            return kodi.push_skin_update_queue(
                self.adb,
                skins_to_push,
                activate_skin_id=activate_id,
                kodi_version=(self.install.version_name if self.install and self.install.installed else ""),
                branch=(kodi.branch_for(self.install.version_name) if self.install and self.install.installed else ""),
                download_dir=paths.DOWNLOAD_DIR,
                backup_dir=paths.BACKUP_DIR,
                fetch=self._fetch(),
                progress=lambda msg: self.app.dispatcher.post(lambda m=msg: self._say(m)),
            )

        def done(report: kodi.SkinPushReport) -> None:
            self._busy = False
            installed_ids = {aid for aid, _v in report.installed}
            self.queued_skins = [s for s in self.queued_skins if s not in installed_ids]
            self._update_queue_label()
            if report.ok:
                show_info(self, self.theme, "Skins pushed to TV", report.summary(),
                          detail="\n".join(report.log_lines))
            else:
                show_error(self, self.theme, "Skin push finished with issues",
                           report.summary(), detail="\n".join(report.log_lines))
            self.refresh()

        self._run(work, done)

    def render_addons(self) -> None:
        for child in self.addon_list.winfo_children():
            child.destroy()
        query = self.search_var.get().strip().lower()
        wanted = self.kind_var.get()
        shown = 0
        for row in self.addons:
            if query and query not in row["addon"].lower() \
                    and query not in str(row.get("name", "")).lower():
                continue
            if wanted != "all" and KIND_LABELS.get(row["kind"], "other") != wanted:
                continue
            shown += 1
            line = tk.Frame(self.addon_list, bg=COLORS["surface"])
            line.pack(fill="x", pady=(0, self.theme.px(3)))
            head = tk.Frame(line, bg=COLORS["surface"])
            head.pack(fill="x", padx=self.theme.px(8), pady=(self.theme.px(4), 0))
            tk.Label(head, text=row["addon"], bg=COLORS["surface"], fg=COLORS["text"],
                     font=self.theme.font(9, "bold"), anchor="w").pack(side="left")
            enabled = "enabled" if row["enabled"] else "disabled"
            tk.Label(head, text=f"{KIND_LABELS.get(row['kind'], 'other')} \u00b7 "
                                f"{row['version'] or '?'} \u00b7 {enabled}",
                     bg=COLORS["surface"],
                     fg=COLORS["green"] if row["enabled"] else COLORS["yellow"],
                     font=self.theme.small).pack(side="right")
            controls = tk.Frame(line, bg=COLORS["surface"])
            controls.pack(fill="x", padx=self.theme.px(8),
                          pady=(self.theme.px(2), self.theme.px(4)))
            ttk.Button(controls, text="VIEW DETAILS", style="Ghost.TButton",
                       command=lambda r=row: self.on_addon_details(r)).pack(side="left")
            if row["kind"] not in ("skin", "repository"):
                ttk.Button(controls, text="REMOVE", style="Ghost.TButton",
                           command=lambda r=row: self.on_remove_addon(r)).pack(
                    side="left", padx=(self.theme.px(6), 0))
                toggle_text = "DISABLE" if row["enabled"] else "ENABLE"
                ttk.Button(controls, text=toggle_text, style="Ghost.TButton",
                           command=lambda r=row: self.on_toggle_addon(r)).pack(
                    side="left", padx=(self.theme.px(6), 0))
            if shown >= 200:
                break
        if not shown:
            tk.Label(self.addon_list, text="No add-on matches that filter.",
                     bg=COLORS["bg"], fg=COLORS["text_muted"],
                     font=self.theme.base).pack(anchor="w", padx=self.theme.px(8))

    # ---------------------------------------------------------------- actions
    def on_install_skin(self, skin: Dict[str, Any]) -> None:
        if not skin["compatible"]:
            show_info(self, self.theme, f"{skin['title']} is not compatible",
                      skin["reason"])
            return
        if not ask_confirm(
                self, self.theme, f"Install {skin['title']}",
                "The package is downloaded from Kodi's official repository, unpacked "
                "on this PC, copied into Kodi's add-ons folder while Kodi is stopped, "
                "and then registered by Kodi.",
                [f"Skin: {skin['addon']}", f"Source: {skin['source']}",
                 f"Compatibility: {skin['reason']}", "",
                 "Nothing is activated yet; activation is a separate verified step."],
                confirm_text="Download and install", danger=False,
                extra_check="I approve copying this skin onto the device"):
            return
        install = self.install

        def work():
            branch = kodi.branch_for(install.version_name) if install else ""
            package, error = kodi.find_official_addon(skin["addon"], branch,
                                                      fetch=self._fetch())
            if package is None:
                return None, error
            target = Path(paths.DOWNLOAD_DIR) / package.filename
            if not (target.exists() and target.stat().st_size > 100_000):
                ok, download_error = kodi.http_download(package.url, target)
                if not ok:
                    return None, download_error
            return kodi.install_skin(
                self.adb, target,
                kodi_version=install.version_name if install else "",
                workdir=Path(paths.BACKUP_DIR)), ""

        def done(payload) -> None:
            self._busy = False
            outcome, error = payload
            if outcome is None:
                self._say(error)
                show_error(self, self.theme, "Skin not installed", error)
                self.refresh()
                return
            self._say(outcome.detail)
            if outcome.ok:
                show_info(self, self.theme, f"{skin['title']} installed",
                          outcome.detail)
            else:
                show_error(self, self.theme, f"{skin['title']} was not installed",
                           outcome.detail)
            self.refresh()

        self._run(work, done)

    def on_dependencies(self, skin: Dict[str, Any]) -> None:
        install = self.install

        def work():
            manifest = kodi.read_addon_manifest(self.adb, skin["addon"])
            if manifest.error:
                return None
            branch = kodi.branch_for(install.version_name) if install else ""
            return kodi.ensure_dependencies(
                self.adb, manifest, branch, fetch=self._fetch(),
                download_dir=Path(paths.DOWNLOAD_DIR),
                workdir=Path(paths.BACKUP_DIR),
                kodi_version=install.version_name if install else "")

        def done(report) -> None:
            self._busy = False
            if report is None:
                show_error(self, self.theme, "Dependencies",
                           "The skin's manifest could not be read from the device.")
                return
            self._say(report.detail)
            if report.ok:
                show_info(self, self.theme, f"{skin['title']}: dependencies ready",
                          report.detail)
            else:
                show_error(self, self.theme, f"{skin['title']}: dependencies missing",
                           report.detail)
            self.refresh()

        self._run(work, done)

    def on_activate(self, skin: Dict[str, Any]) -> None:
        if not ask_confirm(
                self, self.theme, f"Activate {skin['title']}",
                "Kodi will be closed, the active-skin setting will be changed, and "
                "Kodi will be started again. The current settings file is backed up "
                "first and restored automatically if the skin does not load.",
                [f"New skin: {skin['addon']} {skin['version']}",
                 f"Current: {self.active_skin or 'unknown'}", "",
                 "Kodi will restart on the television."],
                confirm_text="Activate and restart Kodi", danger=True,
                extra_check="I am ready for Kodi to restart"):
            return

        def work():
            return kodi.activate_skin(self.adb, skin["addon"],
                                      backup_dir=Path(paths.BACKUP_DIR))

        def done(outcome) -> None:
            self._busy = False
            self._say(outcome.detail)
            if outcome.backup:
                self.last_backup = outcome.backup
                self.restore_button.configure(state="normal")
            if outcome.ok:
                show_info(self, self.theme, f"{skin['title']} is active",
                          outcome.detail)
            else:
                show_error(self, self.theme, "Activation was not confirmed",
                           outcome.detail)
            self.refresh()

        self._run(work, done)

    def on_restore(self) -> None:
        backup = self.last_backup
        if backup is None:
            candidates = sorted(Path(paths.BACKUP_DIR).glob("kodi-guisettings-*.xml"))
            backup = candidates[-1] if candidates else None
        if backup is None:
            show_info(self, self.theme, "No backup yet",
                      "No guisettings backup has been made in this session.")
            return
        if not ask_confirm(self, self.theme, "Restore previous settings",
                           f"guisettings.xml will be restored from {backup.name} and "
                           "Kodi will be restarted.",
                           [f"Backup: {backup}"], confirm_text="Restore", danger=True,
                           extra_check="I want to restore the earlier settings"):
            return

        def work():
            return kodi.restore_guisettings(self.adb, backup)

        def done(payload) -> None:
            self._busy = False
            ok, message = payload
            self._say(message)
            if ok:
                show_info(self, self.theme, "Settings restored", message)
            else:
                show_error(self, self.theme, "Restore failed", message)
            self.refresh()

        self._run(work, done)

    def on_install_addon(self) -> None:
        addon_id = ask_string(self, self.theme, "Install an official add-on",
                              "Add-on id (for example plugin.video.youtube):",
                              initial="", width=520)
        if not addon_id:
            return
        install = self.install

        def work():
            branch = kodi.branch_for(install.version_name) if install else ""
            package, error = kodi.find_official_addon(addon_id.strip(), branch,
                                                      fetch=self._fetch())
            if package is None:
                return None, error
            target = Path(paths.DOWNLOAD_DIR) / package.filename
            if not (target.exists() and target.stat().st_size > 10_000):
                ok, download_error = kodi.http_download(package.url, target)
                if not ok:
                    return None, download_error
            return kodi.install_addon_package(
                self.adb, target,
                kodi_version=install.version_name if install else "",
                workdir=Path(paths.BACKUP_DIR)), ""

        def done(payload) -> None:
            self._busy = False
            outcome, error = payload
            if outcome is None:
                self._say(error)
                show_error(self, self.theme, "Add-on not installed", error)
                return
            self._say(outcome.detail)
            if outcome.ok:
                show_info(self, self.theme, f"{addon_id} installed", outcome.detail)
            else:
                show_error(self, self.theme, f"{addon_id} was not installed",
                           outcome.detail)
            self.refresh()

        self._run(work, done)

    def on_toggle_addon(self, row: Dict[str, Any]) -> None:
        enable = not row["enabled"]
        action = "Enable" if enable else "Disable"
        if not ask_confirm(
                self, self.theme, f"{action} {row['addon']}",
                f"{row['addon']} will be marked {'enabled' if enable else 'disabled'} "
                "in Kodi's add-on database while Kodi is stopped, then Kodi restarts.",
                [f"Add-on: {row['addon']}", f"Current: "
                 f"{'enabled' if row['enabled'] else 'disabled'}"],
                confirm_text=action, danger=not enable,
                extra_check=f"I want to {action.lower()} this add-on"):
            return

        def work():
            return kodi.set_addon_enabled(self.adb, row["addon"], enable,
                                          Path(paths.BACKUP_DIR))

        def done(payload) -> None:
            self._busy = False
            ok, message = payload
            self._say(message)
            if ok:
                show_info(self, self.theme, f"{row['addon']}", message)
            else:
                show_error(self, self.theme, f"{row['addon']}", message)
            self.refresh()

        self._run(work, done)

    def on_remove_addon(self, row: Dict[str, Any]) -> None:
        if not ask_confirm(
                self, self.theme, f"Remove {row['addon']}",
                "The add-on's folder will be deleted from Kodi while Kodi is stopped.",
                [f"Add-on: {row['addon']}", f"Version: {row['version'] or '?'}", "",
                 "Settings in addon_data are left in place."],
                confirm_text="Remove", danger=True,
                extra_check="I want to remove this add-on"):
            return

        def work():
            return kodi.uninstall_addon(self.adb, row["addon"],
                                        workdir=Path(paths.BACKUP_DIR))

        def done(outcome) -> None:
            self._busy = False
            self._say(outcome.detail)
            if outcome.ok:
                show_info(self, self.theme, f"{row['addon']} removed", outcome.detail)
            else:
                show_error(self, self.theme, "Removal failed", outcome.detail)
            self.refresh()

        self._run(work, done)

    def on_addon_details(self, row: Dict[str, Any]) -> None:
        lines = [f"Add-on:      {row['addon']}",
                 f"Name:        {row.get('name') or row['addon']}",
                 f"Category:    {KIND_LABELS.get(row['kind'], 'other')}",
                 f"Version:     {row['version'] or 'unknown'}",
                 f"Enabled:     {'yes' if row['enabled'] else 'no'}",
                 "Dependencies: " + (", ".join(row["dependencies"]) or "none")]
        show_info(self, self.theme, row["addon"], "Installed add-on",
                  detail="\n".join(lines))

    def on_dashboard(self) -> None:
        def work():
            return kodi.dashboard_facts(self.adb, Path(paths.BACKUP_DIR))

        def done(facts) -> None:
            self._busy = False
            if not self.winfo_exists():
                return
            text = [f"Active skin: {facts.active_skin or 'unknown'}",
                    "Installed skins: " + (", ".join(facts.installed_skins) or "none"),
                    ""]
            for kind in kodi.DASHBOARD_KINDS:
                sources = facts.sources(kind)
                text.append(f"{KIND_LABELS.get(kind, kind)}: "
                            + (", ".join(sources) if sources else "none enabled"))
            text.append("")
            for menu, source in facts.menu_rows():
                text.append(f"{menu:<12} {source}")
            text.append("")
            text.extend(facts.notes)
            self.dashboard_text.configure(state="normal")
            self.dashboard_text.delete("1.0", "end")
            self.dashboard_text.insert("end", "\n".join(text))
            self.dashboard_text.configure(state="disabled")
            self._say(f"{facts.inspected} add-ons inspected for dashboard sources.")

        self._run(work, done)
