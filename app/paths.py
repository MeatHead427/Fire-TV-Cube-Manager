"""Filesystem locations used by Fire TV Cube Manager.

Everything the application writes stays inside %LOCALAPPDATA%\\FireTVCubeManager
so that no system configuration, PATH entry or registry value is modified.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Fire TV Cube Manager"
APP_ID = "FireTVCubeManager"
VERSION = "1.7.2"
AUTHOR = "MeatHead427 | Kenneth Smith"
DESIGNER = "Kenneth Smith"
HANDLE = "MeatHead427"
LICENSE_NAME = "MIT"
REPO_URL = "https://github.com/MeatHead427/Fire-TV-Cube-Manager"


def _base_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        base = str(Path.home())
    return Path(base)


ROOT: Path = _base_dir() / APP_ID

ICON_DIR: Path = ROOT / "icons"
INVENTORY_DIR: Path = ROOT / "inventories"
EXPORT_DIR: Path = ROOT / "exports"
LOG_DIR: Path = ROOT / "logs"
CACHE_DIR: Path = ROOT / "cache"
DOWNLOAD_DIR: Path = ROOT / "downloads"
BACKUP_DIR: Path = ROOT / "backups"
SCREENSHOT_DIR: Path = ROOT / "screenshots"

DB_PATH: Path = ROOT / "history.db"
SETTINGS_PATH: Path = ROOT / "settings.json"
LOG_PATH: Path = LOG_DIR / "firetv-manager.log"


def ensure_dirs() -> None:
    """Create the private application folders (idempotent)."""
    for folder in (ROOT, ICON_DIR, INVENTORY_DIR, EXPORT_DIR, LOG_DIR, CACHE_DIR,
                   DOWNLOAD_DIR, BACKUP_DIR, SCREENSHOT_DIR):
        folder.mkdir(parents=True, exist_ok=True)


ensure_dirs()
