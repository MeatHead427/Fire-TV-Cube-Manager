"""Device information: every reported property, plus what could not be read."""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import ttk

from ...controller import Event
from ...formatting import human_bytes, human_duration, human_kb
from ..theme import COLORS
from ..widgets import Card, KeyValueGrid, ScrollFrame, SectionHeading, show_info
from . import BasePage

IDENTITY_KEYS = (
    "Reported name", "Manufacturer", "Brand", "Model code", "Model",
    "Hardware generation", "Device codename", "Fire OS", "Android version",
    "Android API level", "Build (display)", "Build (incremental)", "Build fingerprint",
    "CPU architecture", "CPU ABI list", "Board", "Hardware", "Serial (masked)",
    "Uptime", "Collected",
)
RESOURCE_KEYS = ("Total storage", "Used storage", "Available storage",
                 "Storage mount", "Installed RAM", "Available RAM")
NETWORK_KEYS = ("ADB target", "Connection type", "Device IP address", "Interfaces",
                "Wi-Fi network", "Signal strength", "Link speed", "Frequency",
                "This computer")


class DevicePage(BasePage):
    title = "Device Information"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Device information",
                       "Values are read directly from the Fire TV Cube. Anything the device "
                       "does not report is shown as unavailable.").pack(anchor="w")

        toolbar = tk.Frame(body, bg=COLORS["bg"])
        toolbar.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
        ttk.Button(toolbar, text="REFRESH", style="Accent.TButton",
                   command=self.app.ui_refresh_device).pack(side="left")
        ttk.Button(toolbar, text="COPY SUMMARY", style="TButton",
                   command=self.copy_summary).pack(side="left", padx=(theme.px(8), 0))

        identity = Card(body, theme, "Identity")
        identity.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.grid_identity = KeyValueGrid(identity.body, theme, columns=2)
        self.grid_identity.pack(fill="x")
        for key in IDENTITY_KEYS:
            self.grid_identity.add(key, "\u2014", muted=True)

        resources = Card(body, theme, "Storage and memory")
        resources.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.grid_resources = KeyValueGrid(resources.body, theme, columns=2)
        self.grid_resources.pack(fill="x")
        for key in RESOURCE_KEYS:
            self.grid_resources.add(key, "\u2014", muted=True)
        self.storage_bar = ttk.Progressbar(resources.body, style="TProgressbar",
                                           maximum=100, value=0)
        self.storage_bar.pack(fill="x", pady=(theme.px(10), 0))
        self.storage_hint = tk.Label(resources.body, text="Storage usage unavailable",
                                     bg=COLORS["surface"], fg=COLORS["text_muted"],
                                     font=theme.small, anchor="w")
        self.storage_hint.pack(fill="x", pady=(theme.px(4), 0))

        network = Card(body, theme, "Network")
        network.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.grid_network = KeyValueGrid(network.body, theme, columns=2)
        self.grid_network.pack(fill="x")
        for key in NETWORK_KEYS:
            self.grid_network.add(key, "\u2014", muted=True)

        missing = Card(body, theme, "Not reported by this device")
        missing.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        self.missing_label = tk.Label(
            missing.body, text="Nothing yet \u2014 refresh to read the device.",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.base,
            justify="left", anchor="w", wraplength=theme.px(980))
        self.missing_label.pack(anchor="w")
    # ------------------------------------------------------------------ render
    def on_show(self) -> None:
        self.render()

    def on_event(self, event, payload=None) -> None:
        if event in (Event.DEVICE, Event.STATE):
            self.render()

    def render(self) -> None:
        snapshot = self.snapshot
        controller = self.controller
        if snapshot is None:
            for grid, keys in ((self.grid_identity, IDENTITY_KEYS),
                               (self.grid_resources, RESOURCE_KEYS),
                               (self.grid_network, NETWORK_KEYS)):
                for key in keys:
                    grid.set(key, "\u2014", muted=True)
            self.storage_bar.configure(value=0)
            self.storage_hint.configure(text="Connect to a Fire TV Cube to read storage.")
            self.missing_label.configure(
                text="Not connected. Press CONNECT on the dashboard first.")
            return

        collected = time.strftime("%Y-%m-%d %H:%M:%S",
                                  time.localtime(snapshot.collected_at))
        identity = {
            "Reported name": snapshot.name or "Not reported",
            "Manufacturer": snapshot.manufacturer or "Not reported",
            "Brand": snapshot.brand or "Not reported",
            "Model code": snapshot.model_code or "Not reported",
            "Model": snapshot.model_title,
            "Hardware generation": snapshot.generation or "Not identified",
            "Device codename": snapshot.codename or "Not reported",
            "Fire OS": (snapshot.fire_os or "Unknown")
                        + (" (derived from API level)" if snapshot.fire_os_derived else ""),
            "Android version": snapshot.android_version or "Not reported",
            "Android API level": str(snapshot.api_level) if snapshot.api_level
                                 else "Not reported",
            "Build (display)": snapshot.build_display or "Not reported",
            "Build (incremental)": snapshot.build_incremental or "Not reported",
            "Build fingerprint": snapshot.build_fingerprint or "Not reported",
            "CPU architecture": snapshot.cpu_abi or "Not reported",
            "CPU ABI list": snapshot.cpu_abilist or "Not reported",
            "Board": snapshot.board or "Not reported",
            "Hardware": snapshot.hardware or "Not reported",
            "Serial (masked)": snapshot.serial_masked or "Not exposed",
            "Uptime": human_duration(snapshot.uptime_seconds),
            "Collected": collected,
        }
        unknown = ("Not reported", "Unknown", "Not exposed", "Not identified", "Unavailable")
        for key, value in identity.items():
            self.grid_identity.set(key, value, muted=value in unknown)

        resources = {
            "Total storage": human_bytes(snapshot.storage_total_bytes),
            "Used storage": human_bytes(snapshot.storage_used_bytes),
            "Available storage": human_bytes(snapshot.storage_avail_bytes),
            "Storage mount": snapshot.storage_mount or "Not reported",
            "Installed RAM": human_kb(snapshot.ram_total_kb),
            "Available RAM": human_kb(snapshot.ram_available_kb),
        }
        for key, value in resources.items():
            self.grid_resources.set(key, value, muted=value in unknown)

        percent = snapshot.storage_percent
        if percent is None:
            self.storage_bar.configure(value=0)
            self.storage_hint.configure(text="Storage usage could not be measured.")
        else:
            self.storage_bar.configure(value=percent)
            self.storage_hint.configure(
                text=f"{percent:.1f}% of {human_bytes(snapshot.storage_total_bytes)} used "
                     f"\u2014 {human_bytes(snapshot.storage_avail_bytes)} available")

        interfaces = ", ".join(f"{name}: {ip}" for name, ip in snapshot.interfaces
                               if not ip.startswith("127.")) or "Not reported"
        network = {
            "ADB target": controller.adb.serial or "Not connected",
            "Connection type": snapshot.connection_type or "Unknown",
            "Device IP address": snapshot.ip_address or "Not reported",
            "Interfaces": interfaces,
            "Wi-Fi network": snapshot.wifi_ssid or "Not reported",
            "Signal strength": snapshot.wifi_rssi or "Not reported",
            "Link speed": snapshot.wifi_link_speed or "Not reported",
            "Frequency": snapshot.wifi_frequency or "Not reported",
            "This computer": controller.local_network_summary(),
        }
        for key, value in network.items():
            self.grid_network.set(key, value, muted=value in unknown)

        lines = list(snapshot.unsupported) + list(snapshot.errors)
        text = ("\n".join("\u2022  " + line for line in lines) if lines
                else "Every requested measurement was reported by this device.")
        self.missing_label.configure(text=text)
    # ----------------------------------------------------------------- actions
    def copy_summary(self) -> None:
        snapshot = self.snapshot
        if snapshot is None:
            show_info(self, self.theme, "Nothing to copy",
                      "Connect to the Fire TV Cube first.")
            return
        rows = [
            ("Model", snapshot.model_title),
            ("Model code", snapshot.model_code),
            ("Fire OS", snapshot.fire_os + (" (derived)" if snapshot.fire_os_derived else "")),
            ("Android version", snapshot.android_version),
            ("API level", str(snapshot.api_level)),
            ("Build", snapshot.build_display or snapshot.build_incremental),
            ("CPU", snapshot.cpu_abi),
            ("RAM", human_kb(snapshot.ram_total_kb)),
            ("Storage", f"{human_bytes(snapshot.storage_used_bytes)} used of "
                        f"{human_bytes(snapshot.storage_total_bytes)}"),
            ("IP", snapshot.ip_address),
            ("Uptime", human_duration(snapshot.uptime_seconds)),
            ("Serial", snapshot.serial_masked),
        ]
        text = "Fire TV Cube Manager \u2014 device summary\n" + "=" * 52 + "\n"
        text += "\n".join(f"{key}: {value}" for key, value in rows)
        self.clipboard_clear()
        self.clipboard_append(text)
        show_info(self, self.theme, "Copied",
                  "The device summary has been copied to the clipboard.")
