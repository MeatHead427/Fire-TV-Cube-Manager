"""Complete application inventory with search, filters, sorting and selection."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional

from ... import catalog, risk
from ...controller import Event
from ...formatting import human_bytes
from ...operations import ACTION_LABELS, build_plan
from ...packages import (FILTER_ALL, FILTER_AMAZON, FILTER_BLOAT, FILTER_DISABLED,
                         FILTER_PAID, FILTER_PROTECTED, FILTER_REMOVABLE,
                         FILTER_SIDELOADED, FILTER_SYSTEM, FILTER_USER, FILTERS,
                         PackageInfo)
from ..theme import COLORS, risk_color, risk_label
from ..widgets import (Card, DataTable, Dialog, KeyValueGrid, SectionHeading,
                       ask_confirm, show_info)
from . import BasePage

COLUMNS = [
    ("name", "Application", 205, "w"),
    ("package", "Package name", 215, "w"),
    ("version", "Version", 125, "w"),
    ("type", "Type", 112, "w"),
    ("status", "Status", 84, "w"),
    ("size", "Size", 80, "w"),
    ("risk", "Risk", 116, "w"),
]


class AppsPage(BasePage):
    title = "Installed Apps"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()

        header = tk.Frame(self, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(8)))
        SectionHeading(header, theme, "Installed applications",
                       "Every package the Fire TV Cube reports, including system "
                       "components. Select an app to review it before any change.").pack(
            anchor="w")
        self.counts_label = tk.Label(header, text="No inventory loaded yet.",
                                     bg=COLORS["bg"], fg=COLORS["text_dim"],
                                     font=theme.base, anchor="w")
        self.counts_label.pack(anchor="w", pady=(theme.px(6), 0))

        # ------------------------------------------------------------ controls
        controls = tk.Frame(self, bg=COLORS["bg"])
        controls.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        tk.Label(controls, text="Search", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=theme.small).pack(side="left", padx=(0, theme.px(6)))
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_a: self.render_rows())
        search = ttk.Entry(controls, textvariable=self.search_var, width=34,
                           font=theme.base)
        search.pack(side="left", padx=(0, theme.px(14)))
        tk.Label(controls, text="Filter", bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=theme.small).pack(side="left", padx=(0, theme.px(6)))
        self.filter_var = tk.StringVar(value=str(self.controller.settings.get(
            "filter_apps", FILTER_ALL)))
        filter_box = ttk.Combobox(controls, textvariable=self.filter_var, values=list(FILTERS),
                                  state="readonly", width=26, font=theme.base)
        filter_box.pack(side="left")
        filter_box.bind("<<ComboboxSelected>>", self._on_filter_changed)
        ttk.Button(controls, text="REFRESH APPLICATION LIST", style="TButton",
                   command=self.app.ui_refresh_inventory).pack(side="left",
                                                               padx=(theme.px(14), 0))
        ttk.Button(controls, text="EXPORT LIST", style="Ghost.TButton",
                   command=self.export_list).pack(side="left", padx=(theme.px(8), 0))

        actions = tk.Frame(self, bg=COLORS["bg"])
        actions.pack(fill="x", padx=pad, pady=(0, theme.px(8)))
        ttk.Button(actions, text="SELECT ALL USER APPLICATIONS", style="TButton",
                   command=self.select_all_user).pack(side="left")
        ttk.Button(actions, text="CLEAR SELECTION", style="Ghost.TButton",
                   command=self.clear_selection).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(actions, text="VIEW DETAILS", style="TButton",
                   command=self.view_selected).pack(side="left", padx=(theme.px(8), 0))
        self.remove_button = ttk.Button(actions, text="REVIEW & REMOVE SELECTED",
                                        style="Danger.TButton", command=self.review_removal)
        self.remove_button.pack(side="left", padx=(theme.px(8), 0))
        self.selection_label = tk.Label(actions, text="0 selected", bg=COLORS["bg"],
                                        fg=COLORS["text_dim"], font=theme.base)
        self.selection_label.pack(side="left", padx=(theme.px(12), 0))

        # --------------------------------------------------------------- table
        table_card = Card(self, theme, padding=10)
        table_card.pack(fill="both", expand=True, padx=pad, pady=(0, theme.px(6)))
        self._checked: set = set()
        self.table = DataTable(
            table_card.body, COLUMNS, theme, check_column=True, height=18,
            on_double_click=self.open_details,
            on_select=lambda _iid: None,
            on_toggle=self._on_row_toggle)
        self.table.pack(fill="both", expand=True)

        self.note = tk.Label(
            self, text="Names prefixed with \u2248 are derived from the package id: the "
                       "device does not expose application labels over ADB.",
            bg=COLORS["bg"], fg=COLORS["text_muted"], font=theme.small, anchor="w")
        self.note.pack(fill="x", padx=pad, pady=(0, theme.px(10)))
    # ------------------------------------------------------------------ render
    def on_show(self) -> None:
        self.render_rows()
        if self.connected() and self.inventory is None:
            self.app.ui_refresh_inventory(silent=True)

    def on_event(self, event, payload=None) -> None:
        if event in (Event.INVENTORY, Event.DEVICE, Event.STATE):
            self.render_rows()

    def _on_filter_changed(self, _event=None) -> None:
        self.controller.settings.set("filter_apps", self.filter_var.get())
        self.render_rows()

    def matches(self, pkg: PackageInfo, level: str, filter_name: str) -> bool:
        if filter_name == FILTER_USER:
            return not pkg.is_system and not pkg.uninstalled_for_user
        if filter_name == FILTER_AMAZON:
            return pkg.is_amazon
        if filter_name == FILTER_SYSTEM:
            return pkg.is_system
        if filter_name == FILTER_SIDELOADED:
            return "Likely sideloaded" in pkg.installation_source
        if filter_name == FILTER_DISABLED:
            return not pkg.enabled
        if filter_name == FILTER_REMOVABLE:
            assessment = self.controller.assessment(pkg.name)
            return level in (risk.GREEN, risk.YELLOW) and bool(
                assessment.can_uninstall or assessment.can_uninstall_user
                or assessment.can_disable)
        if filter_name == FILTER_PROTECTED:
            return level == risk.RED
        if filter_name == FILTER_BLOAT:
            return pkg.name in (catalog.BLOATWARE_PACKAGES | catalog.TELEMETRY_AD_PACKAGES)
        if filter_name == FILTER_PAID:
            return pkg.name in catalog.PAID_SERVICE_PACKAGES
        return True

    def visible_packages(self) -> List[PackageInfo]:
        query = self.search_var.get().strip().lower()
        filter_name = self.filter_var.get() or FILTER_ALL
        result = []
        for pkg in self.packages():
            level = self.controller.assessment(pkg.name).level
            if not self.matches(pkg, level, filter_name):
                continue
            if query and query not in pkg.search_blob():
                continue
            result.append(pkg)
        return result

    def render_rows(self) -> None:
        packages = self.packages()
        if not packages:
            self.table.clear()
            self.counts_label.configure(
                text=("Connected, no inventory yet \u2014 press REFRESH APPLICATION LIST."
                      if self.connected() else "Not connected to a Fire TV Cube."))
            self.update_selection_label()
            return

        counts = self.controller.inventory.counts() if self.controller.inventory else {}
        self.counts_label.configure(
            text=(f"{counts.get('total', 0)} packages  \u2022  {counts.get('user', 0)} user  "
                  f"\u2022  {counts.get('system', 0)} system  \u2022  "
                  f"{counts.get('amazon', 0)} Amazon  \u2022  "
                  f"{counts.get('disabled', 0)} disabled  \u2022  "
                  f"{counts.get('sideloaded', 0)} likely sideloaded"))

        rows = []
        for pkg in self.visible_packages():
            level = self.controller.assessment(pkg.name).level
            rows.append({
                "iid": pkg.name,
                "checked": pkg.name in self._checked,
                "name": pkg.display_label,
                "package": pkg.name,
                "version": pkg.version_name or "\u2014",
                "type": pkg.location_label,
                "status": pkg.status_label,
                "size": human_bytes(pkg.size_bytes, "Unknown"),
                "risk": f"\u25cf {risk_label(level)}",
                "tag": "muted" if not pkg.enabled else f"risk_{level}",
                "sort_name": pkg.label.lower(),
                "sort_package": pkg.name.lower(),
                "sort_version": pkg.version_name.lower(),
                "sort_type": pkg.location_label.lower(),
                "sort_status": pkg.status_label.lower(),
                "sort_size": pkg.size_bytes if pkg.size_bytes is not None else -1,
                "sort_risk": {"RED": 0, "YELLOW": 1, "GRAY": 2, "GREEN": 3}.get(level, 4),
            })
        self.table.set_rows(rows)
        if not rows:
            self.counts_label.configure(
                text=("No applications match the current filter or search. "
                      f"({counts.get('total', 0)} packages on the device)"))
        self.update_selection_label()

    def _on_row_toggle(self, iid: str, checked: bool) -> None:
        if checked:
            self._checked.add(iid)
        else:
            self._checked.discard(iid)
        self.update_selection_label()

    def update_selection_label(self) -> None:
        known_names = {pkg.name for pkg in self.packages()}
        if known_names:
            self._checked.intersection_update(known_names)
        count = len(self._checked)
        self.selection_label.configure(text=f"{count} selected" if count else "0 selected")
        self.remove_button.configure(
            text=(f"REVIEW & REMOVE SELECTED ({count})" if count
                  else "REVIEW & REMOVE SELECTED"),
            state=("normal" if count else "disabled"))
    # ----------------------------------------------------------------- select
    def select_all_user(self) -> None:
        targets = []
        for pkg in self.visible_packages():
            assessment = self.controller.assessment(pkg.name)
            if pkg.is_system or pkg.uninstalled_for_user:
                continue
            if assessment.level == risk.GREEN and assessment.can_uninstall:
                targets.append(pkg.name)
        self._checked.update(targets)
        self.table.set_checked(targets, True)
        self.update_selection_label()
        if not targets:
            show_info(self, self.theme, "Nothing selected",
                      "There are no user-installed applications in the current view. "
                      "Protected system components are never selected automatically.")

    def clear_selection(self) -> None:
        self._checked.clear()
        self.table.set_checked(list(self.table.checked_ids()), False)
        self.update_selection_label()

    # ------------------------------------------------------------------ detail
    def view_selected(self) -> None:
        iid = self.table.selected_id()
        if not iid:
            show_info(self, self.theme, "Select an application",
                      "Click an application in the list first, or double-click it.")
            return
        self.open_details(iid)

    def open_details(self, iid: str) -> None:
        pkg = self.controller.package(iid)
        if pkg is None:
            return
        dialog = AppDetailsDialog(self, self.theme, self.controller, pkg)
        action = dialog.show()
        if action:
            self.app.run_package_action(iid, action)

    # ------------------------------------------------------------------ export
    def export_list(self) -> None:
        path, error = self.controller.export_snapshot(
            note="Inventory exported from the Installed Apps screen")
        if path:
            show_info(self, self.theme, "Inventory exported",
                      "A package inventory snapshot has been written.", detail=path)
        else:
            show_info(self, self.theme, "Could not export", error)

    # ------------------------------------------------------------------ removal
    def review_removal(self) -> None:
        ids = sorted(self._checked) if self._checked else list(self.table.checked_ids())
        checked = [self.controller.package(iid) for iid in ids]
        checked = [pkg for pkg in checked if pkg is not None]
        if not checked:
            show_info(self, self.theme, "Nothing selected",
                      "Tick the applications you want to review first.")
            return

        plan = build_plan(checked, self.controller.assessments, "auto")
        refused = [pkg for pkg in checked if pkg not in [p for p, _a, _s in plan]]
        if not plan:
            show_info(self, self.theme, "No action available",
                      "None of the selected packages can be changed safely. "
                      "Protected components are never modified.")
            return

        lines = ["A package inventory will be exported before anything changes.\n"]
        for pkg, action, assessment in plan:
            lines.append(f"{pkg.label}  ({pkg.name})")
            lines.append(f"    Action:        {ACTION_LABELS.get(action, action)}")
            lines.append(f"    Current state: {pkg.status_label}")
            lines.append(f"    Risk level:    {assessment.level} \u2014 {assessment.headline}")
            if assessment.consequences:
                lines.append(f"    Effect:        {assessment.consequences[0]}")
            if assessment.recovery:
                lines.append(f"    Recovery:      {assessment.recovery[0]}")
            lines.append("")
        if refused:
            lines.append("Kept unchanged because they are protected or not verifiably safe:")
            for pkg in refused:
                assessment = self.controller.assessment(pkg.name)
                lines.append(f"    {pkg.label} ({pkg.name}) \u2014 {assessment.level}")
            lines.append("")

        message = (f"{len(plan)} package(s) will be changed. Review every line below, then "
                   "confirm. Nothing is changed until you press the confirm button.")
        confirmed = ask_confirm(
            self, self.theme, "Review changes before applying", message, lines,
            confirm_text=f"Apply {len(plan)} change(s)", danger=True,
            extra_check="I have read the consequences and want to continue",
            height=560)
        if not confirmed:
            self.app.set_status("Removal cancelled \u2014 nothing was changed.")
            return

        snapshot_path, error = self.controller.export_snapshot(
            note="Automatic snapshot taken before removing packages")
        if snapshot_path:
            self.app.set_status(f"Inventory snapshot saved: {snapshot_path}")
        else:
            self.app.set_status(f"Inventory snapshot could not be written: {error}")

        self.app.run_plan(plan, on_done=self.after_removal)

    def after_removal(self, results) -> None:
        self.app.ui_refresh_inventory(silent=True)
        lines = []
        for result in results:
            lines.append(f"{result.label}  ({result.package})")
            lines.append(f"    Action:   {ACTION_LABELS.get(result.action, result.action)}")
            lines.append(f"    Outcome:  {result.headline()}")
            lines.append(f"    Verified: {result.verification_detail}")
            if result.output:
                lines.append(f"    Device said: {result.output}")
            lines.append("")
        summary = (f"{sum(1 for r in results if r.verified)} of {len(results)} change(s) "
                   "were verified by re-reading the device.")
        show_info(self, self.theme, "Change results", summary, detail="\n".join(lines),
                  height=520)
        self.clear_selection()


class AppDetailsDialog(Dialog):
    """Package dossier with only the actions the device can actually support."""

    def __init__(self, parent, theme, controller, pkg: PackageInfo):
        super().__init__(parent, theme, f"{pkg.label}", width=820, height=700,
                         resizable=True)
        assessment = controller.assessment(pkg.name)

        level_color = risk_color(assessment.level)
        badge_row = tk.Frame(self.body, bg=COLORS["bg"])
        badge_row.pack(fill="x")
        tk.Label(badge_row, text=f"\u25cf  {assessment.level} \u2014 {risk_label(assessment.level)}",
                 bg=COLORS["bg"], fg=level_color,
                 font=theme.font(11, "bold")).pack(side="left")
        tk.Label(badge_row, text=f"confidence: {assessment.confidence}", bg=COLORS["bg"],
                 fg=COLORS["text_muted"], font=theme.small).pack(side="left",
                                                                 padx=(theme.px(12), 0))
        tk.Label(self.body, text=assessment.headline, bg=COLORS["bg"], fg=COLORS["text"],
                 font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(760)).pack(anchor="w", pady=(theme.px(6), theme.px(8)))

        pages = ttk.Notebook(self.body)
        pages.pack(fill="both", expand=True)
        details_tab = tk.Frame(pages, bg=COLORS["surface"])
        safety_tab = tk.Frame(pages, bg=COLORS["surface"])
        pages.add(details_tab, text="  Details  ")
        pages.add(safety_tab, text="  Safety review  ")

        grid = KeyValueGrid(details_tab, theme, bg=COLORS["surface"], columns=2)
        grid.pack(fill="both", expand=True, padx=theme.px(12), pady=theme.px(12))
        entries = [
            ("Package name", pkg.name),
            ("Version", pkg.version_name or "Not reported"),
            ("Version code", str(pkg.version_code) if pkg.version_code else "Not reported"),
            ("Install location", pkg.location_label),
            ("Installation source", pkg.installation_source),
            ("Category", pkg.category),
            ("Vendor", pkg.vendor),
            ("Currently", pkg.status_label),
            ("System application", "Yes" if pkg.is_system else "No"),
            ("Updated system app", "Yes" if pkg.is_updated_system else "No"),
            ("Privileged", "Yes" if pkg.is_privileged else "No"),
            ("Storage used", human_bytes(pkg.size_bytes, "Not reported")),
            ("Cache", human_bytes(pkg.cache_bytes, "Not reported")),
            ("Min / target SDK", f"{pkg.min_sdk or '?'} / {pkg.target_sdk or '?'}"),
            ("CPU ABI", pkg.arch or "Not reported"),
            ("UID", str(pkg.uid) if pkg.uid else "Not reported"),
            ("First installed", pkg.first_install or "Not reported"),
            ("Last updated", pkg.last_update or "Not reported"),
            ("Code path", pkg.code_path or "Not reported"),
            ("Data directory", pkg.data_dir or "Not reported"),
        ]
        for key, value in entries:
            grid.add(key, value)

        safety = tk.Text(safety_tab, bg=COLORS["surface"], fg=COLORS["text_dim"],
                         font=theme.base, wrap="word", relief="flat",
                         padx=theme.px(12), pady=theme.px(10))
        scrollbar = ttk.Scrollbar(safety_tab, orient="vertical", command=safety.yview)
        safety.configure(yscrollcommand=scrollbar.set)
        safety.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        blocks = ["WHY THIS CLASSIFICATION"]
        blocks.extend(f"\u2022  {line}" for line in (assessment.reasons or ["No reasons recorded."]))
        blocks.append("\nPOSSIBLE CONSEQUENCES")
        blocks.extend(f"\u2022  {line}" for line in (assessment.consequences or ["None recorded."]))
        blocks.append("\nRECOVERY OPTIONS")
        blocks.extend(f"\u2022  {line}" for line in (assessment.recovery or ["None available."]))
        if assessment.notes:
            blocks.append("\nNOTES")
            blocks.extend(f"\u2022  {line}" for line in assessment.notes)
        blocks.append("\nRECOMMENDED ACTION")
        blocks.append("   " + (assessment.recommended_action or "Leave unchanged"))
        safety.insert("1.0", "\n".join(blocks))
        safety.configure(state="disabled")

        # -------------------------------------------------------------- actions
        tk.Label(self.footer, text="Supported actions for this package:",
                 bg=COLORS["bg"], fg=COLORS["text_muted"], font=theme.small).pack(
            side="left", padx=(0, theme.px(8)))

        def add_action(label: str, action: str, style: str = "TButton") -> None:
            def choose() -> None:
                self.result = action
                self.destroy()

            ttk.Button(self.footer, text=label, style=style, command=choose).pack(
                side="right", padx=(theme.px(6), 0))

        if assessment.can_restore:
            add_action("RESTORE FOR USER 0", risk.ACTION_RESTORE, "Accent.TButton")
        if assessment.can_enable:
            add_action("ENABLE", risk.ACTION_ENABLE, "Accent.TButton")
        if assessment.can_uninstall_user:
            add_action("REMOVE FOR USER 0 (REVERSIBLE)", risk.ACTION_UNINSTALL_USER,
                       "Danger.TButton")
        if assessment.can_uninstall:
            add_action("UNINSTALL", risk.ACTION_UNINSTALL, "Danger.TButton")
        if assessment.can_disable:
            add_action("DISABLE", risk.ACTION_DISABLE, "Danger.TButton")
        if assessment.can_open:
            add_action("OPEN ON FIRE TV", risk.ACTION_OPEN)
        ttk.Button(self.footer, text="Close", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(theme.px(6), 0))

# --END--