"""Device tools: APK installation, launching apps, diagnostics and a guarded console."""

from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from ... import cleaner
from ...apkmeta import inspect_apk
from ...controller import Event
from ...formatting import human_bytes
from ..theme import COLORS
from ..widgets import (Card, ScrollFrame, SectionHeading, ask_confirm, async_call,
                       show_error, show_info)
from . import BasePage

RISKY_TOKENS = ("uninstall", "disable", "enable", "pm clear", "reboot", "install",
                "rm ", "rmdir", "format", "setprop", "force-stop", "kill", "delete",
                "settings put", "su ", "dd ", "chmod", "chown", "mv ")


class ToolsPage(BasePage):
    title = "Device Tools"

    def build(self) -> None:
        theme = self.theme
        pad = self.page_padding()
        self.scroll = ScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        body = self.scroll.body

        header = tk.Frame(body, bg=COLORS["bg"])
        header.pack(fill="x", padx=pad, pady=(pad, theme.px(10)))
        SectionHeading(header, theme, "Device tools",
                       "Install an APK you already trust, open applications, run "
                       "read-only diagnostics or send an explicit ADB command.").pack(
            anchor="w")

        clone_card = Card(
            body, theme, "Clone Fire TV to Multiple Devices",
            "Copy apps, controls, tweaks, safe bloatware state & Kodi skin in one click",
            accent_color=COLORS["green"],
        )
        clone_card.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        clone_row = tk.Frame(clone_card.body, bg=COLORS["surface"])
        clone_row.pack(fill="x")
        tk.Label(
            clone_row,
            text="Program multiple Fire TV Sticks and Fire TV Cubes to match one source device.",
            bg=COLORS["surface"], fg=COLORS["text_dim"], font=theme.base, anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self.clone_button = ttk.Button(
            clone_row, text="CLONE FIRE TV TO OTHER DEVICES", style="Success.TButton",
            command=self._open_clone_dialog,
        )
        self.clone_button.pack(side="right", padx=(theme.px(10), 0))

        install = Card(body, theme, "Install an application (APK or XAPK bundle)")
        install.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        row = tk.Frame(install.body, bg=COLORS["surface"])
        row.pack(fill="x")
        self.apk_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.apk_var, font=theme.base).pack(
            side="left", fill="x", expand=True)
        ttk.Button(row, text="BROWSE", style="TButton",
                   command=self.browse_apk).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(row, text="INSPECT FILE", style="TButton",
                   command=self.inspect_file).pack(side="left", padx=(theme.px(8), 0))
        self.install_button = ttk.Button(row, text="INSTALL", style="Accent.TButton",
                                         command=self.install_selected, state="disabled")
        self.install_button.pack(side="left", padx=(theme.px(8), 0))

        self.apk_info = tk.Text(install.body, bg=COLORS["surface_alt"],
                                fg=COLORS["text_dim"], font=theme.base, height=8,
                                relief="flat", wrap="word", padx=theme.px(10),
                                pady=theme.px(8))
        self.apk_info.pack(fill="x", pady=(theme.px(10), 0))
        self.apk_info.insert("1.0", "Choose an APK, XAPK, APKM, or APKS bundle to read "
                                    "its package name, split APKs, minimum Android "
                                    "version, CPU architectures and signature files.")
        self.apk_info.configure(state="disabled")
        self._apk_path = None
        self._apk_info = None

        remote = Card(
            body, theme, "Virtual Remote & TV Controls",
            "Send remote keys, type text on the TV, capture screenshots or reboot"
        )
        remote.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        remote_wrap = tk.Frame(remote.body, bg=COLORS["surface"])
        remote_wrap.pack(fill="x")

        dpad = tk.Frame(remote_wrap, bg=COLORS["surface"])
        dpad.pack(side="left", padx=(0, theme.px(18)))
        for r in range(3):
            dpad.grid_rowconfigure(r, weight=1)
        for c in range(3):
            dpad.grid_columnconfigure(c, weight=1)
        ttk.Button(dpad, text="\u25b2", width=4,
                   command=lambda: self.send_remote_key("UP")).grid(row=0, column=1, padx=2, pady=2)
        ttk.Button(dpad, text="\u25c0", width=4,
                   command=lambda: self.send_remote_key("LEFT")).grid(row=1, column=0, padx=2, pady=2)
        ttk.Button(dpad, text="OK", style="Accent.TButton", width=4,
                   command=lambda: self.send_remote_key("SELECT")).grid(row=1, column=1, padx=2, pady=2)
        ttk.Button(dpad, text="\u25b6", width=4,
                   command=lambda: self.send_remote_key("RIGHT")).grid(row=1, column=2, padx=2, pady=2)
        ttk.Button(dpad, text="\u25bc", width=4,
                   command=lambda: self.send_remote_key("DOWN")).grid(row=2, column=1, padx=2, pady=2)

        right_controls = tk.Frame(remote_wrap, bg=COLORS["surface"])
        right_controls.pack(side="left", fill="both", expand=True)

        nav_row = tk.Frame(right_controls, bg=COLORS["surface"])
        nav_row.pack(fill="x")
        for label, key in (
            ("BACK", "BACK"), ("HOME", "HOME"), ("MENU", "MENU"),
            ("PLAY / PAUSE", "PLAY_PAUSE"), ("REW", "REWIND"), ("FF", "FAST_FORWARD"),
        ):
            ttk.Button(nav_row, text=label, style="TButton",
                       command=lambda k=key: self.send_remote_key(k)).pack(
                side="left", padx=(0, theme.px(6)))

        media_row = tk.Frame(right_controls, bg=COLORS["surface"])
        media_row.pack(fill="x", pady=(theme.px(6), 0))
        for label, key in (
            ("VOL -", "VOL_DOWN"), ("VOL +", "VOL_UP"), ("MUTE", "MUTE"),
            ("WAKE", "WAKE"), ("SLEEP", "SLEEP"),
        ):
            ttk.Button(media_row, text=label, style="Ghost.TButton",
                       command=lambda k=key: self.send_remote_key(k)).pack(
                side="left", padx=(0, theme.px(6)))

        action_row = tk.Frame(right_controls, bg=COLORS["surface"])
        action_row.pack(fill="x", pady=(theme.px(6), 0))
        self.screenshot_button = ttk.Button(
            action_row, text="TAKE TV SCREENSHOT", style="TButton",
            command=self.take_screenshot)
        self.screenshot_button.pack(side="left", padx=(0, theme.px(8)))
        self.reboot_button = ttk.Button(
            action_row, text="REBOOT FIRE TV", style="Danger.TButton",
            command=self.reboot_device)
        self.reboot_button.pack(side="left")

        text_row = tk.Frame(right_controls, bg=COLORS["surface"])
        text_row.pack(fill="x", pady=(theme.px(8), 0))
        tk.Label(text_row, text="Send text to TV", bg=COLORS["surface"],
                 fg=COLORS["text_dim"], font=theme.small).pack(
            side="left", padx=(0, theme.px(8)))
        self.remote_text_var = tk.StringVar()
        remote_entry = ttk.Entry(text_row, textvariable=self.remote_text_var,
                                 font=theme.base)
        remote_entry.pack(side="left", fill="x", expand=True)
        remote_entry.bind("<Return>", lambda _e: self.send_remote_text())
        ttk.Button(text_row, text="SEND TEXT", style="Accent.TButton",
                   command=self.send_remote_text).pack(side="left", padx=(theme.px(8), 0))

        self.remote_status = tk.Label(
            remote.body,
            text="Remote keys and screenshots run over ADB without touching any settings.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small, anchor="w")
        self.remote_status.pack(fill="x", pady=(theme.px(8), 0))

        self.tools_dock_frame = tk.Frame(remote.body, bg=COLORS["surface"])
        self.tools_dock_frame.pack(fill="x", pady=(theme.px(8), 0))
        self._render_tools_dock()

        launch = Card(body, theme, "Open an application on the TV")
        launch.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        launch_row = tk.Frame(launch.body, bg=COLORS["surface"])
        launch_row.pack(fill="x")
        self.package_var = tk.StringVar()
        self.package_box = ttk.Combobox(launch_row, textvariable=self.package_var,
                                        values=[], font=theme.base, width=48)
        self.package_box.pack(side="left")
        ttk.Button(launch_row, text="LAUNCH", style="Accent.TButton",
                   command=self.launch_package).pack(side="left", padx=(theme.px(8), 0))
        ttk.Button(launch_row, text="REFRESH LIST", style="Ghost.TButton",
                   command=self.refresh_package_choices).pack(side="left",
                                                              padx=(theme.px(8), 0))

        diag = Card(body, theme, "Diagnostics")
        diag.pack(fill="x", padx=pad, pady=(0, theme.px(12)))
        diag_row = tk.Frame(diag.body, bg=COLORS["surface"])
        diag_row.pack(fill="x")
        ttk.Button(diag_row, text="RUN DIAGNOSTICS", style="TButton",
                   command=self.run_diagnostics).pack(side="left")
        self.diag_status = tk.Label(
            diag_row, text="Read-only checks: storage, memory, power, Wi-Fi, processes.",
            bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small)
        self.diag_status.pack(side="left", padx=(theme.px(12), 0))
        self.diag_text = tk.Text(diag.body, bg=COLORS["surface_alt"],
                                 fg=COLORS["text_dim"], font=theme.mono, height=12,
                                 relief="flat", wrap="word", padx=theme.px(10),
                                 pady=theme.px(8))
        self.diag_text.pack(fill="x", pady=(theme.px(10), 0))

        console = Card(body, theme, "ADB console (advanced)")
        console.pack(fill="x", padx=pad, pady=(0, theme.px(20)))
        tk.Label(console.body,
                 text="Everything the application does is available from the screens "
                      "above. Use this only to send a specific shell command; commands "
                      "that change the device ask for confirmation first.",
                 bg=COLORS["surface"], fg=COLORS["text_muted"], font=theme.small,
                 justify="left", anchor="w", wraplength=theme.px(980)).pack(anchor="w")
        console_row = tk.Frame(console.body, bg=COLORS["surface"])
        console_row.pack(fill="x", pady=(theme.px(8), 0))
        self.command_var = tk.StringVar()
        command_entry = ttk.Entry(console_row, textvariable=self.command_var,
                                  font=theme.mono)
        command_entry.pack(side="left", fill="x", expand=True)
        command_entry.bind("<Return>", lambda _e: self.run_command())
        ttk.Button(console_row, text="RUN", style="TButton",
                   command=self.run_command).pack(side="left", padx=(theme.px(8), 0))

        chips_row = tk.Frame(console.body, bg=COLORS["surface"])
        chips_row.pack(fill="x", pady=(theme.px(6), 0))
        quick_cmds = (
            ("Top RAM", "cat /proc/meminfo | head -n 6"),
            ("Running Apps", "ps -A | grep -E 'u0_' | head -n 25"),
            ("VPN Status", "ip -o addr show | grep -E 'tun|wg|ppp|ipsec' || echo no-vpn-tunnel"),
            ("DNS Servers", "getprop net.dns1; getprop net.dns2"),
            ("Wi-Fi Signal", "dumpsys wifi | grep -E 'SSID|RSSI|Link speed' | head -n 5"),
            ("Foreground App", "dumpsys window windows | grep -E 'mCurrentFocus|mFocusedApp'"),
            ("Storage df", "df -h /data"),
            ("Trim Caches", "pm trim-caches 9999999999"),
        )
        for label, cmd_text in quick_cmds:
            ttk.Button(
                chips_row, text=label, style="Chip.TButton",
                command=lambda c=cmd_text: self._run_chip(c),
            ).pack(side="left", padx=(0, theme.px(5)), pady=theme.px(2))
        self.console_text = tk.Text(console.body, bg=COLORS["surface_alt"],
                                    fg=COLORS["text_dim"], font=theme.mono, height=10,
                                    relief="flat", wrap="word", padx=theme.px(10),
                                    pady=theme.px(8))
        self.console_text.pack(fill="x", pady=(theme.px(8), 0))

    # ---------------------------------------------------------------- lifecycle
    def on_show(self) -> None:
        self.refresh_package_choices()
        self._render_tools_dock()

    def on_event(self, event, payload=None) -> None:
        if event in (Event.INVENTORY, Event.DEVICE):
            self.refresh_package_choices()
            self._render_tools_dock()

    def _render_tools_dock(self) -> None:
        for child in self.tools_dock_frame.winfo_children():
            child.destroy()
        tk.Label(self.tools_dock_frame, text="QUICK LAUNCH:", bg=COLORS["surface"],
                 fg=COLORS["text_muted"], font=self.theme.font(8.5, "bold")).pack(
            side="left", padx=(0, self.theme.px(8)))
        for pkg_name, label in self.controller.favorite_packages()[:6]:
            ttk.Button(
                self.tools_dock_frame, text=label, style="Chip.TButton",
                command=lambda p=pkg_name: self.app.run_package_action(p, "open"),
            ).pack(side="left", padx=(0, self.theme.px(5)))

    def _run_chip(self, cmd_text: str) -> None:
        self.command_var.set(cmd_text)
        self.run_command()
    # ------------------------------------------------------------ clone dialog
    def _open_clone_dialog(self) -> None:
        from .clone_dialog import CloneFireTvDialog

        CloneFireTvDialog(self, self.app)

    # --------------------------------------------------------------- APK tools
    def browse_apk(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose an APK or XAPK bundle",
            filetypes=[
                ("Android packages & bundles", "*.apk *.xapk *.apkm *.apks"),
                ("APK files", "*.apk"),
                ("Split bundles", "*.xapk *.apkm *.apks"),
                ("All files", "*.*"),
            ])
        if path:
            self.apk_var.set(path)
            self.inspect_file()

    def inspect_file(self) -> None:
        raw = self.apk_var.get().strip().strip('"')
        if not raw:
            show_info(self, self.theme, "No file selected",
                      "Choose an APK file first.")
            return
        path = Path(raw)
        if not path.is_file():
            show_error(self, self.theme, "File not found",
                       f"{path} does not exist.")
            return
        self.set_apk_info("Reading the APK\u2026")
        async_call(self, lambda: inspect_apk(path),
                   on_success=self.show_apk_info, on_error=self.on_apk_error,
                   dispatcher=self.app.dispatcher)

    def set_apk_info(self, text: str) -> None:
        self.apk_info.configure(state="normal")
        self.apk_info.delete("1.0", "end")
        self.apk_info.insert("1.0", text)
        self.apk_info.configure(state="disabled")

    def show_apk_info(self, info) -> None:
        self._apk_path = info.path
        self._apk_info = info
        snapshot = self.snapshot
        api = snapshot.api_level if snapshot else 0
        abis = []
        if snapshot and snapshot.cpu_abilist:
            abis = [a.strip() for a in snapshot.cpu_abilist.split(",") if a.strip()]
        elif snapshot and snapshot.cpu_abi:
            abis = [snapshot.cpu_abi]

        lines = [
            f"File:            {info.path}",
            f"Size:            {human_bytes(info.size_bytes)}",
            f"SHA-256:         {info.sha256 or 'unavailable'}",
            f"Package:         {info.package or 'could not be read'}",
            f"Version:         {info.version_name or 'not reported'}"
            + (f"  (code {info.version_code})" if info.version_code else ""),
            f"Min / target SDK:{info.min_sdk or '?'} / {info.target_sdk or '?'}",
            f"CPU architectures: {', '.join(info.abis) or 'none (no native libraries)'}",
            f"Signature files:  {', '.join(info.signature_files) or 'none found'}",
        ]
        if getattr(info, "is_bundle", False):
            lines.insert(
                4,
                f"Bundle type:     {info.bundle_type.upper()} "
                f"({len(info.split_apks)} split APK(s)"
                + (f", {len(info.obb_files)} OBB file(s)" if info.obb_files else "")
                + ")",
            )
        if info.error:
            lines.append(f"Problem:         {info.error}")

        issues = info.compatibility_issues(api, abis) if snapshot else [
            "Connect to the Fire TV Cube to check compatibility with this device."]
        lines.append("")
        if issues:
            lines.append("Compatibility notes for this Fire TV Cube:")
            lines.extend("\u2022  " + issue for issue in issues)
        else:
            lines.append("Compatibility: the manifest and CPU architecture match this "
                         "device.")
        self.set_apk_info("\n".join(lines))
        self.install_button.configure(
            state="normal" if info.parsed and self.connected() else "disabled")

    def on_apk_error(self, exc) -> None:
        self.set_apk_info(f"Could not inspect the file: {exc}")

    def install_selected(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected",
                      "Connect to the Fire TV Cube first.")
            return
        if not self._apk_path:
            show_info(self, self.theme, "Inspect first",
                      "Press INSPECT FILE so the APK can be checked before installing.")
            return
        info = self._apk_info if (self._apk_info and self._apk_info.path == self._apk_path) \
            else inspect_apk(self._apk_path)
        snapshot = self.snapshot
        api = snapshot.api_level if snapshot else 0
        abis = []
        if snapshot and snapshot.cpu_abilist:
            abis = [a.strip() for a in snapshot.cpu_abilist.split(",") if a.strip()]
        elif snapshot and snapshot.cpu_abi:
            abis = [snapshot.cpu_abi]
        issues = info.compatibility_issues(api, abis)
        lines = [
            f"Package:    {info.package or 'unknown'}",
            f"Version:    {info.version_name or 'not reported'}",
            f"File size:  {human_bytes(info.size_bytes)}",
            f"SHA-256:    {info.sha256}",
            "",
            "Android checks the package signature itself. This application never "
            "disables signature verification and never installs anything without your "
            "approval.",
        ]
        if issues:
            lines.append("")
            lines.append("Warnings:")
            lines.extend("\u2022  " + issue for issue in issues)
        confirmed = ask_confirm(
            self, self.theme, "Install this APK?",
            f"{info.package or 'This package'} will be installed on the Fire TV Cube.",
            lines, confirm_text="Install now", danger=False,
            extra_check="I trust this APK and want to install it")
        if not confirmed:
            return
        path = self._apk_path
        self.set_apk_info("Installing\u2026 the television may show a progress window.")
        async_call(self, lambda: self.controller.install_apk(path, reinstall=True),
                   on_success=self.after_install, on_error=self.on_apk_error,
                   dispatcher=self.app.dispatcher)

    def after_install(self, result) -> None:
        detail = (
            f"Command: {result.command}\nOutput:  {result.output}\n\n"
            f"{result.detail}")
        title = "Installed" if result.verified else "Install not verified"
        self.set_apk_info(f"{title}\n\n{result.detail}\n\n{result.output}")
        show_info(self, self.theme, title, result.detail, detail=detail)
        self.app.ui_refresh_inventory(silent=True)
    # ------------------------------------------------------------ launch tools
    def refresh_package_choices(self) -> None:
        names = [pkg.name for pkg in self.packages()
                 if pkg.enabled and not pkg.uninstalled_for_user]
        self.package_box.configure(values=names)

    def launch_package(self) -> None:
        package = self.package_var.get().strip()
        if not package:
            show_info(self, self.theme, "Choose an application",
                      "Pick a package from the list, or type its package name.")
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        self.app.run_package_action(package, "open")

    # ------------------------------------------------------------ diagnostics
    def run_diagnostics(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        self.diag_status.configure(text="Running read-only checks\u2026")
        self.diag_text.delete("1.0", "end")

        def progress(message: str) -> None:
            self.app.dispatcher.post(lambda: self.diag_status.configure(text=message))

        async_call(self, lambda: self.controller.diagnostics(progress=progress),
                   on_success=self.show_diagnostics, on_error=self.on_diag_error,
                   dispatcher=self.app.dispatcher)

    def show_diagnostics(self, results) -> None:
        self.diag_text.delete("1.0", "end")
        for label, command, text in results:
            self.diag_text.insert("end", f"=== {label}  (adb {command}) ===\n")
            self.diag_text.insert("end", text.strip() + "\n\n")
        self.diag_status.configure(text="Diagnostics complete (read-only).")

    def on_diag_error(self, exc) -> None:
        self.diag_status.configure(text="Diagnostics failed.")
        self.diag_text.insert("end", f"Error: {exc}\n")

    # ---------------------------------------------------------------- console
    def run_command(self) -> None:
        command = self.command_var.get().strip()
        if not command:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect first.")
            return
        lowered = command.lower()
        if any(token in lowered for token in RISKY_TOKENS) and self.controller.settings.get(
                "confirm_console", True):
            confirmed = ask_confirm(
                self, self.theme, "This command changes the device",
                "The command you typed looks like it can modify the Fire TV Cube.",
                [
                    f"Command:  adb shell {command}",
                    "",
                    "Commands sent here are not verified or reversed by the safety "
                    "classifier used elsewhere in the application. Continue only if you "
                    "are certain about the effect.",
                ],
                confirm_text="Send command", danger=True)
            if not confirmed:
                return
        self.console_text.insert("end", f"$ adb shell {command}\n")
        async_call(self, lambda: self.controller.shell(command),
                   on_success=self.show_command_output, on_error=self.on_command_error,
                   dispatcher=self.app.dispatcher)

    def show_command_output(self, result) -> None:
        output = result.combined.strip() or f"(no output, exit code {result.returncode})"
        self.console_text.insert("end", output + "\n\n")
        self.console_text.see("end")

    def on_command_error(self, exc) -> None:
        self.console_text.insert("end", f"Error: {exc}\n\n")
        self.console_text.see("end")

    # --------------------------------------------------------- virtual remote
    def send_remote_key(self, key_name: str) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        keycode = cleaner.REMOTE_KEYS.get(key_name, key_name)
        self.remote_status.configure(text=f"Sending {keycode}\u2026")
        async_call(
            self, lambda: self.controller.send_key(keycode),
            on_success=lambda res: self.remote_status.configure(
                text=f"Sent {keycode}." if res.ok else f"Failed ({keycode}): {res.summary(120)}"
            ),
            on_error=lambda exc: self.remote_status.configure(text=f"Error: {exc}"),
            dispatcher=self.app.dispatcher,
        )

    def send_remote_text(self) -> None:
        text = self.remote_text_var.get()
        if not text:
            return
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.remote_status.configure(text="Sending text to Fire TV\u2026")

        def done(res) -> None:
            if res.ok:
                self.remote_text_var.set("")
                self.remote_status.configure(text="Text sent to the Fire TV input field.")
            else:
                self.remote_status.configure(text=f"Send text failed: {res.summary(120)}")

        async_call(
            self, lambda: self.controller.send_text(text),
            on_success=done,
            on_error=lambda exc: self.remote_status.configure(text=f"Error: {exc}"),
            dispatcher=self.app.dispatcher,
        )

    def take_screenshot(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        self.remote_status.configure(text="Capturing TV screenshot\u2026")

        def done(payload) -> None:
            path, detail = payload
            self.remote_status.configure(text=detail)
            if path is not None:
                try:
                    if os.name == "nt":
                        os.startfile(str(path.parent))  # noqa: S606 - own screenshots folder
                except OSError:
                    pass
                show_info(self, self.theme, "Screenshot saved",
                          "Captured current Fire TV screen.", detail=str(path))
            else:
                show_error(self, self.theme, "Screenshot failed", detail)

        async_call(
            self, self.controller.take_screenshot,
            on_success=done,
            on_error=lambda exc: show_error(self, self.theme, "Screenshot failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )

    def reboot_device(self) -> None:
        if not self.connected():
            show_info(self, self.theme, "Not connected", "Connect to the Fire TV Cube first.")
            return
        if not ask_confirm(
            self, self.theme, "Reboot Fire TV Cube",
            "The Fire TV Cube will restart immediately. Active playback and ADB "
            "connection will drop until it finishes booting.",
            ["Wait ~30-60 seconds, then press CONNECT."],
            confirm_text="Reboot now", danger=True,
            extra_check="I am ready to reboot the Fire TV Cube",
        ):
            return
        self.remote_status.configure(text="Rebooting Fire TV Cube\u2026")
        async_call(
            self, self.controller.reboot_device,
            on_success=lambda res: self.remote_status.configure(
                text="Reboot command sent." if res.ok else res.summary(140)
            ),
            on_error=lambda exc: show_error(self, self.theme, "Reboot failed", str(exc)),
            dispatcher=self.app.dispatcher,
        )
