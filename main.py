"""Fire TV Cube Manager — desktop entry point.

Run with:  python main.py
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import traceback

from app import paths
from app.history import HistoryStore
from app.settings import Settings, configure_logging

log = logging.getLogger("firetv.main")


def _enable_dpi_awareness() -> None:
    """Ask Windows for crisp text on high-DPI screens (no system change)."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # pragma: no cover - older Windows
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _set_windows_app_id() -> None:
    """Give the process its own AppUserModelID so the taskbar uses our icon."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "MeatHead427.FireTVCubeManager"
        )
    except Exception:  # pragma: no cover - older Windows
        pass


def main() -> int:
    configure_logging(verbose="--verbose" in sys.argv or "--debug" in sys.argv)
    _enable_dpi_awareness()
    _set_windows_app_id()
    paths.ensure_dirs()

    settings = Settings()
    history = HistoryStore()

    from app.ui.app_window import AppWindow

    try:
        window = AppWindow(settings, history)
    except Exception:
        log.exception("The window could not be created")
        traceback.print_exc()
        return 1

    window.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
