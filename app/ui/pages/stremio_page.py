"""MANAGE STREMIO: status, add-ons, Torrentio, cleanup review, backup, diagnostics.

Every value shown here comes from a real device read or a real manifest fetch; when
something cannot be known (for example the account's add-on list before Android
writes a backup the owner approves), the page says so instead of guessing.
"""

from __future__ import annotations

import tkinter as tk
import time
from pathlib import Path
from tkinter import ttk
from typing import List, Optional

from ... import paths, stremio
from ..theme import COLORS
from ..widgets import (Card, DataTable, ScrollFrame, SectionHeading, ask_confirm,
                       async_call, show_error, show_info)
from . import BasePage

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
    title = "Manage Stremio"
    subtitle = ("Verify the installed Stremio, keep Torrentio intact, and review paid "
                "add-ons before anything is changed.")

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.rows: List[stremio.AddonRow] = []
        self.torrentio = stremio.TorrentioStatus()
        self.install = stremio.StremioInstall()
        self.last_backup: Optional[stremio.StremioBackup] = None
        self._busy = False

        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Manage Stremio",
                       "Stremio is already installed. Nothing here reinstalls it, "
                       "clears its data or signs it out.").pack(anchor="w")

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
