"""Reusable interface pieces: cards, badges, tables, scrollers and dialogs."""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from .theme import COLORS, Theme

log = logging.getLogger(__name__)

CHECKED = "\u2611"
UNCHECKED = "\u2610"


class UiDispatcher:
    """Thread-safe bridge between worker threads and the Tk thread.

    Tkinter forbids ``after``/widget calls from another thread unless the
    interpreter is inside ``mainloop``; calling them anyway raises
    ``RuntimeError: main thread is not in main loop`` and the work is lost.  A
    worker therefore *posts* a callable here and the Tk thread drains the queue
    on a short timer.  This replaces every cross-thread ``after`` call.
    """

    def __init__(self, root: tk.Misc) -> None:
        self.root = root
        self._queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._job = None
        self._running = True

    def post(self, callback: Callable[[], None]) -> None:
        """Queue a callable for the Tk thread (safe from any thread)."""
        self._queue.put(callback)

    def start(self) -> None:
        """Begin draining; call once the window exists."""
        self._drain()

    def stop(self) -> None:
        self._running = False
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _drain(self) -> None:
        if not self._running:
            return
        for _ in range(64):                     # bounded so the UI stays responsive
            try:
                callback = self._queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception:  # noqa: BLE001 - one bad callback must not stop the pump
                log.exception("queued UI callback failed")
        try:
            self._job = self.root.after(40, self._drain)
        except tk.TclError:                      # window closing
            self._job = None


class Card(tk.Frame):
    """A surface panel with an optional heading, subtitle and top accent bar."""

    def __init__(self, parent, theme: Theme, title: Optional[str] = None,
                 subtitle: Optional[str] = None, padding: int = 16,
                 accent_color: str = "", **kwargs):
        super().__init__(parent, bg=COLORS["border"], bd=0, highlightthickness=0, **kwargs)
        pad = theme.px(padding)
        self.surface = tk.Frame(self, bg=COLORS["surface"], bd=0, highlightthickness=0)
        self.surface.pack(fill="both", expand=True, padx=1, pady=1)
        if accent_color:
            tk.Frame(self.surface, bg=accent_color, height=3).pack(fill="x")
        self.body = tk.Frame(self.surface, bg=COLORS["surface"], bd=0, highlightthickness=0)
        self.body.pack(fill="both", expand=True, padx=pad, pady=pad)
        if title:
            header = tk.Frame(self.body, bg=COLORS["surface"])
            header.pack(fill="x", anchor="w")
            tk.Label(header, text=title, bg=COLORS["surface"], fg=COLORS["text"],
                     font=theme.section, anchor="w").pack(side="left")
            if subtitle:
                tk.Label(header, text=subtitle, bg=COLORS["surface"],
                         fg=COLORS["text_muted"], font=theme.small, anchor="w").pack(
                    side="left", padx=(theme.px(10), 0), pady=(theme.px(4), 0))
            tk.Frame(self.body, bg=COLORS["border_soft"], height=1).pack(
                fill="x", pady=(theme.px(8), theme.px(10)))


class MeterRow(tk.Frame):
    """Compact telemetry meter: label, numeric value, color-coded bar, subtitle."""

    def __init__(self, parent, theme: Theme, label: str,
                 bg: str = COLORS["surface"]):
        super().__init__(parent, bg=bg)
        top = tk.Frame(self, bg=bg)
        top.pack(fill="x")
        tk.Label(top, text=label.upper(), bg=bg, fg=COLORS["text_muted"],
                 font=theme.font(8.5, "bold"), anchor="w").pack(side="left")
        self.value_label = tk.Label(top, text="\u2014", bg=bg, fg=COLORS["text"],
                                    font=theme.font(9.5, "bold"), anchor="e")
        self.value_label.pack(side="right")
        self.bar = ttk.Progressbar(
            self, maximum=100, value=0, style="Cyan.Horizontal.TProgressbar"
        )
        self.bar.pack(fill="x", pady=(theme.px(4), theme.px(2)))
        self.hint_label = tk.Label(self, text="Waiting for device reading", bg=bg,
                                   fg=COLORS["text_muted"], font=theme.font(8.5),
                                   anchor="w")
        self.hint_label.pack(fill="x")

    def set(self, percent: Optional[float], value_text: str, hint_text: str = "") -> None:
        self.value_label.configure(text=value_text)
        if hint_text:
            self.hint_label.configure(text=hint_text)
        if percent is None:
            self.bar.configure(value=0, style="Cyan.Horizontal.TProgressbar")
            return
        clamped = max(0.0, min(100.0, float(percent)))
        if clamped >= 85.0:
            style_name = "Red.Horizontal.TProgressbar"
        elif clamped >= 70.0:
            style_name = "Yellow.Horizontal.TProgressbar"
        else:
            style_name = "Green.Horizontal.TProgressbar"
        self.bar.configure(value=clamped, style=style_name)


