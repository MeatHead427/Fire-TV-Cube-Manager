"""TV Optimizer page: Fix My Buffering, live telemetry, VPN/speed tools, whitelist & schedule."""

from __future__ import annotations

import datetime as _dt
import tkinter as tk
import webbrowser
from tkinter import ttk
from typing import List, Optional

from ... import optimizer
from ...controller import Event
from ...formatting import human_bytes
from ..theme import COLORS
from ..widgets import (Card, DataTable, MeterRow, ScrollFrame, SectionHeading,
                       StatTile, async_call, show_error, show_info)
from . import BasePage

INTERVAL_OPTIONS = (
    ("Every 6 hours", 6),
    ("Every 12 hours", 12),
    ("Every 24 hours", 24),
)


class OptimizerPage(BasePage):
    title = "TV Optimizer"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body
        body.configure(bg=COLORS["bg"])

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(
            header, theme, "TV Optimizer",
            "Remote-ADB buffering fixes, live telemetry, VPN/DNS checks, speed & ping "
            "tests, app whitelist, and scheduled maintenance for your Fire TV Cube."
        ).pack(anchor="w")

        # ---------------------------------------- Hero: Fix My Buffering + Telemetry
        hero = Card(
            body, theme,
            "Fix My Buffering & Live Telemetry",
            "Remote ADB \u2022 VPN & whitelisted apps stay protected",
            accent_color=COLORS["green"],
        )
        hero.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        tiles = tk.Frame(hero.body, bg=COLORS["surface"])
        tiles.pack(fill="x")
        for idx in range(4):
            tiles.grid_columnconfigure(idx, weight=1, uniform="opt_tile")
        self.health_tile = StatTile(tiles, theme, "Health Score", "\u2014", "Not diagnosed")
        self.ram_tile = StatTile(tiles, theme, "Free RAM", "\u2014", "Not measured")
        self.vpn_tile = StatTile(tiles, theme, "VPN Status", "\u2014", "Not checked")
        self.video_tile = StatTile(tiles, theme, "Video Readiness", "\u2014", "Run speed test")
        for idx, tile in enumerate((self.health_tile, self.ram_tile, self.vpn_tile, self.video_tile)):
            tile.grid(row=0, column=idx, sticky="nsew",
                      padx=(0 if idx == 0 else theme.px(10), 0))

        meters = tk.Frame(hero.body, bg=COLORS["surface"])
        meters.pack(fill="x", pady=(theme.px(12), theme.px(6)))
        meters.grid_columnconfigure(0, weight=1, uniform="opt_meter")
        meters.grid_columnconfigure(1, weight=1, uniform="opt_meter")
        self.ram_meter = MeterRow(meters, theme, "Memory (RAM) usage")
        self.ram_meter.grid(row=0, column=0, sticky="ew", padx=(0, theme.px(10)))
        self.storage_meter = MeterRow(meters, theme, "Internal storage (/data)")
        self.storage_meter.grid(row=0, column=1, sticky="ew", padx=(theme.px(10), 0))

        self.live_caption = tk.Label(
            hero.body,
            text="Connect to your Fire TV Cube and press REFRESH TELEMETRY or FIX MY BUFFERING.",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(960),
        )
        self.live_caption.pack(fill="x", pady=(theme.px(4), theme.px(10)))

        hero_btns = tk.Frame(hero.body, bg=COLORS["surface"])
        hero_btns.pack(fill="x")
        self.fix_button = ttk.Button(
            hero_btns, text="FIX MY BUFFERING (1-CLICK)", style="Success.TButton",
            command=self.run_fix_buffering,
        )
        self.fix_button.pack(side="left")
        ttk.Button(
            hero_btns, text="DIAGNOSE BUFFERING", style="Accent.TButton",
            command=self.run_diagnose,
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            hero_btns, text="BOOST RAM NOW", style="TButton",
            command=self.run_boost_ram,
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            hero_btns, text="REFRESH TELEMETRY", style="Ghost.TButton",
            command=self.refresh_telemetry,
        ).pack(side="left", padx=(theme.px(8), 0))

        self.diag_output = tk.Text(
            hero.body, bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
            font=theme.mono, height=8, relief="flat", wrap="word",
            padx=theme.px(10), pady=theme.px(8),
        )
        self.diag_output.pack(fill="x", pady=(theme.px(10), 0))
        self._set_output(
            "Ready. 'Fix My Buffering' trims temporary caches and force-stops idle "
            "non-whitelisted user apps while protecting VPN clients and Fire OS system components."
        )

        # ---------------------------------------- VPN, Speed Test & Network Scanner
        net_card = Card(
            body, theme,
            "VPN Tools, Speed Test & Network Scanner",
            "Fire TV ping latency \u2022 LAN speed \u2022 DNS & router gateway",
            accent_color=COLORS["cyan"],
        )
        net_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        self.net_info_label = tk.Label(
            net_card.body,
            text="Tunnel: \u2014    |    DNS: \u2014    |    Router gateway: \u2014",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(960),
        )
        self.net_info_label.pack(fill="x")

        self.vpn_watch_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("vpn_watch_enabled", False))
        )
        tk.Checkbutton(
            net_card.body,
            text="Alert me if VPN disconnects while monitoring",
            variable=self.vpn_watch_var,
            command=self._save_vpn_watch,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.small, anchor="w",
        ).pack(fill="x", pady=(theme.px(6), theme.px(8)))

        net_btns = tk.Frame(net_card.body, bg=COLORS["surface"])
        net_btns.pack(fill="x", pady=(0, theme.px(8)))
        ttk.Button(
            net_btns, text="CHECK VPN & DNS", style="Accent.TButton",
            command=self.check_vpn,
        ).pack(side="left")
        ttk.Button(
            net_btns, text="SPEED & PING TEST", style="TButton",
            command=self.run_speed_and_ping,
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            net_btns, text="SCAN LAN DEVICES", style="TButton",
            command=self.scan_lan,
        ).pack(side="left", padx=(theme.px(8), 0))
        self.router_btn = ttk.Button(
            net_btns, text="OPEN ROUTER ADMIN", style="Ghost.TButton",
            command=self.open_router_admin,
        )
        self.router_btn.pack(side="left", padx=(theme.px(8), 0))

        self.net_status = tk.Label(
            net_card.body,
            text="Results appear below. Ping runs directly on the Fire TV Cube.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small, anchor="w",
        )
        self.net_status.pack(fill="x", pady=(0, theme.px(6)))

        self.net_table = DataTable(
            net_card.body,
            [("item", "Check / Device", 260, "w"),
             ("value", "Result", 170, "w"),
             ("status", "Status", 130, "w"),
             ("detail", "Notes", 420, "w")],
            theme, height=9,
        )
        self.net_table.pack(fill="x")
        self._last_gateway_ip = ""

        # ---------------------------------------- App Whitelist (Never Force-Stop)
        wl_card = Card(
            body, theme,
            "App Whitelist (Never Force-Stop)",
            "Auto-protects detected VPN clients plus your pinned apps",
        )
        wl_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        tk.Label(
            wl_card.body,
            text="Apps listed here are skipped by Fix My Buffering, Boost RAM, Quick "
                 "Maintenance, and Scheduled Automation. Known VPN clients are protected "
                 "automatically.",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(960),
        ).pack(fill="x", pady=(0, theme.px(8)))

        wl_row = tk.Frame(wl_card.body, bg=COLORS["surface"])
        wl_row.pack(fill="x", pady=(0, theme.px(8)))
        self.whitelist_var = tk.StringVar()
        self.whitelist_combo = ttk.Combobox(
            wl_row, textvariable=self.whitelist_var, values=[], font=theme.base, width=42
        )
        self.whitelist_combo.pack(side="left", fill="x", expand=True)
        ttk.Button(
            wl_row, text="ADD TO WHITELIST", style="Accent.TButton",
            command=self.add_whitelist,
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            wl_row, text="REMOVE SELECTED", style="Ghost.TButton",
            command=self.remove_whitelist,
        ).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(
            wl_row, text="AUTO-DETECT VPNs", style="TButton",
            command=self.auto_detect_vpns,
        ).pack(side="left", padx=(theme.px(8), 0))

        list_holder = tk.Frame(wl_card.body, bg=COLORS["surface"])
        list_holder.pack(fill="x")
        self.whitelist_list = tk.Listbox(
            list_holder, height=6, bg=COLORS["surface_alt"], fg=COLORS["text"],
            selectbackground=COLORS["selection"], selectforeground=COLORS["white"],
            highlightthickness=1, highlightbackground=COLORS["border"],
            relief="flat", font=theme.mono,
        )
        wl_scroll = ttk.Scrollbar(list_holder, orient="vertical",
                                  command=self.whitelist_list.yview)
        self.whitelist_list.configure(yscrollcommand=wl_scroll.set)
        self.whitelist_list.pack(side="left", fill="x", expand=True)
        wl_scroll.pack(side="right", fill="y")

        # ---------------------------------------- Scheduled Maintenance (Automation)
        auto_card = Card(
            body, theme,
            "Scheduled Maintenance (Automation)",
            "Runs safely while Fire TV Cube Manager is open & connected",
        )
        auto_card.pack(fill="x", padx=pad, pady=(0, theme.px(20)))

        self.auto_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("automation_enabled", False))
        )
        tk.Checkbutton(
            auto_card.body,
            text="Enable automatic maintenance while Fire TV Cube Manager is open & connected",
            variable=self.auto_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.base, anchor="w",
        ).pack(fill="x")

        sched_row = tk.Frame(auto_card.body, bg=COLORS["surface"])
        sched_row.pack(fill="x", pady=(theme.px(8), 0))
        tk.Label(sched_row, text="Interval", bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.small).pack(side="left", padx=(0, theme.px(8)))

        saved_hours = int(self.controller.settings.get("automation_interval_hours", 12) or 12)
        default_label = next(
            (lbl for lbl, h in INTERVAL_OPTIONS if h == saved_hours), INTERVAL_OPTIONS[1][0]
        )
        self.auto_interval_var = tk.StringVar(value=default_label)
        ttk.Combobox(
            sched_row, textvariable=self.auto_interval_var,
            values=[lbl for lbl, _h in INTERVAL_OPTIONS],
            state="readonly", width=22, font=theme.base,
        ).pack(side="left")

        self.auto_trim_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("automation_trim_caches", True))
        )
        self.auto_stop_var = tk.BooleanVar(
            value=bool(self.controller.settings.get("automation_stop_apps", True))
        )
        tk.Checkbutton(
            sched_row, text="Trim application caches", variable=self.auto_trim_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.small,
        ).pack(side="left", padx=(theme.px(16), 0))
        tk.Checkbutton(
            sched_row, text="Stop non-whitelisted background apps",
            variable=self.auto_stop_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.small,
        ).pack(side="left", padx=(theme.px(14), 0))

        auto_btns = tk.Frame(auto_card.body, bg=COLORS["surface"])
        auto_btns.pack(fill="x", pady=(theme.px(10), 0))
        ttk.Button(
            auto_btns, text="SAVE SCHEDULE", style="Accent.TButton",
            command=self.save_schedule,
        ).pack(side="left")
        ttk.Button(
            auto_btns, text="RUN NOW", style="TButton",
            command=self.run_fix_buffering,
        ).pack(side="left", padx=(theme.px(8), 0))
        self.auto_status = tk.Label(
            auto_btns, text="", bg=COLORS["surface"], fg=COLORS["text_muted"],
            font=theme.small, anchor="w",
        )
        self.auto_status.pack(side="left", padx=(theme.px(12), 0))

        self._render_whitelist()
        self._render_auto_status()

    # ---------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        self._populate_whitelist_choices()
        self._render_whitelist()
        self._render_auto_status()
        if self.controller.last_vpn_status is not None:
            self._apply_vpn_status(self.controller.last_vpn_status)

    def on_event(self, event, payload=None) -> None:
        if event in (Event.INVENTORY, Event.DEVICE):
            self._populate_whitelist_choices()
            self._render_whitelist()
        if event == Event.DEVICE and self.snapshot is not None:
            self.storage_meter.set(
                self.snapshot.storage_percent,
                f"{human_bytes(self.snapshot.storage_avail_bytes)} free",
                f"of {human_bytes(self.snapshot.storage_total_bytes)}",
            )

    def _set_output(self, text: str) -> None:
        self.diag_output.configure(state="normal")
        self.diag_output.delete("1.0", "end")
        self.diag_output.insert("1.0", text)
        self.diag_output.configure(state="disabled")

    def _apply_vpn_status(self, vpn: optimizer.VpnStatus) -> None:
        self._last_gateway_ip = vpn.gateway_ip or ""
        if vpn.active:
            iface = ", ".join(vpn.interfaces) if vpn.interfaces else "TRANSPORT_VPN"
            self.vpn_tile.set("ACTIVE", iface, COLORS["green"])
        else:
            installed_note = (
                f"{len(vpn.installed_vpns)} VPN app(s) installed"
                if vpn.installed_vpns else "No tunnel detected"
            )
            self.vpn_tile.set("OFF", installed_note, COLORS["text_dim"])
        dns_txt = ", ".join(vpn.dns_servers) or "none reported"
        gw_txt = vpn.gateway_ip or "unknown"
        iface_txt = ", ".join(vpn.interfaces) if vpn.interfaces else ("TRANSPORT_VPN" if vpn.transport_vpn else "none")
        self.net_info_label.configure(
            text=f"Tunnel: {iface_txt}    |    DNS: {dns_txt}    |    Router gateway: {gw_txt}"
        )
        if hasattr(self.app, "update_vpn_pill"):
            self.app.update_vpn_pill(vpn)

    def _apply_telemetry(self, t: optimizer.LiveTelemetry) -> None:
        if t.ram_total_kb > 0:
            avail_mb = t.ram_avail_kb / 1024.0
            total_mb = t.ram_total_kb / 1024.0
            self.ram_tile.set(f"{avail_mb:.0f} MB", f"of {total_mb:.0f} MB total")
            self.ram_meter.set(
                t.ram_used_pct,
                f"{avail_mb:.0f} MB free",
                f"{t.ram_used_pct:.1f}% used of {total_mb:.0f} MB"
                if t.ram_used_pct is not None else "",
            )
        if t.storage_total_bytes > 0:
            self.storage_meter.set(
                t.storage_used_pct,
                f"{human_bytes(t.storage_avail_bytes)} free",
                f"{t.storage_used_pct:.1f}% used of {human_bytes(t.storage_total_bytes)}"
                if t.storage_used_pct is not None else "",
            )
        parts: List[str] = []
        if t.foreground_package:
            parts.append(f"Foreground: {t.foreground_package}")
        if t.wifi_ssid or t.wifi_rssi_dbm is not None:
            wifi = f"Wi-Fi: {t.wifi_ssid or 'connected'}"
            if t.wifi_rssi_dbm is not None:
                wifi += f" ({t.wifi_rssi_dbm} dBm)"
            if t.wifi_link_mbps is not None:
                wifi += f" @ {t.wifi_link_mbps} Mbps"
            parts.append(wifi)
        if t.cpu_load_1m is not None:
            parts.append(f"CPU load (1m): {t.cpu_load_1m:.2f}")
        self.live_caption.configure(text="   \u2022   ".join(parts) if parts else "Telemetry updated.")
        self._apply_vpn_status(t.vpn)

    # ---------------------------------------------------- hero actions
    def refresh_telemetry(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.live_caption.configure(text="Reading live Fire TV telemetry\u2026")
        async_call(
            self, self.controller.collect_live_telemetry,
            on_success=self._apply_telemetry,
            on_error=lambda exc: show_error(self, self.theme, "Telemetry failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def run_diagnose(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self._set_output("Diagnosing buffering causes on Fire TV Cube\u2026")

        def done(diag: optimizer.BufferingDiagnosis) -> None:
            color = (
                COLORS["green"] if diag.health_score >= 80 else
                COLORS["yellow"] if diag.health_score >= 55 else COLORS["red"]
            )
            self.health_tile.set(f"{diag.health_score}/100", diag.grade, color)
            self._apply_telemetry(diag.telemetry)
            lines = [
                f"HEALTH SCORE: {diag.health_score}/100 ({diag.grade})",
                f"Animation scale: {diag.animation_scale or 'unknown'}   |   "
                f"Stoppable user apps: {len(diag.stoppable_apps)}   |   "
                f"Protected (whitelist/VPN): {len(diag.whitelisted_protected)}",
                "",
                "FINDINGS:",
            ]
            lines.extend(f"  \u2022 {f}" for f in diag.findings)
            lines.append("")
            lines.append("RECOMMENDATIONS:")
            lines.extend(f"  \u2022 {r}" for r in diag.recommendations)
            if diag.pings:
                lines.append("")
                lines.append("PING CHECK:")
                for p in diag.pings:
                    if p.avg_ms is not None:
                        lines.append(
                            f"  \u2022 {p.label} ({p.host}): avg {p.avg_ms:.1f} ms "
                            f"(loss {p.loss_pct or 0:.0f}%)"
                        )
                    else:
                        lines.append(f"  \u2022 {p.label} ({p.host}): unreachable / timed out")
            self._set_output("\n".join(lines))
            self.app.set_status(f"Buffering diagnosis complete: {diag.health_score}/100 ({diag.grade}).")

        self.app._run(
            lambda: self.controller.diagnose_buffering(run_pings=True),
            done,
            busy_text="Diagnosing buffering on Fire TV Cube\u2026",
        )

    def run_fix_buffering(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self._set_output("Running Fix My Buffering (trim caches + stop idle non-whitelisted apps)\u2026")

        def done(res: optimizer.BufferingFixResult) -> None:
            now_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
            self.controller.settings.set("automation_last_run", now_str)
            self._render_auto_status()
            lines = [
                "FIX MY BUFFERING COMPLETE",
                res.summary,
                "",
            ]
            if res.cache_result is not None:
                lines.append(f"Cache trim: {res.cache_result.verification_detail}")
            if res.stopped_apps:
                ok_list = [n for n, ok in res.stopped_apps if ok]
                lines.append(f"Stopped {len(ok_list)}/{len(res.stopped_apps)} background app(s):")
                for name in ok_list[:16]:
                    lines.append(f"  \u2022 {name}")
                if len(ok_list) > 16:
                    lines.append(f"  \u2022 ... and {len(ok_list) - 16} more")
            if res.skipped_whitelisted:
                lines.append(f"Protected (skipped): {', '.join(res.skipped_whitelisted)}")
            self._set_output("\n".join(lines))
            self.app.set_status(f"Fix My Buffering complete: {res.summary}")
            self.refresh_telemetry()

        self.app._run(
            lambda: self.controller.run_fix_my_buffering(
                trim_caches=True, stop_background=True, speed_boost=False
            ),
            done,
            busy_text="Running Fix My Buffering\u2026",
        )

    def run_boost_ram(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self._set_output("Stopping idle non-whitelisted background user apps to boost RAM\u2026")

        def done(res: optimizer.BufferingFixResult) -> None:
            self._set_output(f"RAM BOOST COMPLETE\n{res.summary}")
            self.app.set_status(f"RAM boost complete: {res.summary}")
            self.refresh_telemetry()

        self.app._run(
            lambda: self.controller.run_fix_my_buffering(
                trim_caches=False, stop_background=True, speed_boost=False
            ),
            done,
            busy_text="Boosting Fire TV RAM\u2026",
        )

    # ---------------------------------------------------- VPN & network actions
    def _save_vpn_watch(self) -> None:
        self.controller.settings.set("vpn_watch_enabled", bool(self.vpn_watch_var.get()))
        self.app.set_status(
            "VPN disconnect alerts enabled." if self.vpn_watch_var.get()
            else "VPN disconnect alerts disabled."
        )

    def check_vpn(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.net_status.configure(text="Inspecting VPN tunnel interfaces & DNS servers\u2026")

        def done(vpn: optimizer.VpnStatus) -> None:
            self._apply_vpn_status(vpn)
            rows = [
                {
                    "iid": "vpn-state",
                    "item": "VPN Tunnel Status",
                    "value": "ACTIVE" if vpn.active else "OFF",
                    "status": "Protected" if vpn.active else "Exposed",
                    "detail": vpn.summary,
                    "tag": "risk_GREEN" if vpn.active else "risk_YELLOW",
                },
                {
                    "iid": "vpn-dns",
                    "item": "Device DNS Servers",
                    "value": ", ".join(vpn.dns_servers) or "Not reported",
                    "status": "OK" if vpn.dns_servers else "Unknown",
                    "detail": "Read from net.dns1..net.dns4 on Fire TV.",
                    "tag": "normal",
                },
                {
                    "iid": "vpn-gw",
                    "item": "Router Gateway",
                    "value": vpn.gateway_ip or "Not reported",
                    "status": "LAN" if optimizer.is_private_lan_ip(vpn.gateway_ip) else "Unknown",
                    "detail": "Default route gateway IP on the Fire TV network.",
                    "tag": "normal",
                },
            ]
            for pkg, label in vpn.installed_vpns:
                rows.append({
                    "iid": f"vpn-pkg-{pkg}",
                    "item": label,
                    "value": pkg,
                    "status": "Whitelisted",
                    "detail": "Auto-protected from force-stop.",
                    "tag": "risk_GREEN",
                })
            self.net_table.set_rows(rows)
            self.net_status.configure(text=vpn.summary)

        async_call(
            self, self.controller.detect_vpn_status,
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "VPN check failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def run_speed_and_ping(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.net_status.configure(text="Running Fire TV ping test and download speed test\u2026")
        progress = self.app._progress_reporter()

        def done(report: optimizer.NetworkReport) -> None:
            self._apply_vpn_status(report.vpn)
            if report.download_mbps is not None:
                self.video_tile.set(
                    report.best_video_label,
                    f"{report.download_mbps:.1f} Mbps",
                    COLORS["green"] if report.download_mbps >= 25 else COLORS["yellow"],
                )
            else:
                self.video_tile.set("Unavailable", report.error[:40] or "Offline", COLORS["text_muted"])

            rows = []
            if report.download_mbps is not None:
                rows.append({
                    "iid": "net-dl",
                    "item": "Internet Download Speed",
                    "value": f"{report.download_mbps:.2f} Mbps",
                    "status": report.best_video_label,
                    "detail": report.download_source,
                    "tag": "risk_GREEN" if report.download_mbps >= 15 else "risk_YELLOW",
                })
            else:
                rows.append({
                    "iid": "net-dl",
                    "item": "Internet Download Speed",
                    "value": "Unavailable",
                    "status": "Offline",
                    "detail": report.download_source,
                    "tag": "muted",
                })

            for ping in report.pings:
                rows.append({
                    "iid": f"ping-{ping.host}",
                    "item": f"Ping: {ping.label}",
                    "value": f"{ping.avg_ms:.1f} ms" if ping.avg_ms is not None else "Timeout",
                    "status": f"{ping.loss_pct:.0f}% loss" if ping.loss_pct is not None else ("OK" if ping.ok else "Failed"),
                    "detail": (
                        f"min {ping.min_ms:.1f} / max {ping.max_ms:.1f} ms ({ping.host})"
                        if ping.min_ms is not None and ping.max_ms is not None else ping.host
                    ),
                    "tag": "risk_GREEN" if (ping.ok and (ping.avg_ms or 0) <= 60) else ("risk_YELLOW" if ping.ok else "risk_RED"),
                })

            for fmt in report.video_formats:
                rows.append({
                    "iid": f"fmt-{fmt.format_name}",
                    "item": fmt.format_name,
                    "value": f">= {fmt.min_mbps:.0f} Mbps",
                    "status": "Supported" if fmt.supported else "Limited",
                    "detail": fmt.note,
                    "tag": "risk_GREEN" if fmt.supported else "muted",
                })

            self.net_table.set_rows(rows)
            self.net_status.configure(
                text=f"Complete \u2014 {report.download_source}" if report.download_mbps is not None
                else (report.error or "Ping finished; download speed unavailable.")
            )

        self.app._run(
            lambda: self.controller.run_network_diagnostics(run_speed_test=True, progress=progress),
            done,
            busy_text="Running network speed & ping test\u2026",
        )

    def scan_lan(self) -> None:
        self.net_status.configure(text="Scanning local network for ADB/LAN devices\u2026")

        def done(options) -> None:
            rows = [{
                "iid": f"lan-{i}",
                "item": opt.target,
                "value": f"Port {opt.port}",
                "status": "ADB Open" if "open" in opt.note.lower() else "Seen",
                "detail": opt.note,
                "tag": "risk_GREEN" if "open" in opt.note.lower() else "normal",
            } for i, opt in enumerate(options)]
            if not rows:
                rows.append({
                    "iid": "lan-empty",
                    "item": "No devices responded",
                    "value": "\u2014",
                    "status": "Empty",
                    "detail": "Check that devices are awake on the same Wi-Fi/LAN subnet.",
                    "tag": "muted",
                })
            self.net_table.set_rows(rows)
            self.net_status.configure(text=f"LAN scan found {len(options)} candidate(s).")

        async_call(
            self, self.controller.discover,
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "LAN scan failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def open_router_admin(self) -> None:
        gw = self._last_gateway_ip
        if not gw and self.controller.last_vpn_status is not None:
            gw = self.controller.last_vpn_status.gateway_ip
        if not optimizer.is_private_lan_ip(gw):
            show_info(
                self, self.theme, "Router gateway not found",
                "Press CHECK VPN & DNS while connected to detect your LAN router IP first.",
            )
            return
        webbrowser.open(f"http://{gw}")
        self.net_status.configure(text=f"Opened router admin at http://{gw}")

    # ---------------------------------------------------- whitelist actions
    def _populate_whitelist_choices(self) -> None:
        choices = sorted(
            {pkg.name for pkg in self.packages() if not pkg.is_system and not pkg.uninstalled_for_user}
        )
        self.whitelist_combo.configure(values=choices)

    def _render_whitelist(self) -> None:
        self.whitelist_list.delete(0, "end")
        auto_vpns = dict(optimizer.detect_installed_vpns(self.packages()))
        saved = sorted({str(p).strip() for p in (self.controller.settings.get("app_whitelist", []) or []) if str(p).strip()})
        shown = set()
        for pkg, label in sorted(auto_vpns.items()):
            self.whitelist_list.insert("end", f"{pkg}   [Auto VPN: {label}]")
            shown.add(pkg)
        for pkg in saved:
            if pkg not in shown:
                self.whitelist_list.insert("end", pkg)
        if self.whitelist_list.size() == 0:
            self.whitelist_list.insert("end", "(no custom apps whitelisted yet)")

    def add_whitelist(self) -> None:
        pkg = self.whitelist_var.get().strip()
        if not pkg:
            return
        current = list(self.controller.settings.get("app_whitelist", []) or [])
        if pkg not in current:
            current.append(pkg)
            self.controller.settings.set("app_whitelist", sorted(set(current)))
        self.whitelist_var.set("")
        self._render_whitelist()
        self.app.set_status(f"Whitelisted {pkg} (protected from force-stop).")

    def remove_whitelist(self) -> None:
        sel = self.whitelist_list.curselection()
        if not sel:
            return
        text = self.whitelist_list.get(sel[0]).strip()
        if text.startswith("("):
            return
        pkg = text.split()[0]
        if "[Auto VPN:" in text:
            show_info(
                self, self.theme, "Auto-protected VPN",
                f"{pkg} is a detected VPN client and stays protected automatically.",
            )
            return
        current = [p for p in (self.controller.settings.get("app_whitelist", []) or []) if p != pkg]
        self.controller.settings.set("app_whitelist", current)
        self._render_whitelist()
        self.app.set_status(f"Removed {pkg} from whitelist.")

    def auto_detect_vpns(self) -> None:
        vpns = optimizer.detect_installed_vpns(self.packages())
        if not vpns:
            show_info(
                self, self.theme, "No VPN apps detected",
                "Connect and refresh Installed Apps, or pick a VPN package manually from the dropdown.",
            )
            return
        current = set(self.controller.settings.get("app_whitelist", []) or [])
        for pkg, _label in vpns:
            current.add(pkg)
        self.controller.settings.set("app_whitelist", sorted(current))
        self._render_whitelist()
        show_info(
            self, self.theme, "VPN apps protected",
            f"Added {len(vpns)} detected VPN client(s) to your whitelist.",
            detail="\n".join(f"{label} ({pkg})" for pkg, label in vpns),
        )

    # ---------------------------------------------------- schedule actions
    def _interval_hours(self) -> int:
        chosen = self.auto_interval_var.get()
        for label, hours in INTERVAL_OPTIONS:
            if label == chosen:
                return hours
        return 12

    def save_schedule(self) -> None:
        hours = self._interval_hours()
        self.controller.settings.set("automation_enabled", bool(self.auto_var.get()))
        self.controller.settings.set("automation_interval_hours", hours)
        self.controller.settings.set("automation_trim_caches", bool(self.auto_trim_var.get()))
        self.controller.settings.set("automation_stop_apps", bool(self.auto_stop_var.get()))
        self._render_auto_status()
        self.app.set_status(
            f"Scheduled maintenance enabled (every {hours}h)."
            if self.auto_var.get() else "Scheduled maintenance disabled."
        )

    def _render_auto_status(self) -> None:
        enabled = bool(self.controller.settings.get("automation_enabled", False))
        hours = int(self.controller.settings.get("automation_interval_hours", 12) or 12)
        last_run = str(self.controller.settings.get("automation_last_run", "") or "").strip()
        state = f"ON (every {hours}h)" if enabled else "OFF"
        self.auto_status.configure(
            text=f"Schedule: {state}   \u2022   Last run: {last_run or 'Never'}"
        )
