"""Page base class shared by every screen."""

from __future__ import annotations

import tkinter as tk
from typing import Optional

from ..theme import COLORS


class BasePage(tk.Frame):
    """Common scaffolding: theme, controller and lifecycle hooks."""

    title: str = ""
    subtitle: str = ""

    def __init__(self, parent, app):
        super().__init__(parent, bg=COLORS["bg"])
        self.app = app
        self.theme = app.theme
        self.controller = app.controller
        self.build()

    # ------------------------------------------------------------------ hooks
    def build(self) -> None:  # pragma: no cover - implemented by subclasses
        raise NotImplementedError

    def on_show(self) -> None:
        """Called whenever the page becomes visible."""

    def on_event(self, event, payload=None) -> None:
        """Called for controller events (already on the UI thread)."""

    # --------------------------------------------------------------- helpers
    @property
    def snapshot(self):
        return self.controller.snapshot

    @property
    def inventory(self):
        return self.controller.inventory

    def connected(self) -> bool:
        return self.controller.connected

    def packages(self):
        return self.controller.current_packages()

    def page_padding(self) -> int:
        return self.theme.px(22)
