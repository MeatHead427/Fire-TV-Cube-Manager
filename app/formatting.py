"""Small formatting helpers shared by the engine and the interface."""

from __future__ import annotations

import re
from typing import Optional

_BINARY_UNITS = ("B", "KB", "MB", "GB", "TB", "PB")


def human_bytes(value: Optional[float], unknown: str = "Unavailable") -> str:
    """Format a byte count for display. ``None`` means we could not measure it."""
    if value is None:
        return unknown
    try:
        num = float(value)
    except (TypeError, ValueError):
        return unknown
    if num < 0:
        return unknown
    index = 0
    while num >= 1024 and index < len(_BINARY_UNITS) - 1:
        num /= 1024.0
        index += 1
    if index == 0:
        return f"{int(num)} {_BINARY_UNITS[index]}"
    return f"{num:.2f} {_BINARY_UNITS[index]}" if num < 100 else f"{num:.1f} {_BINARY_UNITS[index]}"


def human_kb(value: Optional[float], unknown: str = "Unavailable") -> str:
    if value is None:
        return unknown
    return human_bytes(float(value) * 1024.0, unknown)


def human_duration(seconds: Optional[float], unknown: str = "Unavailable") -> str:
    """Format an uptime in seconds as days/hours/minutes."""
    if seconds is None:
        return unknown
    total = int(max(0, seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hr")
    if minutes:
        parts.append(f"{minutes} min")
    if not parts:
        parts.append(f"{secs} sec")
    return ", ".join(parts[:3])


def percent(part: Optional[float], whole: Optional[float]) -> Optional[float]:
    if part is None or whole is None or whole <= 0:
        return None
    return max(0.0, min(100.0, (float(part) / float(whole)) * 100.0))


def safe_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def shorten(text: str, limit: int = 60) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "\u2026"


_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_PKG_NOISE = {"com", "org", "net", "io", "android", "app", "apps", "amazon", "client", "androidclient"}


def title_from_package(package: str) -> str:
    """Derive a readable name from a package id.

    This is clearly a *derived* name (the device does not expose app labels over
    ADB).  The interface marks derived names with a leading '~'.
    """
    if not package:
        return "Unknown"
    parts = [p for p in re.split(r"[._\-]+", package) if p]
    useful = [p for p in parts if p.lower() not in _PKG_NOISE]
    stem = useful[-1] if useful else (parts[-1] if parts else package)
    words = []
    for chunk in _CAMEL.split(stem):
        words.append(chunk[:1].upper() + chunk[1:] if chunk else chunk)
    name = " ".join(w for w in words if w)
    return name or package


def csv_escape(value: str) -> str:
    text = "" if value is None else str(value)
    if any(ch in text for ch in ",;\n\r\""):
        return '"' + text.replace('"', '""') + '"'
    return text
