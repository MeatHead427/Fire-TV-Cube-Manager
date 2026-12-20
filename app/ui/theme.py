"""Dark, high-contrast theme for the Tk/ttk interface.

All colours and sizes live here so every screen stays visually consistent.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# --------------------------------------------------------------------- palette
COLORS = {
    "bg": "#0B0F17",
    "sidebar": "#0F1520",
    "sidebar_active": "#182334",
    "surface": "#131B27",
    "surface_alt": "#182231",
    "surface_hi": "#1E2B3E",
    "border": "#253449",
    "border_soft": "#1B2636",
    "text": "#E9EEF5",
    "text_dim": "#9AA9BA",
    "text_muted": "#71818F",
    "accent": "#3B82F6",
    "accent_dark": "#2563EB",
    "accent_soft": "#16263F",
    "cyan": "#06B6D4",
    "cyan_soft": "#0E2A33",
    "green": "#10B981",
    "green_dark": "#059669",
    "green_soft": "#0E2B22",
    "yellow": "#F59E0B",
    "yellow_soft": "#2E2410",
    "red": "#EF4444",
    "red_soft": "#2E1517",
    "gray": "#64748B",
    "gray_soft": "#1B222C",
    "white": "#FFFFFF",
    "selection": "#1E3A5F",
}

RISK_COLORS = {
    "GREEN": COLORS["green"],
    "YELLOW": COLORS["yellow"],
    "RED": COLORS["red"],
    "GRAY": COLORS["gray"],
}

RISK_LABELS = {
    "GREEN": "Safe to remove",
    "YELLOW": "Use caution",
    "RED": "Protected",
    "GRAY": "Unknown",
}


class Theme:
    """Holds the tk root, computed scale and font factory."""

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        try:
            dpi = float(root.winfo_fpixels("1i"))
        except Exception:  # pragma: no cover - headless fallback
            dpi = 96.0
        self.scale = max(1.0, min(2.0, dpi / 96.0))
        self._fonts: dict = {}

    def px(self, value: int) -> int:
        """Scale a pixel value for the current DPI."""
        return int(round(value * self.scale))

    def font(self, size: float = 11, weight: str = "normal", family: str = "Segoe UI"):
        key = (size, weight, family)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(family=family, size=int(round(size)), weight=weight)
        return self._fonts[key]

    @property
    def base(self):
        return self.font(11)

    @property
    def small(self):
        return self.font(9.5)

    @property
    def bold(self):
        return self.font(11, "bold")

    @property
    def section(self):
        return self.font(14, "bold")

    @property
    def title(self):
        return self.font(22, "bold")

    @property
    def stat(self):
        return self.font(17, "bold")

    @property
    def mono(self):
        return self.font(10, family="Consolas")


def risk_color(level: str) -> str:
    return RISK_COLORS.get((level or "").upper(), COLORS["gray"])


def risk_label(level: str) -> str:
    return RISK_LABELS.get((level or "").upper(), "Unknown")
def configure_theme(root: tk.Misc) -> Theme:
    """Apply the dark ttk styling and return the Theme helper."""
    theme = Theme(root)
    root.configure(bg=COLORS["bg"])

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:  # pragma: no cover
        pass

    base = theme.base
    bold = theme.bold

    style.configure(".", background=COLORS["bg"], foreground=COLORS["text"],
                    font=base, borderwidth=0, focuscolor=COLORS["accent"])
    style.configure("TFrame", background=COLORS["bg"])
    style.configure("Card.TFrame", background=COLORS["surface"])
    style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=base)
    style.configure("Card.TLabel", background=COLORS["surface"], foreground=COLORS["text"])
    style.configure("Dim.TLabel", background=COLORS["bg"], foreground=COLORS["text_dim"],
                    font=theme.small)
    style.configure("CardDim.TLabel", background=COLORS["surface"],
                    foreground=COLORS["text_dim"], font=theme.small)
    style.configure("Section.TLabel", background=COLORS["bg"],
                    foreground=COLORS["text"], font=theme.section)
    style.configure("CardSection.TLabel", background=COLORS["surface"],
                    foreground=COLORS["text"], font=theme.section)

    # Buttons ---------------------------------------------------------------
    style.configure("TButton", background=COLORS["surface_hi"], foreground=COLORS["text"],
                    padding=(theme.px(14), theme.px(8)), font=bold, relief="flat")
    style.map("TButton",
              background=[("active", COLORS["border"]), ("disabled", COLORS["surface_alt"])],
              foreground=[("disabled", COLORS["text_muted"])])
    style.configure("Accent.TButton", background=COLORS["accent"], foreground=COLORS["white"])
    style.map("Accent.TButton",
              background=[("active", COLORS["accent_dark"]), ("disabled", COLORS["surface_alt"])],
              foreground=[("disabled", COLORS["text_muted"])])
    style.configure("Success.TButton", background=COLORS["green"], foreground=COLORS["white"])
    style.map("Success.TButton",
              background=[("active", COLORS["green_dark"]), ("disabled", COLORS["surface_alt"])],
              foreground=[("disabled", COLORS["text_muted"])])
    style.configure("Danger.TButton", background=COLORS["red"], foreground=COLORS["white"])
    style.map("Danger.TButton",
              background=[("active", "#B91C1C"), ("disabled", COLORS["surface_alt"])],
              foreground=[("disabled", COLORS["text_muted"])])
    style.configure("Ghost.TButton", background=COLORS["surface"],
                    foreground=COLORS["text_dim"], font=base)
    style.map("Ghost.TButton",
              background=[("active", COLORS["surface_hi"])],
              foreground=[("active", COLORS["text"])])
    style.configure("Chip.TButton", background=COLORS["surface_hi"],
                    foreground=COLORS["cyan"], font=theme.font(9, "bold"),
                    padding=(theme.px(10), theme.px(5)), relief="flat")
    style.map("Chip.TButton",
              background=[("active", COLORS["cyan_soft"]), ("disabled", COLORS["surface_alt"])],
              foreground=[("active", COLORS["white"]), ("disabled", COLORS["text_muted"])])

    # Entries / combos ------------------------------------------------------
    style.configure("TEntry", fieldbackground=COLORS["surface_alt"],
                    foreground=COLORS["text"], insertcolor=COLORS["text"],
                    bordercolor=COLORS["border"], lightcolor=COLORS["border"],
                    darkcolor=COLORS["border"], padding=theme.px(6))
    style.map("TEntry", bordercolor=[("focus", COLORS["accent"])])
    style.configure("TCombobox", fieldbackground=COLORS["surface_alt"],
                    background=COLORS["surface_alt"], foreground=COLORS["text"],
                    arrowcolor=COLORS["text_dim"], bordercolor=COLORS["border"],
                    selectbackground=COLORS["selection"],
                    selectforeground=COLORS["white"],
                    padding=theme.px(5))
    style.map("TCombobox",
              fieldbackground=[("readonly", COLORS["surface_alt"])],
              foreground=[("readonly", COLORS["text"])],
              selectbackground=[("readonly", COLORS["surface_alt"])],
              selectforeground=[("readonly", COLORS["text"])],
              bordercolor=[("focus", COLORS["accent"])])
    try:
        root.option_add("*TCombobox*Listbox.background", COLORS["surface_alt"])
        root.option_add("*TCombobox*Listbox.foreground", COLORS["text"])
        root.option_add("*TCombobox*Listbox.selectBackground", COLORS["selection"])
        root.option_add("*TCombobox*Listbox.selectForeground", COLORS["white"])
        root.option_add("*TCombobox*Listbox.font", theme.base)
    except tk.TclError:  # pragma: no cover
        pass

    # Treeview --------------------------------------------------------------
    style.configure("Treeview", background=COLORS["surface"],
                    fieldbackground=COLORS["surface"], foreground=COLORS["text"],
                    rowheight=theme.px(30), borderwidth=0, font=base)
    style.configure("Treeview.Heading", background=COLORS["surface_alt"],
                    foreground=COLORS["text_dim"], font=bold, relief="flat",
                    padding=(theme.px(8), theme.px(6)))
    style.map("Treeview.Heading", background=[("active", COLORS["surface_hi"])])
    style.map("Treeview",
              background=[("selected", COLORS["selection"])],
              foreground=[("selected", COLORS["white"])])

    # Scrollbars ------------------------------------------------------------
    for orient in ("Vertical", "Horizontal"):
        style.configure(f"{orient}.TScrollbar", background=COLORS["surface_hi"],
                        troughcolor=COLORS["bg"], bordercolor=COLORS["bg"],
                        arrowcolor=COLORS["text_dim"], width=theme.px(12))
        style.map(f"{orient}.TScrollbar", background=[("active", COLORS["border"])])

    style.configure("TProgressbar", background=COLORS["accent"],
                    troughcolor=COLORS["surface_alt"], borderwidth=0,
                    thickness=theme.px(10))
    style.configure("Green.Horizontal.TProgressbar", background=COLORS["green"])
    style.configure("Cyan.Horizontal.TProgressbar", background=COLORS["cyan"])
    style.configure("Yellow.Horizontal.TProgressbar", background=COLORS["yellow"])
    style.configure("Red.Horizontal.TProgressbar", background=COLORS["red"])
    style.configure("TSeparator", background=COLORS["border_soft"])

    return theme
