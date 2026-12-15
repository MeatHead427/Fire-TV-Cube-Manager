"""The Talk to Manager assistant: interpretation, planning and execution.

Public entry points:
    nlu.interpret(text)          -> Interpretation
    planner.build(interp)        -> Plan
    AssistantEngine(controller)  -> interpret(), research(), apply(), finish()
"""

from .executor import AssistantEngine
from .model import (CHANGE, MANUAL, RESEARCH, VERIFY, Plan, RunReport, StepOutcome,
                    StepSpec)

__all__ = ["AssistantEngine", "Plan", "RunReport", "StepOutcome", "StepSpec",
           "RESEARCH", "CHANGE", "MANUAL", "VERIFY"]
