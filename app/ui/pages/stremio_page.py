"""MANAGE STREMIO: status, add-ons, Torrentio, cleanup review, backup, diagnostics.

Every value shown here comes from a real device read or a real manifest fetch; when
something cannot be known (for example the account's add-on list before Android
writes a backup the owner approves), the page says so instead of guessing.
"""

from __future__ import annotations

import tkinter as tk
import time
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Dict, List, Optional

from ... import kodi, paths, risk, streaming, stremio
from ...apkmeta import inspect_apk
from ...controller import Event
from ...formatting import human_bytes
from ..theme import COLORS
from ..widgets import (Card, DataTable, ScrollFrame, SectionHeading, ask_confirm,
                       async_call, show_error, show_info)
from . import BasePage
from .apps_page import AppDetailsDialog
from .kodi_manager import KodiManagerDialog

KODI_SKIN_COLUMNS = [
    ("title", "Skin", 200, "w"),
    ("style", "Style / Best For", 280, "w"),
    ("repo", "Official Repo", 145, "w"),
    ("tv_state", "On Fire TV", 105, "w"),
    ("queued", "Update Queue", 110, "center"),
]

SIDELOAD_COLUMNS = [
    ("name", "Application", 170, "w"),
    ("package", "Package", 195, "w"),
    ("version", "Version", 85, "w"),
    ("update", "Update Status", 155, "w"),
    ("size", "Size", 70, "e"),
    ("status", "Status", 75, "w"),
    ("source", "Source", 130, "w"),
    ("tools", "Special Tools", 110, "w"),
]

FILTERS = ("ALL", "FREE", "PAID", "TORRENT", "UNKNOWN")
FILTER_CATEGORY = {"FREE": "free", "PAID": "paid-only", "UNKNOWN": "unknown"}

TABLE_COLUMNS = [
    ("name", "Add-on", 230, "w"),
    ("version", "Version", 90, "center"),
    ("category", "Payment", 150, "w"),
    ("state", "State", 120, "w"),
    ("host", "Source", 200, "w"),
]


