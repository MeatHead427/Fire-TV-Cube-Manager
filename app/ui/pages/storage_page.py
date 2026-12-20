"""Storage management: capacity, largest applications and safe cache trimming."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ...controller import Event
from ...formatting import human_bytes
from ..theme import COLORS
from ..widgets import (Card, DataTable, ScrollFrame, SectionHeading, StatTile,
                       ask_confirm, async_call, show_error, show_info)
from . import BasePage


class StoragePage(BasePage):
    title = "Storage"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Storage management",
                       "See what occupies the Fire TV Cube, find large applications and "
                       "clean caches safely.").pack(anchor="w")

        capacity = Card(body, theme, "Capacity")
        capacity.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        tiles = tk.Frame(capacity.body, bg=COLORS["surface"])
        tiles.pack(fill="x")
        for index in range(3):
            tiles.grid_columnconfigure(index, weight=1, uniform="cap")
        self.tile_total = StatTile(tiles, theme, "Total storage", "\u2014", "Not measured")
        self.tile_used = StatTile(tiles, theme, "Used storage", "\u2014", "Not measured")
        self.tile_free = StatTile(tiles, theme, "Available", "\u2014", "Not measured")
        for index, tile in enumerate((self.tile_total, self.tile_used, self.tile_free)):
            tile.grid(row=0, column=index, sticky="nsew",
                      padx=(0 if index == 0 else theme.px(10), 0))
        self.bar = ttk.Progressbar(capacity.body, style="TProgressbar", maximum=100, value=0)
        self.bar.pack(fill="x", pady=(theme.px(12), theme.px(6)))
        self.capacity_hint = tk.Label(capacity.body, text="Connect to read storage.",
                                      bg=COLORS["surface"], fg=COLORS["text_muted"],
                                      font=theme.small, anchor="w")
        self.capacity_hint.pack(fill="x")

        apps = Card(body, theme, "Applications by size")
        apps.pack(fill="both", expand=True, padx=pad, pady=(0, theme.px(12)))
        toolbar = tk.Frame(apps.body, bg=COLORS["surface"])
        toolbar.pack(fill="x", pady=(0, theme.px(8)))
        ttk.Button(toolbar, text="REFRESH", style="Accent.TButton",
                   command=self.app.ui_refresh_inventory).pack(side="left")
        ttk.Button(toolbar, text="CLEAN CACHES (SAFE)", style="TButton",
                   command=self.clean_caches).pack(side="left", padx=(theme.px(8), 0))
        self.size_note = tk.Label(toolbar, text="", bg=COLORS["surface"],
                                  fg=COLORS["text_muted"], font=theme.small)
        self.size_note.pack(side="left", padx=(theme.px(12), 0))

        self.table = DataTable(
            apps.body,
            [("name", "Application", 230, "w"),
             ("package", "Package name", 300, "w"),
             ("size", "Size", 100, "e"),
             ("cache", "Cache", 100, "e"),
             ("type", "Type", 130, "w")],
            theme, height=14)
        self.table.pack(fill="both", expand=True)

        notes = Card(body, theme, "Leftover APKs, XAPKs & Large Files (/sdcard)",
                     "Safe user folders only: Download, Downloader, Movies, Documents",
                     accent_color=COLORS["yellow"])
        notes.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        junk_bar = tk.Frame(notes.body, bg=COLORS["surface"])
        junk_bar.pack(fill="x", pady=(0, theme.px(8)))
        self.junk_thresh_var = tk.StringVar(value="All APKs + >50 MB")
        ttk.Combobox(
            junk_bar, textvariable=self.junk_thresh_var,
            values=("All APKs + >25 MB", "All APKs + >50 MB", "All APKs + >100 MB"),
            state="readonly", width=22, font=theme.base,
        ).pack(side="left")
        ttk.Button(junk_bar, text="SCAN /SDCARD", style="Accent.TButton",
                   command=self.scan_junk).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(junk_bar, text="DELETE SELECTED", style="Danger.TButton",
                   command=self.delete_selected_junk).pack(side="left", padx=(theme.px(8), 0))
        self.junk_status = tk.Label(
            junk_bar, text="Click SCAN /SDCARD to find leftover installers and large files.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
        )
        self.junk_status.pack(side="left", padx=(theme.px(12), 0))
        self.junk_table = DataTable(
            notes.body,
            [("name", "File name", 260, "w"),
             ("category", "Category", 130, "w"),
             ("size", "Size", 100, "e"),
             ("path", "Path", 390, "w")],
            theme, check_column=True, height=7,
        )
        self.junk_table.pack(fill="x")

        info_notes = Card(body, theme, "What cleaning does \u2014 and does not do")
        info_notes.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        text = (
            "Cleaning caches asks Android to delete temporary files that applications can "
            "re-download. It never removes saved settings, sign-in sessions or downloaded "
            "purchases, and no personal media is touched.\n\n"
            "Clearing application data is a different, destructive operation: it removes "
            "logins, preferences and offline downloads. This application does not clear "
            "application data, and it never modifies protected streaming or DRM content."
        )
        tk.Label(info_notes.body, text=text, bg=COLORS["surface"], fg=COLORS["text_dim"],
                 font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(980)).pack(anchor="w")
    # ---------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        self.render()

    def on_event(self, event, payload=None) -> None:
        if event in (Event.DEVICE, Event.INVENTORY, Event.STATE):
            self.render()

    def render(self) -> None:
        snapshot = self.snapshot
        if snapshot is None:
            self.tile_total.set("\u2014", "Not measured")
            self.tile_used.set("\u2014", "Not measured")
            self.tile_free.set("\u2014", "Not measured")
            self.bar.configure(value=0)
            self.capacity_hint.configure(text="Connect to a Fire TV Cube to read storage.")
            self.table.clear()
            self.size_note.configure(text="")
            return

        self.tile_total.set(human_bytes(snapshot.storage_total_bytes),
                            snapshot.storage_mount or "device storage")
        self.tile_used.set(human_bytes(snapshot.storage_used_bytes), "in use")
        self.tile_free.set(human_bytes(snapshot.storage_avail_bytes), "available")
        percent = snapshot.storage_percent
        if percent is None:
            self.bar.configure(value=0)
            self.capacity_hint.configure(text="Storage usage could not be measured.")
        else:
            self.bar.configure(value=percent)
            self.capacity_hint.configure(
                text=f"{percent:.1f}% used \u2014 {human_bytes(snapshot.storage_avail_bytes)} "
                     f"still free of {human_bytes(snapshot.storage_total_bytes)}")

        inventory = self.inventory
        if inventory is None:
            self.table.clear()
            self.size_note.configure(text="Press REFRESH to measure applications.")
            return

        measured = [pkg for pkg in inventory.packages if pkg.size_bytes]
        measured.sort(key=lambda p: p.size_bytes or 0, reverse=True)
        rows = []
        for pkg in measured[:400]:
            rows.append({
                "iid": pkg.name,
                "name": pkg.display_label,
                "package": pkg.name,
                "size": human_bytes(pkg.size_bytes, "Unknown"),
                "cache": human_bytes(pkg.cache_bytes, "Unknown"),
                "type": pkg.location_label,
                "tag": "normal" if pkg.enabled else "muted",
                "sort_name": pkg.label.lower(),
                "sort_package": pkg.name.lower(),
                "sort_size": pkg.size_bytes or 0,
                "sort_cache": pkg.cache_bytes or -1,
                "sort_type": pkg.location_label.lower(),
            })
        self.table.set_rows(rows)
        self.table.sort_by("size", True)

        if inventory.sizes_available:
            note = f"{len(measured)} applications measured by the device."
        elif measured:
            note = "Sizes are APK sizes only \u2014 full data sizes were not reported."
        else:
            note = "The device did not report per-application sizes."
        self.size_note.configure(text=note)

    # ----------------------------------------------------------------- actions
    def clean_caches(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        confirmed = ask_confirm(
            self, self.theme, "Clean application caches",
            "Android will be asked to delete cached files for all applications "
            "(pm trim-caches). This removes only temporary data that apps can rebuild.",
            [
                "Kept: accounts, sign-in sessions, settings, preferences and downloads.",
                "Removed: temporary cache files, thumbnails and update leftovers.",
                "Never touched: personal media, DRM licences and system partitions.",
                "",
                "The device reports the result, and the new free space is measured "
                "before this dialog closes.",
            ],
            confirm_text="Clean caches", danger=False,
            extra_check="I understand only cache data will be removed")
        if not confirmed:
            return
        self.capacity_hint.configure(text="Cleaning caches\u2026")

        def work():
            before = self.controller.measure_storage()
            result = self.controller.trim_caches()
            after = self.controller.measure_storage()
            return result, before, after

        async_call(self, work, on_success=self.after_clean, on_error=self.on_error,
                   dispatcher=self.app.dispatcher)

    def after_clean(self, payload) -> None:
        result, before, after = payload
        freed = None
        if before.get("available") is not None and after.get("available") is not None:
            freed = after["available"] - before["available"]
        lines = [
            f"Command: {result.command}",
            f"Exit code: {result.return_code}",
            f"Accepted by device: {'yes' if result.verified else 'no'}",
            f"Available before: {human_bytes(before.get('available'))}",
            f"Available after:  {human_bytes(after.get('available'))}",
        ]
        if freed is not None and freed > 0:
            lines.append(f"Space reclaimed:  {human_bytes(freed)}")
        elif freed is not None:
            lines.append("Space reclaimed:  none reported (caches were already small)")
        lines.append("")
        lines.append(result.output)
        show_info(self, self.theme, "Cache cleanup result",
                  result.verification_detail, detail="\n".join(lines))
        self.app.ui_refresh_device(silent=True)

    def on_error(self, exc) -> None:
        show_info(self, self.theme, "Cache cleanup failed", str(exc))

    # ---------------------------------------------------- /sdcard junk scanner
    def _min_large_mb(self) -> int:
        val = self.junk_thresh_var.get()
        if "25" in val:
            return 25
        if "100" in val:
            return 100
        return 50

    def scan_junk(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        min_mb = self._min_large_mb()
        self.junk_status.configure(text="Scanning /sdcard user folders\u2026")

        def done(items) -> None:
            rows = [{
                "iid": item.path,
                "checked": False,
                "name": item.name,
                "category": item.category,
                "size": human_bytes(item.size_bytes),
                "path": item.path,
                "sort_size": item.size_bytes,
                "tag": "risk_YELLOW" if item.category.startswith("Leftover") else "normal",
            } for item in items]
            self.junk_table.set_rows(rows)
            total = sum(i.size_bytes for i in items)
            self.junk_status.configure(
                text=f"Found {len(items)} file(s) ({human_bytes(total)} total)."
                if items else "No leftover APKs/XAPKs or large files found."
            )

        async_call(
            self, lambda: self.controller.scan_storage_junk(min_large_mb=min_mb),
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "Scan failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def delete_selected_junk(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        selected = self.junk_table.checked_ids()
        if not selected:
            show_info(self, self.theme, "Nothing selected",
                      "Tick the checkbox beside each file you want to delete.")
            return
        total_bytes = sum(
            int((self.junk_table.row(iid) or {}).get("sort_size", 0) or 0)
            for iid in selected
        )
        lines = [f"Files to delete: {len(selected)} ({human_bytes(total_bytes)} total)", ""]
        lines.extend(f"\u2022 {path}" for path in selected)
        lines.extend(["", "Deleted files are removed permanently from /sdcard."])
        if not ask_confirm(
            self, self.theme, "Delete selected files?",
            "These files will be removed from the Fire TV Cube and verified gone.",
            lines, confirm_text=f"Delete {len(selected)} file(s)",
            danger=True, extra_check="I want to permanently delete the selected file(s)",
        ):
            return
        self.junk_status.configure(text="Deleting selected file(s)\u2026")

        def done(results) -> None:
            ok = sum(1 for _p, verified, _d in results if verified)
            detail = "\n".join(
                f"{'OK' if v else 'FAILED'}: {p} — {d}" for p, v, d in results
            )
            show_info(self, self.theme, "Deletion results",
                      f"Deleted and verified {ok} of {len(results)} file(s).",
                      detail=detail)
            self.scan_junk()
            self.app.ui_refresh_device(silent=True)

        self.app._run(
            lambda: self.controller.delete_storage_files(selected),
            done,
            busy_text="Deleting selected files from /sdcard\u2026",
        )
