"""Typed building blocks for an assistant request.

A plan is a *data structure produced by this application*, not free text: the
executor will only ever run capabilities named in its whitelist, with parameters
it has validated first.  An AI model (local or remote) can choose among these
steps but can never introduce a new command.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

#: Phase names. Research is read-only, change alters the device, manual needs a
#: human on the television, verify re-reads the device afterwards.
RESEARCH = "research"
CHANGE = "change"
MANUAL = "manual"
VERIFY = "verify"


@dataclass
class StepSpec:
    """One planned capability call."""

    key: str
    title: str
    capability: str
    phase: str = RESEARCH
    parameters: Dict[str, Any] = field(default_factory=dict)
    required: bool = True
    note: str = ""

    @property
    def mutating(self) -> bool:
        return self.phase == CHANGE

    @property
    def manual(self) -> bool:
        return self.phase == MANUAL


@dataclass
class Plan:
    """What the assistant understood and what it proposes to do."""

    instruction: str
    intent: str
    summary: str
    understood: List[str] = field(default_factory=list)
    steps: List[StepSpec] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    source: str = "local rules"

    def by_phase(self, phase: str) -> List[StepSpec]:
        return [step for step in self.steps if step.phase == phase]

    @property
    def change_steps(self) -> List[StepSpec]:
        return self.by_phase(CHANGE)

    @property
    def manual_steps(self) -> List[StepSpec]:
        return self.by_phase(MANUAL)

    def describe(self) -> str:
        lines = [self.summary, ""]
        for index, step in enumerate(self.steps, start=1):
            tag = {RESEARCH: "read-only", CHANGE: "CHANGES THE DEVICE",
                   MANUAL: "needs you at the TV", VERIFY: "verify"}.get(
                       step.phase, step.phase)
            lines.append(f"{index:>2}. [{tag}] {step.title}")
        return "\n".join(lines)


@dataclass
class StepOutcome:
    key: str
    title: str
    phase: str
    status: str = "not run"      # ok | failed | skipped | manual | cancelled
    detail: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def blocking_failure(self) -> bool:
        return self.status == "failed"


@dataclass
class RunReport:
    """The honest record of what happened, produced by the executor."""

    plan: Plan
    outcomes: List[StepOutcome] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)
    cancelled: bool = False
    started: float = field(default_factory=time.time)
    finished: float = 0.0

    def add(self, outcome: StepOutcome) -> None:
        self.outcomes.append(outcome)

    def find(self, key: str) -> Optional[StepOutcome]:
        for outcome in self.outcomes:
            if outcome.key == key:
                return outcome
        return None

    def count(self, status: str) -> int:
        return sum(1 for o in self.outcomes if o.status == status)

    @property
    def failed(self) -> List[StepOutcome]:
        return [o for o in self.outcomes if o.status == "failed"]

    @property
    def manual(self) -> List[StepOutcome]:
        return [o for o in self.outcomes if o.status == "manual"]

    def headline(self) -> str:
        if self.cancelled:
            return "Stopped by the user."
        if self.failed:
            return f"{len(self.failed)} step(s) failed; see the activity log."
        if self.manual:
            return (f"{self.count('ok')} step(s) verified, {len(self.manual)} step(s) "
                    "waiting for you at the television.")
        return f"{self.count('ok')} step(s) completed and verified."

    def summary_lines(self) -> List[str]:
        lines: List[str] = []
        for outcome in self.outcomes:
            mark = {"ok": "[ok]", "failed": "[FAILED]", "skipped": "[skipped]",
                    "manual": "[ACTION NEEDED]", "cancelled": "[stopped]"}.get(
                        outcome.status, "[?]")
            lines.append(f"{mark} {outcome.title}")
            if outcome.detail:
                lines.append(f"        {outcome.detail}")
        return lines