class StremioPage(BasePage):
    title = "Manage Sideloaded"
    subtitle = ("Scan your Fire TV Cube to manage any sideloaded application, "
                "plus deep tools for Kodi and Stremio.")

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.rows: List[stremio.AddonRow] = []
        self.torrentio = stremio.TorrentioStatus()
        self.install = stremio.StremioInstall()
        self.last_backup: Optional[stremio.StremioBackup] = None
        self._busy = False
        self._checking_updates = False
        self._sideload_updates: Dict[str, streaming.SideloadUpdateStatus] = {}
        self._queued_kodi_skins: List[str] = []
        self._queued_app_updates: List[str] = []
        self._kodi_skins_data: List[Dict[str, object]] = kodi.preview_working_skins("omega")
        self._kodi_install: Optional[kodi.KodiInstall] = None
        self._kodi_branch: str = "omega"

        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Manage Sideloaded Apps",
                       "Once your Fire TV Cube is scanned, manage any sideloaded "
                       "application here alongside dedicated Kodi & Stremio tools.").pack(
            anchor="w")

        # ------------------------------- Any sideloaded application management
        sl_card = Card(
            body, theme, "SIDELOADED APPLICATIONS ON YOUR FIRE TV",
            "Auto-updates after device scan",
            accent_color=COLORS["cyan"],
        )
        sl_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        sl_bar = tk.Frame(sl_card.body, bg=COLORS["surface"])
        sl_bar.pack(fill="x", pady=(0, theme.px(8)))
        tk.Label(sl_bar, text="Show", bg=COLORS["surface"], fg=COLORS["text_muted"],
                 font=theme.small).pack(side="left", padx=(0, theme.px(6)))
        self.sideload_scope_var = tk.StringVar(value="Sideloaded Only")
        scope_combo = ttk.Combobox(
            sl_bar, textvariable=self.sideload_scope_var, state="readonly",
            width=16, values=("Sideloaded Only", "All User Apps"),
        )
        scope_combo.pack(side="left", padx=(0, theme.px(10)))
        scope_combo.bind("<<ComboboxSelected>>", lambda _e: self.render_sideloaded())

        tk.Label(sl_bar, text="Search", bg=COLORS["surface"], fg=COLORS["text_muted"],
                 font=theme.small).pack(side="left", padx=(0, theme.px(6)))
        self.sideload_search_var = tk.StringVar()
        self.sideload_search_var.trace_add("write", lambda *_a: self.render_sideloaded())
        ttk.Entry(sl_bar, textvariable=self.sideload_search_var, width=22,
                  font=theme.base).pack(side="left", padx=(0, theme.px(10)))

        ttk.Button(sl_bar, text="SCAN DEVICE", style="Accent.TButton",
                   command=self.app.ui_refresh_inventory).pack(side="left")
        self.sl_check_updates_btn = ttk.Button(
            sl_bar, text="CHECK FOR UPDATES", style="Success.TButton",
            command=self.check_sideloaded_updates,
        )
        self.sl_check_updates_btn.pack(side="left", padx=(theme.px(8), 0))
        self.sideloaded_count_label = tk.Label(
            sl_bar,
            text="Connect and scan your Fire TV Cube to discover sideloaded apps.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small, anchor="e",
        )
        self.sideloaded_count_label.pack(side="right", padx=(theme.px(8), 0))

        self.sideloaded_table = DataTable(
            sl_card.body, SIDELOAD_COLUMNS, theme, height=7,
            on_double_click=self._open_sideloaded_details,
            on_select=lambda _iid: self._update_sideloaded_buttons(),
        )
        self.sideloaded_table.pack(fill="x")

        sl_actions = tk.Frame(sl_card.body, bg=COLORS["surface"])
        sl_actions.pack(fill="x", pady=(theme.px(8), 0))
        ttk.Button(sl_actions, text="LAUNCH APP", style="Accent.TButton",
                   command=self._sl_launch).pack(side="left")
        self.sl_update_one_btn = ttk.Button(
            sl_actions, text="UPDATE SELECTED APP", style="Success.TButton",
            command=self._sl_update_selected,
        )
        self.sl_update_one_btn.pack(side="left", padx=(theme.px(6), 0))
        ttk.Button(sl_actions, text="BACK UP APK", style="TButton",
                   command=self._sl_backup_apk).pack(side="left", padx=(theme.px(6), 0))
        ttk.Button(sl_actions, text="FORCE STOP", style="TButton",
                   command=self._sl_force_stop).pack(side="left", padx=(theme.px(6), 0))
        self.sl_toggle_btn = ttk.Button(sl_actions, text="DISABLE / ENABLE",
                                        style="TButton",
                                        command=self._sl_toggle_enable)
        self.sl_toggle_btn.pack(side="left", padx=(theme.px(6), 0))
        ttk.Button(sl_actions, text="UNINSTALL", style="Danger.TButton",
                   command=self._sl_uninstall).pack(side="left", padx=(theme.px(6), 0))
        self.sl_kodi_btn = ttk.Button(sl_actions, text="OPEN KODI MANAGER",
                                      style="TButton",
                                      command=self._sl_open_kodi_manager)
        self.sl_kodi_btn.pack(side="right")

        sl_actions2 = tk.Frame(sl_card.body, bg=COLORS["surface"])
        sl_actions2.pack(fill="x", pady=(theme.px(6), 0))
        self.sl_whitelist_btn = ttk.Button(sl_actions2, text="WHITELIST",
                                           style="Ghost.TButton",
                                           command=self._sl_toggle_whitelist)
        self.sl_whitelist_btn.pack(side="left")
        self.sl_pin_btn = ttk.Button(sl_actions2, text="PIN TO DOCK",
                                     style="Ghost.TButton",
                                     command=self._sl_toggle_pin)
        self.sl_pin_btn.pack(side="left", padx=(theme.px(6), 0))
        self.sl_add_update_btn = ttk.Button(
            sl_actions2, text="+ ADD UPDATE TO QUEUE", style="TButton",
            command=self._sl_toggle_app_update_queue,
        )
        self.sl_add_update_btn.pack(side="left", padx=(theme.px(6), 0))
        self.sl_update_summary_label = tk.Label(
            sl_actions2,
            text="Updates are checked only when you click CHECK FOR UPDATES.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small, anchor="e",
        )
        self.sl_update_summary_label.pack(side="right", padx=(theme.px(8), 0))

        self.render_sideloaded()

        # --------------------------- Kodi top working skins & 1-click push to TV
        kodi_card = Card(
            body, theme, "KODI TOP WORKING SKINS \u2014 ONE-CLICK QUEUE & PUSH TO TV",
            "Official mirrors.kodi.tv builds \u2022 Auto backup, deps & kodi.log verify",
            accent_color=COLORS["green"],
        )
        kodi_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        ks_bar = tk.Frame(kodi_card.body, bg=COLORS["surface"])
        ks_bar.pack(fill="x", pady=(0, theme.px(8)))
        self.kodi_skin_status_label = tk.Label(
            ks_bar,
            text="Showing top working Kodi Omega skins \u2014 connect & press REFRESH WORKING SKINS to check live status.",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(560),
        )
        self.kodi_skin_status_label.pack(side="left", fill="x", expand=True)
        ttk.Button(ks_bar, text="OPEN FULL KODI MANAGER", style="Ghost.TButton",
                   command=self._sl_open_kodi_manager).pack(side="right")
        ttk.Button(ks_bar, text="REFRESH WORKING SKINS", style="Accent.TButton",
                   command=self.refresh_kodi_skins).pack(side="right", padx=(0, theme.px(8)))

        self.kodi_skins_table = DataTable(
            kodi_card.body, KODI_SKIN_COLUMNS, theme, height=8,
            on_double_click=lambda iid: self.toggle_skin_in_queue(iid),
            on_select=lambda _iid: self._update_kodi_queue_ui(),
        )
        self.kodi_skins_table.pack(fill="x")

        ks_row1 = tk.Frame(kodi_card.body, bg=COLORS["surface"])
        ks_row1.pack(fill="x", pady=(theme.px(8), 0))
        self.add_skin_update_btn = ttk.Button(
            ks_row1, text="+ ADD SKIN TO UPDATE", style="Accent.TButton",
            command=self.toggle_selected_skin_in_queue,
        )
        self.add_skin_update_btn.pack(side="left")
        self.kodi_activate_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            ks_row1, text="Activate last queued skin on TV after push",
            variable=self.kodi_activate_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.small,
        ).pack(side="left", padx=(theme.px(14), 0))
        ttk.Button(ks_row1, text="CLEAR QUEUE", style="Ghost.TButton",
                   command=self.clear_update_queue).pack(side="right")

        ks_row2 = tk.Frame(kodi_card.body, bg=COLORS["surface_alt"])
        ks_row2.pack(fill="x", pady=(theme.px(8), 0))
        self.queue_summary_label = tk.Label(
            ks_row2,
            text="Update Queue is empty \u2014 click any skin above and press '+ ADD SKIN TO UPDATE' (or double-click).",
            bg=COLORS["surface_alt"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(650),
            padx=theme.px(10), pady=theme.px(8),
        )
        self.queue_summary_label.pack(side="left", fill="x", expand=True)
        self.push_update_btn = ttk.Button(
            ks_row2, text="PUSH UPDATE TO TV (0)", style="Success.TButton",
            command=self.push_update_queue_to_tv,
        )
        self.push_update_btn.pack(side="right", padx=theme.px(8), pady=theme.px(6))

        self.push_log = tk.Text(
            kodi_card.body, height=5, wrap="word",
            bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
            relief="flat", font=theme.mono, padx=theme.px(10), pady=theme.px(6),
            state="disabled",
        )
        self.push_log.pack(fill="x", pady=(theme.px(8), 0))
        self._set_push_log(
            "One-click workflow: 1) Select a top working Kodi skin above  "
            "2) Click '+ ADD SKIN TO UPDATE'  3) Click 'PUSH UPDATE TO TV' to "
            "back up, download, install, pull dependencies, activate & verify in kodi.log."
        )
        self._render_kodi_skins()
        self._update_kodi_queue_ui()

        # ---------------------------------------------- Deep Stremio tools
        stremio_hdr = tk.Frame(body, bg=COLORS["bg"])
        stremio_hdr.pack(fill="x", padx=pad, pady=(theme.px(4), theme.px(6)))
        tk.Label(stremio_hdr, text="STREMIO DEEP MANAGEMENT",
                 bg=COLORS["bg"], fg=COLORS["accent"],
                 font=theme.font(9.5, "bold"), anchor="w").pack(anchor="w")
        tk.Label(stremio_hdr,
                 text="Nothing here reinstalls Stremio, clears its data or signs it out.",
                 bg=COLORS["bg"], fg=COLORS["text_muted"], font=theme.small,
                 anchor="w").pack(anchor="w")

        status_card = Card(body, theme, "STREMIO STATUS")
        status_card.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
        self.status_label = tk.Label(
            status_card.body, text="Not checked yet.", bg=COLORS["surface"],
            fg=COLORS["text"], font=theme.base, anchor="w", justify="left",
            wraplength=theme.px(820))
        self.status_label.pack(fill="x")
        status_buttons = tk.Frame(status_card.body, bg=COLORS["surface"])
        status_buttons.pack(fill="x", pady=(theme.px(6), 0))
        self.verify_button = ttk.Button(status_buttons, text="VERIFY STREMIO",
                                        style="Accent.TButton",
                                        command=self.verify_status)
        self.verify_button.pack(side="left")
        ttk.Button(status_buttons, text="LAUNCH STREMIO", style="Ghost.TButton",
                   command=self.launch).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(status_buttons, text="BACK UP (APPROVE ON TV)", style="Ghost.TButton",
                   command=self.backup).pack(side="left", padx=(theme.px(8), 0))
        self.recovery_label = tk.Label(
            status_card.body, text="Recovery: no backup taken yet.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(820))
        self.recovery_label.pack(fill="x", pady=(theme.px(6), 0))

        addons_card = Card(body, theme, "STREMIO ADD-ONS")
        addons_card.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
        toolbar = tk.Frame(addons_card.body, bg=COLORS["surface"])
        toolbar.pack(fill="x")
        tk.Label(toolbar, text="Filter", bg=COLORS["surface"], fg=COLORS["text_muted"],
                 font=theme.small).pack(side="left")
        self.filter_var = tk.StringVar(value="ALL")
        filter_combo = ttk.Combobox(toolbar, textvariable=self.filter_var, state="readonly",
                                    width=12, values=list(FILTERS))
        filter_combo.pack(side="left", padx=(6, 10))
        filter_combo.bind("<<ComboboxSelected>>", lambda _e: self.render_addons())
        ttk.Button(toolbar, text="APPLY", style="Ghost.TButton",
                   command=self.render_addons).pack(side="left")
        ttk.Button(toolbar, text="VERIFY ADD-ONS", style="Accent.TButton",
                   command=self.verify_addons).pack(side="right")
        self.addon_table = DataTable(addons_card.body, TABLE_COLUMNS, theme)
        self.addon_table.pack(fill="x", pady=(theme.px(6), 0))
        self.addon_note = tk.Label(
            addons_card.body, text="", bg=COLORS["surface"], fg=COLORS["text_dim"],
            font=theme.small, anchor="w", justify="left", wraplength=theme.px(820))
        self.addon_note.pack(fill="x", pady=(theme.px(6), 0))

        torrentio_card = Card(body, theme, "TORRENTIO STATUS")
        torrentio_card.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
        self.torrentio_label = tk.Label(
            torrentio_card.body, text="Not checked yet.", bg=COLORS["surface"],
            fg=COLORS["text"], font=theme.base, anchor="w", justify="left",
            wraplength=theme.px(820))
        self.torrentio_label.pack(fill="x")
        torrentio_buttons = tk.Frame(torrentio_card.body, bg=COLORS["surface"])
        torrentio_buttons.pack(fill="x", pady=(theme.px(6), 0))
        ttk.Button(torrentio_buttons, text="VERIFY TORRENTIO", style="Accent.TButton",
                   command=self.verify_torrentio).pack(side="left")
        ttk.Button(torrentio_buttons, text="CONFIGURE GUIDANCE", style="Ghost.TButton",
                   command=self.torrentio_guidance).pack(side="left",
                                                          padx=(theme.px(8), 0))

        cleanup_card = Card(body, theme, "PAID ADD-ON CLEANUP")
        cleanup_card.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
        self.cleanup_label = tk.Label(
            cleanup_card.body, text="Nothing reviewed yet.", bg=COLORS["surface"],
            fg=COLORS["text"], font=theme.base, anchor="w", justify="left",
            wraplength=theme.px(820))
        self.cleanup_label.pack(fill="x")
        cleanup_buttons = tk.Frame(cleanup_card.body, bg=COLORS["surface"])
        cleanup_buttons.pack(fill="x", pady=(theme.px(6), 0))
        ttk.Button(cleanup_buttons, text="REVIEW PAID ADD-ONS", style="Ghost.TButton",
                   command=self.review_paid).pack(side="left")
        ttk.Button(cleanup_buttons, text="CHECK CONFIGURATION", style="Ghost.TButton",
                   command=self.check_configuration).pack(side="left",
                                                          padx=(theme.px(8), 0))
        ttk.Button(cleanup_buttons, text="EXPORT DIAGNOSTIC REPORT", style="Ghost.TButton",
                   command=self.export_report).pack(side="left",
                                                    padx=(theme.px(8), 0))

        self.log_label = tk.Label(
            body, text="", bg=COLORS["bg"], fg=COLORS["text_muted"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(900))
        self.log_label.pack(fill="x", padx=pad, pady=(0, pad))

    # ------------------------------------------------- sideloaded apps lifecycle
    def on_show(self) -> None:
        self.render_sideloaded()

    def on_event(self, event, payload=None) -> None:
        if event == Event.INVENTORY:
            # Never auto-check updates on scan; clear stale results instead.
            self._sideload_updates.clear()
            if hasattr(self, "sl_update_summary_label"):
                self.sl_update_summary_label.configure(
                    text="Updates are checked only when you click CHECK FOR UPDATES.",
                    fg=COLORS["text_muted"],
                )
        if event in (Event.INVENTORY, Event.DEVICE, Event.STATE):
            self.render_sideloaded()

    def _special_tools_label(self, pkg_name: str) -> str:
        if pkg_name == stremio.PACKAGE:
            return "Stremio Add-ons"
        if pkg_name == "org.xbmc.kodi":
            return "Kodi Manager"
        return "App Controls"

    def render_sideloaded(self) -> None:
        if self.controller.inventory is None:
            self.sideloaded_table.clear()
            self.sideloaded_count_label.configure(
                text="Connect and scan your Fire TV Cube to discover sideloaded apps."
            )
            self._update_sideloaded_buttons()
            return
        include_all = self.sideload_scope_var.get() == "All User Apps"
        pkgs = self.controller.sideloaded_packages(include_all_user=include_all)
        query = self.sideload_search_var.get().strip().lower()
        if query:
            pkgs = [p for p in pkgs if query in p.search_blob()]
        rows = []
        for pkg in pkgs:
            upd = self._sideload_updates.get(pkg.name)
            update_text = upd.status_text if upd is not None else "Not checked"
            if not pkg.enabled:
                tag = "muted"
            elif upd is not None and upd.state == "update_available":
                tag = "risk_YELLOW"
            elif upd is not None and upd.state in ("up_to_date", "direct_available"):
                tag = "risk_GREEN"
            elif pkg.name in (stremio.PACKAGE, "org.xbmc.kodi"):
                tag = "risk_GREEN"
            else:
                tag = "normal"
            rows.append({
                "iid": pkg.name,
                "name": pkg.display_label,
                "package": pkg.name,
                "version": pkg.version_name or "Unknown",
                "update": update_text,
                "size": human_bytes(pkg.size_bytes, "—"),
                "status": pkg.status_label,
                "source": pkg.installation_source,
                "tools": self._special_tools_label(pkg.name),
                "sort_size": pkg.size_bytes or 0,
                "tag": tag,
            })
        self.sideloaded_table.set_rows(rows)
        noun = "user app(s)" if include_all else "sideloaded app(s)"
        self.sideloaded_count_label.configure(text=f"{len(pkgs)} {noun} detected on device.")
        self._update_sideloaded_buttons()

    def _selected_sideloaded(self) -> Optional[str]:
        return self.sideloaded_table.selected_id() or None

    def _update_sideloaded_buttons(self) -> None:
        pkg_name = self._selected_sideloaded()
        whitelist = set(self.controller.settings.get("app_whitelist", []) or [])
        favorites = set(self.controller.settings.get("favorite_apps", []) or [])
        kodi_installed = self.controller.package("org.xbmc.kodi") is not None
        self.sl_kodi_btn.configure(state="normal" if kodi_installed else "disabled")
        if not pkg_name:
            self.sl_toggle_btn.configure(text="DISABLE / ENABLE")
            self.sl_whitelist_btn.configure(text="WHITELIST")
            self.sl_pin_btn.configure(text="PIN TO DOCK")
            return
        pkg = self.controller.package(pkg_name)
        if pkg is not None:
            self.sl_toggle_btn.configure(text="DISABLE" if pkg.enabled else "ENABLE")
        self.sl_whitelist_btn.configure(
            text="UNWHITELIST" if pkg_name in whitelist else "WHITELIST"
        )
        self.sl_pin_btn.configure(
            text="UNPIN DOCK" if pkg_name in favorites else "PIN TO DOCK"
        )

    def _require_selected_pkg(self) -> Optional[str]:
        pkg_name = self._selected_sideloaded()
        if not pkg_name:
            show_info(self, self.theme, "Select an app",
                      "Select a sideloaded application in the table first.")
            return None
        return pkg_name

    def _open_sideloaded_details(self, iid: str) -> None:
        pkg = self.controller.package(iid)
        if pkg is None:
            return
        dialog = AppDetailsDialog(self, self.theme, self.controller, pkg)
        action = dialog.show()
        if action:
            self.app.run_package_action(pkg.name, action)

    def _sl_launch(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.app.run_package_action(pkg_name, risk.ACTION_OPEN)

    def _sl_force_stop(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        if pkg_name in set(self.controller.effective_whitelist()):
            if not ask_confirm(
                self, self.theme, "App is whitelisted / VPN",
                f"{pkg_name} is protected by your whitelist or auto-detected as a VPN.",
                ["Force-stopping a VPN drops tunnel protection.",
                 "Continue only if you intend to stop this app now."],
                confirm_text="Force-stop anyway", danger=True,
            ):
                return

        def work():
            res = self.controller.shell(f"am force-stop {pkg_name}", timeout=20)
            return res

        def done(res) -> None:
            self._busy = False
            msg = (f"Force-stopped {pkg_name}." if res.ok
                   else f"Force-stop failed: {res.summary(120)}")
            self._say(msg)
            self.app.set_status(msg)

        self._run(work, done)

    def _sl_toggle_enable(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        pkg = self.controller.package(pkg_name)
        action = risk.ACTION_ENABLE if (pkg is not None and not pkg.enabled) else risk.ACTION_DISABLE
        self.app.run_package_action(pkg_name, action)

    def _sl_uninstall(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.app.run_package_action(pkg_name, risk.ACTION_UNINSTALL)

    def _sl_backup_apk(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return

        def done(payload) -> None:
            self._busy = False
            target, detail = payload
            self._say(detail)
            if target is not None:
                show_info(self, self.theme, "APK backed up", f"Saved APK for {pkg_name}.",
                          detail=detail)
            else:
                show_error(self, self.theme, "APK backup failed", detail)

        self._run(lambda: self.controller.backup_package_apk(pkg_name), done)

    def _sl_toggle_whitelist(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        current = [str(p).strip() for p in (self.controller.settings.get("app_whitelist", []) or []) if str(p).strip()]
        if pkg_name in current:
            current = [p for p in current if p != pkg_name]
            msg = f"Removed {pkg_name} from whitelist."
        else:
            current.append(pkg_name)
            msg = f"Added {pkg_name} to whitelist."
        self.controller.settings.set("app_whitelist", sorted(set(current)))
        self._say(msg)
        self.app.set_status(msg)
        self._update_sideloaded_buttons()

    def _sl_toggle_pin(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        current = [str(p).strip() for p in (self.controller.settings.get("favorite_apps", []) or []) if str(p).strip()]
        if pkg_name in current:
            current = [p for p in current if p != pkg_name]
            msg = f"Unpinned {pkg_name} from quick-launch dock."
        else:
            current.append(pkg_name)
            msg = f"Pinned {pkg_name} to quick-launch dock."
        self.controller.settings.set("favorite_apps", current)
        self._say(msg)
        self.app.set_status(msg)
        self._update_sideloaded_buttons()
        dash = self.app._pages.get("dashboard")
        if dash is not None and hasattr(dash, "_render_dock"):
            dash._render_dock()

    def _sl_open_kodi_manager(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        KodiManagerDialog(self, self.app, None)

    # ---------------------------------------- Kodi skins & 1-click update queue
    def _set_push_log(self, text: str) -> None:
        self.push_log.configure(state="normal")
        self.push_log.delete("1.0", "end")
        self.push_log.insert("1.0", text)
        self.push_log.see("end")
        self.push_log.configure(state="disabled")

    def _append_push_log(self, line: str) -> None:
        self.push_log.configure(state="normal")
        self.push_log.insert("end", "\n" + line)
        self.push_log.see("end")
        self.push_log.configure(state="disabled")

    def _catalog_entry_for_package(self, pkg_name: str):
        try:
            entries, _src = streaming.load_catalog()
        except Exception:  # noqa: BLE001
            return None
        return streaming.find_catalog_entry(entries, pkg_name)

    def check_sideloaded_updates(self) -> None:
        """Manually check official sources for updates to scanned sideloaded apps.

        Read-only: never downloads APKs and never applies updates automatically.
        """
        if self._checking_updates:
            return
        if self.controller.inventory is None:
            show_info(
                self, self.theme, "Scan device first",
                "Connect to your Fire TV Stick or Fire TV Cube and click SCAN DEVICE first.",
            )
            return
        include_all = self.sideload_scope_var.get() == "All User Apps"
        pkgs = self.controller.sideloaded_packages(include_all_user=include_all)
        if not pkgs:
            show_info(self, self.theme, "No sideloaded apps found",
                      "Scan found no sideloaded applications to check.")
            return
        abis = streaming.device_abis(self.controller.adb, self.controller.snapshot)
        entries, _src = streaming.load_catalog()
        self._checking_updates = True
        self.sl_check_updates_btn.configure(state="disabled")
        self.sl_update_summary_label.configure(
            text=f"Checking {len(pkgs)} app(s) for updates\u2026",
            fg=COLORS["accent"],
        )

        def work():
            return streaming.check_sideloaded_updates(pkgs, abis, entries=entries)

        def done(results: Dict[str, streaming.SideloadUpdateStatus]) -> None:
            self._checking_updates = False
            self.sl_check_updates_btn.configure(state="normal")
            self._sideload_updates = dict(results)
            self.render_sideloaded()
            updates = sum(1 for r in results.values() if r.state == "update_available")
            direct = sum(1 for r in results.values() if r.state == "direct_available")
            manual = sum(1 for r in results.values() if r.state == "manual")
            summary = (
                f"{updates} update(s) available, {direct} official APK ready, "
                f"{manual} manual \u2022 update one at a time with UPDATE SELECTED APP"
            )
            self.sl_update_summary_label.configure(
                text=summary,
                fg=COLORS["yellow"] if updates else COLORS["green"],
            )
            self._say(f"Update check complete: {summary}")
            self.app.set_status(f"Update check complete: {updates} update(s) available.")

        def failed(exc: Exception) -> None:
            self._checking_updates = False
            self.sl_check_updates_btn.configure(state="normal")
            self.sl_update_summary_label.configure(
                text=f"Update check failed: {exc}",
                fg=COLORS["red"],
            )
            show_error(self, self.theme, "Update check failed", str(exc))

        async_call(
            self, work, on_success=done, on_error=failed,
            dispatcher=self.app.dispatcher,
        )

    def _sl_update_selected(self) -> None:
        """Update strictly one selected sideloaded application after user approval."""
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to your Fire TV Stick or Fire TV Cube first.")
            return
        pkg = self.controller.package(pkg_name)
        pkg_label = pkg.display_label if pkg is not None else pkg_name
        installed_ver = pkg.version_name if pkg is not None else "unknown"
        entry = self._catalog_entry_for_package(pkg_name)
        status = self._sideload_updates.get(pkg_name)

        # Path A: official downloadable source (one app only, with explicit approval)
        if entry is not None and entry.resolution in streaming.RESOLVABLE_STRATEGIES:
            abis = streaming.device_abis(self.controller.adb, self.controller.snapshot)
            api = streaming.device_api(self.controller.adb, self.controller.snapshot)
            cached_res = status.resolution if (status and status.resolution and status.resolution.ok) else None
            self._say(f"Preparing update for {pkg_label}\u2026")

            def work():
                res = cached_res or streaming.resolve_latest(
                    entry, abis, installed_version=installed_ver
                )
                if not res.ok or not res.url:
                    return res, None, False, [], None
                target = paths.DOWNLOAD_DIR / (Path(res.filename).name or f"{entry.key}-latest.apk")
                force_dl = entry.resolution == "direct_apk"
                if force_dl or not (target.exists() and target.stat().st_size > 100_000):
                    ok, dl_err = streaming.download(res.url, target)
                    if not ok:
                        return streaming.Resolution(kind=res.kind, reason=dl_err), None, False, [], None
                valid, problems, info = streaming.validate_download(
                    target, entry.package, api, abis, entry.package_aliases
                )
                return res, target, valid, problems, info

            def done(payload) -> None:
                res, target, valid, problems, info = payload
                if target is None:
                    show_error(self, self.theme, f"Update unavailable: {pkg_label}",
                               res.reason or "No official APK download was found.")
                    return
                lines = [
                    f"Application:  {pkg_label} ({pkg_name})",
                    f"Installed:    {installed_ver}",
                    f"New version:  {info.version_name or res.version} (code {info.version_code})",
                    f"Package file: {target.name}",
                    f"Size:         {info.size_bytes:,} bytes",
                    f"Source:       {res.kind} \u2014 {res.url}",
                    "",
                    "This updates ONLY this single application using `adb install -r`",
                    "(existing data and sign-in are preserved).",
                ]
                if not valid:
                    lines.extend(["", "VALIDATION ISSUES:"] + [f"  \u2022 {p}" for p in problems])
                    show_error(self, self.theme, "Update APK rejected",
                               "The downloaded APK failed validation and will not be installed.",
                               "\n".join(lines))
                    return
                if not ask_confirm(
                    self, self.theme, f"Update {pkg_label}",
                    f"Update {pkg_label} on your Fire TV?",
                    lines,
                    confirm_text="Update this app",
                    danger=False,
                    extra_check="I approve updating this single application",
                ):
                    self._say(f"Update cancelled for {pkg_label}.")
                    return

                def install_work():
                    return self.controller.install_apk(target, reinstall=True)

                def install_done(inst) -> None:
                    if inst.verified:
                        msg = f"Updated {pkg_label} successfully."
                        self._say(msg)
                        show_info(self, self.theme, "App updated", msg,
                                  detail=inst.detail)
                        self.app.ui_refresh_inventory(silent=True)
                    else:
                        self._say(f"Update failed for {pkg_label}: {inst.detail}")
                        show_error(self, self.theme, "Update failed", inst.detail,
                                   inst.output)

                self.app._run(install_work, install_done,
                              busy_text=f"Updating {pkg_label}\u2026")

            self.app._run(work, done, busy_text=f"Downloading & validating {pkg_label}\u2026")
            return

        # Path B: manual APK / uncataloged sideloaded app (one app only)
        chosen = filedialog.askopenfilename(
            parent=self,
            title=f"Select update APK for {pkg_label} ({pkg_name})",
            filetypes=[
                ("Android package / bundle", "*.apk *.xapk *.apkm *.apks"),
                ("All files", "*.*"),
            ],
        )
        if not chosen:
            return
        apk_path = Path(chosen)
        accepted = {pkg_name}
        if entry is not None:
            accepted |= {entry.package, *entry.package_aliases} - {""}

        def inspect_work():
            return inspect_apk(apk_path)

        def inspect_done(info) -> None:
            if info.error:
                show_error(self, self.theme, "Could not read APK", info.error)
                return
            if info.package and info.package not in accepted:
                show_error(
                    self, self.theme, "Wrong application APK",
                    f"Selected file is '{info.package}', not '{pkg_label}' ({pkg_name}).",
                    detail="Pick an APK matching the selected app so nothing else is modified.",
                )
                return
            lines = [
                f"Application:  {pkg_label} ({pkg_name})",
                f"Installed:    {installed_ver}",
                f"Selected APK: {apk_path.name}",
                f"New version:  {info.version_name or 'unknown'} (code {info.version_code})",
                f"Size:         {info.size_bytes:,} bytes",
                "",
                "This updates ONLY this single application using `adb install -r`",
                "(existing data and sign-in are preserved).",
            ]
            if not ask_confirm(
                self, self.theme, f"Update {pkg_label}",
                f"Install {apk_path.name} to update {pkg_label}?",
                lines,
                confirm_text="Update this app",
                danger=True,
                extra_check="I trust this APK and approve updating this single app",
            ):
                self._say(f"Update cancelled for {pkg_label}.")
                return

            def install_work():
                return self.controller.install_apk(apk_path, reinstall=True)

            def install_done(inst) -> None:
                if inst.verified:
                    msg = f"Updated {pkg_label} from {apk_path.name}."
                    self._say(msg)
                    show_info(self, self.theme, "App updated", msg, detail=inst.detail)
                    self.app.ui_refresh_inventory(silent=True)
                else:
                    self._say(f"Update failed for {pkg_label}: {inst.detail}")
                    show_error(self, self.theme, "Update failed", inst.detail, inst.output)

            self.app._run(install_work, install_done,
                          busy_text=f"Updating {pkg_label}\u2026")

        async_call(
            self, inspect_work, on_success=inspect_done,
            on_error=lambda exc: show_error(self, self.theme, "APK inspection failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def _sl_toggle_app_update_queue(self) -> None:
        pkg_name = self._require_selected_pkg()
        if not pkg_name:
            return
        entry = self._catalog_entry_for_package(pkg_name)
        if entry is None or entry.resolution not in streaming.RESOLVABLE_STRATEGIES:
            show_info(
                self, self.theme, "No direct APK update source",
                f"{pkg_name} is managed outside the built-in official APK catalog "
                "(custom APK or Fire TV Appstore app).",
                detail="Use UPDATE SELECTED APP to pick a local APK for this app, "
                       "or use the table below for Kodi skins.",
            )
            return
        if entry.key in self._queued_app_updates:
            self._queued_app_updates.remove(entry.key)
            msg = f"Removed {entry.name} update from queue."
        else:
            self._queued_app_updates.append(entry.key)
            msg = f"Added {entry.name} update to queue — click PUSH UPDATE TO TV when ready."
        self._say(msg)
        self.app.set_status(msg)
        self._update_kodi_queue_ui()

    def _render_kodi_skins(self) -> None:
        queued_set = set(self._queued_kodi_skins)
        rows = []
        for skin in self._kodi_skins_data:
            addon_id = str(skin.get("addon") or "")
            is_active = bool(skin.get("active"))
            is_installed = bool(skin.get("installed"))
            tv_state = "ACTIVE" if is_active else ("Installed" if is_installed else "Available")
            in_queue = addon_id in queued_set
            rows.append({
                "iid": addon_id,
                "title": str(skin.get("title") or addon_id),
                "style": str(skin.get("description") or ""),
                "repo": str(skin.get("repo_status") or "Official Repo"),
                "tv_state": tv_state,
                "queued": "\u2713 QUEUED" if in_queue else "\u2014",
                "tag": "risk_GREEN" if (in_queue or is_active) else (
                    "normal" if is_installed else "muted"
                ),
            })
        self.kodi_skins_table.set_rows(rows)

    def _update_kodi_queue_ui(self) -> None:
        selected = self.kodi_skins_table.selected_id()
        if selected and selected in self._queued_kodi_skins:
            self.add_skin_update_btn.configure(text="REMOVE FROM UPDATE")
        else:
            self.add_skin_update_btn.configure(text="+ ADD SKIN TO UPDATE")

        parts: List[str] = []
        for app_key in self._queued_app_updates:
            parts.append(f"App: {app_key.title()}")
        for addon_id in self._queued_kodi_skins:
            parts.append(f"Skin: {kodi.SKIN_TITLES.get(addon_id, addon_id)}")
        total = len(parts)
        self.push_update_btn.configure(text=f"PUSH UPDATE TO TV ({total})")
        if total == 0:
            self.queue_summary_label.configure(
                text="Update Queue is empty \u2014 click any skin above and press '+ ADD SKIN TO UPDATE' (or double-click).",
                fg=COLORS["text_dim"],
            )
        else:
            self.queue_summary_label.configure(
                text=f"Update Queue ({total}): " + ", ".join(parts) + " \u2014 ready to push to Fire TV.",
                fg=COLORS["green"],
            )

    def toggle_skin_in_queue(self, addon_id: str) -> None:
        sid = (addon_id or "").strip()
        if not sid:
            return
        title = kodi.SKIN_TITLES.get(sid, sid)
        if sid in self._queued_kodi_skins:
            self._queued_kodi_skins.remove(sid)
            msg = f"Removed {title} from update queue."
        else:
            self._queued_kodi_skins.append(sid)
            msg = f"Added {title} to update queue — click PUSH UPDATE TO TV to push."
        self._render_kodi_skins()
        self._update_kodi_queue_ui()
        self._say(msg)
        self.app.set_status(msg)

    def toggle_selected_skin_in_queue(self) -> None:
        sid = self.kodi_skins_table.selected_id()
        if not sid:
            show_info(self, self.theme, "Select a Kodi skin",
                      "Click a working Kodi skin in the table first, then press '+ ADD SKIN TO UPDATE'.")
            return
        self.toggle_skin_in_queue(sid)

    def clear_update_queue(self) -> None:
        self._queued_kodi_skins.clear()
        self._queued_app_updates.clear()
        self._render_kodi_skins()
        self._update_kodi_queue_ui()
        self._say("Update queue cleared.")

    def refresh_kodi_skins(self) -> None:
        self.kodi_skin_status_label.configure(
            text="Checking official Kodi mirror for top working skins\u2026"
        )
        assistant = getattr(self.app, "assistant", None)
        fetch_fn = getattr(assistant, "fetch", kodi.http_text)

        def done(payload) -> None:
            install, branch, rows = payload
            self._kodi_install = install
            self._kodi_branch = branch
            self._kodi_skins_data = rows
            if install.installed:
                status = f"Kodi {install.version_name} ({branch}) \u2022 {len(rows)} official working skin(s)"
            else:
                status = f"Kodi '{branch}' curated list ({len(rows)} working skins) \u2022 connect Fire TV for live TV status"
            self.kodi_skin_status_label.configure(text=status)
            self._render_kodi_skins()
            self._update_kodi_queue_ui()

        async_call(
            self,
            lambda: kodi.list_working_skins(self.controller.adb, fetch=fetch_fn),
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "Kodi skins refresh failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def push_update_queue_to_tv(self) -> None:
        total = len(self._queued_kodi_skins) + len(self._queued_app_updates)
        if total == 0:
            show_info(self, self.theme, "Update queue is empty",
                      "Add one or more Kodi skins (or a sideloaded app update) to the queue first.")
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to your Fire TV Cube before pushing updates.")
            return

        queued_skins = list(self._queued_kodi_skins)
        queued_apps = list(self._queued_app_updates)
        activate_id = (
            queued_skins[-1]
            if (queued_skins and self.kodi_activate_var.get())
            else ""
        )
        assistant = getattr(self.app, "assistant", None)
        fetch_fn = getattr(assistant, "fetch", kodi.http_text)

        self._set_push_log(
            f"Starting 1-click push to TV ({len(queued_apps)} app update(s), "
            f"{len(queued_skins)} Kodi skin(s))\u2026"
        )

        def emit_line(text: str) -> None:
            self.app.dispatcher.post(lambda t=text: self._append_push_log(t))

        def work():
            app_results: List[str] = []
            app_errors: List[str] = []
            if queued_apps:
                entries, _src = streaming.load_catalog()
                by_key = {e.key: e for e in entries}
                snapshot = self.controller.snapshot
                abis = []
                if snapshot is not None:
                    if snapshot.cpu_abilist:
                        abis = [a.strip() for a in snapshot.cpu_abilist.split(",") if a.strip()]
                    elif snapshot.cpu_abi:
                        abis = [snapshot.cpu_abi]
                for key in queued_apps:
                    entry = by_key.get(key)
                    if entry is None:
                        app_errors.append(f"{key}: not found in catalog")
                        continue
                    emit_line(f"Resolving latest official {entry.name}\u2026")
                    res = streaming.resolve_latest(entry, abis)
                    if not res.ok or not res.url:
                        err = res.note or "no downloadable official APK found"
                        app_errors.append(f"{entry.name}: {err}")
                        emit_line(f"ERROR {entry.name}: {err}")
                        continue
                    target = paths.DOWNLOAD_DIR / (res.filename or f"{entry.key}-latest.apk")
                    if not (target.exists() and target.stat().st_size > 50_000):
                        emit_line(f"Downloading {target.name}\u2026")
                        ok, dl_err = streaming.download(res.url, target)
                        if not ok:
                            app_errors.append(f"{entry.name}: {dl_err}")
                            emit_line(f"ERROR downloading {entry.name}: {dl_err}")
                            continue
                    emit_line(f"Installing {entry.name} to Fire TV\u2026")
                    inst = self.controller.install_apk(target, reinstall=True)
                    if inst.verified:
                        app_results.append(f"{entry.name} {res.version}".strip())
                        emit_line(f"Verified {entry.name} installed.")
                    else:
                        app_errors.append(f"{entry.name}: {inst.detail}")
                        emit_line(f"ERROR installing {entry.name}: {inst.detail}")

            skin_report = None
            if queued_skins:
                skin_report = kodi.push_skin_update_queue(
                    self.controller.adb,
                    queued_skins,
                    activate_skin_id=activate_id,
                    kodi_version=(self._kodi_install.version_name if (self._kodi_install and self._kodi_install.installed) else ""),
                    branch=(self._kodi_branch if (self._kodi_install and self._kodi_install.installed) else ""),
                    download_dir=paths.DOWNLOAD_DIR,
                    backup_dir=paths.BACKUP_DIR,
                    fetch=fetch_fn,
                    progress=emit_line,
                )
            return app_results, app_errors, skin_report

        def done(payload) -> None:
            app_results, app_errors, skin_report = payload
            summary_parts: List[str] = []
            if app_results:
                summary_parts.append("Apps updated: " + ", ".join(app_results))
                self._queued_app_updates = [
                    k for k in self._queued_app_updates
                    if not any(k in r.lower() for r in app_results)
                ]
            if skin_report is not None:
                summary_parts.append(skin_report.summary())
                installed_ids = {aid for aid, _v in skin_report.installed}
                self._queued_kodi_skins = [
                    sid for sid in self._queued_kodi_skins if sid not in installed_ids
                ]
            all_errors = list(app_errors) + (list(skin_report.errors) if skin_report else [])
            if all_errors:
                summary_parts.append("Errors: " + "; ".join(all_errors))
            summary = " | ".join(summary_parts) or "Push finished."
            self._append_push_log("\nDONE: " + summary)
            self._render_kodi_skins()
            self._update_kodi_queue_ui()
            self.app.set_status(summary)
            if not all_errors:
                show_info(self, self.theme, "Update pushed to Fire TV", summary)
                self.refresh_kodi_skins()
                self.app.ui_refresh_inventory(silent=True)
            else:
                show_error(self, self.theme, "Push finished with issues", summary)

        self.app._run(work, done, busy_text="Pushing update queue to Fire TV Cube\u2026")

    # ---------------------------------------------------------------- helpers
    def _say(self, text: str) -> None:
        self.log_label.configure(text=f"{time.strftime('%H:%M:%S')}  {text}")

    def _urls(self) -> List[str]:
        """Add-on URLs from the newest approved backup, if there is one."""
        folder = Path(paths.BACKUP_DIR) / "stremio"
        files = sorted(folder.glob("stremio-*.ab")) if folder.exists() else []
        if not files:
            return []
        payload = stremio.backup_payload(files[-1])
        if not payload:
            return []
        return stremio.extract_addon_urls(text for _name, text
                                          in stremio.prefs_documents(payload))

    def _run(self, work, done) -> None:
        if self._busy:
            self._say("Another Stremio operation is still running.")
            return
        if not self.connected():
            self._say("Connect to the Fire TV Cube first.")
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube before verifying Stremio.")
            return
        self._busy = True
        async_call(self, work, on_success=done, on_error=self._fail,
                   dispatcher=self.app.dispatcher)

    def _fail(self, exc: Exception) -> None:
        self._busy = False
        self._say(f"Error: {exc}")
        show_error(self, self.theme, "Stremio", str(exc))

    # ---------------------------------------------------------------- actions
    def verify_status(self) -> None:
        def work():
            install = stremio.detect(self.controller.adb)
            running = (stremio.is_running(self.controller.adb)
                       if install.installed else False)
            return install, running

        def done(payload) -> None:
            self._busy = False
            install, running = payload
            self.install = install
            text = install.summary()
            text += " Running now." if running else " Not running."
            if install.installed:
                text += (f" Package: {stremio.PACKAGE}."
                         f" Backup allowed: {'yes' if install.allow_backup else 'no'}.")
            self.status_label.configure(
                text=f"{text}  (checked {time.strftime('%H:%M:%S')})")
            self._say(install.summary())

        self._run(work, done)

    def launch(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube first.")
            return
        if not ask_confirm(self, self.theme, "Launch Stremio",
                           "Stremio will open on the television, which interrupts "
                           "whatever is on screen.",
                           ["The app is only started; nothing is changed."],
                           confirm_text="Launch", danger=False,
                           extra_check="I am ready for Stremio to open on the TV"):
            return

        def work():
            return stremio.launch(self.controller.adb)

        def done(payload) -> None:
            self._busy = False
            ok, detail = payload
            self._say(detail)
            (show_info if ok else show_error)(self, self.theme, "Stremio", detail)

        self._run(work, done)

    def backup(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube first.")
            return
        if not ask_confirm(
                self, self.theme, "Back up Stremio",
                "Android will ask on the television for permission to back up "
                "Stremio. Approve it there; the copy stays on this PC.",
                ["Approve 'Back up my data' on the TV when it appears.",
                 "Without that approval Android writes nothing and nothing is changed."],
                confirm_text="Start the backup", danger=False,
                extra_check="I will approve the backup on the television"):
            return

        def work():
            return stremio.run_backup(self.controller.adb,
                                      Path(paths.BACKUP_DIR) / "stremio")

        def done(backup) -> None:
            self._busy = False
            self.last_backup = backup
            self.recovery_label.configure(
                text=f"Recovery: {backup.recovery}. {backup.summary()}")
            self._say(backup.summary())
            if backup.ok:
                show_info(self, self.theme, "Stremio backup", backup.summary())
            else:
                show_error(self, self.theme, "Stremio backup", backup.summary())

        self._run(work, done)

    def verify_addons(self) -> None:
        def work():
            urls = self._urls()
            if not urls:
                return [], "no approved backup yet"
            rows, problems = stremio.build_inventory(urls)
            return rows, "; ".join(problems)

        def done(payload) -> None:
            self._busy = False
            rows, note = payload
            self.rows = rows
            if not rows:
                self.addon_table.set_rows([])
                self.addon_note.configure(
                    text="The add-on list is not readable yet: Stremio keeps it in its "
                         "private data and in the account. Use BACK UP, approve it on "
                         "the TV, then VERIFY ADD-ONS again.")
                self._say("Add-on list unavailable without an approved backup.")
                return
            self.render_addons()
            self.addon_note.configure(text=f"Source: approved backup. {note}".strip())
            self._say(f"{len(rows)} add-on(s) verified.")

        self._run(work, done)

    def render_addons(self) -> None:
        wanted = self.filter_var.get()
        rows = self.rows
        if wanted == "TORRENT":
            rows = [row for row in rows if row.torrent]
        elif wanted in FILTER_CATEGORY:
            rows = [row for row in rows if row.category == FILTER_CATEGORY[wanted]]
        seen_iids = set()
        table_rows = []
        for idx, row in enumerate(rows):
            base_iid = row.addon_id or row.name or f"addon-{idx}"
            iid = base_iid if base_iid not in seen_iids else f"{base_iid}#{idx}"
            seen_iids.add(iid)
            table_rows.append({
                "iid": iid,
                "name": row.name or row.addon_id,
                "version": row.version or "?",
                "category": row.payment_text(),
                "state": "verified" if row.reachable else "unreadable",
                "host": row.host or "\u2014",
                "tag": "normal" if row.reachable else "muted",
            })
        self.addon_table.set_rows(table_rows)

    def verify_torrentio(self) -> None:
        def work():
            return stremio.verify_torrentio(self._urls())

        def done(status) -> None:
            self._busy = False
            self.torrentio = status
            text = status.summary()
            if status.notes:
                text += " " + " ".join(status.notes)
            self.torrentio_label.configure(text=text)
            self._say(status.summary())

        self._run(work, done)

    def torrentio_guidance(self) -> None:
        show_info(
            self, self.theme, "Configuring Torrentio",
            "Torrentio is kept exactly as it is unless you change it.",
            detail=("Free configuration (no paid service):\n"
                    " 1. In Stremio open Add-ons \u2192 Torrentio \u2192 Configure.\n"
                    " 2. Leave every Debrid provider empty.\n"
                    " 3. Install it; Stremio stores the free URL in your account.\n\n"
                    "To remove a paid integration:\n"
                    " 1. Open the same Configure page.\n"
                    " 2. Clear the Real-Debrid / AllDebrid / Premiumize key field.\n"
                    " 3. Install again and confirm Torrentio is still listed.\n"
                    " 4. Return here and press VERIFY TORRENTIO.\n\n"
                    "The manager never asks for, stores or displays a debrid key."),
            width=680, height=430)


    def review_paid(self) -> None:
        if not self.rows:
            show_info(self, self.theme, "Nothing to review",
                      "Verify the add-ons first; the review is built from the real "
                      "inventory.")
            return
        plan = stremio.plan_cleanup(self.rows)
        if not plan.remove:
            self.cleanup_label.configure(text=plan.summary())
            show_info(self, self.theme, "No paid-only add-ons", plan.summary(),
                      detail="\n".join(plan.notes))
            return
        names = [f"{row.name} ({row.addon_id})" for row in plan.remove]
        confirmed = ask_confirm(
            self, self.theme, "Review paid add-ons",
            "These add-ons only work with a paid subscription. Removing them changes "
            "your Stremio account on every signed-in device, and Stremio has no API "
            "this manager may use to delete them, so you remove them in Stremio.",
            names + ["", "Torrentio and every free add-on are kept.",
                     "Unknown add-ons are left untouched."],
            confirm_text="I have reviewed the list", danger=True,
            extra_check="I understand this list affects my whole Stremio account")
        self.cleanup_label.configure(
            text=plan.summary() + ("  Reviewed and acknowledged." if confirmed
                                   else "  Not acknowledged."))

    def check_configuration(self) -> None:
        def work():
            return stremio.verify_torrentio(self._urls())

        def done(status) -> None:
            self._busy = False
            self.torrentio = status
            state = (("a paid debrid integration is configured: "
                      + ", ".join(status.debrid)) if status.debrid
                     else "no paid debrid integration is configured")
            text = (f"Torrentio: {state}. Free operation: "
                    f"{'yes' if status.free_capable else 'not established'}. "
                    f"Resources: {', '.join(status.resources) or 'unknown'}.")
            self.torrentio_label.configure(text=text)
            self._say(text)

        self._run(work, done)

    def export_report(self) -> None:
        def work():
            install = stremio.detect(self.controller.adb)
            urls = self._urls()
            rows, _problems = stremio.build_inventory(urls) if urls else ([], [])
            torrentio = stremio.verify_torrentio(urls)
            folder = Path(paths.BACKUP_DIR).parent / "reports" / "stremio"
            target = folder / f"stremio-report-{time.strftime('%Y%m%d-%H%M%S')}.json"
            return stremio.write_report(rows, target, torrentio=torrentio,
                                        install=install)

        def done(path) -> None:
            self._busy = False
            self._say(f"Report written to {path}")
            show_info(self, self.theme, "Diagnostic report",
                      f"Written to:\n{path}",
                      detail="It contains no API keys or account tokens.")

        self._run(work, done)
