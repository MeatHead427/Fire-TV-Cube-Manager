"""Filesystem locations used by Fire TV Cube Manager.

Everything the application writes stays inside %LOCALAPPDATA%\\FireTVCubeManager
so that no system configuration, PATH entry or registry value is modified.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "Fire TV Cube Manager"
APP_ID = "FireTVCubeManager"
VERSION = "1.7.7"
AUTHOR = "MeatHead427 | Kenneth S."
DESIGNER = "Kenneth S."
HANDLE = "MeatHead427"
LICENSE_NAME = "MIT"
REPO_URL = "https://github.com/MeatHead427/Fire-TV-Cube-Manager"


def resource_path(*parts: str) -> Path:
    """Locate a bundled read-only asset in source checkouts or PyInstaller builds."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        candidate = meipass.joinpath(*parts)
        if candidate.exists():
            return candidate
        return exe_dir.joinpath(*parts)
    return Path(__file__).resolve().parent.parent.joinpath(*parts)


APP_ICON_ICO: Path = resource_path("assets", "app_icon.ico")
APP_ICON_PNG: Path = resource_path("assets", "app_icon.png")
APP_ICON_BADGE_PNG: Path = resource_path("assets", "app_icon_40.png")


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
CLONE_DIR: Path = ROOT / "clones"
SCREENSHOT_DIR: Path = ROOT / "screenshots"

DB_PATH: Path = ROOT / "history.db"
SETTINGS_PATH: Path = ROOT / "settings.json"
LOG_PATH: Path = LOG_DIR / "firetv-manager.log"


def ensure_dirs() -> None:
    """Create the private application folders (idempotent)."""
    for folder in (ROOT, ICON_DIR, INVENTORY_DIR, EXPORT_DIR, LOG_DIR, CACHE_DIR,
                   DOWNLOAD_DIR, BACKUP_DIR, CLONE_DIR, SCREENSHOT_DIR):
        folder.mkdir(parents=True, exist_ok=True)


ensure_dirs()
