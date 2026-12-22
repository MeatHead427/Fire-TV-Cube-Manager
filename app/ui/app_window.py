"""Main application window: navigation, header, status bar and controller wiring."""

from __future__ import annotations

import logging
import sys
import threading
import tkinter as tk
from tkinter import ttk
from typing import Dict, Optional

from .. import paths, risk
from ..controller import ConnectionState, Controller, Event
from ..history import HistoryStore
from ..operations import ACTION_LABELS
from ..settings import Settings
from .theme import COLORS, configure_theme
from .widgets import (DataTable, Dialog, StatusPill, UiDispatcher, ask_confirm,
                      ask_string, async_call, show_error, show_info)
from .pages import BasePage
from .pages.apps_page import AppsPage
from .pages.cleanup_page import CleanupPage
from .pages.dashboard import DashboardPage
from .pages.device_page import DevicePage
from .pages.history_page import HistoryPage
from .pages.manager_page import ManagerPage
from .pages.optimizer_page import OptimizerPage
from .pages.settings_page import SettingsPage
from .pages.sideload_page import SideloadPage
from .pages.stremio_page import StremioPage
from .pages.storage_page import StoragePage
from .pages.tools_page import ToolsPage

NAV_GROUPS = (
    ("OVERVIEW", (
        ("dashboard", "Dashboard", "\u25a6"),
        ("device", "Device Information", "\u25ce"),
        ("manager", "Talk to Manager", "\u260e"),
    )),
    ("CLEAN & OPTIMIZE", (
        ("optimizer", "TV Optimizer", "\u26a1"),
        ("cleanup", "Clean & Optimize", "\u2728"),
        ("apps", "Installed Apps", "\u25a4"),
        ("storage", "Storage", "\u25a5"),
    )),
    ("APPS & STREAMING", (
        ("sideload", "Sideload", "\u2913"),
        ("stremio", "Manage Sideloaded", "\u25b6"),
    )),
    ("SYSTEM & TOOLS", (
        ("tools", "Device Tools", "\u2692"),
        ("history", "Change History", "\u21ba"),
        ("settings", "Settings", "\u2699"),
    )),
)

NAV_ITEMS = tuple(item for _group, items in NAV_GROUPS for item in items)

PAGE_CLASSES = {
    "manager": ManagerPage,
    "sideload": SideloadPage,
    "stremio": StremioPage,
    "dashboard": DashboardPage,
    "device": DevicePage,
    "apps": AppsPage,
    "optimizer": OptimizerPage,
    "cleanup": CleanupPage,
    "storage": StoragePage,
    "tools": ToolsPage,
    "history": HistoryPage,
    "settings": SettingsPage,
}

STATE_COLORS = {
    ConnectionState.CONNECTED: COLORS["green"],
    ConnectionState.CONNECTING: COLORS["yellow"],
    ConnectionState.UNAUTHORIZED: COLORS["yellow"],
    ConnectionState.DISCONNECTED: COLORS["red"],
    ConnectionState.ERROR: COLORS["red"],
}

log = logging.getLogger(__name__)


