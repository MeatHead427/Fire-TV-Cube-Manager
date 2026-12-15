"""Settings: ADB location, connection defaults, data folders and About."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from ... import paths
from ...adbutil import AdbClient
from ..theme import COLORS
from ..widgets import Card, ScrollFrame, SectionHeading, async_call, show_info
from . import BasePage


class SettingsPage(BasePage):
    title = "Settings"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Settings",
                       "Connection details and where this application stores its files. "
                       "No Windows system settings are modified.").pack(anchor="w")

        adb = Card(body, theme, "Android Debug Bridge (adb.exe)")
        adb.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        row = tk.Frame(adb.body, bg=COLORS["surface"])
        row.pack(fill="x")
        self.adb_var = tk.StringVar(value=str(self.controller.settings.get("adb_path", "")))
        ttk.Entry(row, textvariable=self.adb_var, font=theme.base).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="BROWSE", style="TButton",
                   command=self.browse_adb).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(row, text="DETECT AUTOMATICALLY", style="TButton",
                   command=self.auto_detect).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(row, text="SAVE & TEST", style="Accent.TButton",
                   command=self.save_adb).pack(side="left", padx=(theme.px(8), 0))
        self.adb_status = tk.Label(adb.body, text="", bg=COLORS["surface"],
                                   fg=COLORS["text_muted"], font=theme.small,
                                   anchor="w", justify="left", wraplength=theme.px(980))
        self.adb_status.pack(fill="x", pady=(theme.px(10), 0))
        self.refresh_adb_status()

        connection = Card(body, theme, "Connection defaults")
        connection.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        conn_row = tk.Frame(connection.body, bg=COLORS["surface"])
        conn_row.pack(fill="x")
        tk.Label(conn_row, text="Device address", bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.small).pack(side="left")
        self.host_var = tk.StringVar(value=str(self.controller.settings.get("last_host", "")))
        ttk.Entry(conn_row, textvariable=self.host_var, width=22,
                  font=theme.base).pack(side="left", padx=(theme.px(6), theme.px(14)))
        tk.Label(conn_row, text="Port", bg=COLORS["surface"], fg=COLORS["text_dim"],
                 font=theme.small).pack(side="left")
        self.port_var = tk.StringVar(value=str(self.controller.settings.get("last_port", 5555)))
        ttk.Entry(conn_row, textvariable=self.port_var, width=8,
                  font=theme.base).pack(side="left", padx=(theme.px(6), theme.px(14)))
        ttk.Button(conn_row, text="SAVE", style="TButton",
                   command=self.save_connection).pack(side="left")

        self.auto_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("auto_connect", True)))
        self.monitor_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("monitor_enabled", True)))
        for text, var, key in (
            ("Reconnect to the last device when the application starts", self.auto_var,
             "auto_connect"),
            ("Monitor the connection in the background", self.monitor_var,
             "monitor_enabled"),
        ):
            tk.Checkbutton(
                connection.body, text=text, variable=var, bg=COLORS["surface"],
                fg=COLORS["text"], selectcolor=COLORS["surface_hi"],
                activebackground=COLORS["surface"], activeforeground=COLORS["text"],
                font=theme.base, anchor="w",
                command=(lambda k=key, v=var: self.controller.settings.set(k, bool(v.get())))
            ).pack(fill="x", pady=(theme.px(6), 0))
        data = Card(body, theme, "Data folders")
        data.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        tk.Label(data.body, text=f"Everything is stored in {paths.ROOT}",
                 bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.base,
                 anchor="w").pack(fill="x")
        buttons = tk.Frame(data.body, bg=COLORS["surface"])
        buttons.pack(fill="x", pady=(theme.px(8), 0))
        for label, folder in (("OPEN DATA FOLDER", paths.ROOT),
                              ("INVENTORIES", paths.INVENTORY_DIR),
                              ("EXPORTS", paths.EXPORT_DIR),
                              ("LOG FILE", paths.LOG_DIR)):
            ttk.Button(buttons, text=label, style="Ghost.TButton",
                       command=(lambda f=folder: self.open_folder(f))).pack(
                side="left", padx=(0, theme.px(8)))

        about = Card(body, theme, "About")
        about.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        text = (
            f"{paths.APP_NAME}  {paths.VERSION}\n"
            f"Designer: {paths.DESIGNER} ({paths.HANDLE})\n"
            f"License: {paths.LICENSE_NAME} (Open Source)\n"
            f"Repository: {paths.REPO_URL}\n\n"
            "This application talks to your Fire TV Cube only through ADB commands that "
            "Fire OS already exposes. It never modifies system partitions, never uses root, "
            "never disables signature verification and never changes protected components. "
            "Every change is confirmed first, verified by re-reading the device and recorded "
            "in the change history."
        )
        tk.Label(about.body, text=text, bg=COLORS["surface"], fg=COLORS["text_dim"],
                 font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(980)).pack(anchor="w")

    # ------------------------------------------------------------------ actions
    def on_show(self) -> None:
        self.refresh_adb_status()

    def refresh_adb_status(self) -> None:
        adb = AdbClient(self.controller.settings.get("adb_path", ""))
        if adb.available:
            self.adb_status.configure(
                text=f"Detected: {adb.path}\n{self.controller.adb_version()}")
        else:
            self.adb_status.configure(
                text="adb.exe was not found. Install Android SDK Platform Tools or point "
                     "this field at your existing platform-tools folder.")

    def browse_adb(self) -> None:
        path = filedialog.askopenfilename(
            title="Select adb.exe", filetypes=[("ADB executable", "adb.exe"),
                                                ("All files", "*.*")])
        if path:
            self.adb_var.set(path)

    def auto_detect(self) -> None:
        adb = AdbClient("")
        if adb.available:
            self.adb_var.set(str(adb.path))
            self.adb_status.configure(text=f"Detected: {adb.path}")
        else:
            self.adb_status.configure(
                text="No adb.exe found automatically. Browse to it manually.")

    def save_adb(self) -> None:
        value = self.adb_var.get().strip().strip('"')
        self.controller.set_adb_path(value)
        client = AdbClient(value)
        if client.available:
            self.adb_status.configure(text=f"Testing {client.path}\u2026")
            async_call(
                self,
                client.version,
                on_success=lambda version: self._after_save_adb(client, version),
                on_error=lambda exc: show_info(self, self.theme, "ADB test failed", str(exc)),
                dispatcher=self.app.dispatcher,
            )
        else:
            self.refresh_adb_status()
            show_info(self, self.theme, "ADB not found",
                      "That path does not contain adb.exe.")

    def _after_save_adb(self, client: AdbClient, version) -> None:
        self.refresh_adb_status()
        show_info(self, self.theme, "ADB ready",
                  "The adb path has been saved and tested.",
                  detail=version.combined or "(no output)")

    def save_connection(self) -> None:
        host = self.host_var.get().strip()
        port_text = self.port_var.get().strip()
        try:
            port = int(port_text) if port_text else 5555
        except ValueError:
            show_info(self, self.theme, "Invalid port",
                      "The port must be a number (5555 is the standard for Fire TV).")
            return
        self.controller.settings.set("last_host", host)
        self.controller.settings.set("last_port", port)
        show_info(self, self.theme, "Saved",
                  f"Connection defaults updated: {host or 'no address'}:{port}")

    def open_folder(self, folder: Path) -> None:
        try:
            os.startfile(str(folder))  # noqa: S606 - opening our own data folder
        except OSError as exc:
            show_info(self, self.theme, "Could not open folder", str(exc))
