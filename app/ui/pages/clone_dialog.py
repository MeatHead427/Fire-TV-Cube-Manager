"""Modal dialog for one-button cloning of a Fire TV Cube / Stick to other devices."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional, Tuple

from ... import cloner, paths
from ..theme import COLORS
from ..widgets import Card, DataTable, Dialog, ask_confirm, async_call, show_error, show_info


class CloneFireTvDialog(Dialog):
    """Clone apps, settings, tweaks, safe bloatware disables, and Kodi skin to other Fire TVs."""

    def __init__(self, parent, app) -> None:
        self.app = app
        self.controller = app.controller
        self._devices: List[Tuple[str, str]] = []
        self._label_to_serial: Dict[str, str] = {}
        self._busy = False
        super().__init__(
            parent, app.theme, "Clone Fire TV to Multiple Devices",
            width=900, height=780, resizable=True,
        )
        self._build_ui()
        self._load_connected_devices()

    def _build_ui(self) -> None:
        theme = self.theme

        tk.Label(
            self.body,
            text="Pick one source ('Master') Fire TV and check every other Fire TV Stick "
                 "or Cube you want programmed the same (Amazon Fire TV devices only).",
            bg=COLORS["bg"], fg=COLORS["text_dim"], font=theme.base,
            justify="left", anchor="w", wraplength=theme.px(840),
        ).pack(fill="x", pady=(0, theme.px(6)))

        # 1. Source ("Master") Fire TV
        src_card = Card(self.body, theme, "1. SOURCE ('MASTER') FIRE TV", padding=8)
        src_card.pack(fill="x", pady=(0, theme.px(6)))
        src_row = tk.Frame(src_card.body, bg=COLORS["surface"])
        src_row.pack(fill="x")
        self.source_var = tk.StringVar()
        self.source_combo = ttk.Combobox(
            src_row, textvariable=self.source_var, state="readonly",
            font=theme.base, width=42,
        )
        self.source_combo.pack(side="left", fill="x", expand=True)
        self.source_combo.bind("<<ComboboxSelected>>", lambda _e: self._populate_targets())
        self.btn_scan_network = ttk.Button(
            src_row, text="SCAN NETWORK FOR OTHER FIRE TVs", style="Accent.TButton",
            command=self._scan_network,
        )
        self.btn_scan_network.pack(side="left", padx=(theme.px(10), 0))
        self.scan_note_label = tk.Label(
            src_card.body,
            text="Tip: Click SCAN NETWORK FOR OTHER FIRE TVs to auto-connect devices on your Wi-Fi/LAN.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(820),
        )
        self.scan_note_label.pack(fill="x", pady=(theme.px(4), 0))

        # 2. Target Fire TVs
        tgt_card = Card(
            self.body, theme, "2. TARGET FIRE TVs TO PROGRAM THE SAME", padding=8
        )
        tgt_card.pack(fill="x", pady=(0, theme.px(6)))
        self.target_table = DataTable(
            tgt_card.body,
            [("label", "Device", 400, "w"),
             ("serial", "ADB Target", 260, "w"),
             ("status", "Status", 130, "w")],
            theme, check_column=True, height=3,
        )
        self.target_table.pack(fill="x")

        # 3. What to clone (2-column compact grid)
        opt_card = Card(self.body, theme, "3. WHAT TO CLONE", padding=8)
        opt_card.pack(fill="x", pady=(0, theme.px(6)))
        opt_grid = tk.Frame(opt_card.body, bg=COLORS["surface"])
        opt_grid.pack(fill="x")
        opt_grid.grid_columnconfigure(0, weight=1, uniform="clone_opt")
        opt_grid.grid_columnconfigure(1, weight=1, uniform="clone_opt")
        self.var_apps = tk.BooleanVar(value=True)
        self.var_protections = tk.BooleanVar(value=True)
        self.var_tweaks = tk.BooleanVar(value=True)
        self.var_bloatware = tk.BooleanVar(value=True)
        self.var_kodi_skin = tk.BooleanVar(value=True)

        self.chk_apps = self._make_check(
            opt_grid, "Sideloaded apps (pull & install APKs)", self.var_apps, 0, 0
        )
        self.chk_protections = self._make_check(
            opt_grid, "Auto-Update & Sideload Protection settings", self.var_protections, 0, 1
        )
        self.chk_tweaks = self._make_check(
            opt_grid, "Performance & display tweaks", self.var_tweaks, 1, 0
        )
        self.chk_bloatware = self._make_check(
            opt_grid, "Disabled bloatware (safe non-RED only)", self.var_bloatware, 1, 1
        )
        self.chk_kodi_skin = self._make_check(
            opt_grid, "Active official Kodi skin (if Kodi installed)", self.var_kodi_skin, 2, 0,
            columnspan=2,
        )

        # 4. Progress log
        log_card = Card(self.body, theme, "4. LIVE CLONE PROGRESS", padding=6)
        log_card.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            log_card.body, height=4, wrap="word",
            bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
            relief="flat", font=theme.mono, padx=theme.px(8), pady=theme.px(4),
            state="disabled",
        )
        self.log_text.pack(fill="both", expand=True)
        self._set_log("Ready. Choose a Source Fire TV, check Target Fire TV(s), and click CLONE.")

        # Footer
        self.btn_clone = ttk.Button(
            self.footer, text="CLONE TO SELECTED FIRE TVs", style="Success.TButton",
            command=self._start_clone,
        )
        self.btn_clone.pack(side="right")
        ttk.Button(
            self.footer, text="Close", style="Ghost.TButton",
            command=self.destroy,
        ).pack(side="right", padx=(0, theme.px(8)))

    def _make_check(
        self, parent, text: str, var: tk.BooleanVar,
        row: int, column: int, columnspan: int = 1,
    ) -> tk.Checkbutton:
        cb = tk.Checkbutton(
            parent, text=text, variable=var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=self.theme.small, anchor="w",
        )
        cb.grid(row=row, column=column, columnspan=columnspan, sticky="w",
                padx=(0, self.theme.px(10)), pady=(0, self.theme.px(2)))
        return cb

    def _set_log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _append_log(self, line: str) -> None:
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", "\n" + line)
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        except tk.TclError:
            pass

    def _load_connected_devices(self) -> None:
        try:
            devices = self.controller.connected_fire_tv_serials()
        except Exception:  # noqa: BLE001
            devices = []
        self._apply_device_list(devices, [])

    def _apply_device_list(
        self,
        devices: List[Tuple[str, str]],
        unauthorized: List[str],
    ) -> None:
        self._devices = list(devices)
        self._label_to_serial = {label: serial for serial, label in self._devices}
        labels = [label for _serial, label in self._devices]
        self.source_combo.configure(values=labels)

        current_serial = self.controller.adb.serial or ""
        preferred = next(
            (label for serial, label in self._devices if serial == current_serial),
            labels[0] if labels else "",
        )
        self.source_var.set(preferred)
        self._populate_targets()

        if unauthorized:
            self.scan_note_label.configure(
                text=f"Found {len(devices)} authorized Fire TV(s). Waiting for TV approval on: "
                     + ", ".join(unauthorized),
                fg=COLORS["yellow"],
            )
        elif devices:
            self.scan_note_label.configure(
                text=f"Found {len(devices)} authorized Amazon Fire TV device(s).",
                fg=COLORS["green"],
            )
        else:
            self.scan_note_label.configure(
                text="No authorized Amazon Fire TV devices detected yet. Click SCAN NETWORK FOR OTHER FIRE TVs.",
                fg=COLORS["text_muted"],
            )

    def _populate_targets(self) -> None:
        src_serial = self._label_to_serial.get(self.source_var.get(), "")
        rows = []
        for serial, label in self._devices:
            if serial == src_serial:
                continue
            rows.append({
                "iid": serial,
                "checked": True,
                "label": label,
                "serial": serial,
                "status": "Authorized",
                "tag": "risk_GREEN",
            })
        self.target_table.set_rows(rows)

    def _scan_network(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.btn_scan_network.configure(state="disabled")
        self._append_log("Scanning local network for Fire TV devices\u2026")

        def progress(msg: str) -> None:
            self.app.dispatcher.post(lambda m=msg: self._append_log(m))

        def work():
            return self.controller.discover_and_connect_fire_tvs(progress=progress)

        def done(payload) -> None:
            self._busy = False
            self.btn_scan_network.configure(state="normal")
            devices, unauthorized = payload
            self._apply_device_list(devices, unauthorized)
            self._append_log(
                f"Scan complete: {len(devices)} authorized Fire TV(s), "
                f"{len(unauthorized)} unauthorized."
            )

        def failed(exc: Exception) -> None:
            self._busy = False
            self.btn_scan_network.configure(state="normal")
            self._append_log(f"Scan error: {exc}")
            show_error(self, self.theme, "Network scan failed", str(exc))

        async_call(
            self, work, on_success=done, on_error=failed,
            dispatcher=self.app.dispatcher,
        )

    def _current_options(self) -> cloner.CloneOptions:
        return cloner.CloneOptions(
            clone_apps=bool(self.var_apps.get()),
            clone_update_sideload_controls=bool(self.var_protections.get()),
            clone_tweaks=bool(self.var_tweaks.get()),
            clone_disabled_bloatware=bool(self.var_bloatware.get()),
            clone_kodi_skin=bool(self.var_kodi_skin.get()),
        )

    def _start_clone(self) -> None:
        if self._busy:
            return
        src_label = self.source_var.get()
        src_serial = self._label_to_serial.get(src_label, "")
        if not src_serial:
            show_info(
                self, self.theme, "Select a source Fire TV",
                "Connect and select a source ('Master') Fire TV first.",
            )
            return
        target_serials = [
            s for s in self.target_table.checked_ids() if s != src_serial
        ]
        if not target_serials:
            show_info(
                self, self.theme, "Select at least one target",
                "Check one or more target Fire TV devices to clone onto.",
            )
            return
        options = self._current_options()
        chosen_items = []
        if options.clone_apps:
            chosen_items.append("Sideloaded apps (APKs)")
        if options.clone_update_sideload_controls:
            chosen_items.append("Auto-Update & Sideload Protection settings")
        if options.clone_tweaks:
            chosen_items.append("Performance & display tweaks")
        if options.clone_disabled_bloatware:
            chosen_items.append("Safe disabled bloatware / telemetry")
        if options.clone_kodi_skin:
            chosen_items.append("Active official Kodi skin")
        if not chosen_items:
            show_info(self, self.theme, "Nothing selected",
                      "Check at least one item under 'What to Clone'.")
            return

        label_by_serial = dict(self._devices)
        target_labels = [label_by_serial.get(s, s) for s in target_serials]
        if not ask_confirm(
            self, self.theme, "Confirm Clone Fire TV",
            f"Clone from {src_label} to {len(target_serials)} Fire TV device(s)?",
            [
                f"Source:  {src_label}",
                f"Targets: {', '.join(target_labels)}",
                "",
                "Items to clone:",
                *[f"  \u2022 {item}" for item in chosen_items],
                "",
                "Safety: APKs are checked for target ABI/API compatibility; "
                "disabled packages are re-checked per target and protected RED "
                "system packages are never touched.",
            ],
            confirm_text=f"Clone to {len(target_serials)} Fire TV(s)",
            danger=False,
        ):
            return

        self._busy = True
        self.btn_clone.configure(state="disabled")
        self.btn_scan_network.configure(state="disabled")
        self._set_log(f"Starting clone from {src_label} to {len(target_serials)} target(s)\u2026")

        def progress(msg: str) -> None:
            self.app.dispatcher.post(lambda m=msg: self._append_log(m))

        def work():
            return cloner.clone_fire_tv_to_targets(
                self.controller.adb.adb_path,
                src_serial,
                target_serials,
                options=options,
                work_dir=paths.CLONE_DIR,
                progress=progress,
            )

        def done(payload) -> None:
            self._busy = False
            self.btn_clone.configure(state="normal")
            self.btn_scan_network.configure(state="normal")
            profile, reports = payload
            lines = [
                f"Source captured: {profile.source_model or profile.source_serial} "
                f"({len(profile.apps)} sideloaded app(s), "
                f"{len(profile.disabled_packages)} disabled safe package(s))",
                "",
            ]
            for rep in reports:
                lines.append(rep.summary())
                for err in rep.errors:
                    lines.append(f"    ! {err}")
            self._append_log("\nDONE:\n" + "\n".join(lines))
            show_info(
                self, self.theme, "Clone complete",
                f"Finished cloning to {len(reports)} Fire TV device(s).",
                detail="\n".join(lines),
            )

        def failed(exc: Exception) -> None:
            self._busy = False
            self.btn_clone.configure(state="normal")
            self.btn_scan_network.configure(state="normal")
            self._append_log(f"ERROR: {exc}")
            show_error(self, self.theme, "Clone failed", str(exc))

        async_call(
            self, work, on_success=done, on_error=failed,
            dispatcher=self.app.dispatcher,
        )
