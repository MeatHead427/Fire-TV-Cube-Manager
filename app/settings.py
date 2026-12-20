"""Persistent application settings (plain JSON, no registry writes)."""

from __future__ import annotations

import json
import logging
import logging.handlers
from pathlib import Path
from typing import Any, Dict

from . import paths

log = logging.getLogger(__name__)

DEFAULTS: Dict[str, Any] = {
    "adb_path": "",            # optional manual override
    "last_host": "",           # last successfully used Fire TV address
    "last_port": 5555,
    "auto_connect": True,      # reconnect on start-up to last_host
    "monitor_enabled": True,   # background connection monitor
    "confirm_console": True,   # extra confirmation for powerful console commands
    "window_geometry": "",
    "sidebar_width": 232,
    "sort_apps_by": "name",
    "filter_apps": "ALL APPLICATIONS",
    "clean_preset": "recommended",
    "app_whitelist": [],
    "favorite_apps": [],
    "vpn_watch_enabled": False,
    "automation_enabled": False,
    "automation_interval_hours": 12,
    "automation_trim_caches": True,
    "automation_stop_apps": True,
    "automation_last_run": "",
    "ai_provider": "off",
    "ai_endpoint": "",
    "ai_model": "gpt-4o-mini",
    "ai_api_key": "",
}


class Settings:
    """Tiny JSON-backed settings store with atomic saves."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else paths.SETTINGS_PATH
        self._data: Dict[str, Any] = dict(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            if self.path.exists():
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for key, value in raw.items():
                        if key in DEFAULTS or key.startswith("_"):
                            self._data[key] = value
        except (OSError, ValueError) as exc:
            log.warning("Could not read settings (%s); using defaults", exc)

    def save(self) -> None:
        try:
            tmp = self.path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as exc:
            log.warning("Could not save settings: %s", exc)

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._data:
            return self._data[key]
        return DEFAULTS.get(key, default)

    def set(self, key: str, value: Any, save: bool = True) -> None:
        self._data[key] = value
        if save:
            self.save()


def configure_logging(verbose: bool = False) -> None:
    """Rotating file log in the private app folder."""
    paths.ensure_dirs()
    root = logging.getLogger()
    if getattr(root, "_firetv_configured", False):
        return
    root.setLevel(logging.DEBUG)
    handler = logging.handlers.RotatingFileHandler(
        paths.LOG_PATH, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    handler.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(handler)
    if verbose:
        console = logging.StreamHandler()
        console.setLevel(logging.DEBUG)
        console.setFormatter(logging.Formatter("%(levelname)-7s %(name)s: %(message)s"))
        root.addHandler(console)
    root._firetv_configured = True  # type: ignore[attr-defined]
