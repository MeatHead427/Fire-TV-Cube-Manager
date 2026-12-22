"""Clean & Optimize: automated Fire TV cleaner, performance tweaks and reversible tools."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional

from ... import cleaner, risk
from ...formatting import human_bytes
from ...operations import ACTION_LABELS, build_plan
from ...packages import PackageInfo
from ..theme import COLORS
from ..widgets import (Card, DataTable, Dialog, ScrollFrame, SectionHeading,
                       ask_confirm, async_call, show_error, show_info)
from . import BasePage

#: Feature, availability, explanation. Availability is honest, not aspirational.
#: Explanations are kept to one readable line so the table needs no horizontal scroll.
FEATURES = [
    ("Change the order of home-screen tiles", "On the TV",
     "Home \u2192 Your Apps & Channels \u2192 Options \u2192 Move, on the device."),
    ("Hide an unwanted app from the home screen", "Supported (reversible)",
     "Disabling hides the app and stops it running. Enable restores it."),
    ("Reduce Amazon recommendations", "Restricted by Amazon",
     "Produced by protected Fire OS parts; removing them needs root."),
    ("Replace the Fire TV launcher", "Not supported",
     "Blocked by Fire OS. Workarounds break after updates, so not offered."),
    ("Turn off background applications", "Supported (reversible)",
     "Non-critical background packages only; boot, network and input stay."),
    ("Screensaver and ambient display", "On the TV",
     "Configured in Fire TV Settings; this app can open it for you."),
    ("Display, audio and accessibility", "On the TV",
     "Fire OS settings that ADB cannot change safely. Opened on request."),
    ("Choose which app starts on wake", "Restricted",
     "Controlled by Fire OS; no supported way to force another app."),
    ("Keep remote-control navigation working", "Guaranteed",
     "Input, launcher and remote components are never disabled here."),
]


SUPPORTED_STATUSES = ("Supported (reversible)", "Guaranteed", "On the TV")


class CleanupPage(BasePage):
    title = "Clean & Optimize"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(
            header, theme, "Clean & Optimize Fire TV",
            "Automated bloatware, ad/telemetry and paid-service cleanup, performance "
            "tweaks, and reversible Fire OS controls."
        ).pack(anchor="w")

        # ------------------------------------------ Clean My Fire TV (presets)
        clean_card = Card(
            body, theme, "Clean My Fire TV — automated cleaner",
            "Reversible via pm disable-user --user 0"
        )
        clean_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        preset_row = tk.Frame(clean_card.body, bg=COLORS["surface"])
        preset_row.pack(fill="x")
        tk.Label(preset_row, text="Cleanup routine", bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.small).pack(
            side="left", padx=(0, theme.px(8)))

        saved_key = str(self.controller.settings.get("clean_preset", "recommended")
                        or "recommended")
        initial_preset = cleaner.get_preset(saved_key)
        self.preset_var = tk.StringVar(value=initial_preset.label)
        self.preset_combo = ttk.Combobox(
            preset_row,
            textvariable=self.preset_var,
            values=[p.label for p in cleaner.CLEAN_PRESETS],
            state="readonly",
            width=54,
            font=theme.base,
        )
        self.preset_combo.pack(side="left", fill="x", expand=True)
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_changed)

        self.clean_button = ttk.Button(
            preset_row, text="CLEAN MY FIRE TV", style="Accent.TButton",
            command=self.launch_clean_routine)
        self.clean_button.pack(side="left", padx=(theme.px(10), 0))
        self.undo_clean_button = ttk.Button(
            preset_row, text="UNDO CLEAN (RESTORE DISABLED)", style="TButton",
            command=lambda: self.launch_clean_routine("restore_all"))
        self.undo_clean_button.pack(side="left", padx=(theme.px(8), 0))

        self.preset_desc = tk.Label(
            clean_card.body, text=initial_preset.description,
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(980))
        self.preset_desc.pack(fill="x", pady=(theme.px(8), 0))

        # ---------------------------------------- Performance & display tweaks
        tweak_card = Card(
            body, theme, "Performance & display tweaks",
            "Inspired by open-source Fire TV optimizers (tv-tweak / TDUK)"
        )
        tweak_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        tweak_grid = tk.Frame(tweak_card.body, bg=COLORS["surface"])
        tweak_grid.pack(fill="x")
        for idx in range(3):
            tweak_grid.grid_columnconfigure(idx, weight=1, uniform="tweak")

        self.anim_var = tk.StringVar(value=cleaner.TWEAK_ANIMATION_OPTIONS[1][0])
        self.sleep_var = tk.StringVar(value=cleaner.TWEAK_SLEEP_OPTIONS[1][0])
        self.screen_var = tk.StringVar(value=cleaner.TWEAK_SCREENSAVER_OPTIONS[0][0])

        for col, (label, var, options) in enumerate((
            ("UI animation speed", self.anim_var, cleaner.TWEAK_ANIMATION_OPTIONS),
            ("Device sleep timeout", self.sleep_var, cleaner.TWEAK_SLEEP_OPTIONS),
            ("Screensaver / ambient timeout", self.screen_var,
             cleaner.TWEAK_SCREENSAVER_OPTIONS),
        )):
            cell = tk.Frame(tweak_grid, bg=COLORS["surface"])
            cell.grid(row=0, column=col, sticky="ew",
                      padx=(0 if col == 0 else theme.px(10), 0))
            tk.Label(cell, text=label.upper(), bg=COLORS["surface"],
                     fg=COLORS["text_muted"], font=theme.font(8.5, "bold"),
                     anchor="w").pack(fill="x")
            ttk.Combobox(
                cell, textvariable=var,
                values=[opt[0] for opt in options],
                state="readonly", font=theme.base,
            ).pack(fill="x", pady=(theme.px(4), 0))

        tweak_actions = tk.Frame(tweak_card.body, bg=COLORS["surface"])
        tweak_actions.pack(fill="x", pady=(theme.px(10), 0))
        ttk.Button(tweak_actions, text="READ CURRENT", style="TButton",
                   command=self.read_tweaks).pack(side="left")
        ttk.Button(tweak_actions, text="APPLY TWEAKS", style="Accent.TButton",
                   command=self.apply_tweaks).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(tweak_actions, text="RESTORE DEFAULTS", style="Ghost.TButton",
                   command=self.restore_tweak_defaults).pack(
            side="left", padx=(theme.px(8), 0))
        self.tweaks_status = tk.Label(
            tweak_actions,
            text="Connect and press READ CURRENT to inspect active settings.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
            anchor="w")
        self.tweaks_status.pack(side="left", padx=(theme.px(12), 0))

        # ------------------------ Auto-Updates & Sideload Protection (reversible)
        prot_card = Card(
            body, theme, "Auto-Updates & Sideload Protection (Reversible)",
            "Safe settings/appops controls \u2022 Works on Fire OS 7 & 8 without root",
            accent_color=COLORS["yellow"],
        )
        prot_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))

        self.disable_updates_var = tk.BooleanVar(value=True)
        self.chk_disable_updates = tk.Checkbutton(
            prot_card.body,
            text="Disable Auto-Updates (restrict OTA background services, AOSP OTA flag & disable Auto-Offload)",
            variable=self.disable_updates_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.base, anchor="w",
        )
        self.chk_disable_updates.pack(fill="x", anchor="w")

        self.allow_sideload_var = tk.BooleanVar(value=True)
        self.chk_allow_sideload = tk.Checkbutton(
            prot_card.body,
            text="Unblock Sideloaded Apps (Unknown Sources ON, Package Verifier OFF, grant installer permissions)",
            variable=self.allow_sideload_var,
            bg=COLORS["surface"], fg=COLORS["text"],
            activebackground=COLORS["surface"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=theme.base, anchor="w",
        )
        self.chk_allow_sideload.pack(fill="x", anchor="w", pady=(theme.px(4), 0))

        prot_btns = tk.Frame(prot_card.body, bg=COLORS["surface"])
        prot_btns.pack(fill="x", pady=(theme.px(10), 0))
        self.btn_read_protections = ttk.Button(
            prot_btns, text="READ STATUS", style="TButton",
            command=self.read_protections,
        )
        self.btn_read_protections.pack(side="left")
        self.btn_apply_protections = ttk.Button(
            prot_btns, text="APPLY TO THIS FIRE TV", style="Accent.TButton",
            command=self.apply_protections_current,
        )
        self.btn_apply_protections.pack(side="left", padx=(theme.px(8), 0))
        self.btn_apply_all_devices = ttk.Button(
            prot_btns, text="APPLY TO ALL CONNECTED FIRE TVs", style="Success.TButton",
            command=self.apply_protections_all,
        )
        self.btn_apply_all_devices.pack(side="left", padx=(theme.px(8), 0))
        self.btn_ota_dns_guide = ttk.Button(
            prot_btns, text="ROUTER / DNS OTA BLOCKLIST", style="Ghost.TButton",
            command=self.show_ota_dns_blocklist,
        )
        self.btn_ota_dns_guide.pack(side="right")

        self.protections_status = tk.Label(
            prot_card.body,
            text="Connect and click READ STATUS to inspect auto-update and sideload settings.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
            anchor="w", justify="left", wraplength=theme.px(980),
        )
        self.protections_status.pack(fill="x", pady=(theme.px(8), 0))

        # ------------------------------------------ Reversible manual pickers
        actions = Card(body, theme, "Manual reversible cleanup tools")
        actions.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        row = tk.Frame(actions.body, bg=COLORS["surface"])
        row.pack(fill="x")
        ttk.Button(row, text="HIDE APPS (DISABLE)", style="Accent.TButton",
                   command=self.choose_apps_to_hide).pack(side="left")
        ttk.Button(row, text="REDUCE BACKGROUND APPS", style="TButton",
                   command=self.choose_background_apps).pack(side="left",
                                                              padx=(theme.px(8), 0))
        ttk.Button(row, text="OPEN FIRE TV SETTINGS", style="TButton",
                   command=self.open_device_settings).pack(side="left",
                                                           padx=(theme.px(8), 0))
        ttk.Button(row, text="PREVIEW CURRENT STATE", style="Ghost.TButton",
                   command=self.preview_state).pack(side="left", padx=(theme.px(8), 0))
        tk.Label(actions.body,
                 text="Every tool here is reversible: disabled apps can be enabled again "
                      "and no application data is deleted.",
                 bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
                 anchor="w", justify="left").pack(fill="x", pady=(theme.px(10), 0))

        # ------------------------------------------------- Fire OS matrix card
        matrix = Card(body, theme, "What Fire OS allows")
        matrix.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        self.feature_table = DataTable(
            matrix.body,
            [("feature", "Feature", 325, "w"),
             ("status", "Availability", 150, "w"),
             ("explain", "What this app can do", 535, "w")],
            theme, height=9)
        self.feature_table.pack(fill="x")
        self.feature_table.set_rows([
            {"iid": f"feature-{index}", "feature": feature, "status": status,
             "explain": explain,
             "tag": "normal" if status in SUPPORTED_STATUSES else "muted"}
            for index, (feature, status, explain) in enumerate(FEATURES)
        ])

        notes = Card(body, theme, "Why some options are unavailable")
        notes.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        text = (
            "Amazon does not provide a supported way to remove promotional rows, replace "
            "the launcher or change startup behaviour. Achieving those results requires "
            "modifying protected system components or gaining root, both of which can break "
            "updates, DRM playback and the device itself.\n\n"
            "This application therefore sticks to changes Fire OS supports and that can be "
            "reversed: disabling an application, or removing it for the current user while "
            "keeping the system copy. Nothing here promises to remove advertising."
        )
        tk.Label(notes.body, text=text, bg=COLORS["surface"], fg=COLORS["text_dim"],
                 font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(980)).pack(anchor="w")

    # ---------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        saved_key = str(self.controller.settings.get("clean_preset", "recommended")
                        or "recommended")
        preset = cleaner.get_preset(saved_key)
        if self.preset_var.get() != preset.label:
            self.preset_var.set(preset.label)
            self.preset_desc.configure(text=preset.description)

    def on_event(self, event, payload=None) -> None:
        pass

    def _on_preset_changed(self, _event=None) -> None:
        preset = cleaner.get_preset(self.preset_var.get())
        self.preset_desc.configure(text=preset.description)
        self.controller.settings.set("clean_preset", preset.key)

    # -------------------------------------------------- Clean My Fire TV flow
    def launch_clean_routine(self, preset_key: Optional[str] = None) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube before running Clean My Fire TV.")
            return
        preset = cleaner.get_preset(preset_key or self.preset_var.get())
        self.preset_var.set(preset.label)
        self.preset_desc.configure(text=preset.description)
        self.controller.settings.set("clean_preset", preset.key)

        if not self.inventory:
            progress = self.app._progress_reporter("Refreshing apps: ")
            self.app._run(
                lambda: self.controller.refresh_inventory(progress=progress),
                lambda _inv: self._open_clean_review(preset.key),
                busy_text="Reading Fire TV packages before cleaning\u2026",
            )
            return
        self._open_clean_review(preset.key)

    def _open_clean_review(self, preset_key: str) -> None:
        whitelist = self.controller.effective_whitelist()
        plan = cleaner.build_clean_candidates(
            preset_key,
            self.packages(),
            self.controller.assessments,
            self.snapshot,
            whitelist=whitelist,
        )
        has_work = (bool(plan.candidates) or plan.trim_caches or plan.speed_boost
                    or bool(plan.stop_background_packages))
        if not has_work:
            show_info(
                self, self.theme, "Nothing to clean",
                f"No matching packages or maintenance steps were found for '{plan.preset.label}'.",
                detail=("This usually means the targeted bloatware or services are "
                        "already disabled or not installed on your Fire TV Cube."))
            return

        dialog = CleanReviewDialog(self, self.theme, plan, whitelist_count=len(whitelist))
        choice = dialog.show()
        if not choice:
            self.app.set_status("Clean cancelled \u2014 nothing was changed.")
            return

        selected_names = choice["packages"]
        do_trim = choice["trim_caches"]
        do_boost = choice["speed_boost"]
        do_stop = choice["stop_background"]

        selected_set = set(selected_names)
        pkg_plan = [
            (item.package, item.action, item.assessment)
            for item in plan.candidates
            if item.package.name in selected_set
        ]
        if not pkg_plan and not do_trim and not do_boost and not do_stop:
            self.app.set_status("Nothing selected \u2014 nothing was changed.")
            return

        snap_path, snap_err = self.controller.export_snapshot(
            note=f"Pre-clean snapshot ({plan.preset.key})"
        )
        self.app.set_status(
            f"Inventory snapshot saved: {snap_path}" if snap_path
            else f"Snapshot note: {snap_err}"
        )

        progress = self.app._progress_reporter()

        def work():
            before_storage = self.controller.measure_storage()
            pkg_results = []
            if pkg_plan:
                pkg_results = self.controller.operations.execute_plan(
                    pkg_plan,
                    self.snapshot,
                    progress=lambda i, t, txt: progress(f"[{i}/{t}] {txt}"),
                )
            cache_result = None
            if do_trim:
                progress("Trimming application caches\u2026")
                cache_result = self.controller.trim_caches()
            tweak_results = []
            if do_boost:
                progress("Applying snappy 0.5x UI animations\u2026")
                tweak_results = cleaner.apply_device_tweaks(
                    self.controller.adb,
                    self.controller.operations,
                    self.snapshot,
                    animation_scale="0.5",
                )
            stopped_results = []
            if do_stop and plan.stop_background_packages:
                progress("Stopping idle background user apps\u2026")
                stopped_results = self.controller.stop_background_apps(
                    plan.stop_background_packages
                )
            after_storage = self.controller.measure_storage()
            return {
                "preset": plan.preset,
                "pkg_results": pkg_results,
                "cache_result": cache_result,
                "tweak_results": tweak_results,
                "stopped_results": stopped_results,
                "before_storage": before_storage,
                "after_storage": after_storage,
            }

        def done(summary: Dict[str, object]) -> None:
            self._show_clean_summary(summary)
            self.app.ui_refresh_all(silent=True)

        self.app._run(work, done, busy_text=f"Running {plan.preset.label}\u2026")

    def _show_clean_summary(self, summary: Dict[str, object]) -> None:
        preset: cleaner.CleanPreset = summary["preset"]  # type: ignore[assignment]
        pkg_results = summary["pkg_results"]  # type: ignore[assignment]
        cache_result = summary["cache_result"]
        tweak_results = summary["tweak_results"]  # type: ignore[assignment]
        stopped_results = summary["stopped_results"]  # type: ignore[assignment]
        before_s: dict = summary["before_storage"]  # type: ignore[assignment]
        after_s: dict = summary["after_storage"]  # type: ignore[assignment]

        verified_pkgs = sum(1 for r in pkg_results if r.verified)
        lines: List[str] = [f"Routine: {preset.label}", ""]
        if pkg_results:
            lines.append(
                f"Packages verified: {verified_pkgs} of {len(pkg_results)}"
            )
            for res in pkg_results:
                lines.append(
                    f"  \u2022 {res.label} ({res.package}): {res.headline()} "
                    f"\u2014 {res.verification_detail}"
                )
            lines.append("")
        if cache_result is not None:
            lines.append(f"Cache trim: {cache_result.verification_detail}")
        if tweak_results:
            ok_tw = sum(1 for t in tweak_results if t.verified)
            lines.append(
                f"Animation speed boost (0.5x): {ok_tw} of {len(tweak_results)} "
                "settings verified."
            )
        if stopped_results:
            ok_st = sum(1 for _n, ok in stopped_results if ok)
            lines.append(
                f"Background apps stopped: {ok_st} of {len(stopped_results)}"
            )
        if (before_s.get("available") is not None
                and after_s.get("available") is not None):
            reclaimed = after_s["available"] - before_s["available"]
            lines.extend([
                "",
                f"Free storage before: {human_bytes(before_s['available'])}",
                f"Free storage after:  {human_bytes(after_s['available'])}",
                f"Space reclaimed:     {human_bytes(max(0, reclaimed))}",
            ])
        headline = (
            f"Completed '{preset.label}': {verified_pkgs}/{len(pkg_results)} "
            "package change(s) verified."
            if pkg_results else f"Completed '{preset.label}'."
        )
        self.app.set_status(headline)
        show_info(self, self.theme, "Clean My Fire TV results", headline,
                  detail="\n".join(lines), width=700, height=520)

    # ----------------------------------------------------- Performance tweaks
    @staticmethod
    def _value_for_label(label: str, options) -> str:
        for opt_label, value in options:
            if opt_label == label:
                return value
        return options[0][1]

    @staticmethod
    def _label_for_value(value: str, options) -> Optional[str]:
        norm = (value or "").strip()
        for opt_label, opt_val in options:
            if norm == opt_val:
                return opt_label
            try:
                if float(norm) == float(opt_val):
                    return opt_label
            except ValueError:
                pass
        return None

    def read_tweaks(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.tweaks_status.configure(text="Reading device settings\u2026")

        def done(tweaks: cleaner.DeviceTweaks) -> None:
            self.tweaks_status.configure(text=tweaks.summary())
            anim_lbl = self._label_for_value(
                tweaks.window_animation_scale, cleaner.TWEAK_ANIMATION_OPTIONS)
            if anim_lbl:
                self.anim_var.set(anim_lbl)
            sleep_lbl = self._label_for_value(
                tweaks.sleep_timeout, cleaner.TWEAK_SLEEP_OPTIONS)
            if sleep_lbl:
                self.sleep_var.set(sleep_lbl)
            scr_lbl = self._label_for_value(
                tweaks.screen_off_timeout, cleaner.TWEAK_SCREENSAVER_OPTIONS)
            if scr_lbl:
                self.screen_var.set(scr_lbl)

        async_call(
            self,
            lambda: cleaner.read_device_tweaks(self.controller.adb),
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "Tweaks", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def apply_tweaks(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        anim = self._value_for_label(self.anim_var.get(), cleaner.TWEAK_ANIMATION_OPTIONS)
        sleep = self._value_for_label(self.sleep_var.get(), cleaner.TWEAK_SLEEP_OPTIONS)
        screen = self._value_for_label(self.screen_var.get(), cleaner.TWEAK_SCREENSAVER_OPTIONS)
        if not ask_confirm(
            self, self.theme, "Apply Fire TV tweaks",
            "These Android settings will be updated and verified on the Fire TV Cube.",
            [
                f"UI animation scales: {self.anim_var.get()} ({anim})",
                f"Sleep timeout:       {self.sleep_var.get()} ({sleep} ms)",
                f"Screensaver timeout: {self.screen_var.get()} ({screen} ms)",
                "",
                "Every change is reversible via RESTORE DEFAULTS.",
            ],
            confirm_text="Apply tweaks", danger=False,
        ):
            return

        def work():
            return cleaner.apply_device_tweaks(
                self.controller.adb,
                self.controller.operations,
                self.snapshot,
                animation_scale=anim,
                sleep_timeout=sleep,
                screen_off_timeout=screen,
            )

        def done(results) -> None:
            ok = sum(1 for r in results if r.verified)
            lines = [
                f"{r.setting}: {'verified' if r.verified else 'not verified'} "
                f"(observed={r.observed or 'empty'})"
                for r in results
            ]
            self.tweaks_status.configure(
                text=f"Tweaks applied: {ok}/{len(results)} verified."
            )
            show_info(self, self.theme, "Tweaks result",
                      f"{ok} of {len(results)} setting(s) verified.",
                      detail="\n".join(lines))

        self.app._run(work, done, busy_text="Applying Fire TV tweaks\u2026")

    def restore_tweak_defaults(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        if not ask_confirm(
            self, self.theme, "Restore default Fire TV timings",
            "Restore UI animations (1.0x), sleep timeout (20 minutes) and screen "
            "timeout (5 minutes).",
            ["All three settings will be restored and verified."],
            confirm_text="Restore defaults", danger=False,
        ):
            return

        def work():
            return cleaner.restore_default_tweaks(
                self.controller.adb, self.controller.operations, self.snapshot
            )

        def done(results) -> None:
            ok = sum(1 for r in results if r.verified)
            self.anim_var.set(cleaner.TWEAK_ANIMATION_OPTIONS[0][0])
            self.sleep_var.set(cleaner.TWEAK_SLEEP_OPTIONS[1][0])
            self.screen_var.set(cleaner.TWEAK_SCREENSAVER_OPTIONS[0][0])
            self.tweaks_status.configure(
                text=f"Defaults restored: {ok}/{len(results)} verified."
            )
            show_info(self, self.theme, "Defaults restored",
                      f"{ok} of {len(results)} default setting(s) verified.")

        self.app._run(work, done, busy_text="Restoring Fire TV defaults\u2026")

    # ------------------------ Auto-Updates & Sideload Protection (reversible)
    def read_protections(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to a Fire TV Cube or Fire TV Stick first.")
            return
        self.protections_status.configure(text="Reading auto-update & sideload settings\u2026")

        def done(state: cleaner.UpdateSideloadState) -> None:
            self.disable_updates_var.set(state.auto_updates_restricted)
            self.allow_sideload_var.set(state.sideload_unrestricted)
            self.protections_status.configure(
                text=state.summary(),
                fg=COLORS["green"] if (state.auto_updates_restricted and state.sideload_unrestricted)
                else COLORS["text_dim"],
            )

        self.app._run(
            lambda: self.controller.read_update_sideload_state(),
            done,
            busy_text="Reading auto-update & sideload protection status\u2026",
        )

    def _protection_summary_lines(self, disable_upd: bool, allow_sl: bool, targets: List[str]) -> List[str]:
        upd_text = (
            "RESTRICT (AOSP OTA flag ON, Auto-Offload OFF, OTA background ops -> ignore)"
            if disable_upd
            else "RESTORE DEFAULTS (AOSP OTA flag OFF, Auto-Offload 838MB, OTA background ops -> allow)"
        )
        sl_text = (
            "UNBLOCK (Unknown Sources ON, Package/ADB Verifiers OFF, installer perms -> allow)"
            if allow_sl
            else "RESTORE DEFAULTS (Unknown Sources OFF, Package/ADB Verifiers ON, installer perms -> default)"
        )
        lines = [
            f"Target device(s): {', '.join(targets)}",
            "",
            f"Auto-Updates:  {upd_text}",
            f"Sideloading:   {sl_text}",
            "",
            "Everything here is 100% reversible via settings/appops and never disables "
            "protected Fire OS system packages.",
        ]
        return lines

    def apply_protections_current(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to a Fire TV Cube or Fire TV Stick first.")
            return
        disable_upd = bool(self.disable_updates_var.get())
        allow_sl = bool(self.allow_sideload_var.get())
        target = self.controller.adb.serial or "current device"
        if not ask_confirm(
            self, self.theme, "Apply Auto-Update & Sideload Controls",
            f"Apply these reversible settings to {target}?",
            self._protection_summary_lines(disable_upd, allow_sl, [target]),
            confirm_text="Apply settings", danger=False,
        ):
            return

        def work():
            results = self.controller.apply_update_sideload_controls(disable_upd, allow_sl)
            state = self.controller.read_update_sideload_state()
            return results, state

        def done(payload) -> None:
            results, state = payload
            ok = sum(1 for r in results if r.verified)
            failed = [r for r in results if not r.verified]
            self.protections_status.configure(
                text=state.summary(),
                fg=COLORS["green"] if not failed else COLORS["yellow"],
            )
            detail_lines = [f"{'OK' if r.verified else 'REFUSED'}  {r.setting} -> {r.observed or r.output}"
                            for r in results]
            if failed:
                detail_lines.append("")
                detail_lines.append(
                    "Note: Fire OS 7.6+/8.1+ can restrict certain commands. For full OTA "
                    "blocking, also click 'ROUTER / DNS OTA BLOCKLIST'."
                )
            show_info(
                self, self.theme, "Controls applied",
                f"Verified {ok} of {len(results)} setting(s) on {target}.",
                detail="\n".join(detail_lines),
            )

        self.app._run(work, done, busy_text="Applying auto-update & sideload controls\u2026")

    def apply_protections_all(self) -> None:
        disable_upd = bool(self.disable_updates_var.get())
        allow_sl = bool(self.allow_sideload_var.get())

        def discover_work():
            return self.controller.connected_fire_tv_serials()

        def after_discover(devices) -> None:
            if not devices:
                show_info(
                    self, self.theme, "No authorized Fire TVs found",
                    "Connect and authorize at least one Amazon Fire TV Cube or Fire TV Stick over ADB first.",
                )
                return
            labels = [lbl for _ser, lbl in devices]
            serials = [ser for ser, _lbl in devices]
            if not ask_confirm(
                self, self.theme, "Apply to All Connected Fire TVs",
                f"Apply these reversible controls to {len(devices)} Fire TV device(s)?",
                self._protection_summary_lines(disable_upd, allow_sl, labels),
                confirm_text=f"Apply to {len(devices)} Fire TV(s)", danger=False,
            ):
                return

            def apply_work():
                return cleaner.apply_controls_to_devices(
                    self.controller.adb.adb_path,
                    serials,
                    disable_auto_updates=disable_upd,
                    allow_sideload_unrestricted=allow_sl,
                )

            def apply_done(reports: List[cleaner.ControlApplyReport]) -> None:
                lines = []
                for rep in reports:
                    lines.append(rep.summary())
                    for r in rep.results:
                        if not r.verified:
                            lines.append(f"    REFUSED: {r.setting} -> {r.observed or r.output}")
                lines.append("")
                lines.append(
                    "Tip: For 100% network-level OTA blocking, also block the domains in "
                    "'ROUTER / DNS OTA BLOCKLIST' and turn off Appstore Automatic Updates on each TV."
                )
                self.protections_status.configure(
                    text=" | ".join(rep.summary() for rep in reports),
                    fg=COLORS["green"] if all(rep.failed_count == 0 for rep in reports) else COLORS["yellow"],
                )
                show_info(
                    self, self.theme, "Applied to all connected Fire TVs",
                    f"Processed {len(reports)} Fire TV device(s).",
                    detail="\n".join(lines),
                )

            self.app._run(
                apply_work, apply_done,
                busy_text=f"Applying controls to {len(devices)} Fire TV device(s)\u2026",
            )

        self.app._run(discover_work, after_discover,
                      busy_text="Finding connected Amazon Fire TV devices\u2026")

    def show_ota_dns_blocklist(self) -> None:
        lines = [
            "Modern Fire OS 7.6+ and Fire OS 8.1+ protect OTA packages from `pm disable-user`",
            "at the OS level (raising SecurityException). This app safely restricts OTA",
            "background execution, disables auto-offload, and sets the AOSP OTA flag.",
            "",
            "For 100% OS-level OTA update blocking, block these domains in your router,",
            "Pi-hole, AdGuard Home, or NextDNS:",
            "",
            *[f"  \u2022 {domain}" for domain in cleaner.OTA_DNS_BLOCKLIST],
            "",
            "Also turn off Appstore automatic app updates on each Fire TV:",
            "  Settings \u2192 Applications \u2192 Appstore \u2192 Automatic Updates \u2192 OFF",
        ]
        show_info(
            self, self.theme, "Router / DNS OTA Blocklist & TV Settings",
            "Complete Fire TV Auto-Update Blocking Guide",
            detail="\n".join(lines),
        )

    # ------------------------------------------------------------- candidates
    def hide_candidates(self) -> List[PackageInfo]:
        result = []
        for pkg in self.packages():
            if pkg.is_system or not pkg.enabled or pkg.uninstalled_for_user:
                continue
            assessment = self.controller.assessment(pkg.name)
            if assessment.level in (risk.GREEN, risk.YELLOW) and assessment.can_disable:
                result.append(pkg)
        return result

    def background_candidates(self) -> List[PackageInfo]:
        categories = ("Background Service", "Diagnostics & Logging", "Shopping & Ads",
                      "Screensaver", "Uncategorised")
        result = []
        for pkg in self.packages():
            if not pkg.is_system or not pkg.enabled:
                continue
            if pkg.category not in categories:
                continue
            assessment = self.controller.assessment(pkg.name)
            if assessment.level == risk.YELLOW and assessment.can_disable:
                result.append(pkg)
        return result

    # ---------------------------------------------------------------- actions
    def choose_apps_to_hide(self) -> None:
        candidates = self.hide_candidates()
        if not candidates:
            show_info(self, self.theme, "Nothing to hide",
                      "No user applications are available to hide. Refresh the "
                      "application list first.")
            return
        picker = DisablePickerDialog(
            self, self.theme, "Hide applications from the home screen",
            "Tick the applications you want to disable. They disappear from the Fire TV "
            "home screen and stop running; Enable brings them back at any time.",
            candidates, self.controller)
        chosen = picker.show()
        if chosen:
            self.apply_disable(chosen)

    def choose_background_apps(self) -> None:
        candidates = self.background_candidates()
        if not candidates:
            show_info(self, self.theme, "Nothing to review",
                      "No non-critical background packages were identified on this "
                      "device. Refresh the application list first.")
            return
        picker = DisablePickerDialog(
            self, self.theme, "Reduce background applications",
            "These packages run in the background and are not part of boot, networking, "
            "DRM or input. Review each one before confirming.",
            candidates, self.controller)
        chosen = picker.show()
        if chosen:
            self.apply_disable(chosen)

    def apply_disable(self, names) -> None:
        packages = [self.controller.package(name) for name in names]
        packages = [pkg for pkg in packages if pkg is not None]
        plan = build_plan(packages, self.controller.assessments, risk.ACTION_DISABLE)
        if not plan:
            show_info(self, self.theme, "No action available",
                      "None of the selected packages can be disabled safely.")
            return
        lines = []
        for pkg, _action, assessment in plan:
            effect = assessment.consequences[0] if assessment.consequences else (
                "The related feature becomes unavailable")
            lines.append(f"{pkg.label}  ({pkg.name})")
            lines.append(f"    Category: {pkg.category}")
            lines.append(f"    Effect:   {effect}")
            lines.append("    Recovery: Enable in this app brings it back")
            lines.append("")
        confirmed = ask_confirm(
            self, self.theme, "Confirm disabling applications",
            f"{len(plan)} application(s) will be disabled. Nothing is changed until you "
            "confirm. Disabling is reversible and deletes no data.",
            lines, confirm_text=f"Disable {len(plan)} application(s)",
            extra_check="I understand these apps will stop working until re-enabled")
        if not confirmed:
            self.app.set_status("Cancelled \u2014 nothing was changed.")
            return
        path, error = self.controller.export_snapshot(
            note="Snapshot taken before disabling applications")
        self.app.set_status(f"Inventory snapshot: {path}" if path
                            else f"Snapshot unavailable: {error}")
        self.app.run_plan(plan, on_done=self.after_disable)

    def after_disable(self, results) -> None:
        self.app.ui_refresh_inventory(silent=True)
        lines = [f"{r.label} ({r.package}): {r.headline()} \u2014 {r.verification_detail}"
                 for r in results]
        show_info(self, self.theme, "Disable results",
                  f"{sum(1 for r in results if r.verified)} of {len(results)} change(s) "
                  "verified on the device.", detail="\n".join(lines))

    def open_device_settings(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube first.")
            return

        def work():
            result = self.controller.shell("am start -a android.settings.SETTINGS", timeout=30)
            if not result.ok:
                result = self.controller.shell("monkey -p com.amazon.tv.settings 1", timeout=30)
            return result

        def done(result) -> None:
            show_info(self, self.theme, "Settings opened",
                      "Fire TV Settings should now be on screen. Display, sound, screensaver "
                      "and network options are managed there by Fire OS.",
                      detail=result.summary(220))

        async_call(
            self, work, on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "Settings", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def preview_state(self) -> None:
        if not self.inventory:
            show_info(self, self.theme, "No data yet",
                      "Refresh the application list first.")
            return
        disabled = [pkg for pkg in self.packages() if not pkg.enabled]
        hidden_user = [pkg for pkg in disabled if not pkg.is_system]
        lines = [f"{len(disabled)} package(s) are currently disabled "
                 f"({len(hidden_user)} of them are user applications).", ""]
        if disabled:
            for pkg in sorted(disabled, key=lambda p: p.label.lower()):
                lines.append(f"\u2022  {pkg.label} ({pkg.name}) \u2014 {pkg.location_label}")
        else:
            lines.append("No packages are disabled. The home screen is unmodified.")
        lines.append("")
        lines.append("Anything disabled here can be restored from Installed Apps "
                     "(Enable) or from the Change History screen.")
        show_info(self, self.theme, "Current interface state",
                  "Reversible changes currently applied to the home screen:",
                  detail="\n".join(lines), height=520)


class CleanReviewDialog(Dialog):
    """Interactive review checklist for a 'Clean My Fire TV' preset."""

    def __init__(self, parent, theme, plan: cleaner.CleanPlan, whitelist_count: int = 0):
        super().__init__(parent, theme, f"Review: {plan.preset.label}",
                         width=920, height=640, resizable=True)
        self.plan = plan
        tk.Label(self.body, text=plan.preset.description, bg=COLORS["bg"],
                 fg=COLORS["text_dim"], font=theme.base, justify="left",
                 anchor="w", wraplength=theme.px(860)).pack(
            anchor="w", fill="x", pady=(0, theme.px(8)))

        rows = [{
            "iid": item.package.name,
            "checked": True,
            "name": item.package.display_label,
            "package": item.package.name,
            "reason": item.reason,
            "tier": item.safety_tier,
            "action": ACTION_LABELS.get(item.action, item.action),
            "size": human_bytes(item.package.size_bytes, "Unknown"),
            "tag": (
                "risk_GREEN" if item.safety_tier == "Safe"
                else ("risk_YELLOW" if item.safety_tier == "Moderate" else "normal")
            ),
        } for item in plan.candidates]

        self.table = DataTable(
            self.body,
            [("name", "Application", 190, "w"),
             ("package", "Package name", 230, "w"),
             ("reason", "Category", 150, "w"),
             ("tier", "Safety tier", 90, "w"),
             ("action", "Action", 120, "w"),
             ("size", "Size", 75, "w")],
            theme, check_column=True, height=13,
            on_toggle=lambda _i, _v: self._update_count(),
        )
        self.table.pack(fill="both", expand=True)
        self.table.set_rows(rows)

        extras = tk.Frame(self.body, bg=COLORS["bg"])
        extras.pack(fill="x", pady=(theme.px(8), 0))
        self.trim_var = tk.BooleanVar(value=plan.trim_caches)
        self.boost_var = tk.BooleanVar(value=plan.speed_boost)
        self.stop_var = tk.BooleanVar(value=bool(plan.stop_background_packages))

        if plan.preset.trim_caches or not plan.preset.restore_disabled:
            self._add_check(extras, "Also trim temporary application caches (pm trim-caches)",
                            self.trim_var)
        if plan.preset.speed_boost or not plan.preset.restore_disabled:
            self._add_check(extras, "Also apply snappy 0.5x UI animation speed",
                            self.boost_var)
        if plan.stop_background_packages:
            self._add_check(
                extras,
                f"Force-stop {len(plan.stop_background_packages)} idle user background app(s)"
                + (f" ({whitelist_count} whitelisted/VPN app(s) protected)" if whitelist_count else ""),
                self.stop_var,
            )

        self.count_label = tk.Label(self.footer, text="", bg=COLORS["bg"],
                                    fg=COLORS["text_dim"], font=theme.base)
        self.count_label.pack(side="left")
        ttk.Button(self.footer, text="SELECT ALL", style="Ghost.TButton",
                   command=self._select_all).pack(side="left", padx=(theme.px(10), 0))
        ttk.Button(self.footer, text="SELECT NONE", style="Ghost.TButton",
                   command=self._select_none).pack(side="left", padx=(theme.px(4), 0))

        verb = "Restore selected" if plan.preset.restore_disabled else "Clean Fire TV now"
        ttk.Button(self.footer, text=verb, style="Accent.TButton",
                   command=self._confirm).pack(side="right")
        ttk.Button(self.footer, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(0, theme.px(8)))
        self._update_count()

    def _add_check(self, parent, label: str, var: tk.BooleanVar) -> None:
        tk.Checkbutton(
            parent, text=label, variable=var, bg=COLORS["bg"], fg=COLORS["text"],
            activebackground=COLORS["bg"], activeforeground=COLORS["text"],
            selectcolor=COLORS["surface_hi"], font=self.theme.small, anchor="w",
        ).pack(fill="x")

    def _select_all(self) -> None:
        self.table.set_checked([item.package.name for item in self.plan.candidates], True)
        self._update_count()

    def _select_none(self) -> None:
        self.table.set_checked([item.package.name for item in self.plan.candidates], False)
        self._update_count()

    def _update_count(self) -> None:
        count = len(self.table.checked_ids())
        total = len(self.plan.candidates)
        self.count_label.configure(text=f"{count} of {total} package(s) selected")

    def _confirm(self) -> None:
        self.result = {
            "packages": list(self.table.checked_ids()),
            "trim_caches": bool(self.trim_var.get()),
            "speed_boost": bool(self.boost_var.get()),
            "stop_background": bool(self.stop_var.get()),
        }
        self.destroy()


class DisablePickerDialog(Dialog):
    """Checklist of packages that may be safely disabled."""

    def __init__(self, parent, theme, title: str, description: str, candidates,
                 controller):
        super().__init__(parent, theme, title, width=780, height=580, resizable=True)
        self.candidates = list(candidates)
        self.controller = controller
        tk.Label(self.body, text=description, bg=COLORS["bg"], fg=COLORS["text_dim"],
                 font=theme.base, justify="left", anchor="w",
                 wraplength=theme.px(700)).pack(anchor="w", fill="x",
                                                pady=(0, theme.px(10)))
        rows = [{
            "iid": pkg.name,
            "checked": False,
            "name": pkg.display_label,
            "package": pkg.name,
            "category": pkg.category,
            "size": human_bytes(pkg.size_bytes, "Unknown"),
            "tag": "normal",
        } for pkg in self.candidates]

        self.table = DataTable(
            self.body,
            [("name", "Application", 220, "w"),
             ("package", "Package name", 300, "w"),
             ("category", "Category", 160, "w"),
             ("size", "Size", 90, "w")],
            theme, check_column=True, height=14,
            on_toggle=lambda _i, _v: self.update_label())
        self.table.pack(fill="both", expand=True)
        self.table.set_rows(rows)

        self.count_label = tk.Label(self.footer, text="0 selected", bg=COLORS["bg"],
                                    fg=COLORS["text_dim"], font=theme.base)
        self.count_label.pack(side="left")

        ttk.Button(self.footer, text="CONTINUE", style="Accent.TButton",
                   command=self.confirm).pack(side="right")
        ttk.Button(self.footer, text="Cancel", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(0, theme.px(8)))

    def confirm(self) -> None:
        self.result = list(self.table.checked_ids())
        self.destroy()

    def update_label(self) -> None:
        self.count_label.configure(text=f"{len(self.table.checked_ids())} selected")
