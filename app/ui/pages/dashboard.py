"""Dashboard: connection state, headline device facts and quick actions."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ... import cleaner
from ...controller import ConnectionState, Event
from ...formatting import human_bytes, human_duration, human_kb
from ..theme import COLORS
from ..widgets import (Card, DataTable, Dialog, KeyValueGrid, MeterRow,
                       ScrollFrame, SectionHeading, StatTile, StatusPill,
                       show_info)
from . import BasePage

SUMMARY_KEYS = (
    "Device name", "Model", "Hardware generation", "Fire OS version",
    "Android API level", "Firmware build", "CPU architecture", "Installed RAM",
    "Total storage", "Used storage", "Available storage", "IP address",
    "Connection status", "Device uptime", "Network", "Serial (masked)",
)

DEVELOPER_MODE_GUIDE = (
    "Follow these steps once on your Fire TV Cube or Fire TV Stick (all generations):\n\n"
    "1.  Unlock Developer Mode (hidden by default on Fire OS 7 / 8):\n"
    "    \u2022 Open  Settings \u2192 My Fire TV  (or Device & Software) \u2192 About.\n"
    "    \u2022 Highlight your device name (Fire TV Cube / Fire TV Stick) and press "
    "Select (center button) 7 times quickly until you see 'No need, you are already a developer.'\n\n"
    "2.  Enable ADB Debugging:\n"
    "    \u2022 Press Back once and open the new  Developer Options  menu.\n"
    "    \u2022 Turn  ADB Debugging  ON.\n"
    "    \u2022 Optional: enable  Install unknown apps  only if you also sideload via TV apps.\n\n"
    "3.  Find Your IP Address (optional \u2014 auto-discovery also scans your LAN):\n"
    "    \u2022 Open  Settings \u2192 My Fire TV \u2192 About \u2192 Network  (for example 192.168.1.50).\n\n"
    "4.  Connect & Approve on TV:\n"
    "    \u2022 Click FIND MY FIRE TV (or CONNECT), pick your device, then tick "
    "'Always allow from this computer' and press Allow on the TV prompt.\n\n"
    "Tip: Your PC and Fire TV must be on the same Wi-Fi/LAN network (not a guest Wi-Fi). "
    "Nothing changes on your device until you review and confirm an action."
)

DEVELOPER_MODE_SUMMARY = (
    "1. Unlock Developer Mode (Fire OS 7 / 8):\n"
    "   Settings \u2192 My Fire TV \u2192 About \u2192 highlight Fire TV Cube / Stick "
    "and press Select (center button) 7\u00d7 quickly.\n\n"
    "2. Turn on ADB Debugging:\n"
    "   Press Back \u2192 Developer Options \u2192 ADB Debugging ON.\n\n"
    "3. Same Wi-Fi / LAN & Approve on TV:\n"
    "   Click FIND MY FIRE TV on the left (or check IP under My Fire TV "
    "\u2192 About \u2192 Network), then press Allow on the TV prompt."
)


class DashboardPage(BasePage):
    title = "Dashboard"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        body.configure(bg=COLORS["bg"])

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Dashboard",
                       "Everything about your Fire TV Cube or Fire TV Stick in one place.").pack(
            anchor="w")

        # ---------------------------------------------------------- stat row
        stats = tk.Frame(body, bg=COLORS["bg"])
        stats.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        for index in range(4):
            stats.grid_columnconfigure(index, weight=1, uniform="stat")
        self.tile_device = StatTile(stats, theme, "Device", "\u2014", "Not connected")
        self.tile_os = StatTile(stats, theme, "Fire OS", "\u2014", "Version unknown")
        self.tile_storage = StatTile(stats, theme, "Storage free", "\u2014",
                                     "Available space")
        self.tile_apps = StatTile(stats, theme, "Applications", "\u2014",
                                  "Installed packages")
        for index, tile in enumerate((self.tile_device, self.tile_os,
                                      self.tile_storage, self.tile_apps)):
            tile.grid(row=0, column=index, sticky="nsew",
                      padx=(0 if index == 0 else theme.px(10), 0))

        # -------------------------------------------- connection + dev mode strip
        conn_strip = tk.Frame(body, bg=COLORS["bg"])
        conn_strip.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        conn_strip.grid_columnconfigure(0, weight=5, uniform="conn_pair")
        conn_strip.grid_columnconfigure(1, weight=5, uniform="conn_pair")
        conn_strip.grid_rowconfigure(0, weight=1)

        self.conn_card = Card(conn_strip, theme, "Connection")
        self.conn_card.grid(row=0, column=0, sticky="nsew")
        row = tk.Frame(self.conn_card.body, bg=COLORS["surface"])
        row.pack(fill="x")
        self.pill = StatusPill(row, theme)
        self.pill.pack(side="left")
        self.conn_hint = tk.Label(row, text="Not connected to a Fire TV Cube or Fire TV Stick.",
                                  bg=COLORS["surface"], fg=COLORS["text_dim"],
                                  font=theme.base, anchor="w", justify="left",
                                  wraplength=theme.px(300))
        self.conn_hint.pack(side="left", padx=(theme.px(12), 0), fill="x", expand=True)
        row.bind(
            "<Configure>",
            lambda e: self.conn_hint.configure(
                wraplength=max(theme.px(160), e.width - self.pill.winfo_reqwidth() - theme.px(24))
            ),
        )

        btn_row_1 = tk.Frame(self.conn_card.body, bg=COLORS["surface"])
        btn_row_1.pack(fill="x", pady=(theme.px(12), 0))
        self.btn_connect = ttk.Button(btn_row_1, text="CONNECT", style="Accent.TButton",
                                      command=self.app.ui_connect)
        self.btn_find = ttk.Button(btn_row_1, text="FIND MY FIRE TV", style="TButton",
                                   command=self.app.ui_find_device)
        self.btn_disconnect = ttk.Button(btn_row_1, text="DISCONNECT", style="Ghost.TButton",
                                         command=self.app.ui_disconnect)
        for button in (self.btn_connect, self.btn_find, self.btn_disconnect):
            button.pack(side="left", padx=(0, theme.px(8)))

        btn_row_2 = tk.Frame(self.conn_card.body, bg=COLORS["surface"])
        btn_row_2.pack(fill="x", pady=(theme.px(8), 0))
        self.btn_refresh = ttk.Button(btn_row_2, text="REFRESH", style="TButton",
                                      command=self.app.ui_refresh_all)
        self.btn_check_sl_updates = ttk.Button(
            btn_row_2, text="CHECK SIDELOADED UPDATES", style="TButton",
            command=self._open_sideload_updates)
        self.btn_clone_fire_tv = ttk.Button(
            btn_row_2, text="CLONE FIRE TV", style="Success.TButton",
            command=self._open_clone_dialog)
        self.btn_dev_guide = ttk.Button(
            btn_row_2, text="DEVELOPER MODE GUIDE", style="Ghost.TButton",
            command=self._show_dev_mode_guide)
        for button in (self.btn_refresh, self.btn_check_sl_updates,
                       self.btn_clone_fire_tv, self.btn_dev_guide):
            button.pack(side="left", padx=(0, theme.px(8)))

        self.adb_label = tk.Label(self.conn_card.body, text="", bg=COLORS["surface"],
                                  fg=COLORS["text_muted"], font=theme.small, anchor="w",
                                  justify="left", wraplength=theme.px(420))
        self.adb_label.pack(fill="x", pady=(theme.px(10), 0))
        self.conn_card.body.bind(
            "<Configure>",
            lambda e: self.adb_label.configure(
                wraplength=max(theme.px(220), e.width - theme.px(12))
            ),
        )

        self.help_card = Card(
            conn_strip, theme, "Enable Developer Mode (Fire TV Cube / Stick)")
        self.help_card.grid(row=0, column=1, sticky="nsew", padx=(theme.px(12), 0))
        self.help_label = tk.Label(
            self.help_card.body, text=DEVELOPER_MODE_SUMMARY, bg=COLORS["surface"],
            fg=COLORS["text_dim"], font=theme.small, justify="left", anchor="w",
            wraplength=theme.px(420))
        self.help_label.pack(fill="both", expand=True, anchor="nw")
        self.help_card.body.bind(
            "<Configure>",
            lambda e: self.help_label.configure(
                wraplength=max(theme.px(240), e.width - theme.px(12))
            ),
        )

        # ----------------------------------------------------------- summary
        summary = Card(body, theme, "Device summary")
        summary.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.grid_info = KeyValueGrid(summary.body, theme, bg=COLORS["surface"], columns=2)
        self.grid_info.pack(fill="x")
        for key in SUMMARY_KEYS:
            self.grid_info.add(key, "\u2014", muted=True)

        # -------------------------------------------- TV Optimizer quick strip
        opt_card = Card(
            body, theme, "TV Optimizer Quick Strip",
            "Live meters & 1-click buffering fixes",
            accent_color=COLORS["green"],
        )
        opt_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        opt_meters = tk.Frame(opt_card.body, bg=COLORS["surface"])
        opt_meters.pack(fill="x", pady=(0, theme.px(10)))
        opt_meters.grid_columnconfigure(0, weight=1, uniform="dash_meter")
        opt_meters.grid_columnconfigure(1, weight=1, uniform="dash_meter")
        self.dash_ram_meter = MeterRow(opt_meters, theme, "Memory (RAM)")
        self.dash_ram_meter.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(10)))
        self.dash_storage_meter = MeterRow(opt_meters, theme, "Internal storage (/data)")
        self.dash_storage_meter.grid(row=0, column=1, sticky="ew", padx=(theme.px(10), 0))

        opt_btns = tk.Frame(opt_card.body, bg=COLORS["surface"])
        opt_btns.pack(fill="x")
        ttk.Button(
            opt_btns, text="FIX MY BUFFERING", style="Success.TButton",
            command=lambda: self.app.open_optimizer("fix_buffering"),
        ).pack(side="left")
        ttk.Button(
            opt_btns, text="OPEN TV OPTIMIZER", style="Accent.TButton",
            command=lambda: self.app.show_page("optimizer"),
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            opt_btns, text="VPN & SPEED CHECK", style="TButton",
            command=lambda: self.app.open_optimizer("network"),
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            opt_btns, text="VIRTUAL REMOTE", style="Ghost.TButton",
            command=lambda: self.app.show_page("tools"),
        ).pack(side="left", padx=(theme.px(8), 0))

        # ------------------------------------------- Favorite Apps launch dock
        dock_card = Card(
            body, theme, "Favorite Apps Quick-Launch Dock",
            "One-click remote launch",
            accent_color=COLORS["cyan"],
        )
        dock_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        dock_top = tk.Frame(dock_card.body, bg=COLORS["surface"])
        dock_top.pack(fill="x")
        self.dock_frame = tk.Frame(dock_top, bg=COLORS["surface"])
        self.dock_frame.pack(side="left", fill="x", expand=True)
        ttk.Button(
            dock_top, text="EDIT FAVORITES", style="Ghost.TButton",
            command=self._edit_favorites,
        ).pack(side="right", padx=(theme.px(8), 0))
        self._render_dock()

        # ------------------------------------------------------ clean my fire tv
        clean_card = Card(body, theme, "Clean My Fire TV",
                          "Automated bloatware, telemetry and paid-service cleanup")
        clean_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        clean_row = tk.Frame(clean_card.body, bg=COLORS["surface"])
        clean_row.pack(fill="x")
        saved_key = str(self.controller.settings.get("clean_preset", "recommended")
                        or "recommended")
        initial_preset = cleaner.get_preset(saved_key)
        self.quick_clean_var = tk.StringVar(value=initial_preset.label)
        self.quick_clean_combo = ttk.Combobox(
            clean_row,
            textvariable=self.quick_clean_var,
            values=[p.label for p in cleaner.CLEAN_PRESETS],
            state="readonly",
            width=52,
            font=theme.base,
        )
        self.quick_clean_combo.pack(side="left", fill="x", expand=True)
        self.quick_clean_combo.bind("<<ComboboxSelected>>", self._on_quick_preset_changed)
        ttk.Button(clean_row, text="CLEAN MY FIRE TV", style="Accent.TButton",
                   command=self._run_quick_clean).pack(side="left", padx=(theme.px(10), 0))
        ttk.Button(clean_row, text="OPEN CLEAN & OPTIMIZE", style="Ghost.TButton",
                   command=lambda: self.app.show_page("cleanup")).pack(
            side="left", padx=(theme.px(8), 0))
        self.quick_clean_desc = tk.Label(
            clean_card.body, text=initial_preset.description,
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(960))
        self.quick_clean_desc.pack(fill="x", pady=(theme.px(8), 0))

        # ------------------------------------------------------ quick actions
        actions = Card(body, theme, "Quick actions")
        actions.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        grid = tk.Frame(actions.body, bg=COLORS["surface"])
        grid.pack(fill="x")
        entries = [
            ("TV OPTIMIZER", "optimizer"),
            ("TALK TO MANAGER", "manager"),
            ("SIDELOAD APPS", "sideload"),
            ("MANAGE STREMIO", "stremio"),
            ("CLEAN & OPTIMIZE", "cleanup"),
            ("INSTALLED APPLICATIONS", "apps"),
            ("STORAGE MANAGEMENT", "storage"),
            ("DEVICE INFORMATION", "device"),
            ("DEVICE TOOLS", "tools"),
            ("CHANGE HISTORY", "history"),
        ]
        for index, (label, page) in enumerate(entries):
            grid.grid_columnconfigure(index % 3, weight=1, uniform="qa")
            ttk.Button(grid, text=label, style="TButton",
                       command=(lambda p=page: self.app.show_page(p))).grid(
                row=index // 3, column=index % 3, sticky="ew",
                padx=(0, theme.px(8)), pady=theme.px(4))

    # ------------------------------------------------------------------ render
    def _show_dev_mode_guide(self) -> None:
        show_info(
            self.app, self.theme,
            "How to Enable Developer Mode (Fire TV Cube & Fire TV Stick)",
            DEVELOPER_MODE_GUIDE,
        )

    def _open_sideload_updates(self) -> None:
        self.app.show_page("stremio")
        page = self.app._pages.get("stremio")
        if page is None or not hasattr(page, "check_sideloaded_updates"):
            return
        if self.controller.inventory is not None and self.controller.adb.serial:
            page.check_sideloaded_updates()
        else:
            show_info(
                self, self.theme, "Scan device first",
                "Connect to your Fire TV Stick or Fire TV Cube and press SCAN DEVICE "
                "before checking for sideloaded app updates.",
                detail="Update checks only run when you click CHECK FOR UPDATES, "
                       "and updates are applied one app at a time.",
            )

    def _open_clone_dialog(self) -> None:
        from .clone_dialog import CloneFireTvDialog

        CloneFireTvDialog(self, self.app)
    def _on_quick_preset_changed(self, _event=None) -> None:
        preset = cleaner.get_preset(self.quick_clean_var.get())
        self.quick_clean_desc.configure(text=preset.description)
        self.controller.settings.set("clean_preset", preset.key)

    def _render_dock(self) -> None:
        for child in self.dock_frame.winfo_children():
            child.destroy()
        favorites = self.controller.favorite_packages()
        for pkg_name, label in favorites:
            ttk.Button(
                self.dock_frame, text=label, style="Chip.TButton",
                command=lambda p=pkg_name: self._launch_favorite(p),
            ).pack(side="left", padx=(0, self.theme.px(6)), pady=self.theme.px(2))

    def _launch_favorite(self, package: str) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube to launch apps.")
            return
        self.app.run_package_action(package, "open")

    def _edit_favorites(self) -> None:
        pkgs = [
            p for p in self.packages()
            if p.enabled and not p.uninstalled_for_user
        ]
        if not pkgs:
            show_info(self, self.theme, "No app list yet",
                      "Connect and refresh Installed Apps first to pick custom favorites.")
            return
        dialog = FavoritesDialog(self, self.theme, pkgs, self.controller)
        chosen = dialog.show()
        if chosen is not None:
            self.controller.settings.set("favorite_apps", chosen)
            self._render_dock()

    def _run_quick_clean(self) -> None:
        preset = cleaner.get_preset(self.quick_clean_var.get())
        self.app.open_clean_fire_tv(preset.key)

    def on_show(self) -> None:
        saved_key = str(self.controller.settings.get("clean_preset", "recommended")
                        or "recommended")
        preset = cleaner.get_preset(saved_key)
        if self.quick_clean_var.get() != preset.label:
            self.quick_clean_var.set(preset.label)
            self.quick_clean_desc.configure(text=preset.description)
        self.render()
        if self.connected() and self.controller.snapshot is None:
            self.app.ui_refresh_all(silent=True)

    def on_event(self, event, payload=None) -> None:
        if event in (Event.STATE, Event.DEVICE, Event.INVENTORY, Event.MESSAGE):
            self.render()

    def render(self) -> None:
        controller = self.controller
        state = controller.state
        colors = {
            ConnectionState.CONNECTED: COLORS["green"],
            ConnectionState.CONNECTING: COLORS["yellow"],
            ConnectionState.UNAUTHORIZED: COLORS["yellow"],
            ConnectionState.DISCONNECTED: COLORS["red"],
            ConnectionState.ERROR: COLORS["red"],
        }
        self.pill.set(state.label, colors.get(state, COLORS["gray"]))
        self.conn_hint.configure(
            text=controller.message or "Not connected to a Fire TV Cube or Fire TV Stick.")
        self.adb_label.configure(
            text=f"ADB: {controller.adb_path or 'not found'}    |    "
                 f"{controller.adb_version()}")
        self.btn_connect.configure(
            state="normal" if state in (ConnectionState.DISCONNECTED,
                                        ConnectionState.ERROR) else "disabled")
        self.btn_disconnect.configure(
            state="normal" if state != ConnectionState.DISCONNECTED else "disabled")
        if state == ConnectionState.CONNECTED:
            self.help_card.grid_remove()
            self.conn_card.grid_configure(columnspan=2)
        else:
            self.conn_card.grid_configure(columnspan=1)
            self.help_card.grid(
                row=0, column=1, sticky="nsew", padx=(self.theme.px(12), 0))

        snapshot = controller.snapshot
        inventory = controller.inventory
        if snapshot is None:
            self.tile_device.set("\u2014", "Not connected")
            self.tile_os.set("\u2014", "Version unknown")
            self.tile_storage.set("\u2014", "Available space")
            self.tile_apps.set("\u2014", "Installed packages")
            self.dash_ram_meter.set(None, "\u2014", "Not connected")
            self.dash_storage_meter.set(None, "\u2014", "Not connected")
            for key in SUMMARY_KEYS:
                self.grid_info.set(key, "\u2014", muted=True)
            self._render_dock()
            return

        self.tile_device.set(snapshot.model_title,
                             snapshot.generation or "Generation not reported")
        os_label = snapshot.fire_os or "Unknown"
        if " (" in os_label:          # keep the tile readable, build goes in the hint
            os_label = os_label.split(" (", 1)[0]
        self.tile_os.set(os_label,
                         "Derived from Android API" if snapshot.fire_os_derived
                         else f"Build {snapshot.build_incremental or 'not reported'}")
        percent = snapshot.storage_percent
        used_hint = f"{percent:.0f}% used" if percent is not None else "Usage unknown"
        self.tile_storage.set(
            human_bytes(snapshot.storage_avail_bytes),
            f"free of {human_bytes(snapshot.storage_total_bytes)} ({used_hint})")
        if inventory is not None:
            counts = inventory.counts()
            self.tile_apps.set(str(counts["total"]),
                               f"{counts['user']} user  \u2022  {counts['system']} system")
        else:
            self.tile_apps.set("\u2014", "Refresh to load")

        rows = {
            "Device name": snapshot.display_name,
            "Model": snapshot.model_title,
            "Hardware generation": snapshot.generation or "Not reported",
            "Fire OS version": (snapshot.fire_os or "Unknown")
                                + (" (derived)" if snapshot.fire_os_derived else ""),
            "Android API level": str(snapshot.api_level) if snapshot.api_level
                                 else "Not reported",
            "Firmware build": (snapshot.build_display or snapshot.build_incremental
                               or "Not reported"),
            "CPU architecture": snapshot.cpu_abi or "Not reported",
            "Installed RAM": human_kb(snapshot.ram_total_kb),
            "Total storage": human_bytes(snapshot.storage_total_bytes),
            "Used storage": human_bytes(snapshot.storage_used_bytes),
            "Available storage": human_bytes(snapshot.storage_avail_bytes),
            "IP address": snapshot.ip_address or "Not reported",
            "Connection status": controller.state.label,
            "Device uptime": human_duration(snapshot.uptime_seconds),
            "Network": snapshot.connection_type or "Unknown",
            "Serial (masked)": snapshot.serial_masked or "Not exposed",
        }
        unknown = ("Not reported", "Unknown", "Not exposed", "Unavailable")
        for key, value in rows.items():
            self.grid_info.set(key, value, muted=value in unknown)

        # Update live dashboard telemetry meters.
        if snapshot.ram_total_kb and snapshot.ram_available_kb is not None:
            used_pct = ((snapshot.ram_total_kb - snapshot.ram_available_kb)
                        / snapshot.ram_total_kb) * 100.0
            self.dash_ram_meter.set(
                used_pct,
                f"{human_kb(snapshot.ram_available_kb)} free",
                f"{used_pct:.0f}% used of {human_kb(snapshot.ram_total_kb)}",
            )
        self.dash_storage_meter.set(
            snapshot.storage_percent,
            f"{human_bytes(snapshot.storage_avail_bytes)} free",
            f"of {human_bytes(snapshot.storage_total_bytes)} ({used_hint})",
        )
        self._render_dock()


class FavoritesDialog(Dialog):
    """Picker for pinning favorite Fire TV apps to the quick-launch dock."""

    def __init__(self, parent, theme, packages, controller):
        super().__init__(parent, theme, "Edit Favorite Apps Dock",
                         width=720, height=560, resizable=True)
        saved = set(str(p).strip() for p in (controller.settings.get("favorite_apps", []) or []))
        tk.Label(
            self.body,
            text="Tick the apps you want pinned to the Favorite Apps Quick-Launch Dock "
                 "on the Dashboard and Device Tools screens.",
            bg=COLORS["bg"], fg=COLORS["text_dim"], font=theme.base,
            justify="left", anchor="w", wraplength=theme.px(660),
        ).pack(fill="x", pady=(0, theme.px(8)))

        rows = [{
            "iid": pkg.name,
            "checked": pkg.name in saved,
            "name": pkg.display_label,
            "package": pkg.name,
            "type": pkg.location_label,
            "tag": "normal",
        } for pkg in sorted(packages, key=lambda p: p.label.lower())]

        self.table = DataTable(
            self.body,
            [("name", "Application", 230, "w"),
             ("package", "Package name", 290, "w"),
             ("type", "Type", 120, "w")],
            theme, check_column=True, height=14,
        )
        self.table.pack(fill="both", expand=True)
        self.table.set_rows(rows)

        ttk.Button(self.footer, text="SAVE FAVORITES", style="Accent.TButton",
                   command=self._save).pack(side="right")
        ttk.Button(self.footer, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(0, theme.px(8)))

    def _save(self) -> None:
        self.result = list(self.table.checked_ids())
        self.destroy()
