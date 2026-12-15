"""Optional AI refinement of an already-understood instruction.

Design rules
------------
* Off by default.  The deterministic interpreter in :mod:`nlu` always works.
* The model may only *choose one of the intents this application implements*.
  It cannot add steps, name a capability, or supply a command.
* Any error, timeout or unexpected answer is ignored, and the local plan stands.

Settings keys (Settings screen, or settings.json):
    ai_provider   "off" (default) or "openai-compatible"
    ai_endpoint   e.g. https://api.openai.com/v1/chat/completions
    ai_model      e.g. gpt-4o-mini
    ai_api_key    stored locally; never logged or displayed
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Optional

from . import nlu, planner
from .model import Plan

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You classify a Fire TV management instruction. Reply with JSON only: "
    '{"intent": "<one of the allowed intents>", "confidence": 0.0-1.0, '
    '"reason": "<short>"}. Never suggest commands.')


def enabled(settings) -> bool:
    if settings is None:
        return False
    provider = str(settings.get("ai_provider", "off") or "off").lower()
    key = str(settings.get("ai_api_key", "") or "").strip()
    endpoint = str(settings.get("ai_endpoint", "") or "").strip()
    return provider not in ("", "off", "none") and bool(key) and endpoint.startswith("http")


def _ask(text: str, settings) -> Optional[dict]:
    endpoint = str(settings.get("ai_endpoint", ""))
    model = str(settings.get("ai_model", "") or "gpt-4o-mini")
    key = str(settings.get("ai_api_key", ""))
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content":
                f"Allowed intents: {', '.join(nlu.INTENTS)}.\n"
                f"Instruction: {text}"},
        ],
    }
    request = urllib.request.Request(
        endpoint, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=12) as response:
        payload = json.loads(response.read().decode("utf-8", "replace"))
    content = payload["choices"][0]["message"]["content"]
    cleaned = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
    return json.loads(cleaned.strip())


def refine(text: str, plan: Plan, settings) -> Optional[Plan]:
    """Return a re-planned result only when the model picks a valid, different intent."""
    if not enabled(settings):
        return None
    try:
        answer = _ask(text, settings)
    except (urllib.error.URLError, KeyError, ValueError, OSError) as exc:
        log.info("AI refinement unavailable: %s", exc)
        return None
    intent = str((answer or {}).get("intent", "")).strip()
    if intent not in nlu.INTENTS or intent == plan.intent:
        return None
    try:
        confidence = float((answer or {}).get("confidence", 0))
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < 0.6:
        return None
    interpretation = nlu.interpret(text)
    interpretation.intent = intent
    interpretation.confidence = confidence
    interpretation.understood.append(
        f"An AI model confirmed this is a '{intent}' instruction "
        f"(confidence {confidence:.2f}): {str(answer.get('reason', ''))[:160]}")
    refined = planner.build(interpretation)
    refined.source = "local rules + AI confirmation"
    return refined
