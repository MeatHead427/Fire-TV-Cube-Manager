"""Dashboard: connection state, headline device facts and quick actions."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ... import cleaner
from ...controller import ConnectionState, Event
from ...formatting import human_bytes, human_duration, human_kb
from ..theme import COLORS
from ..widgets import (Card, KeyValueGrid, ScrollFrame, SectionHeading, StatTile,
                       StatusPill, show_info)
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
    "    \u2022 Click FIND MY FIRE TV CUBE (or CONNECT), pick your device, then tick "
    "'Always allow from this computer' and press Allow on the TV prompt.\n\n"
    "Tip: Your PC and Fire TV must be on the same Wi-Fi/LAN network (not a guest Wi-Fi). "
    "Nothing changes on your device until you review and confirm an action."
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
                       "Everything about your Fire TV Cube in one place.").pack(anchor="w")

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

        # -------------------------------------------------------- connection
        conn = Card(body, theme, "Connection")
        conn.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        row = tk.Frame(conn.body, bg=COLORS["surface"])
        row.pack(fill="x")
        self.pill = StatusPill(row, theme)
        self.pill.pack(side="left")
        self.conn_hint = tk.Label(row, text="Not connected to a Fire TV Cube or Fire TV Stick.",
                                  bg=COLORS["surface"], fg=COLORS["text_dim"],
                                  font=theme.base, anchor="w", justify="left",
                                  wraplength=theme.px(560))
        self.conn_hint.pack(side="left", padx=(theme.px(14), 0), fill="x", expand=True)

        buttons = tk.Frame(conn.body, bg=COLORS["surface"])
        buttons.pack(fill="x", pady=(theme.px(12), 0))
        self.btn_connect = ttk.Button(buttons, text="CONNECT", style="Accent.TButton",
                                      command=self.app.ui_connect)
        self.btn_disconnect = ttk.Button(buttons, text="DISCONNECT", style="Ghost.TButton",
                                         command=self.app.ui_disconnect)
        self.btn_find = ttk.Button(buttons, text="FIND MY FIRE TV CUBE", style="TButton",
                                   command=self.app.ui_find_device)
        self.btn_refresh = ttk.Button(buttons, text="REFRESH", style="TButton",
                                      command=self.app.ui_refresh_all)
        self.btn_dev_guide = ttk.Button(
            buttons, text="DEVELOPER MODE GUIDE", style="Ghost.TButton",
            command=self._show_dev_mode_guide)
        for button in (self.btn_connect, self.btn_disconnect, self.btn_find,
                       self.btn_refresh, self.btn_dev_guide):
            button.pack(side="left", padx=(0, theme.px(8)))

        self.adb_label = tk.Label(conn.body, text="", bg=COLORS["surface"],
                                  fg=COLORS["text_muted"], font=theme.small, anchor="w",
                                  justify="left")
        self.adb_label.pack(fill="x", pady=(theme.px(10), 0))

        # ----------------------------------------------------------- summary
        summary = Card(body, theme, "Device summary")
        summary.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.grid_info = KeyValueGrid(summary.body, theme, bg=COLORS["surface"], columns=2)
        self.grid_info.pack(fill="x")
        for key in SUMMARY_KEYS:
            self.grid_info.add(key, "\u2014", muted=True)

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
        # ----------------------------------------------------------- help card
        self.help_card = Card(
            body, theme,
            "How to Enable Developer Mode & Connect (Fire TV Cube / Fire TV Stick)")
        self.help_card.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        tk.Label(self.help_card.body, text=DEVELOPER_MODE_GUIDE, bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(980)).pack(anchor="w")

    # ------------------------------------------------------------------ render
    def _show_dev_mode_guide(self) -> None:
        show_info(
            self.app, self.theme,
            "How to Enable Developer Mode (Fire TV Cube & Fire TV Stick)",
            DEVELOPER_MODE_GUIDE,
        )
    def _on_quick_preset_changed(self, _event=None) -> None:
        preset = cleaner.get_preset(self.quick_clean_var.get())
        self.quick_clean_desc.configure(text=preset.description)
        self.controller.settings.set("clean_preset", preset.key)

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
            self.help_card.pack_forget()
        else:
            self.help_card.pack(fill="x", padx=self.page_padding(),
                                pady=(0, self.theme.px(20)))

        snapshot = controller.snapshot
        inventory = controller.inventory
        if snapshot is None:
            self.tile_device.set("\u2014", "Not connected")
            self.tile_os.set("\u2014", "Version unknown")
            self.tile_storage.set("\u2014", "Available space")
            self.tile_apps.set("\u2014", "Installed packages")
            for key in SUMMARY_KEYS:
                self.grid_info.set(key, "\u2014", muted=True)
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