class AppWindow(tk.Tk):
    """The Fire TV Cube Manager desktop window."""

    def __init__(self, settings: Settings, store: HistoryStore) -> None:
        super().__init__()
        self.settings = settings
        self.history = store
        self.theme = configure_theme(self)
        self.title(f"{paths.APP_NAME}  {paths.VERSION}")
        self._apply_window_icon()
        self.geometry(str(settings.get("window_geometry") or "1360x880"))
        self.minsize(self.theme.px(1080), self.theme.px(700))
        self.controller = Controller(settings, store)
        self.controller.add_listener(self._on_controller_event)

        self._busy = False
        self._monitor_job = None
        self._monitor_tick_count = 0
        self._pages: Dict[str, BasePage] = {}
        self._nav: Dict[str, dict] = {}
        self._current = ""

        # Thread-safe delivery for every worker thread (see UiDispatcher).
        self.dispatcher = UiDispatcher(self)
        self.dispatcher.start()

        self._build_layout()
        self._build_pages()
        self.show_page("dashboard")
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(200, self._startup)
        self.after(900, self._verify_layout)
        self.after(4000, self._monitor_tick)

    def _apply_window_icon(self) -> None:
        """Apply the Firestick-on-fire icon to the window, taskbar, and dialogs."""
        if sys.platform == "win32" and paths.APP_ICON_ICO.is_file():
            try:
                self.iconbitmap(default=str(paths.APP_ICON_ICO))
            except Exception as exc:  # pragma: no cover - headless/non-Win32
                log.debug("Could not apply .ico window icon: %s", exc)
        if paths.APP_ICON_PNG.is_file():
            try:
                self._app_icon_photo = tk.PhotoImage(file=str(paths.APP_ICON_PNG))
                self.iconphoto(True, self._app_icon_photo)
            except Exception as exc:  # pragma: no cover - headless Tk
                log.debug("Could not apply .png window icon: %s", exc)

    def _verify_layout(self, attempt: int = 1) -> None:
        """Bounded, mapping-aware self-check for a collapsed content area.

        Tk reports 1x1 for widgets that have not been mapped yet, so the check only
        evaluates after the window is genuinely on screen and retries a few times
        before it reports anything.
        """
        try:
            if not self.winfo_ismapped() or not self.page_host.winfo_ismapped():
                if attempt <= 6:
                    self.after(300, lambda: self._verify_layout(attempt + 1))
                return
            width, height = self.page_host.winfo_width(), self.page_host.winfo_height()
        except tk.TclError:  # pragma: no cover
            return

        if width < 200 or height < 80:
            if attempt <= 5:
                self.after(300, lambda: self._verify_layout(attempt + 1))
                return
            message = (f"Layout problem: the content area is only {width}x{height}. "
                       "Pages cannot be displayed.")
            log.error(message)
            self.set_status(message)
            show_error(self, self.theme, "Layout problem", message,
                       "Check the row weights of the main frame in app_window.py.")
        else:
            log.debug("Layout check ok: content area %dx%d (attempt %d)",
                      width, height, attempt)


    # ------------------------------------------------------------------ layout
    def _build_layout(self) -> None:
        theme = self.theme
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        sidebar = tk.Frame(self, bg=COLORS["sidebar"], width=theme.px(238))
        sidebar.grid(row=0, column=0, sticky="nsw")
        sidebar.grid_propagate(False)
        self.sidebar = sidebar

        brand = tk.Frame(sidebar, bg=COLORS["sidebar"])
        brand.pack(fill="x", padx=theme.px(14), pady=(theme.px(14), theme.px(8)))
        if paths.APP_ICON_BADGE_PNG.is_file():
            try:
                self._brand_icon_photo = tk.PhotoImage(file=str(paths.APP_ICON_BADGE_PNG))
                tk.Label(brand, image=self._brand_icon_photo, bg=COLORS["sidebar"]).pack(
                    side="left", padx=(0, theme.px(10)), anchor="n")
            except Exception as exc:  # pragma: no cover - headless Tk
                log.debug("Could not load sidebar brand icon: %s", exc)
        brand_text = tk.Frame(brand, bg=COLORS["sidebar"])
        brand_text.pack(side="left", fill="x", expand=True)
        tk.Label(brand_text, text="FIRE TV", bg=COLORS["sidebar"], fg=COLORS["accent"],
                 font=theme.font(9, "bold"), anchor="w").pack(anchor="w")
        tk.Label(brand_text, text="Cube Manager", bg=COLORS["sidebar"], fg=COLORS["text"],
                 font=theme.font(14, "bold"), anchor="w").pack(anchor="w")
        tk.Label(brand_text, text=f"v{paths.VERSION}", bg=COLORS["sidebar"],
                 fg=COLORS["text_muted"], font=theme.font(8.5),
                 anchor="w").pack(anchor="w", pady=(theme.px(1), 0))

        for group_index, (group_title, items) in enumerate(NAV_GROUPS):
            tk.Label(sidebar, text=group_title, bg=COLORS["sidebar"],
                     fg=COLORS["text_muted"], font=theme.font(7.5, "bold"),
                     anchor="w").pack(
                fill="x", padx=theme.px(18),
                pady=(theme.px(8 if group_index else 4), theme.px(2)))
            for key, label, icon in items:
                self._add_nav_item(sidebar, key, label, icon)

        tk.Frame(sidebar, bg=COLORS["sidebar"]).pack(fill="both", expand=True)

        footer = tk.Frame(sidebar, bg=COLORS["sidebar"])
        footer.pack(fill="x", padx=theme.px(16), pady=(0, theme.px(16)))
        tk.Frame(footer, bg=COLORS["border_soft"], height=1).pack(
            fill="x", pady=(0, theme.px(10)))
        self.sidebar_device = tk.Label(footer, text="No device connected",
                                       bg=COLORS["sidebar"], fg=COLORS["text_muted"],
                                       font=theme.font(9), anchor="w", justify="left",
                                       wraplength=theme.px(200))
        self.sidebar_device.pack(anchor="w")

        main = tk.Frame(self, bg=COLORS["bg"])
        main.grid(row=0, column=1, sticky="nsew")
        # Row map: 0 = header, 1 = busy strip (fixed), 2 = page container, 3 = status.
        # The page container must own the stretch, otherwise the pages (which are
        # place()d and therefore request no size) collapse to a single pixel.
        main.grid_rowconfigure(0, weight=0)
        main.grid_rowconfigure(1, weight=0)
        main.grid_rowconfigure(2, weight=1)
        main.grid_rowconfigure(3, weight=0)
        main.grid_columnconfigure(0, weight=1)
        self.main_area = main

        header = tk.Frame(main, bg=COLORS["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=theme.px(22),
                    pady=(theme.px(16), theme.px(4)))
        header.grid_columnconfigure(0, weight=1)
        titles = tk.Frame(header, bg=COLORS["bg"])
        titles.grid(row=0, column=0, sticky="w")
        self.header_title = tk.Label(titles, text="Dashboard", bg=COLORS["bg"],
                                     fg=COLORS["text"], font=theme.font(16, "bold"),
                                     anchor="w")
        self.header_title.pack(anchor="w")
        self.header_subtitle = tk.Label(titles, text="", bg=COLORS["bg"],
                                        fg=COLORS["text_muted"], font=theme.small,
                                        anchor="w")
        self.header_subtitle.pack(anchor="w")

        right = tk.Frame(header, bg=COLORS["bg"])
        right.grid(row=0, column=1, sticky="e")
        self.vpn_pill = StatusPill(right, theme)
        self.vpn_pill.set("VPN: \u2014", COLORS["gray"])
        self.vpn_pill.pack(side="left", padx=(0, theme.px(8)))
        self.pill = StatusPill(right, theme)
        self.pill.pack(side="left", padx=(0, theme.px(10)))
        self.connect_button = ttk.Button(right, text="CONNECT", style="Accent.TButton",
                                         command=self.ui_connect)
        self.connect_button.pack(side="left")
        self.disconnect_button = ttk.Button(right, text="DISCONNECT", style="Ghost.TButton",
                                            command=self.ui_disconnect)
        self.disconnect_button.pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(right, text="REFRESH", style="TButton",
                   command=self.ui_refresh_all).pack(side="left", padx=(theme.px(8), 0))

        self.busy_frame = tk.Frame(main, bg=COLORS["bg"])
        self.busy_frame.grid(row=1, column=0, sticky="ew", padx=theme.px(22))
        tk.Frame(self.busy_frame, bg=COLORS["border_soft"], height=1).pack(
            fill="x", side="top", pady=(theme.px(6), theme.px(2)))
        self.progress = ttk.Progressbar(self.busy_frame, mode="indeterminate",
                                        style="TProgressbar", length=theme.px(240))
        self.progress_label = tk.Label(self.busy_frame, text="", bg=COLORS["bg"],
                                       fg=COLORS["accent"], font=theme.small, anchor="w")

        self.page_host = tk.Frame(main, bg=COLORS["bg"])
        self.page_host.grid(row=2, column=0, sticky="nsew")

        status = tk.Frame(main, bg=COLORS["sidebar"])
        status.grid(row=3, column=0, sticky="ew")
        self.status_label = tk.Label(status, text="Ready.", bg=COLORS["sidebar"],
                                     fg=COLORS["text_dim"], font=theme.small, anchor="w")
        self.status_label.pack(side="left", padx=theme.px(22), pady=theme.px(6))
        self.status_adb = tk.Label(status, text="", bg=COLORS["sidebar"],
                                   fg=COLORS["text_muted"], font=theme.small, anchor="e")
        self.status_adb.pack(side="right", padx=theme.px(22), pady=theme.px(6))
    def _add_nav_item(self, parent, key: str, label: str, icon: str) -> None:
        theme = self.theme
        row = tk.Frame(parent, bg=COLORS["sidebar"], cursor="hand2")
        row.pack(fill="x", padx=theme.px(10), pady=1)
        bar = tk.Frame(row, bg=COLORS["sidebar"], width=theme.px(3))
        bar.pack(side="left", fill="y")
        inner = tk.Frame(row, bg=COLORS["sidebar"])
        inner.pack(side="left", fill="x", expand=True, padx=(theme.px(9), 0),
                   pady=theme.px(5))
        icon_label = tk.Label(inner, text=icon, bg=COLORS["sidebar"],
                              fg=COLORS["text_muted"], font=theme.font(11))
        icon_label.pack(side="left", padx=(0, theme.px(9)))
        text_label = tk.Label(inner, text=label, bg=COLORS["sidebar"],
                              fg=COLORS["text_dim"], font=theme.font(10.5), anchor="w")
        text_label.pack(side="left", fill="x", expand=True)
        widgets = [row, inner, icon_label, text_label]

        def on_click(_event=None, k=key):
            self.show_page(k)

        def on_enter(_event=None):
            if self._current != key:
                for widget in widgets:
                    widget.configure(bg=COLORS["sidebar_active"])

        def on_leave(_event=None):
            if self._current != key:
                for widget in widgets:
                    widget.configure(bg=COLORS["sidebar"])

        for widget in widgets:
            widget.bind("<Button-1>", on_click)
            widget.bind("<Enter>", on_enter)
            widget.bind("<Leave>", on_leave)
        self._nav[key] = {"bar": bar, "icon": icon_label, "text": text_label,
                          "widgets": widgets}

    # ------------------------------------------------------------------- pages
    def _build_pages(self) -> None:
        for key, page_class in PAGE_CLASSES.items():
            page = page_class(self.page_host, self)
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
            page.lower()
            self._pages[key] = page

    def show_page(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self._current = key
        for other_key, other in self._pages.items():
            if other_key == key:
                other.lift()
            else:
                other.lower()
        for nav_key, parts in self._nav.items():
            active = nav_key == key
            background = COLORS["sidebar_active"] if active else COLORS["sidebar"]
            for widget in parts["widgets"]:
                widget.configure(bg=background)
            parts["bar"].configure(
                bg=COLORS["accent"] if active else COLORS["sidebar"])
            parts["icon"].configure(
                fg=COLORS["accent"] if active else COLORS["text_muted"])
            parts["text"].configure(
                fg=COLORS["white"] if active else COLORS["text_dim"])
        self.header_title.configure(text=page.title or key.title())
        snapshot = self.controller.snapshot
        self.header_subtitle.configure(
            text=(snapshot.summary_line() if snapshot
                  else "Not connected \u2014 use CONNECT or FIND MY FIRE TV CUBE"))
        try:
            page.on_show()
        except Exception as exc:  # pragma: no cover - a page must not kill the window
            self.set_status(f"Page error: {exc}")
        self.set_status(f"{page.title} loaded.")
    # -------------------------------------------------------------- controller
    def _on_controller_event(self, event: Event, payload: object = None) -> None:
        def handle() -> None:
            self._handle_event(event, payload)

        # The controller may emit from a worker thread; never call Tk from there.
        self.dispatcher.post(handle)

    def _handle_event(self, event: Event, payload: object = None) -> None:
        controller = self.controller
        state = controller.state
        self.pill.set(state.label, STATE_COLORS.get(state, COLORS["gray"]))
        connected = state == ConnectionState.CONNECTED
        self.connect_button.configure(state=("disabled" if connected else "normal"))
        self.disconnect_button.configure(state=("normal" if connected else "disabled"))
        self.status_adb.configure(
            text=f"adb: {controller.adb_path or 'not found'}"
                 + (f"   |   device: {controller.adb.serial}" if controller.adb.serial else ""))
        snapshot = controller.snapshot
        if snapshot is not None:
            self.sidebar_device.configure(text=snapshot.summary_line())
            self.header_subtitle.configure(text=snapshot.summary_line())
        else:
            self.sidebar_device.configure(text="No device connected")
        if event == Event.MESSAGE and isinstance(payload, str):
            self.set_status(payload)
        if event == Event.STATE and isinstance(payload, ConnectionState):
            self.set_status(payload.label)
        if event in (Event.INVENTORY, Event.STATE) and "stremio" in self._nav:
            if controller.inventory is not None:
                count = len(controller.sideloaded_packages())
                nav_text = f"Manage Sideloaded ({count})"
            else:
                nav_text = "Manage Sideloaded"
            self._nav["stremio"]["text"].configure(text=nav_text)
        for page in self._pages.values():
            try:
                page.on_event(event, payload)
            except Exception:  # pragma: no cover - a page must not break the loop
                continue

    # -------------------------------------------------------------- busy state
    def set_status(self, message: str) -> None:
        self.status_label.configure(text=message)

    def set_busy(self, busy: bool, text: str = "") -> None:
        self._busy = busy
        if busy:
            self.progress_label.configure(text=text)
            self.progress.pack(side="left")
            self.progress_label.pack(side="left", padx=(self.theme.px(10), 0))
            try:
                self.progress.start(14)
            except tk.TclError:
                pass
            if text:
                self.set_status(text)
        else:
            try:
                self.progress.stop()
            except tk.TclError:
                pass
            self.progress.pack_forget()
            self.progress_label.pack_forget()

    def _run(self, work, on_done=None, on_error=None, busy_text: str = "Working\u2026") -> None:
        if self._busy:
            self.set_status("Please wait for the current operation to finish.")
            return
        self.set_busy(True, busy_text)

        def done(value) -> None:
            self.set_busy(False)
            if on_done:
                on_done(value)

        def failed(exc) -> None:
            self.set_busy(False)
            show_error(self, self.theme, "Operation failed", str(exc))
            if on_error:
                on_error(exc)

        async_call(self, work, on_success=done, on_error=failed,
                   dispatcher=self.dispatcher)

    def _progress_reporter(self, prefix: str = ""):
        def report(message: str) -> None:
            text = f"{prefix}{message}" if prefix else message
            self.dispatcher.post(lambda: self.set_status(text))

        return report
    # ---------------------------------------------------------------- actions
    def ui_connect(self) -> None:
        controller = self.controller
        if controller.state == ConnectionState.CONNECTED:
            self.set_status("Already connected.")
            return
        host = str(self.settings.get("last_host", "") or "").strip()
        port = int(self.settings.get("last_port", 5555) or 5555)
        if host:
            self._connect_to(host, port)
        else:
            self.ui_find_device()

    def _connect_to(self, host: str, port: int, quiet: bool = False) -> None:
        progress = self._progress_reporter()

        def work():
            return self.controller.connect(host, port, progress=progress)

        def done(result):
            ok, message = result
            self.set_status(message)
            if ok:
                self.ui_refresh_all(silent=True)
            elif not quiet:
                show_error(self, self.theme, "Connection problem", message)

        self._run(work, done, busy_text=f"Connecting to {host}:{port}\u2026")

    def ui_disconnect(self) -> None:
        self._run(self.controller.disconnect, lambda _r: self.set_status("Disconnected."),
                  busy_text="Disconnecting\u2026")

    def ui_find_device(self) -> None:
        if not self.controller.adb.available:
            show_error(self, self.theme, "ADB not found",
                       "adb.exe could not be located. Open Settings and point the "
                       "application at your platform-tools folder.")
            return
        dialog = FindDeviceDialog(self)
        choice = dialog.show()
        if choice:
            host, port = choice
            self._connect_to(host, port)

    def ui_refresh_all(self, silent: bool = False) -> None:
        if not self.controller.adb.serial:
            if not silent:
                show_info(self, self.theme, "Not connected",
                          "Connect to the Fire TV Cube before refreshing.")
            return
        progress = self._progress_reporter()

        def work():
            return self.controller.refresh_all(progress=progress)

        def done(ok):
            self.set_status("Device and application data refreshed." if ok
                            else "Refresh did not complete; see the status bar.")

        self._run(work, done, busy_text="Refreshing device and applications\u2026")

    def ui_refresh_device(self, silent: bool = False) -> None:
        if not self.controller.adb.serial:
            if not silent:
                show_info(self, self.theme, "Not connected", "Connect first.")
            return
        progress = self._progress_reporter()
        self._run(lambda: self.controller.refresh_device(progress=progress),
                  lambda _s: self.set_status("Device information refreshed."),
                  busy_text="Reading device information\u2026")

    def ui_refresh_inventory(self, silent: bool = False) -> None:
        if not self.controller.adb.serial:
            if not silent:
                show_info(self, self.theme, "Not connected", "Connect first.")
            return
        progress = self._progress_reporter()

        def done(inventory):
            count = len(inventory.packages) if inventory else 0
            self.set_status(f"Application list refreshed: {count} packages.")

        self._run(lambda: self.controller.refresh_inventory(progress=progress), done,
                  busy_text="Reading the application list\u2026")
    def open_clean_fire_tv(self, preset_key: str = "") -> None:
        """Switch to Clean & Optimize and launch the automated cleaner."""
        self.show_page("cleanup")
        page = self._pages.get("cleanup")
        if page is not None and hasattr(page, "launch_clean_routine"):
            page.launch_clean_routine(preset_key or None)

    def open_optimizer(self, action: str = "") -> None:
        """Switch to TV Optimizer and optionally trigger a quick action."""
        self.show_page("optimizer")
        page = self._pages.get("optimizer")
        if page is None:
            return
        if action == "fix_buffering" and hasattr(page, "run_fix_buffering"):
            page.run_fix_buffering()
        elif action == "network" and hasattr(page, "run_speed_and_ping"):
            page.run_speed_and_ping()
        elif action == "vpn" and hasattr(page, "check_vpn"):
            page.check_vpn()

    def update_vpn_pill(self, vpn_status) -> None:
        """Update the top header VPN status pill safely on the UI thread."""
        if vpn_status is None:
            self.vpn_pill.set("VPN: \u2014", COLORS["gray"])
            return
        if vpn_status.active:
            self.vpn_pill.set("VPN ON", COLORS["green"])
        elif self.controller._vpn_was_active:
            self.vpn_pill.set("VPN DROPPED!", COLORS["red"])
        else:
            self.vpn_pill.set("VPN OFF", COLORS["text_muted"])

    # ------------------------------------------------------- package operations
    def run_package_action(self, package: str, action: str, force: bool = False,
                           skip_confirm: bool = False, on_done=None) -> None:
        pkg = self.controller.package(package)
        assessment = self.controller.assessment(package)
        label = pkg.label if pkg else package
        if action != risk.ACTION_OPEN and not skip_confirm:
            lines = [
                f"Application:  {label}",
                f"Package:      {package}",
                f"Risk level:   {assessment.level} \u2014 {assessment.headline}",
                "",
                "WHAT WILL HAPPEN",
            ]
            lines.extend(f"\u2022  {line}" for line in assessment.consequences
                         or ["The package state changes on the device."])
            lines.append("")
            lines.append("RECOVERY")
            lines.extend(f"\u2022  {line}" for line in assessment.recovery
                         or ["No recovery information is available."])
            confirmed = ask_confirm(
                self, self.theme, "Confirm this change",
                f"{label} will be changed on the Fire TV Cube "
                f"({ACTION_LABELS.get(action, action)}).",
                lines, confirm_text="Apply change", danger=(action != risk.ACTION_OPEN),
                extra_check="I have read the consequences and want to continue")
            if not confirmed:
                self.set_status("Cancelled \u2014 nothing was changed.")
                return
        self._run(lambda: self.controller.run_action(package, action, force=force),
                  lambda result: self._after_action(result, on_done=on_done),
                  busy_text=f"{ACTION_LABELS.get(action, action)}: {label}")

    def _after_action(self, result, on_done=None) -> None:
        detail = (
            f"Package: {result.package}\n"
            f"Action:  {ACTION_LABELS.get(result.action, result.action)}\n"
            f"Command: {result.command}\n"
            f"Outcome: {result.headline()}\n\n"
            f"{result.verification_detail}\n\n{result.output}")
        title = "Change verified" if result.verified else "Change not verified"
        show_info(self, self.theme, title, result.verification_detail, detail=detail,
                  height=360)
        self.set_status(f"{result.label}: {result.headline()}")
        if result.action != risk.ACTION_OPEN:
            self.ui_refresh_inventory(silent=True)
        if on_done is not None:
            on_done(result)

    def run_plan(self, plan, on_done=None) -> None:
        if not plan:
            return
        def progress(index: int, total: int, text: str) -> None:
            self._progress_reporter()(f"[{index}/{total}] {text}")

        def done(results):
            verified = sum(1 for r in results if r.verified)
            self.set_status(f"{verified} of {len(results)} change(s) verified.")
            if on_done:
                on_done(results)

        self._run(lambda: self.controller.run_plan(plan, progress=progress), done,
                  busy_text="Applying reviewed changes\u2026")

    # ------------------------------------------------------------- lifecycle
    def _startup(self) -> None:
        controller = self.controller
        self.status_adb.configure(text=f"adb: {controller.adb_path or 'not found'}")
        if not controller.adb.available:
            self.set_status("adb.exe was not found \u2014 open Settings to locate it.")
            return
        self.set_status(f"Ready. {controller.adb_version()}")
        if self.settings.get("auto_connect", True):
            host = str(self.settings.get("last_host", "") or "").strip()
            if host:
                port = int(self.settings.get("last_port", 5555) or 5555)
                self._connect_to(host, port, quiet=True)

    def _monitor_tick(self) -> None:
        try:
            self._monitor_tick_count += 1
            if (self.settings.get("monitor_enabled", True) and not self._busy
                    and self.controller.adb.serial):
                tick_num = self._monitor_tick_count

                def work() -> None:
                    try:
                        state = self.controller.check_connection()
                        if state != ConnectionState.CONNECTED:
                            return
                        if self.settings.get("vpn_watch_enabled", False) and tick_num % 4 == 0:
                            was_active = self.controller._vpn_was_active
                            vpn = self.controller.detect_vpn_status()
                            if vpn.active:
                                self.controller._vpn_was_active = True
                            self.dispatcher.post(lambda v=vpn: self.update_vpn_pill(v))
                            if was_active and not vpn.active:
                                self.dispatcher.post(
                                    lambda: self.set_status(
                                        "WARNING: VPN disconnected on Fire TV Cube!"
                                    )
                                )
                        if self.settings.get("automation_enabled", False) and tick_num % 8 == 0:
                            self._maybe_run_scheduled_maintenance()
                    except Exception:  # pragma: no cover - never kill the monitor
                        pass

                threading.Thread(target=work, daemon=True).start()
        finally:
            try:
                self._monitor_job = self.after(8000, self._monitor_tick)
            except tk.TclError:  # pragma: no cover
                self._monitor_job = None

    def _maybe_run_scheduled_maintenance(self) -> None:
        import datetime as _dt

        interval_h = int(self.settings.get("automation_interval_hours", 12) or 12)
        last_raw = str(self.settings.get("automation_last_run", "") or "").strip()
        due = True
        if last_raw:
            try:
                last_dt = _dt.datetime.strptime(last_raw, "%Y-%m-%d %H:%M")
                if (_dt.datetime.now() - last_dt).total_seconds() < interval_h * 3600:
                    due = False
            except ValueError:
                due = True
        if not due or self._busy:
            return
        trim = bool(self.settings.get("automation_trim_caches", True))
        stop = bool(self.settings.get("automation_stop_apps", True))
        if not trim and not stop:
            return
        res = self.controller.run_fix_my_buffering(
            trim_caches=trim, stop_background=stop, speed_boost=False
        )
        now_str = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        self.settings.set("automation_last_run", now_str)
        self.dispatcher.post(
            lambda msg=f"Scheduled maintenance finished: {res.summary}": self.set_status(msg)
        )

    def _on_close(self) -> None:
        if self._monitor_job is not None:
            try:
                self.after_cancel(self._monitor_job)
            except tk.TclError:  # pragma: no cover
                pass
            self._monitor_job = None
        try:
            self.dispatcher.stop()
        except Exception:  # pragma: no cover
            pass
        try:
            self.settings.set("window_geometry", self.geometry(), save=True)
        except tk.TclError:  # pragma: no cover
            pass
        try:
            self.history.close()
        except Exception:  # pragma: no cover
            pass
        self.destroy()


class FindDeviceDialog(Dialog):
    """Discovery window with a progress line, host list and manual entry."""

    def __init__(self, parent):
        app = parent
        super().__init__(parent, app.theme, "Find my Fire TV Cube", width=820,
                         height=580, resizable=True)
        self.app = app
        theme = self.theme

        tk.Label(self.body,
                 text="Scanning this computer's network for a Fire TV Cube that accepts "
                      "ADB connections. Only the ADB port is probed; nothing is changed.",
                 bg=COLORS["bg"], fg=COLORS["text_dim"], font=theme.base,
                 justify="left", anchor="w", wraplength=theme.px(740)).pack(
            anchor="w", fill="x")
        tk.Label(self.body, text=f"This computer: {app.controller.local_network_summary()}",
                 bg=COLORS["bg"], fg=COLORS["text_muted"], font=theme.small,
                 anchor="w").pack(anchor="w", pady=(theme.px(4), theme.px(10)))

        self.progress = ttk.Progressbar(self.body, mode="determinate",
                                        style="TProgressbar", maximum=100)
        self.progress.pack(fill="x")
        self.progress_label = tk.Label(self.body, text="Starting scan\u2026",
                                       bg=COLORS["bg"], fg=COLORS["accent"],
                                       font=theme.small, anchor="w")
        self.progress_label.pack(anchor="w", pady=(theme.px(4), theme.px(8)))

        self.table = DataTable(
            self.body,
            [("target", "Device address", 170, "w"),
             ("detail", "What was detected", 590, "w")],
            theme, height=9, on_double_click=lambda _iid: self.choose())
        self.table.pack(fill="both", expand=True)

        self.hint = tk.Label(self.body, text="", bg=COLORS["bg"],
                             fg=COLORS["text_muted"], font=theme.small,
                             justify="left", anchor="w", wraplength=theme.px(740))
        self.hint.pack(anchor="w", fill="x", pady=(theme.px(8), 0))

        ttk.Button(self.footer, text="CONNECT TO SELECTED", style="Accent.TButton",
                   command=self.choose).pack(side="right")
        ttk.Button(self.footer, text="ENTER ADDRESS MANUALLY", style="TButton",
                   command=self.manual).pack(side="right", padx=(0, theme.px(8)))
        ttk.Button(self.footer, text="RESCAN", style="Ghost.TButton",
                   command=self.start_scan).pack(side="right", padx=(0, theme.px(8)))
        ttk.Button(self.footer, text="Close", style="Ghost.TButton",
                   command=self.destroy).pack(side="right", padx=(0, theme.px(8)))

        self.start_scan()

    def start_scan(self) -> None:
        self.table.clear()
        self.progress.configure(value=0)
        self.progress_label.configure(text="Checking the ARP cache and local subnet\u2026")
        self.hint.configure(
            text="If nothing appears, make sure the Fire TV Cube is awake and that "
                 "Settings \u2192 My Fire TV \u2192 Developer Options \u2192 ADB Debugging is ON, "
                 "then use ENTER ADDRESS MANUALLY.")

        def progress(done: int, total: int, message: str) -> None:
            percent = int((done / total) * 100) if total else 0
            text = f"{message} {done}/{total} addresses checked"

            def update() -> None:
                try:
                    if self.winfo_exists():
                        self.progress.configure(value=percent)
                        self.progress_label.configure(text=text)
                except tk.TclError:  # pragma: no cover
                    pass

            try:
                self.app.dispatcher.post(update)
            except Exception:  # pragma: no cover
                pass

        async_call(self, lambda: self.app.controller.discover(progress=progress),
                   on_success=self.show_options, on_error=self.on_scan_error,
                   dispatcher=self.app.dispatcher)

    def on_scan_error(self, exc) -> None:
        try:
            self.progress_label.configure(text=f"Scan failed: {exc}")
        except tk.TclError:  # pragma: no cover
            pass

    def show_options(self, options) -> None:
        try:
            self.progress.configure(value=100)
            if not options:
                self.progress_label.configure(
                    text="No ADB-enabled device was found on this network.")
                self.hint.configure(
                    text="Enable ADB Debugging on the Fire TV Cube (Settings \u2192 My Fire TV "
                         "\u2192 Developer Options) and make sure both devices are on the same "
                         "network, then press RESCAN or enter the address manually.")
                return
            self.progress_label.configure(
                text=f"{len(options)} address(es) responded. The most likely device is "
                     "listed first.")
            rows = []
            for index, option in enumerate(options):
                prefix = "\u2605  " if (index == 0 and option.note.count("open")) else ""
                rows.append({
                    "iid": option.target,
                    "target": option.target,
                    "detail": prefix + option.note,
                    "tag": "normal",
                })
            self.table.set_rows(rows)
            children = self.table.tree.get_children()
            if children:
                self.table.tree.selection_set(children[0])
        except tk.TclError:  # pragma: no cover
            pass

    def choose(self) -> None:
        iid = self.table.selected_id()
        if not iid:
            self.hint.configure(text="Select a device in the list first, or press "
                                     "ENTER ADDRESS MANUALLY.")
            return
        host, _, port = iid.partition(":")
        try:
            port_number = int(port) if port else 5555
        except ValueError:
            port_number = 5555
        self.result = (host, port_number)
        self.destroy()

    def manual(self) -> None:
        address = ask_string(
            self, self.theme, "Enter the Fire TV Cube address",
            "Type the IP address shown on the TV under Settings \u2192 Network. The standard "
            "ADB port 5555 is used automatically.",
            initial=str(self.app.settings.get("last_host", "") or ""))
        if not address:
            return
        host, _, port = address.partition(":")
        try:
            port_number = int(port) if port else 5555
        except ValueError:
            port_number = 5555
        self.result = (host.strip(), port_number)
        self.destroy()

# --END--