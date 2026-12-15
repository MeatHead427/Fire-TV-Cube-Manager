"""Change history: every attempted change, its verified outcome and recovery."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from ...controller import Event
from ...operations import ACTION_LABELS
from ..theme import COLORS
from ..widgets import (Card, DataTable, ScrollFrame, SectionHeading, ask_confirm,
                       show_info)
from . import BasePage

HISTORY_COLUMNS = [
    ("time", "When", 150, "w"),
    ("app", "Application", 200, "w"),
    ("package", "Package name", 250, "w"),
    ("action", "Action", 170, "w"),
    ("outcome", "Outcome", 170, "w"),
    ("verified", "Verified", 90, "center"),
]


class HistoryPage(BasePage):
    title = "Change History"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        # Scrollable body with fixed-height tables: every card keeps its natural size
        # and stays mapped, even when the window is smaller than the full content.
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Change history",
                       "Every change attempted by this application, with the device's "
                       "answer and the verification result.").pack(anchor="w")

        toolbar = tk.Frame(body, bg=COLORS["bg"])
        toolbar.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        ttk.Button(toolbar, text="REFRESH", style="Accent.TButton",
                   command=self.reload).pack(side="left")
        ttk.Button(toolbar, text="EXPORT CSV", style="TButton",
                   command=lambda: self.export(False)).pack(side="left",
                                                             padx=(theme.px(8), 0))
        ttk.Button(toolbar, text="EXPORT JSON", style="TButton",
                   command=lambda: self.export(True)).pack(side="left",
                                                           padx=(theme.px(8), 0))
        ttk.Button(toolbar, text="EXPORT INVENTORY SNAPSHOT", style="TButton",
                   command=self.export_snapshot).pack(side="left", padx=(theme.px(8), 0))
        self.restore_button = ttk.Button(toolbar, text="RESTORE / RE-ENABLE",
                                         style="Ghost.TButton", command=self.restore,
                                         state="disabled")
        self.restore_button.pack(side="left", padx=(theme.px(8), 0))

        self.status = tk.Label(body, text="", bg=COLORS["bg"],
                               fg=COLORS["text_muted"], font=theme.small, anchor="w")
        self.status.pack(fill="x", padx=pad, pady=(0, theme.px(6)))

        table_card = Card(body, theme, padding=10)
        table_card.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        self.table = DataTable(table_card.body, HISTORY_COLUMNS, theme, height=10,
                               on_select=self.on_select)
        self.table.pack(fill="both", expand=True)

        self.empty_label = tk.Label(
            body, text="", bg=COLORS["surface"], fg=COLORS["text_dim"],
            font=theme.base, anchor="w", justify="left",
            padx=theme.px(14), pady=theme.px(10), wraplength=theme.px(960))
        self.empty_label.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        self.empty_label.pack_forget()

        detail = Card(body, theme, "Selected change")
        detail.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        self.detail_card = detail
        self.detail = tk.Text(detail.body, bg=COLORS["surface"], fg=COLORS["text_dim"],
                              font=theme.base, height=7, relief="flat", wrap="word")
        self.detail.pack(fill="x")
        self.detail.insert("1.0", "Select a change above to see the exact command, the "
                                  "device's answer and the recovery options.")
        self.detail.configure(state="disabled")

        snaps = Card(body, theme, "Inventory snapshots")
        snaps.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        self.snap_table = DataTable(
            snaps.body,
            [("time", "When", 150, "w"), ("device", "Device", 220, "w"),
             ("count", "Packages", 90, "center"), ("path", "File", 520, "w")],
            theme, height=4)
        self.snap_table.pack(fill="x")
        self.snap_empty = tk.Label(
            snaps.body, text="", bg=COLORS["surface"], fg=COLORS["text_muted"],
            font=theme.small, anchor="w", justify="left",
            wraplength=theme.px(960))
        self.snap_empty.pack(fill="x", pady=(theme.px(6), 0))
    # ---------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        self.reload()

    def on_event(self, event, payload=None) -> None:
        if event == Event.INVENTORY and self.winfo_ismapped():
            self.reload()

    def reload(self) -> None:
        rows = self.controller.history.operations(limit=500)
        table_rows = []
        for row in rows:
            verified = bool(row["verified"])
            table_rows.append({
                "iid": str(row["id"]),
                "time": row["timestamp"],
                "app": row["package_label"] or "\u2014",
                "package": row["package"],
                "action": ACTION_LABELS.get(row["action"], row["action"]),
                "outcome": ("Verified success" if verified and row["return_code"] == 0
                            else ("Command accepted, unverified" if row["return_code"] == 0
                                  else "Failed")),
                "verified": "Yes" if verified else "No",
                "tag": "normal" if verified else "muted",
                "sort_time": row["timestamp"],
                "sort_app": (row["package_label"] or "").lower(),
            })
        self.table.set_rows(table_rows)
        total = self.controller.history.count_operations()
        self.status.configure(
            text=f"{total} change(s) recorded \u2022 showing the latest {len(rows)}")
        if rows:
            self.empty_label.pack_forget()
        else:
            self.empty_label.configure(
                text="No history available yet. Nothing has been changed on this Fire TV "
                     "Cube by Fire TV Cube Manager. Every confirmed action will be listed "
                     "here with its exact command, the device's answer and the verification "
                     "result.")
            # Pack in the intended position (above the detail card), not at the end.
            self.empty_label.pack(fill="x", padx=self.page_padding(),
                                  pady=(0, self.theme.px(8)),
                                  before=self.detail_card)

        snap_rows = []
        for row in self.controller.history.snapshots(limit=50):
            snap_rows.append({
                "iid": str(row["id"]),
                "time": row["timestamp"],
                "device": row["device_model"] or "\u2014",
                "count": str(row["package_count"]),
                "path": row["path"],
                "tag": "normal",
            })
        self.snap_table.set_rows(snap_rows)
        if snap_rows:
            self.snap_empty.pack_forget()
        else:
            self.snap_empty.configure(
                text="No inventory snapshots yet. One is written automatically before any "
                     "change and can be taken manually with EXPORT INVENTORY SNAPSHOT.")
            self.snap_empty.pack(fill="x", pady=(self.theme.px(6), 0))

    def on_select(self, iid: str) -> None:
        record = self._record(iid)
        text = "No record selected."
        self.restore_button.configure(state="disabled")
        if record is not None:
            verified = bool(record["verified"])
            lines = [
                f"Application:  {record['package_label'] or 'unknown'}",
                f"Package:      {record['package']}",
                f"Action:       {ACTION_LABELS.get(record['action'], record['action'])}",
                f"When:         {record['timestamp']}",
                f"Device:       {record['device_model'] or 'unknown'}  "
                f"({record['fire_os'] or 'Fire OS version not recorded'})",
                f"State before: {record['before_state'] or 'not recorded'}",
                f"Command:      {record['command']}",
                f"Exit code:    {record['return_code']}",
                f"Verification: {record['verification_detail']}",
                f"Outcome:      {'verified' if verified else 'not verified'}",
                f"Recovery:     {record['recovery'] or 'no recovery note recorded'}",
            ]
            if record["output"]:
                lines.append(f"Device said:  {record['output']}")
            text = "\n".join(lines)
            if self._restorable(record):
                self.restore_button.configure(state="normal")
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.configure(state="disabled")

    def _record(self, iid: str):
        try:
            return self.controller.history.get_operation(int(iid))
        except (TypeError, ValueError):
            return None

    def _restorable(self, record) -> bool:
        return record["action"] in ("uninstall", "uninstall-user", "disable")

    # ----------------------------------------------------------------- actions
    def export(self, as_json: bool) -> None:
        path, error = self.controller.export_history(as_json)
        if path:
            show_info(self, self.theme, "History exported",
                      "The change history has been written to a file.", detail=path)
        else:
            show_info(self, self.theme, "Could not export", error)

    def export_snapshot(self) -> None:
        path, error = self.controller.export_snapshot(
            note="Manual inventory snapshot from Change History")
        if path:
            show_info(self, self.theme, "Inventory snapshot saved",
                      "A package inventory has been written. This is a list of installed "
                      "packages, not a full device backup.", detail=path)
            self.reload()
        else:
            show_info(self, self.theme, "Could not export", error)

    def restore(self) -> None:
        iid = self.table.selected_id()
        record = self._record(iid) if iid else None
        if record is None:
            return
        action = ("enable" if record["action"] == "disable" else "restore")
        label = record["package_label"] or record["package"]
        explanation = (
            "Enable switches the package back on." if action == "enable"
            else "Restore reinstalls the system copy for user 0.")
        confirmed = ask_confirm(
            self, self.theme, "Restore this application?",
            f"{label} ({record['package']}) will be restored on the Fire TV Cube.",
            [
                f"Recorded action: {ACTION_LABELS.get(record['action'], record['action'])}",
                f"Performed:       {record['timestamp']}",
                f"New action:      {explanation}",
                "",
                "Restoration only works while the package still exists on the device. If "
                "the APK or system copy was removed, reinstall it from the Amazon Appstore "
                "or your own APK file.",
            ],
            confirm_text="Restore now", danger=False)
        if confirmed:
            self.app.run_package_action(
                record["package"], action, force=True, skip_confirm=True,
                on_done=lambda _r: self.reload(),
            )

# --END--