class SectionHeading(tk.Frame):
    def __init__(self, parent, theme: Theme, text: str, subtitle: str = ""):
        super().__init__(parent, bg=COLORS["bg"])
        tk.Label(self, text=text, bg=COLORS["bg"], fg=COLORS["text"],
                 font=theme.title, anchor="w").pack(anchor="w")
        if subtitle:
            tk.Label(self, text=subtitle, bg=COLORS["bg"], fg=COLORS["text_dim"],
                     font=theme.base, anchor="w", justify="left").pack(
                anchor="w", pady=(theme.px(3), 0))


_ACTIVE_SCROLLFRAME: Optional["ScrollFrame"] = None


def _on_global_mousewheel(event) -> None:
    target = _ACTIVE_SCROLLFRAME
    if target is None:
        return
    try:
        if not target.winfo_exists() or not target.winfo_ismapped():
            return
        # Only scroll if the canvas actually overflows its viewport.
        first, last = target.canvas.yview()
        if first <= 0.0 and last >= 1.0:
            return
        delta = int(-event.delta / 120)
        if delta == 0 and event.delta:
            delta = -1 if event.delta > 0 else 1
        target.canvas.yview_scroll(delta, "units")
    except tk.TclError:  # pragma: no cover
        pass


class ScrollFrame(tk.Frame):
    """Vertically scrollable container; put widgets into ``.body``."""

    def __init__(self, parent, bg: str = COLORS["bg"]):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0)
        self.canvas = tk.Canvas(self, bg=bg, bd=0, highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.body = tk.Frame(self.canvas, bg=bg, bd=0, highlightthickness=0)
        self._window = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.canvas.bind_all("<MouseWheel>", _on_global_mousewheel)

    def _on_body_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _on_enter(self, _event=None) -> None:
        global _ACTIVE_SCROLLFRAME
        _ACTIVE_SCROLLFRAME = self

    def _on_leave(self, event=None) -> None:
        global _ACTIVE_SCROLLFRAME
        if _ACTIVE_SCROLLFRAME is not self:
            return
        if event is not None:
            try:
                widget = self.winfo_containing(event.x_root, event.y_root)
                while widget is not None:
                    if widget is self:
                        return
                    widget = getattr(widget, "master", None)
            except tk.TclError:
                pass
        _ACTIVE_SCROLLFRAME = None


class Badge(tk.Label):
    """Small coloured status token."""

    def __init__(self, parent, text: str, color: str = COLORS["accent"],
                 bg: Optional[str] = None, theme: Optional[Theme] = None):
        font = theme.font(9, "bold") if theme else ("Segoe UI", 9)
        super().__init__(parent, text=text.upper(), bg=bg or COLORS["surface_hi"], fg=color,
                         font=font, padx=10, pady=3, bd=0, highlightthickness=0)

    def set(self, text: str, color: Optional[str] = None, bg: Optional[str] = None) -> None:
        self.configure(text=text.upper())
        if color:
            self.configure(fg=color)
        if bg:
            self.configure(bg=bg)


class StatusPill(tk.Frame):
    """Connection indicator with a coloured dot and a short label."""

    def __init__(self, parent, theme: Theme):
        super().__init__(parent, bg=COLORS["surface_alt"], bd=0, highlightthickness=0)
        size = theme.px(14)
        self.dot = tk.Canvas(self, width=size + 6, height=size + 6,
                             bg=COLORS["surface_alt"], highlightthickness=0, bd=0)
        self.dot.pack(side="left", padx=(theme.px(12), theme.px(6)), pady=theme.px(6))
        self._oval = self.dot.create_oval(3, 3, size + 3, size + 3,
                                          fill=COLORS["gray"], outline="")
        self.label = tk.Label(self, text="DISCONNECTED", bg=COLORS["surface_alt"],
                              fg=COLORS["text"], font=theme.font(10, "bold"))
        self.label.pack(side="left", padx=(0, theme.px(14)), pady=theme.px(6))

    def set(self, text: str, color: str) -> None:
        self.dot.itemconfigure(self._oval, fill=color)
        self.label.configure(text=text.upper(), fg=color)
class StatTile(tk.Frame):
    """Label + big value + optional hint, used on the dashboard."""

    def __init__(self, parent, theme: Theme, label: str, value: str = "\u2014",
                 hint: str = ""):
        super().__init__(parent, bg=COLORS["surface_alt"], bd=0, highlightthickness=0)
        pad = theme.px(14)
        tk.Label(self, text=label.upper(), bg=COLORS["surface_alt"],
                 fg=COLORS["text_muted"], font=theme.font(9, "bold"), anchor="w").pack(
            fill="x", padx=pad, pady=(pad, 0))
        self.value = tk.Label(self, text=value, bg=COLORS["surface_alt"], fg=COLORS["text"],
                              font=theme.stat, anchor="w")
        self.value.pack(fill="x", padx=pad, pady=(theme.px(2), 0))
        self.hint = tk.Label(self, text=hint, bg=COLORS["surface_alt"],
                             fg=COLORS["text_muted"], font=theme.small, anchor="w")
        self.hint.pack(fill="x", padx=pad, pady=(0, pad))

    def set(self, value: str, hint: Optional[str] = None, color: Optional[str] = None) -> None:
        self.value.configure(text=value)
        if color:
            self.value.configure(fg=color)
        if hint is not None:
            self.hint.configure(text=hint)


class KeyValueGrid(tk.Frame):
    """Two-column label/value list used by the information screens."""

    def __init__(self, parent, theme: Theme, bg: str = COLORS["surface"], columns: int = 1):
        super().__init__(parent, bg=bg)
        self.theme = theme
        self.bg = bg
        self.columns = max(1, columns)
        self._row = 0
        self._col = 0
        self._widgets: Dict[str, tk.Label] = {}

    def add(self, key: str, value: str = "\u2014", muted: bool = False) -> None:
        cell = tk.Frame(self, bg=self.bg)
        cell.grid(row=self._row, column=self._col, sticky="nsew",
                  padx=(0, self.theme.px(18)), pady=self.theme.px(5))
        tk.Label(cell, text=key.upper(), bg=self.bg, fg=COLORS["text_muted"],
                 font=self.theme.font(8.5, "bold"), anchor="w").pack(fill="x")
        value_label = tk.Label(cell, text=value, bg=self.bg,
                               fg=COLORS["text_muted"] if muted else COLORS["text"],
                               font=self.theme.base, anchor="w", justify="left",
                               wraplength=self.theme.px(360))
        value_label.pack(fill="x")
        self._widgets[key] = value_label
        self._col += 1
        if self._col >= self.columns:
            self._col = 0
            self._row += 1
        for index in range(self.columns):
            self.grid_columnconfigure(index, weight=1, uniform="kv")

    def set(self, key: str, value: str, muted: bool = False) -> None:
        label = self._widgets.get(key)
        if label is not None:
            label.configure(text=value, fg=COLORS["text_muted"] if muted else COLORS["text"])

    def clear(self) -> None:
        for child in self.winfo_children():
            child.destroy()
        self._widgets.clear()
        self._row = 0
        self._col = 0
class DataTable(ttk.Frame):
    """Sortable Treeview with an optional checkbox column."""

    def __init__(self, parent, columns: Sequence[tuple], theme: Theme,
                 check_column: bool = False, height: int = 14,
                 on_double_click: Optional[Callable[[str], None]] = None,
                 on_select: Optional[Callable[[str], None]] = None,
                 on_toggle: Optional[Callable[[str, bool], None]] = None):
        super().__init__(parent)
        self.theme = theme
        self.check_column = check_column
        self.on_double_click = on_double_click
        self.on_select = on_select
        self.on_toggle = on_toggle
        self._rows: Dict[str, Dict[str, object]] = {}
        self._sort_key: Optional[str] = None
        self._sort_reverse = False

        columns = list(columns)
        if check_column:
            columns = [("sel", " ", 40, "center")] + columns
        self.column_ids = [c[0] for c in columns]
        self.columns = columns

        self.tree = ttk.Treeview(self, columns=self.column_ids, show="headings",
                                 height=height, selectmode="browse")
        for key, heading, width, anchor in columns:
            self.tree.heading(key, text=heading, command=(lambda k=key: self.sort_by(k)))
            self.tree.column(key, width=theme.px(width), anchor=anchor,
                             stretch=(key != "sel"))
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.hsb = ttk.Scrollbar(self, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=self.vsb.set, xscrollcommand=self.hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")
        self.hsb.grid(row=1, column=0, sticky="ew")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        for level, color in (("GREEN", COLORS["green"]), ("YELLOW", COLORS["yellow"]),
                             ("RED", COLORS["red"]), ("GRAY", COLORS["text_muted"])):
            self.tree.tag_configure(f"risk_{level}", foreground=color)
        self.tree.tag_configure("muted", foreground=COLORS["text_muted"])
        self.tree.tag_configure("normal", foreground=COLORS["text"])

        self.tree.bind("<Button-1>", self._on_click)
        self.tree.bind("<Double-1>", self._on_double)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<space>", self._on_space)

    # ------------------------------------------------------------------ rows
    def set_rows(self, rows: Iterable[Dict[str, object]]) -> None:
        selected = self.selected_id()
        self.tree.delete(*self.tree.get_children())
        self._rows.clear()
        for row in rows:
            iid = str(row.get("iid") or row.get("id") or "")
            if not iid:
                continue
            values = []
            for column_id in self.column_ids:
                if column_id == "sel":
                    values.append(CHECKED if row.get("checked") else UNCHECKED)
                else:
                    values.append(row.get(column_id, ""))
            tag = str(row.get("tag") or "normal")
            self.tree.insert("", "end", iid=iid, values=values, tags=(tag,))
            self._rows[iid] = dict(row)
        if selected and selected in self._rows:
            self.tree.selection_set(selected)
        if self._sort_key:
            self._apply_sort()

    def clear(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self._rows.clear()

    def selected_id(self) -> str:
        selection = self.tree.selection()
        return selection[0] if selection else ""

    def row(self, iid: str) -> Optional[Dict[str, object]]:
        return self._rows.get(iid)

    def checked_ids(self) -> List[str]:
        return [iid for iid, row in self._rows.items() if row.get("checked")]

    def set_checked(self, iids: Sequence[str], value: bool = True) -> None:
        for iid in iids:
            row = self._rows.get(iid)
            if row is None:
                continue
            row["checked"] = value
            self.tree.set(iid, "sel", CHECKED if value else UNCHECKED)
            if self.on_toggle:
                self.on_toggle(iid, value)
    # ---------------------------------------------------------------- events
    def _on_click(self, event) -> None:
        if not self.check_column:
            return
        region = self.tree.identify_region(event.x, event.y)
        column = self.tree.identify_column(event.x)
        iid = self.tree.identify_row(event.y)
        if region == "cell" and column == "#1" and iid:
            row = self._rows.get(iid)
            if row is not None:
                self.set_checked([iid], not bool(row.get("checked")))

    def _on_space(self, _event) -> bool:
        iid = self.selected_id()
        if self.check_column and iid:
            row = self._rows.get(iid)
            if row is not None:
                self.set_checked([iid], not bool(row.get("checked")))
                return True
        return False

    def _on_double(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if iid and self.on_double_click:
            self.on_double_click(iid)

    def _on_tree_select(self, _event) -> None:
        iid = self.selected_id()
        if iid and self.on_select:
            self.on_select(iid)

    def sort_by(self, key: str, reverse: Optional[bool] = None) -> None:
        if key == "sel":
            return
        if reverse is None:
            reverse = not self._sort_reverse if self._sort_key == key else False
        self._sort_key = key
        self._sort_reverse = reverse
        self._apply_sort()

    def _apply_sort(self) -> None:
        key = self._sort_key or ""
        if not key:
            return

        def sort_value(iid: str):
            row = self._rows.get(iid, {})
            value = row.get(f"sort_{key}", row.get(key))
            if isinstance(value, (int, float)):
                return (0, float(value), "")
            if value is None:
                return (1, 0.0, "")
            return (2, 0.0, str(value).lower())

        children = sorted(self.tree.get_children(), key=sort_value,
                          reverse=self._sort_reverse)
        for index, iid in enumerate(children):
            self.tree.move(iid, "", index)
# ---------------------------------------------------------------------- dialogs
def _center(window: tk.Toplevel, parent: tk.Misc, width: int, height: int) -> None:
    """Place a dialog fully on screen, never taller than the display allows.

    High-DPI scaling used to make confirmation dialogs taller than the monitor,
    which pushed the Confirm/Cancel row below the visible area.  Clamping here
    keeps the button row reachable without resizing the window by hand.
    """
    parent.update_idletasks()
    try:
        screen_w = parent.winfo_screenwidth()
        screen_h = parent.winfo_screenheight()
    except tk.TclError:  # pragma: no cover
        screen_w, screen_h = 1920, 1080
    # Leave room for the taskbar and the window frame.
    width = max(360, min(int(width), screen_w - 80))
    height = max(240, min(int(height), screen_h - 140))
    try:
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 3)
    except tk.TclError:  # pragma: no cover
        x, y = 200, 80
    x = max(0, min(int(x), max(0, screen_w - width)))
    y = max(0, min(int(y), max(0, screen_h - height - 48)))
    window.geometry(f"{width}x{height}+{x}+{y}")
    window.maxsize(screen_w - 20, screen_h - 60)


class Dialog(tk.Toplevel):
    """Base modal window with a title, body area and a always-visible button row."""

    def __init__(self, parent, theme: Theme, title: str, width: int = 620,
                 height: int = 420, resizable: bool = False):
        super().__init__(parent)
        self.theme = theme
        self.result = None
        self.title(title)
        self.configure(bg=COLORS["bg"])
        self.transient(parent)
        self.resizable(resizable, resizable)
        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        self.header = tk.Frame(self, bg=COLORS["bg"])
        self.header.pack(side="top", fill="x", padx=theme.px(20),
                         pady=(theme.px(16), 0))
        tk.Label(self.header, text=title, bg=COLORS["bg"], fg=COLORS["text"],
                 font=theme.font(15, "bold"), anchor="w").pack(anchor="w")

        # The footer is packed before the body so an expanding body can never
        # squeeze the buttons out of the window.
        self.footer = tk.Frame(self, bg=COLORS["bg"])
        self.footer.pack(side="bottom", fill="x", padx=theme.px(20),
                         pady=(theme.px(6), theme.px(16)))

        self.body = tk.Frame(self, bg=COLORS["bg"])
        self.body.pack(side="top", fill="both", expand=True, padx=theme.px(20),
                       pady=theme.px(12))

        _center(self, parent, theme.px(width), theme.px(height))
        try:
            self.grab_set()
        except tk.TclError:  # pragma: no cover
            pass

    def add_button(self, text: str, command, style: str = "TButton") -> ttk.Button:
        button = ttk.Button(self.footer, text=text, command=command, style=style)
        button.pack(side="right", padx=(self.theme.px(8), 0))
        return button

    def _on_cancel(self) -> None:
        self.result = None
        self.destroy()

    def show(self):
        self.wait_window(self)
        return self.result


def show_info(parent, theme: Theme, title: str, message: str,
              detail: str = "", width: int = 640, height: int = 340) -> None:
    dialog = Dialog(parent, theme, title, width=width,
                    height=max(height, 420) if detail else height,
                    resizable=bool(detail))
    tk.Label(dialog.body, text=message, bg=COLORS["bg"], fg=COLORS["text"],
             font=theme.base, wraplength=theme.px(width - 60), justify="left",
             anchor="w").pack(anchor="w", fill="x")
    if detail:
        holder = tk.Frame(dialog.body, bg=COLORS["bg"])
        holder.pack(fill="both", expand=True, pady=(theme.px(10), 0))
        text = tk.Text(holder, bg=COLORS["surface"], fg=COLORS["text_dim"],
                       font=theme.mono, wrap="word", relief="flat", height=10,
                       padx=theme.px(10), pady=theme.px(8),
                       insertbackground=COLORS["text"])
        scroll = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", detail)
        text.configure(state="disabled")
    dialog.add_button("Close", dialog.destroy, "Accent.TButton")
    dialog.show()


def show_error(parent, theme: Theme, title: str, message: str,
               detail: str = "") -> None:
    dialog = Dialog(parent, theme, title, width=640, height=360)
    tk.Label(dialog.body, text=message, bg=COLORS["bg"], fg=COLORS["red"],
             font=theme.font(11, "bold"), wraplength=theme.px(580), justify="left",
             anchor="w").pack(anchor="w", fill="x")
    if detail:
        holder = tk.Frame(dialog.body, bg=COLORS["bg"])
        holder.pack(fill="both", expand=True, pady=(theme.px(10), 0))
        text = tk.Text(holder, bg=COLORS["surface"], fg=COLORS["text_dim"],
                       font=theme.mono, wrap="word", relief="flat", height=8)
        scroll = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", detail)
        text.configure(state="disabled")
    dialog.add_button("Close", dialog.destroy, "Accent.TButton")
    dialog.show()
def ask_confirm(parent, theme: Theme, title: str, message: str,
                lines: Sequence[str] = (), confirm_text: str = "Confirm",
                danger: bool = True, extra_check: str = "",
                width: int = 700, height: int = 500) -> bool:
    """Modal confirmation that always shows consequences before acting."""
    dialog = Dialog(parent, theme, title, width=width, height=height, resizable=True)
    tk.Label(dialog.body, text=message, bg=COLORS["bg"], fg=COLORS["text"],
             font=theme.base, wraplength=theme.px(width - 70), justify="left",
             anchor="w").pack(anchor="w", fill="x")
    holder = tk.Frame(dialog.body, bg=COLORS["bg"])
    holder.pack(fill="both", expand=True, pady=(theme.px(10), 0))
    text = tk.Text(holder, bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.base,
                   wrap="word", relief="flat", padx=theme.px(12), pady=theme.px(10),
                   insertbackground=COLORS["text"])
    scroll = ttk.Scrollbar(holder, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    text.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    text.insert("1.0", "\n".join(lines))
    text.configure(state="disabled")

    state = {"confirmed": False}
    var = None
    if extra_check:
        var = tk.BooleanVar(value=False)

        def toggle() -> None:
            confirm_button.configure(state=("normal" if var.get() else "disabled"))

        check = tk.Checkbutton(
            dialog.body, text=extra_check, variable=var, bg=COLORS["bg"],
            fg=COLORS["text"], activebackground=COLORS["bg"],
            activeforeground=COLORS["text"], selectcolor=COLORS["surface_hi"],
            font=theme.base, anchor="w", command=toggle)
        check.pack(fill="x", pady=(theme.px(8), 0))

    def confirm() -> None:
        state["confirmed"] = True
        dialog.destroy()

    ttk.Button(dialog.footer, text="Cancel", command=dialog.destroy,
               style="Ghost.TButton").pack(side="right", padx=(theme.px(8), 0))
    confirm_button = ttk.Button(
        dialog.footer, text=confirm_text, command=confirm,
        style="Danger.TButton" if danger else "Accent.TButton")
    confirm_button.pack(side="right")
    if var is not None:
        confirm_button.configure(state="disabled")

    dialog.show()
    return state["confirmed"]


def ask_string(parent, theme: Theme, title: str, prompt: str, initial: str = "",
               width: int = 520, height: int = 230) -> Optional[str]:
    """Simple single-line prompt; returns None when cancelled."""
    dialog = Dialog(parent, theme, title, width=width, height=height)
    tk.Label(dialog.body, text=prompt, bg=COLORS["bg"], fg=COLORS["text_dim"],
             font=theme.base, wraplength=theme.px(width - 60), justify="left",
             anchor="w").pack(anchor="w", fill="x", pady=(0, theme.px(8)))
    entry = ttk.Entry(dialog.body, font=theme.font(12))
    entry.pack(fill="x")
    entry.insert(0, initial)
    entry.focus_set()

    def confirm() -> None:
        dialog.result = entry.get().strip()
        dialog.destroy()

    entry.bind("<Return>", lambda _e: confirm())
    dialog.add_button("OK", confirm, "Accent.TButton")
    dialog.add_button("Cancel", dialog.destroy, "Ghost.TButton")
    dialog.show()
    return dialog.result


def async_call(widget: tk.Misc, work, on_success=None, on_error=None,
               dispatcher=None) -> None:
    """Run ``work`` in a worker thread and deliver the result on the UI thread.

    Delivery goes through ``dispatcher`` when one is supplied (the application
    window's :class:`UiDispatcher`), which is the only thread-safe way to touch Tk
    from a worker.  Without it, delivery falls back to ``after`` and is skipped
    silently if the widget has gone away.
    """
    import threading

    def deliver(callback, value) -> None:
        if callback is None:
            return
        if dispatcher is not None:
            dispatcher.post(lambda: callback(value))
            return
        try:
            widget.after(0, lambda: callback(value))
        except (tk.TclError, RuntimeError):  # window or main loop already gone
            pass

    def runner() -> None:
        try:
            result = work()
        except Exception as exc:  # noqa: BLE001 - surfaced to the user
            deliver(on_error, exc)
            return
        deliver(on_success, result)

    threading.Thread(target=runner, daemon=True).start()

# --END--