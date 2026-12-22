"""Application controller: connection lifecycle, data refresh, operations.

All methods that talk to the device are blocking and designed to be called from a
worker thread; results are announced through listeners that the interface
marshals back onto the Tk main loop.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import cleaner, discovery, history as history_mod, optimizer, paths, risk
from .adbutil import AdbClient, AdbError, AdbResult
from .apkmeta import InstallResult, inspect_apk, install_apk
from .deviceinfo import DeviceSnapshot, collect_device
from .operations import DeviceOperations, OperationResult
from .packages import InventoryResult, PackageInfo, collect_inventory
from .settings import Settings

log = logging.getLogger(__name__)


class ConnectionState(str, Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    UNAUTHORIZED = "awaiting authorization"
    CONNECTED = "connected"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {
            ConnectionState.DISCONNECTED: "Disconnected",
            ConnectionState.CONNECTING: "Connecting",
            ConnectionState.UNAUTHORIZED: "Awaiting authorization",
            ConnectionState.CONNECTED: "Connected and authorized",
            ConnectionState.ERROR: "Connection error",
        }[self]


class Event(str, Enum):
    STATE = "state"
    DEVICE = "device"
    INVENTORY = "inventory"
    MESSAGE = "message"


@dataclass
class HostOption:
    """A discovered host offered to the user."""

    host: str
    port: int
    note: str

    @property
    def target(self) -> str:
        return f"{self.host}:{self.port}"


class Controller:
    def __init__(self, settings: Settings, store: history_mod.HistoryStore) -> None:
        self.settings = settings
        self.history = store
        self.adb = AdbClient(settings.get("adb_path", ""))
        self.operations = DeviceOperations(self.adb, store)
        self.state: ConnectionState = ConnectionState.DISCONNECTED
        self.message: str = ""
        self.snapshot: Optional[DeviceSnapshot] = None
        self.inventory: Optional[InventoryResult] = None
        self.assessments: Dict[str, risk.Assessment] = {}
        self.last_progress: str = ""
        self.last_vpn_status: Optional[optimizer.VpnStatus] = None
        self._vpn_was_active: bool = False
        self._listeners: List[Callable[[Event, object], None]] = []
        self._adb_version_cache: Optional[str] = None
        self._network_summary_cache: Optional[str] = None

    # ------------------------------------------------------------- listeners
    def add_listener(self, listener: Callable[[Event, object], None]) -> None:
        self._listeners.append(listener)

    def _emit(self, event: Event, payload: object = None) -> None:
        for listener in list(self._listeners):
            try:
                listener(event, payload)
            except Exception:  # pragma: no cover - a listener must not break the worker
                log.exception("listener failed for %s", event)

    def set_state(self, state: ConnectionState, message: str = "") -> None:
        self.state = state
        if message:
            self.message = message
        self._emit(Event.STATE, state)
        if message:
            self._emit(Event.MESSAGE, message)

    def set_message(self, message: str) -> None:
        self.message = message
        self._emit(Event.MESSAGE, message)

    # ----------------------------------------------------------------- status
    @property
    def connected(self) -> bool:
        return self.state == ConnectionState.CONNECTED and bool(self.adb.serial)

    @property
    def adb_path(self) -> str:
        return str(self.adb.path) if self.adb.path else ""

    def adb_version(self) -> str:
        """Cached: the version string is shown on several screens."""
        if self._adb_version_cache is not None:
            return self._adb_version_cache
        if not self.adb.available:
            self._adb_version_cache = "adb not found"
            return self._adb_version_cache
        result = self.adb.version()
        text = "adb found"
        for line in result.stdout.splitlines():
            if line.strip().lower().startswith("version"):
                text = line.strip()
                break
        else:
            text = result.first_line() or "adb found"
        self._adb_version_cache = text
        return text

    def set_adb_path(self, path: str) -> None:
        self.settings.set("adb_path", path)
        self.adb.set_adb_path(path)
        self._adb_version_cache = None

    def ensure_adb(self) -> Tuple[bool, str]:
        if not self.adb.available:
            return False, (
                "adb.exe could not be found. Install Android SDK Platform Tools, or set "
                "the adb.exe location in Settings."
            )
        return True, ""

    # ------------------------------------------------------------------ state
    def current_packages(self) -> List[PackageInfo]:
        return list(self.inventory.packages) if self.inventory else []

    def package(self, name: str) -> Optional[PackageInfo]:
        if not self.inventory:
            return None
        return self.inventory.by_name().get(name)

    def assessment(self, name: str) -> risk.Assessment:
        if name in self.assessments:
            return self.assessments[name]
        pkg = self.package(name)
        if pkg is None:
            return risk.Assessment(level=risk.GRAY, headline="Unknown package")
        assessment = risk.classify(pkg, self.snapshot)
        self.assessments[name] = assessment
        return assessment

    def recompute_assessments(self) -> None:
        self.assessments = risk.classify_all(self.current_packages(), self.snapshot)

    # ------------------------------------------------------------- connection
    def connect(self, host: str = "", port: int = 5555, auth_timeout: float = 120,
                progress: Optional[Callable[[str], None]] = None) -> Tuple[bool, str]:
        """Connect (or adopt an already-authorized device) and wait for approval."""

        def step(text: str) -> None:
            if progress:
                progress(text)
            self.set_message(text)

        ok, message = self.ensure_adb()
        if not ok:
            self.set_state(ConnectionState.ERROR, message)
            return False, message

        self.set_state(ConnectionState.CONNECTING, "Starting the ADB server\u2026")
        self.adb.start_server()

        host = (host or "").strip()
        target = f"{host}:{int(port)}" if host else ""

        if target:
            step(f"Connecting to {target}\u2026")
            result = self.adb.connect(host, int(port))
            text = (result.stdout + " " + result.stderr).lower()
            if "cannot connect" in text or "failed to connect" in text or "unable to connect" in text:
                message = (
                    f"Could not reach {target}. Check that the Fire TV Cube is on, awake "
                    "and that ADB Debugging is enabled in Developer Options."
                )
                self.set_state(ConnectionState.ERROR, message)
                return False, message
            if "failed to authenticate" in text or "unauthorized" in text:
                # The device is there and answering, but this computer is not trusted yet.
                self.set_state(
                    ConnectionState.UNAUTHORIZED,
                    "The Fire TV Cube is asking for permission. On the television choose "
                    "Allow (tick 'Always allow from this computer'). If the prompt closes, "
                    "press CONNECT again.",
                )
                auth_timeout = min(auth_timeout, 45)
            self.adb.serial = target
        else:
            devices = self.adb.devices()
            authorized = [serial for serial, state in devices if state == "device"]
            if authorized:
                self.adb.serial = authorized[0]
                step(f"Using device already connected: {authorized[0]}")
            else:
                unauthorised = [s for s, st in devices if st == "unauthorized"]
                if unauthorised:
                    self.adb.serial = unauthorised[0]
                else:
                    message = (
                        "No Fire TV Cube found. Use 'Find my Fire TV Cube' or type its IP "
                        "address, then try again."
                    )
                    self.set_state(ConnectionState.DISCONNECTED, message)
                    return False, message

        deadline = time.time() + max(15, auth_timeout)
        announced = False
        while time.time() < deadline:
            state = self.adb.state()
            if state == "device" and self.adb.is_ready():
                self.set_state(ConnectionState.CONNECTED, f"Connected to {self.adb.serial}")
                serial = self.adb.serial or ""
                self.settings.set("last_host", host or serial.split(":")[0])
                self.settings.set("last_port", int(port))
                return True, "Connected"
            if state == "unauthorized":
                if not announced:
                    self.set_state(
                        ConnectionState.UNAUTHORIZED,
                        "Look at the TV: choose Allow on the 'Allow USB debugging?' prompt.",
                    )
                    announced = True
            elif state in ("offline", "unknown") and not announced:
                self.set_state(ConnectionState.CONNECTING,
                               "Waiting for the Fire TV Cube to respond\u2026")
            time.sleep(1.5)

        message = (
            "The Fire TV Cube did not authorize this computer in time. On the TV, open "
            "Settings > My Fire TV > Developer Options, make sure ADB Debugging is ON, "
            "then approve the prompt when it appears."
        )
        if self.adb.state() == "unauthorized":
            self.set_state(ConnectionState.UNAUTHORIZED, message)
        else:
            self.set_state(ConnectionState.ERROR, message)
        return False, message

    def disconnect(self) -> None:
        if self.adb.available:
            self.adb.disconnect()
        self.snapshot = None
        self.inventory = None
        self.assessments = {}
        self.set_state(ConnectionState.DISCONNECTED, "Disconnected from the Fire TV Cube.")
        self._emit(Event.DEVICE, None)
        self._emit(Event.INVENTORY, None)

    def check_connection(self) -> ConnectionState:
        """Cheap, read-only probe used by the connection monitor."""
        if not self.adb.available or not self.adb.serial:
            if self.state != ConnectionState.DISCONNECTED:
                self.set_state(ConnectionState.DISCONNECTED)
            return self.state
        state = self.adb.state()
        if state == "device":
            if self.state != ConnectionState.CONNECTED:
                self.set_state(ConnectionState.CONNECTED)
        elif state == "unauthorized":
            if self.state != ConnectionState.UNAUTHORIZED:
                self.set_state(ConnectionState.UNAUTHORIZED)
        elif self.state in (ConnectionState.CONNECTED, ConnectionState.CONNECTING):
            self.set_state(ConnectionState.DISCONNECTED,
                           "The Fire TV Cube stopped responding.")
        return self.state
    # ---------------------------------------------------------------- refresh
    def refresh_device(self, progress: Optional[Callable[[str], None]] = None) -> DeviceSnapshot:
        snapshot = collect_device(self.adb, progress=progress)
        self.snapshot = snapshot
        self.recompute_assessments()
        self._emit(Event.DEVICE, snapshot)
        return snapshot

    def refresh_inventory(self, progress: Optional[Callable[[str], None]] = None,
                          measure_sizes: bool = True) -> InventoryResult:
        inventory = collect_inventory(self.adb, progress=progress, measure_sizes=measure_sizes)
        self.inventory = inventory
        self.recompute_assessments()
        self._emit(Event.INVENTORY, inventory)
        return inventory

    def refresh_all(self, progress: Optional[Callable[[str], None]] = None) -> bool:
        if not self.adb.serial:
            return False
        try:
            self.refresh_device(progress)
            self.refresh_inventory(progress)
        except AdbError as exc:
            self.set_state(ConnectionState.ERROR, str(exc))
            return False
        return True

    # --------------------------------------------------------------- discovery
    def discover(self, progress: Optional[Callable[[int, int, str], None]] = None
                 ) -> List[HostOption]:
        def mdns_runner() -> str:
            if not self.adb.available:
                return ""
            return self.adb.run(["mdns", "services"], timeout=10, use_serial=False).stdout

        candidates = discovery.discover_hosts(progress=progress, adb_mdns_runner=mdns_runner)
        return [HostOption(c.ip, c.port, c.describe()) for c in candidates]

    def probe_host(self, host: str, port: int = 5555) -> bool:
        return discovery.tcp_probe(host, port)

    def local_network_summary(self) -> str:
        """Cached: querying ipconfig on every redraw would make the UI sluggish."""
        if self._network_summary_cache is not None:
            return self._network_summary_cache
        interfaces = discovery.local_interfaces()
        if not interfaces:
            self._network_summary_cache = "No network adapters detected"
            return self._network_summary_cache
        parts = []
        for iface in interfaces:
            tag = " (virtual)" if iface.is_virtual else ""
            parts.append(f"{iface.address}/{iface.prefix}{tag}")
        self._network_summary_cache = "  \u2022  ".join(parts)
        return self._network_summary_cache

    # -------------------------------------------------------------- operations
    def export_snapshot(self, note: str = "") -> Tuple[Optional[str], str]:
        """Write a package inventory and register it in the change history."""
        if not self.inventory:
            return None, "No inventory loaded yet."
        model = self.snapshot.model_title if self.snapshot else "Unknown device"
        fire_os = self.snapshot.fire_os if self.snapshot else ""
        api = self.snapshot.api_level if self.snapshot else 0
        try:
            path = history_mod.export_inventory(
                self.inventory.packages, model, fire_os, api, note=note)
            digest = history_mod.file_sha256(path)
            self.history.record_snapshot(
                path, model, fire_os, len(self.inventory.packages), digest,
                note or "Package inventory snapshot")
            return str(path), ""
        except OSError as exc:
            return None, f"Could not write the inventory file: {exc}"

    def export_history(self, as_json: bool = False) -> Tuple[Optional[str], str]:
        records = self.history.operations(limit=100000)
        try:
            path = (history_mod.export_operations_json(records) if as_json
                    else history_mod.export_operations_csv(records))
            return str(path), ""
        except OSError as exc:
            return None, f"Could not export the history: {exc}"

    def run_action(self, package: str, action: str, force: bool = False):
        pkg = self.package(package)
        if pkg is None:
            from .formatting import title_from_package
            from .packages import PackageInfo as _Pkg
            pkg = _Pkg(name=package, label=title_from_package(package))
        return self.operations.run_action(
            pkg, action, self.assessment(package) if package in self.assessments else None,
            self.snapshot, force=force)

    def run_plan(self, plan, progress=None) -> List[OperationResult]:
        return self.operations.execute_plan(plan, self.snapshot, progress=progress)

    def trim_caches(self, batch_id: str = "") -> OperationResult:
        return self.operations.trim_caches(snapshot=self.snapshot, batch_id=batch_id)

    def measure_storage(self) -> Dict[str, Optional[int]]:
        return self.operations.measure_storage()

    def install_apk(self, path, reinstall: bool = False,
                    allow_downgrade: bool = False) -> InstallResult:
        abis: List[str] = []
        if self.snapshot is not None:
            if self.snapshot.cpu_abilist:
                abis = [a.strip() for a in self.snapshot.cpu_abilist.split(",") if a.strip()]
            elif self.snapshot.cpu_abi:
                abis = [self.snapshot.cpu_abi]
        return install_apk(self.adb, path, reinstall=reinstall,
                           allow_downgrade=allow_downgrade, device_abis=abis or None)

    def shell(self, command: str, timeout: float = 30) -> AdbResult:
        """Execute an ADB shell command against the active device."""
        return self.adb.shell(command, timeout=timeout)

    def take_screenshot(self) -> Tuple[Optional[Path], str]:
        """Capture the Fire TV screen as a PNG into the private screenshots folder."""
        if not self.adb.serial:
            return None, "Not connected to a Fire TV Cube."
        paths.ensure_dirs()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = paths.SCREENSHOT_DIR / f"firetv-{stamp}.png"
        result = self.adb.exec_out_to_file(["screencap", "-p"], target, timeout=45)
        if result.ok and target.exists() and target.stat().st_size > 100:
            return target, f"Screenshot saved to {target}"
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None, result.summary(240) or "Screenshot could not be captured."

    _ALLOWED_KEYCODE_RE = re.compile(r"^(?:KEYCODE_[A-Z0-9_]+|\d{1,3})$")

    def send_key(self, keycode: str) -> AdbResult:
        """Send a validated Android keyevent to the connected Fire TV."""
        code = str(keycode or "").strip().upper()
        if not self._ALLOWED_KEYCODE_RE.match(code):
            return AdbResult(command=f"input keyevent {code}", returncode=-1,
                             stdout="", stderr=f"Invalid keycode: {keycode!r}")
        return self.adb.shell(f"input keyevent {code}", timeout=15)

    def send_text(self, text: str) -> AdbResult:
        """Send text input to the connected Fire TV with safe shell escaping."""
        raw = str(text or "")
        if not raw:
            return AdbResult(command="input text", returncode=-1,
                             stdout="", stderr="No text provided.")
        # Escape characters that Android `input text` or sh treats specially.
        escaped_chars: List[str] = []
        for ch in raw:
            if ch == " ":
                escaped_chars.append("%s")
            elif ch in r"""'"\&|;<>()$!*?~`{}[]#""":
                escaped_chars.append("\\" + ch)
            elif ch not in ("\r", "\n", "\t"):
                escaped_chars.append(ch)
        payload = "".join(escaped_chars)
        return self.adb.shell(f"input text {payload}", timeout=20)

    def reboot_device(self) -> AdbResult:
        """Reboot the connected Fire TV Cube."""
        return self.adb.run(["reboot"], timeout=20)

    def stop_background_apps(self, packages: Sequence[str],
                             batch_id: str = "") -> List[Tuple[str, bool]]:
        """Force-stop non-protected, non-whitelisted user packages to reclaim RAM safely."""
        protected = set(self.effective_whitelist())
        results: List[Tuple[str, bool]] = []
        for name in packages:
            pkg = self.package(name)
            assessment = self.assessment(name)
            if (assessment.level == risk.RED or (pkg is not None and pkg.is_system)
                    or name in protected):
                results.append((name, False))
                continue
            if not re.match(r"^[A-Za-z0-9._]+$", name):
                results.append((name, False))
                continue
            res = self.adb.shell(f"am force-stop {name}", timeout=20)
            results.append((name, res.ok))
            self.operations.record_custom(
                package=name,
                label=pkg.label if pkg else name,
                action="force-stop",
                command=res.command,
                return_code=res.returncode,
                output=res.summary(300),
                verified=res.ok,
                verification_detail=("Background process stopped."
                                     if res.ok else "Could not stop package."),
                recovery="Re-opens normally next time you launch the app.",
                snapshot=self.snapshot,
                batch_id=batch_id,
            )
        return results

    # ------------------------------------------------------------ TV Optimizer
    _DEFAULT_FAVORITE_CANDIDATES: Tuple[Tuple[str, str], ...] = (
        ("org.xbmc.kodi", "Kodi"),
        ("com.stremio.one", "Stremio"),
        ("org.smarttube.stable", "SmartTube"),
        ("com.teamsmart.videomanager.tv", "SmartTube"),
        ("org.videolan.vlc", "VLC"),
        ("org.courville.nova", "NOVA Video"),
        ("com.plexapp.android", "Plex"),
        ("org.jellyfin.androidtv", "Jellyfin"),
        ("com.amazon.firetv.youtube", "YouTube"),
        ("com.amazon.avod.thirdpartyclient", "Prime Video"),
    )

    def effective_whitelist(self) -> List[str]:
        """Saved whitelist merged with auto-detected installed VPN packages."""
        raw = self.settings.get("app_whitelist", []) or []
        merged = {str(p).strip() for p in raw if str(p).strip()}
        for pkg_name, _label in optimizer.detect_installed_vpns(self.current_packages()):
            merged.add(pkg_name)
        return sorted(merged)

    def detect_vpn_status(self) -> optimizer.VpnStatus:
        status = optimizer.detect_vpn_status(self.adb, self.current_packages())
        self.last_vpn_status = status
        return status

    def collect_live_telemetry(self) -> optimizer.LiveTelemetry:
        telemetry = optimizer.collect_live_telemetry(self.adb, self.current_packages())
        self.last_vpn_status = telemetry.vpn
        return telemetry

    def diagnose_buffering(self, run_pings: bool = True) -> optimizer.BufferingDiagnosis:
        diag = optimizer.diagnose_buffering(
            self.adb,
            self.snapshot,
            self.current_packages(),
            self.effective_whitelist(),
            run_pings=run_pings,
        )
        self.last_vpn_status = diag.telemetry.vpn
        return diag

    def run_fix_my_buffering(
        self,
        *,
        trim_caches: bool = True,
        stop_background: bool = True,
        speed_boost: bool = False,
        batch_id: str = "",
    ) -> optimizer.BufferingFixResult:
        return optimizer.run_fix_my_buffering(
            self,
            self.effective_whitelist(),
            trim_caches=trim_caches,
            stop_background=stop_background,
            speed_boost=speed_boost,
            batch_id=batch_id,
        )

    def run_network_diagnostics(
        self,
        *,
        run_speed_test: bool = True,
        progress: Optional[Callable[[str], None]] = None,
    ) -> optimizer.NetworkReport:
        report = optimizer.run_network_diagnostics(
            self.adb,
            self.current_packages(),
            run_speed_test=run_speed_test,
            progress=progress,
        )
        self.last_vpn_status = report.vpn
        return report

    def scan_storage_junk(self, min_large_mb: int = 50) -> List[optimizer.StorageJunkItem]:
        return optimizer.scan_storage_junk(self.adb, min_large_mb=min_large_mb)

    def delete_storage_files(
        self,
        file_paths: Sequence[str],
        batch_id: str = "",
    ) -> List[Tuple[str, bool, str]]:
        return optimizer.delete_storage_files(
            self.adb,
            self.operations,
            self.snapshot,
            file_paths,
            batch_id=batch_id,
        )

    # --------------------------------- auto-update & sideload protection controls
    def connected_fire_tv_serials(self) -> List[Tuple[str, str]]:
        """Return ``[(serial, label)]`` for authorized Amazon Fire TV devices only."""
        from .adbutil import AdbClient

        results: List[Tuple[str, str]] = []
        for serial, state in self.adb.devices():
            if state != "device":
                continue
            probe = AdbClient(self.adb.adb_path)
            probe.serial = serial
            manufacturer = (probe.getprop("ro.product.manufacturer") or "").strip()
            model = (probe.getprop("ro.product.model") or "").strip()
            if model.upper().startswith("AFT") or manufacturer.lower() == "amazon":
                label = f"{model or 'Fire TV'} ({serial})"
                results.append((serial, label))
        return results

    def discover_and_connect_fire_tvs(
        self,
        progress: Optional[Callable[[str], None]] = None,
    ) -> Tuple[List[Tuple[str, str]], List[str]]:
        """Scan LAN for ADB-enabled Fire TVs, connect to them, and classify auth state."""
        existing = {serial: state for serial, state in self.adb.devices()}
        if progress:
            progress("Scanning local network for Fire TV devices on port 5555\u2026")
        candidates = discovery.discover_hosts()
        for cand in candidates:
            if not cand.adb_port_open:
                continue
            target = cand.target
            if target in existing and existing[target] == "device":
                continue
            if progress:
                progress(f"Connecting to {target}\u2026")
            self.adb.connect(cand.ip, cand.port)
        authorized = self.connected_fire_tv_serials()
        unauthorized = [
            serial for serial, state in self.adb.devices() if state == "unauthorized"
        ]
        return authorized, unauthorized

    def read_update_sideload_state(self) -> cleaner.UpdateSideloadState:
        return cleaner.read_update_sideload_state(self.adb)

    def apply_update_sideload_controls(
        self,
        disable_auto_updates: bool,
        allow_sideload_unrestricted: bool,
        batch_id: str = "",
    ) -> List[cleaner.TweakResult]:
        out: List[cleaner.TweakResult] = []
        out.extend(cleaner.apply_update_controls(
            self.adb, disable_auto_updates, self.operations, self.snapshot,
            batch_id=batch_id,
        ))
        out.extend(cleaner.apply_sideload_controls(
            self.adb, allow_sideload_unrestricted, self.operations, self.snapshot,
            batch_id=batch_id,
        ))
        return out

    def apply_update_sideload_controls_all_devices(
        self,
        disable_auto_updates: bool,
        allow_sideload_unrestricted: bool,
    ) -> List[cleaner.ControlApplyReport]:
        targets = [serial for serial, _label in self.connected_fire_tv_serials()]
        if not targets and self.adb.serial:
            targets = [self.adb.serial]
        return cleaner.apply_controls_to_devices(
            self.adb.adb_path,
            targets,
            disable_auto_updates=disable_auto_updates,
            allow_sideload_unrestricted=allow_sideload_unrestricted,
        )

    def favorite_packages(self) -> List[Tuple[str, str]]:
        """Return ``[(package, label)]`` pinned for the quick-launch dock."""
        saved = self.settings.get("favorite_apps", []) or []
        by_name = {pkg.name: pkg for pkg in self.current_packages()}
        if saved:
            out: List[Tuple[str, str]] = []
            for name in saved:
                pkg_name = str(name).strip()
                if not pkg_name:
                    continue
                pkg = by_name.get(pkg_name)
                label = pkg.label if pkg else pkg_name.rsplit(".", 1)[-1].title()
                out.append((pkg_name, label))
            if out:
                return out
        # Smart default dock: show installed favorites when known, else core presets.
        if by_name:
            found: List[Tuple[str, str]] = []
            seen_labels = set()
            for pkg_name, label in self._DEFAULT_FAVORITE_CANDIDATES:
                pkg = by_name.get(pkg_name)
                if pkg is not None and pkg.enabled and not pkg.uninstalled_for_user:
                    if label not in seen_labels:
                        seen_labels.add(label)
                        found.append((pkg_name, pkg.label or label))
            if found:
                return found[:8]
        return [
            ("org.xbmc.kodi", "Kodi"),
            ("com.stremio.one", "Stremio"),
            ("org.videolan.vlc", "VLC"),
            ("org.courville.nova", "NOVA Video"),
            ("com.plexapp.android", "Plex"),
            ("com.amazon.avod.thirdpartyclient", "Prime Video"),
        ]

    _KNOWN_SIDELOAD_PACKAGES = frozenset({
        "com.stremio.one",
        "org.xbmc.kodi",
        "org.smarttube.stable",
        "com.teamsmart.videomanager.tv",
        "com.liskovsoft.smarttubetv",
        "com.liskovsoft.smarttubetv.beta",
        "org.courville.nova",
        "org.videolan.vlc",
        "org.jellyfin.androidtv",
        "io.github.visnkmr.bapl",
        "com.ixolit.ipvanish",
        "com.ipvanish.vpn",
        "link.unlinked",
        "com.apktime.apktime",
        "flix.com.vision",
        "com.player.bear",
        "com.community.mbox.tv",
        "com.booking.okrtravel",
    })
    _STORE_INSTALLERS = frozenset({
        "com.amazon.venezia",
        "com.amazon.ftv.appstore",
        "com.amazon.device.software.ota",
        "com.amazon.tv.settings.v2",
        "com.android.vending",
    })

    def sideloaded_packages(self, include_all_user: bool = False) -> List[PackageInfo]:
        """Return installed sideloaded user packages (or all user apps when asked)."""
        results: List[PackageInfo] = []
        for pkg in self.current_packages():
            if pkg.is_system or pkg.uninstalled_for_user:
                continue
            if pkg.name.startswith("com.amazon.tv.") and ".overlay." in pkg.name:
                continue
            if include_all_user:
                results.append(pkg)
                continue
            installer = (pkg.installer or "").strip()
            if (
                "Likely sideloaded" in pkg.installation_source
                or installer not in self._STORE_INSTALLERS
                or pkg.name in self._KNOWN_SIDELOAD_PACKAGES
            ):
                results.append(pkg)
        results.sort(key=lambda p: p.label.lower())
        return results

    def backup_package_apk(self, package: str) -> Tuple[Optional[Path], str]:
        """Pull an installed package's base APK into ``%LOCALAPPDATA%\\...\\backups\\apks``."""
        pkg = (package or "").strip()
        if not re.match(r"^[A-Za-z0-9._]+$", pkg):
            return None, f"Invalid package name: {package!r}"
        if not self.adb.serial:
            return None, "Not connected to a Fire TV Cube."
        res = self.adb.shell(f"pm path {pkg}", timeout=20)
        if not res.ok:
            return None, f"Could not locate APK on device: {res.summary(160)}"
        candidates: List[str] = []
        for raw in res.stdout.splitlines():
            line = raw.strip()
            if line.startswith("package:"):
                remote = line[len("package:"):].strip()
                if remote:
                    candidates.append(remote)
        if not candidates:
            return None, f"The device reported no APK path for {pkg}."
        remote_path = next((c for c in candidates if c.endswith("base.apk")), candidates[0])
        backup_dir = paths.BACKUP_DIR / "apks"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        target = backup_dir / f"{pkg}-{stamp}.apk"
        pull_res = self.adb.pull(remote_path, target, timeout=180)
        if pull_res.ok and target.exists() and target.stat().st_size > 1024:
            return target, f"APK backed up to {target}"
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None, pull_res.summary(200) or "APK backup failed or produced an empty file."

    # ------------------------------------------------------------- diagnostics
    def diagnostics(self, progress: Optional[Callable[[str], None]] = None
                    ) -> List[Tuple[str, str, str]]:
        """Run a small set of read-only commands for the diagnostics panel."""
        commands = [
            ("ADB version", ["version"], "adb version", False),
            ("Device list", ["devices", "-l"], "adb devices -l", False),
            ("Fire OS version",
             ["shell", "getprop ro.build.version.name; getprop ro.build.version.incremental; "
                       "getprop ro.build.version.sdk"], "getprop (Fire OS)", True),
            ("Storage", ["shell", "df -h /data"], "df -h /data", True),
            ("Memory", ["shell", "cat /proc/meminfo | head -n 5"], "cat /proc/meminfo", True),
            ("Power state",
             ["shell", "dumpsys power | grep -E 'mWakefulness|mScreenOn' | head -n 5"],
             "dumpsys power", True),
            ("Wi-Fi summary",
             ["shell", "dumpsys wifi | grep -E 'SSID|RSSI|Link speed' | head -n 5"],
             "dumpsys wifi", True),
            ("Running processes", ["shell", "ps -A | wc -l"], "ps -A", True),
        ]
        results: List[Tuple[str, str, str]] = []
        for label, args, shown, use_serial in commands:
            if progress:
                progress(f"Running: {label}")
            result = self.adb.run(args, timeout=45, use_serial=use_serial)
            text = result.combined.strip() or f"(no output, exit code {result.returncode})"
            results.append((label, shown, text))
        return results

# --END--
