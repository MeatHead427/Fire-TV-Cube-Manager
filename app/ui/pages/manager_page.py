"""TALK TO MANAGER: natural language and voice control of the real manager.

Typed or spoken instructions are interpreted by :mod:`app.assistant`, turned into
a typed plan, approved by the user, then executed through the application's own
ADB/operations layer.  Every step reports from the device, and steps that need
the television remote are completed by the user and re-verified here.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, Optional

from ... import voice
from ...assistant import AssistantEngine
from ...assistant.model import (CHANGE, MANUAL, RESEARCH, VERIFY, Plan, RunReport,
                                StepOutcome)
from ..theme import COLORS
from ..widgets import Card, DataTable, ask_confirm, show_info
from . import BasePage

PHASE_LABELS = {RESEARCH: "read-only", CHANGE: "changes device",
                MANUAL: "you at the TV", VERIFY: "verify"}


class ManagerPage(BasePage):
    """The assistant page: instruction box, conversation, plan and controls."""

    title = "Talk to Manager"
    subtitle = "Type or speak an instruction; the manager performs it."

    # ------------------------------------------------------------------ layout
    def build(self) -> None:
        theme = self.theme
        self.engine = AssistantEngine(self.controller, self.app.settings)
        self.plan: Optional[Plan] = None
        self.context: Dict[str, Any] = {}
        self.report: Optional[RunReport] = None
        self.stage = "idle"
        self._stop = threading.Event()
        self._listening = False
        self._statuses: Dict[str, str] = {}
        self._voice_status: Optional[voice.VoiceStatus] = None

        outer = tk.Frame(self, bg=COLORS["bg"])
        outer.pack(fill="both", expand=True, padx=self.page_padding(),
                   pady=(theme.px(6), theme.px(10)))
        outer.grid_columnconfigure(0, weight=1)
        outer.grid_rowconfigure(3, weight=1)

        heading = tk.Frame(outer, bg=COLORS["bg"])
        heading.grid(row=0, column=0, sticky="ew")
        tk.Label(heading, text="TALK TO MANAGER", bg=COLORS["bg"],
                 fg=COLORS["accent"], font=theme.font(10, "bold"),
                 anchor="w").pack(anchor="w")
        tk.Label(heading,
                 text="Say or type what you want done. The manager plans it, you "
                      "approve it, and the manager runs it through its own ADB engine.",
                 bg=COLORS["bg"], fg=COLORS["text_dim"], font=theme.base,
                 anchor="w", justify="left").pack(anchor="w", fill="x")

        entry_card = Card(outer, theme, padding=12)
        entry_card.grid(row=1, column=0, sticky="ew", pady=(theme.px(8), 0))
        self.input = tk.Text(entry_card.body, height=3, wrap="word",
                             bg=COLORS["surface_alt"], fg=COLORS["text"],
                             insertbackground=COLORS["text"], relief="flat",
                             font=theme.font(12), padx=theme.px(8),
                             pady=theme.px(6), highlightthickness=0)
        self.input.pack(fill="both", expand=True)
        self.input.bind("<Control-Return>", lambda _e: self.on_send())

        controls = tk.Frame(outer, bg=COLORS["bg"])
        controls.grid(row=2, column=0, sticky="ew", pady=(theme.px(8), theme.px(8)))
        self.send_button = ttk.Button(controls, text="SEND INSTRUCTION",
                                      style="Accent.TButton", command=self.on_send)
        self.send_button.pack(side="left")
        self.mic_button = ttk.Button(controls, text="\u25CF SPEAK", style="TButton",
                                     command=self.on_mic, state="disabled")
        self.mic_button.pack(side="left", padx=(theme.px(8), 0))
        self.stop_button = ttk.Button(controls, text="STOP", style="Danger.TButton",
                                      command=self.on_stop, state="disabled")
        self.stop_button.pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(controls, text="Clear", style="Ghost.TButton",
                   command=self.on_clear).pack(side="left", padx=(theme.px(8), 0))
        self.voice_label = tk.Label(controls, text="Checking the microphone\u2026",
                                    bg=COLORS["bg"], fg=COLORS["text_muted"],
                                    font=theme.small, anchor="w")
        self.voice_label.pack(side="left", padx=(theme.px(14), 0))

        panes = tk.Frame(outer, bg=COLORS["bg"])
        panes.grid(row=3, column=0, sticky="nsew")
        panes.grid_columnconfigure(0, weight=3)
        panes.grid_columnconfigure(1, weight=2)
        panes.grid_rowconfigure(0, weight=1)

        left_col = tk.Frame(panes, bg=COLORS["bg"])
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, theme.px(10)))
        left_col.grid_columnconfigure(0, weight=1)
        left_col.grid_rowconfigure(0, weight=3)
        left_col.grid_rowconfigure(1, weight=2)

        left = Card(left_col, theme, title="Conversation", padding=10)
        left.grid(row=0, column=0, sticky="nsew")
        self.transcript = tk.Text(left.body, height=5, wrap="word",
                                  bg=COLORS["surface"], fg=COLORS["text_dim"],
                                  relief="flat", font=theme.base,
                                  padx=theme.px(4), pady=theme.px(4),
                                  highlightthickness=0, state="disabled")
        scroll = ttk.Scrollbar(left.body, orient="vertical",
                               command=self.transcript.yview)
        self.transcript.configure(yscrollcommand=scroll.set)
        self.transcript.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for kind, colour in (("You", COLORS["accent"]), ("You (voice)", COLORS["accent"]),
                             ("Manager", COLORS["green"]),
                             ("Facts", COLORS["yellow"]), ("Action", COLORS["red"])):
            self.transcript.tag_configure(
                kind, foreground=colour,
                font=theme.bold if kind == "Manager" else theme.base)

        log_card = Card(left_col, theme, title="Installation activity log", padding=10)
        log_card.grid(row=1, column=0, sticky="nsew", pady=(theme.px(10), 0))
        self.log = tk.Text(log_card.body, height=4, wrap="word",
                           bg=COLORS["surface_alt"], fg=COLORS["text_dim"],
                           relief="flat", font=theme.mono, padx=theme.px(6),
                           pady=theme.px(4), highlightthickness=0, state="disabled")
        log_scroll = ttk.Scrollbar(log_card.body, orient="vertical",
                                   command=self.log.yview)
        self.log.configure(yscrollcommand=log_scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

        right = tk.Frame(panes, bg=COLORS["bg"])
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        status_card = Card(right, theme, title="Current task", padding=12)
        status_card.grid(row=0, column=0, sticky="ew")
        self.stage_label = tk.Label(status_card.body,
                                    text="Waiting for an instruction",
                                    bg=COLORS["surface"], fg=COLORS["text"],
                                    font=theme.font(11, "bold"), anchor="w",
                                    justify="left", wraplength=theme.px(330))
        self.stage_label.pack(fill="x")
        self.progress = ttk.Progressbar(status_card.body, mode="determinate",
                                        style="TProgressbar", maximum=1, value=0)
        self.progress.pack(fill="x", pady=(theme.px(8), theme.px(8)))
        button_row = tk.Frame(status_card.body, bg=COLORS["surface"])
        button_row.pack(fill="x")
        self.approve_button = ttk.Button(button_row, text="APPROVE",
                                         style="Accent.TButton",
                                         command=self.on_approve, state="disabled")
        self.approve_button.pack(side="left")
        self.cancel_button = ttk.Button(button_row, text="CANCEL PLAN",
                                        style="Ghost.TButton",
                                        command=self.on_cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=(theme.px(8), 0))
        self.verify_button = ttk.Button(button_row, text="VERIFY MANUAL STEP",
                                        style="TButton",
                                        command=self.on_verify_manual,
                                        state="disabled")
        self.verify_button.pack(side="left", padx=(theme.px(8), 0))

        plan_card = Card(right, theme, title="Planned operations", padding=10)
        plan_card.grid(row=1, column=0, sticky="nsew", pady=(theme.px(10), 0))
        self.table = DataTable(
            plan_card.body,
            [("n", "#", 30, "center"), ("step", "Operation", 236, "w"),
             ("phase", "Type", 100, "w"), ("status", "Status", 92, "w")],
            theme, height=5)
        self.table.pack(fill="both", expand=True)

        self._append("Manager", "Ready. Try \u201cClean my Fire TV\u201d, \u201cSet up the "
                                "best Kodi dashboard with a skin\u201d, or type \u201chelp\u201d.")
        self._probe_voice()


    # ------------------------------------------------------------- small helpers
    def _ui(self, callback, *args) -> None:
        """Run a callback on the Tk thread, ignoring a closing window."""
        dispatcher = getattr(self.app, "dispatcher", None)
        if dispatcher is not None:
            dispatcher.post(lambda: callback(*args))
            return
        try:
            self.app.after(0, lambda: callback(*args))
        except (tk.TclError, RuntimeError):  # window or main loop already gone
            pass

    def _append(self, speaker: str, text: str) -> None:
        try:
            self.transcript.configure(state="normal")
            if speaker:
                self.transcript.insert("end", f"{speaker}: ", speaker)
            self.transcript.insert("end", text + "\n\n")
            self.transcript.configure(state="disabled")
            self.transcript.see("end")
        except tk.TclError:  # pragma: no cover
            pass

    def _log(self, text: str) -> None:
        try:
            self.log.configure(state="normal")
            self.log.insert("end", text.rstrip() + "\n")
            self.log.configure(state="disabled")
            self.log.see("end")
        except tk.TclError:  # pragma: no cover
            pass

    def _set_stage(self, text: str, *, approve: bool = False, cancel: bool = False,
                   verify: bool = False, stop: bool = False, send: bool = True) -> None:
        try:
            self.stage_label.configure(text=text)
            self.approve_button.configure(state="normal" if approve else "disabled")
            self.cancel_button.configure(state="normal" if cancel else "disabled")
            self.verify_button.configure(state="normal" if verify else "disabled")
            self.stop_button.configure(state="normal" if stop else "disabled")
            self.send_button.configure(state="normal" if send else "disabled")
        except tk.TclError:  # pragma: no cover
            pass

    def _background(self, work, done=None) -> None:
        def runner() -> None:
            try:
                value = work()
            except Exception as exc:  # noqa: BLE001 - shown to the user
                self._ui(self._worker_error, exc)
                return
            if done is not None:
                self._ui(done, value)

        threading.Thread(target=runner, daemon=True).start()

    def _worker_error(self, exc: Exception) -> None:
        self._append("Action", f"The manager hit an error: {exc}")
        self._set_stage(f"Error: {exc}")
        self._log(f"ERROR {type(exc).__name__}: {exc}")

    def _probe_voice(self) -> None:
        def work():
            return voice.status()

        def done(status: voice.VoiceStatus) -> None:
            self._voice_status = status
            colour = COLORS["green"] if status.available else COLORS["yellow"]
            text = ("Microphone ready \u2014 press SPEAK and talk."
                    if status.available else f"Voice unavailable: {status.detail}")
            try:
                self.voice_label.configure(text=text, fg=colour)
                self.mic_button.configure(state="normal" if status.available
                                          else "disabled")
            except tk.TclError:  # pragma: no cover
                pass
            self._log(f"Speech recognition: {status.detail}")

        self._background(work, done)

    # ------------------------------------------------------------------- planning
    def _render_plan(self) -> None:
        if self.plan is None:
            self.table.set_rows([])
            return
        rows = []
        for index, step in enumerate(self.plan.steps, start=1):
            status = self._statuses.get(step.key, "not run")
            rows.append({
                "iid": step.key, "n": index, "step": step.title,
                "phase": PHASE_LABELS.get(step.phase, step.phase),
                "status": status,
                "tag": {"ok": "risk_GREEN", "failed": "risk_RED",
                        "manual": "risk_YELLOW", "skipped": "muted",
                        "cancelled": "muted"}.get(status, "normal"),
            })
        self.table.set_rows(rows)
        try:
            done = sum(1 for s in self.plan.steps
                       if self._statuses.get(s.key) in
                       ("ok", "failed", "skipped", "manual", "cancelled"))
            self.progress.configure(maximum=max(1, len(self.plan.steps)), value=done)
        except tk.TclError:  # pragma: no cover
            pass

    def _worker_emit(self, kind: str, payload: Any = None) -> None:
        """Every streamed event is applied on the Tk thread."""
        if kind == "status":
            self._ui(self._on_status, str(payload))
        elif kind == "log":
            self._ui(self._log, str(payload))
        elif kind == "step":
            self._ui(self._on_step, payload)
        elif kind == "manual":
            self._ui(self._on_manual, payload)

    def _on_status(self, text: str) -> None:
        try:
            self.stage_label.configure(text=text)
        except tk.TclError:  # pragma: no cover
            pass

    def _on_step(self, outcome: StepOutcome) -> None:
        self._statuses[outcome.key] = outcome.status
        self._render_plan()
        if outcome.status == "failed":
            self._append("Action", f"{outcome.title} FAILED: {outcome.detail}")

    def _on_manual(self, instructions) -> None:
        lines = instructions if isinstance(instructions, list) else [str(instructions)]
        body = "ACTION NEEDED AT THE TELEVISION" + "\n" + "\n".join(
            "  " + line for line in lines)
        self._append("Action", body)

    # -------------------------------------------------------------------- actions
    def on_send(self) -> None:
        if self.stage in ("researching", "applying", "verifying"):
            self._append("Manager", "A task is already running. Press STOP first.")
            return
        text = self.input.get("1.0", "end").strip()
        if not text:
            self._set_stage("Type an instruction (or press SPEAK) before sending.")
            return
        self.input.delete("1.0", "end")
        self._append("You", text)
        self._stop.clear()
        self._statuses = {}
        self.context = {}
        self.report = None
        self.plan = self.engine.interpret(text)
        self._render_plan()
        self._append("Manager", self.plan.summary)
        if self.plan.understood:
            self._append("Facts", "Understood: " + " | ".join(self.plan.understood))
        for note in self.plan.notes:
            self._append("Facts", note)
        for missing in self.plan.missing:
            self._append("Facts", missing)
        if not self.plan.steps:
            self._set_stage("Nothing to execute for that instruction.")
            return
        self.stage = "researching"
        self._set_stage("Reading the device and researching (read-only)\u2026",
                        stop=True, send=False)
        self._log(f"PLAN ({self.plan.source}): {len(self.plan.steps)} step(s), "
                  f"intent '{self.plan.intent}'.")
        plan = self.plan

        def work():
            return self.engine.research(plan, self._worker_emit, self._stop.is_set)

        self._background(work, self._after_research)

    def _after_research(self, report: RunReport) -> None:
        self.report = report
        self.context = report.context
        if report.cancelled:
            self.stage = "idle"
            self._set_stage("Stopped. Nothing further will run.")
            self._append("Manager", "Stopped before any change was made.")
            return
        if report.failed:
            self.stage = "idle"
            self._set_stage("Research failed; nothing was changed.")
            self._append("Action", report.failed[0].detail)
            return
        changes = self.plan.change_steps if self.plan else []
        if not changes:
            self._append("Manager", "No changes are needed. Verifying the state\u2026")
            self._start_finish()
            return
        self.stage = "awaiting_approval"
        titles = "\n".join(f"  \u2022 {step.title}" for step in changes)
        self._set_stage("Waiting for your approval \u2014 " + report.headline(),
                        approve=True, cancel=True)
        self._append("Manager", "Proposed changes (these alter the Fire TV Cube):\n"
                     + titles + "\nPress APPROVE to run them, or CANCEL PLAN.")

    def on_approve(self) -> None:
        if self.plan is None or self.stage != "awaiting_approval":
            return
        lines = list(self.plan.describe().splitlines()[2:])
        lines.append("")
        lines.append("Read-only research already completed:")
        if self.report is not None:
            lines.extend(f"  {line}" for line in self.report.summary_lines())
        confirmed = ask_confirm(
            self, self.theme, "Approve these device changes",
            "Fire TV Cube Manager will run the following steps on your Fire TV Cube. "
            "Nothing has been changed yet.", lines,
            confirm_text="Approve and run", danger=False,
            extra_check="I approve these changes on my Fire TV Cube")
        if not confirmed:
            self.stage = "idle"
            self._append("Manager", "Approval declined \u2014 nothing was changed.")
            self._set_stage("Approval declined. Nothing was changed.")
            return
        self.stage = "applying"
        self._set_stage("Running the approved steps\u2026", stop=True, send=False)
        self._log("Approval granted by the user.")
        plan, context = self.plan, self.context

        def work():
            first = self.engine.apply(plan, context, self._worker_emit, self._stop.is_set)
            if first.cancelled or first.failed:
                return first
            return self.engine.finish(plan, context, self._worker_emit,
                                      self._stop.is_set, report=first)

        self._background(work, self._after_run)

    def _start_finish(self) -> None:
        if self.plan is None:
            return
        self.stage = "verifying"
        self._set_stage("Verifying on the device\u2026", stop=True, send=False)
        plan, context = self.plan, self.context

        def work():
            return self.engine.finish(plan, context, self._worker_emit,
                                      self._stop.is_set)

        self._background(work, self._after_run)

    def _after_run(self, report: RunReport) -> None:
        self.report = report
        self.stage = "done"
        has_manual = any(o.status == "manual" for o in report.outcomes)
        self._set_stage(report.headline(), verify=has_manual, send=True)
        self._append("Manager", report.headline())
        for line in report.summary_lines():
            self._append("Facts", line)
        self._write_report(report)

    def _write_report(self, report: RunReport) -> None:
        """Persist the run as evidence for the acceptance test."""
        import json
        import time as _time
        from ... import paths

        payload = {
            "instruction": report.plan.instruction,
            "intent": report.plan.intent,
            "source": report.plan.source,
            "understood": report.plan.understood,
            "steps": [{"key": o.key, "title": o.title, "phase": o.phase,
                       "status": o.status, "detail": o.detail,
                       "seconds": round(o.seconds, 2)} for o in report.outcomes],
            "headline": report.headline(),
            "cancelled": report.cancelled,
            "finished": report.finished,
        }
        try:
            target = paths.EXPORT_DIR / _time.strftime(
                "assistant-run-%Y%m%d-%H%M%S.json")
            target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            self._log(f"Run report written to {target}")
        except OSError as exc:  # pragma: no cover
            self._log(f"Could not write the run report: {exc}")

    # ------------------------------------------------------------------ controls
    def on_stop(self) -> None:
        self._stop.set()
        self.stage = "stopping"
        self._set_stage("Stopping after the current step finishes\u2026", send=False)
        self._append("Manager", "Stop requested. The step in progress is allowed to "
                                "finish so the device is never left half-changed.")

    def on_cancel(self) -> None:
        self._stop.set()
        self.stage = "idle"
        self._set_stage("Plan cancelled. Nothing was changed.")
        self._append("Manager", "Plan cancelled by the user. No changes were made.")

    def on_clear(self) -> None:
        self._stop.clear()
        self.plan = None
        self.report = None
        self.context = {}
        self._statuses = {}
        self.stage = "idle"
        self.table.set_rows([])
        for widget in (self.transcript, self.log):
            try:
                widget.configure(state="normal")
                widget.delete("1.0", "end")
                widget.configure(state="disabled")
            except tk.TclError:  # pragma: no cover
                pass
        try:
            self.progress.configure(value=0, maximum=1)
        except tk.TclError:  # pragma: no cover
            pass
        self._set_stage("Waiting for an instruction")
        self._append("Manager", "Cleared. Type or speak a new instruction.")

    def on_verify_manual(self) -> None:
        if self.plan is None or self.stage != "done":
            return
        self.stage = "verifying"
        self._set_stage("Re-checking the device after the manual step\u2026",
                        stop=True, send=False)
        plan, context = self.plan, self.context

        def work():
            return self.engine.verify(plan, context, self._worker_emit,
                                      self._stop.is_set)

        self._background(work, self._after_run)

    # --------------------------------------------------------------------- voice
    def on_mic(self) -> None:
        status = self._voice_status or voice.status()
        self._voice_status = status
        if not status.available:
            show_info(self, self.theme, "Voice input is not available",
                      f"{status.detail}\n\nYou can still type the instruction and "
                      "press SEND INSTRUCTION.",
                      detail="Voice input uses the Windows speech engine installed on "
                             "this computer. A microphone and a matching recogniser "
                             "are required. No cloud service is used.")
            return
        if self._listening:
            return
        self._listening = True
        try:
            self.mic_button.configure(text="\u25CF LISTENING\u2026", state="disabled")
        except tk.TclError:  # pragma: no cover
            pass
        self._set_stage("Listening \u2014 speak your instruction now.")
        self._log("Microphone opened; recording one utterance.")

        def work():
            return voice.listen(12)

        self._background(work, self._after_voice)

    def _after_voice(self, result: voice.VoiceResult) -> None:
        self._listening = False
        try:
            self.mic_button.configure(text="\u25CF SPEAK", state="normal")
        except tk.TclError:  # pragma: no cover
            pass
        if not result.ok:
            self._append("Action", f"Voice: {result.detail}")
            self._set_stage("Nothing was recognised. Press SPEAK to try again, or type "
                            "the instruction.")
            return
        self.input.delete("1.0", "end")
        self.input.insert("1.0", result.text)
        self.input.focus_set()
        self._append("You (voice)", result.text)
        self._append("Facts", f"{result.detail} Edit the text if it is wrong, then press "
                              "SEND INSTRUCTION.")
        self._set_stage("Transcription ready \u2014 check it, then press SEND.")

# --END--
