"""Read-only device inspection: properties, memory, storage, network, uptime.

Every parser is a pure function so it can be unit tested against captured ADB
output.  Anything the device does not expose is reported as ``None`` and listed
in ``DeviceSnapshot.unsupported`` instead of being invented.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import catalog
from .adbutil import AdbClient
from .formatting import safe_int

log = logging.getLogger(__name__)


# --------------------------------------------------------------- pure parsers
def parse_props(text: str) -> Dict[str, str]:
    """Parse ``getprop`` output: ``[key]: [value]`` lines."""
    props: Dict[str, str] = {}
    for line in (text or "").splitlines():
        match = re.match(r"^\[(?P<key>[^\]]+)\]:\s*\[(?P<value>.*)\]\s*$", line.strip())
        if match:
            props[match.group("key")] = match.group("value")
    return props


def parse_meminfo(text: str) -> Dict[str, Optional[int]]:
    """Return total/free/available memory in kilobytes."""
    values: Dict[str, int] = {}
    for line in (text or "").splitlines():
        match = re.match(r"^(\w+):\s+(\d+)\s*kB", line.strip())
        if match:
            values[match.group(1)] = int(match.group(2))
    total = values.get("MemTotal")
    available = values.get("MemAvailable")
    free = values.get("MemFree")
    return {
        "total_kb": total,
        "available_kb": available if available is not None else free,
        "free_kb": free,
    }


_SIZE_SUFFIX = {
    "B": 1, "K": 1024, "KB": 1024, "M": 1024 ** 2, "MB": 1024 ** 2,
    "G": 1024 ** 3, "GB": 1024 ** 3, "T": 1024 ** 4, "TB": 1024 ** 4,
}


def parse_size_token(token: str) -> Optional[int]:
    """Parse ``1024``, ``512K``, ``5.3G`` style tokens into bytes."""
    text = (token or "").strip().replace(",", "")
    if not text:
        return None
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]{0,2})$", text)
    if not match:
        return None
    number = float(match.group(1))
    suffix = (match.group(2) or "B").upper()
    multiplier = _SIZE_SUFFIX.get(suffix)
    if multiplier is None:
        return None
    return int(number * multiplier)


@dataclass
class MountEntry:
    filesystem: str
    mount: str
    size_bytes: Optional[int]
    used_bytes: Optional[int]
    avail_bytes: Optional[int]
    use_percent: Optional[int]

    @property
    def is_pseudo(self) -> bool:
        return self.filesystem.split("/")[-1] in (
            "tmpfs", "proc", "sysfs", "devtmpfs", "none", "overlay", "cgroup",
            "rootfs", "devpts", "configfs", "tracefs", "debugfs",
        )


def parse_df(text: str) -> List[MountEntry]:
    """Parse Android ``df`` output (1K-block or human readable variants)."""
    entries: List[MountEntry] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("filesystem"):
            continue
        tokens = line.split()
        if len(tokens) < 6:
            continue
        mount = tokens[-1]
        percent_token = tokens[-2]
        avail_token = tokens[-3]
        used_token = tokens[-4]
        size_token = tokens[-5]
        filesystem = " ".join(tokens[:-5]) or tokens[0]

        size = parse_size_token(size_token)
        used = parse_size_token(used_token)
        avail = parse_size_token(avail_token)
        # Android's classic output is in 1K blocks with no suffix.
        if size_token.isdigit():
            size = int(size_token) * 1024
        if used_token.isdigit():
            used = int(used_token) * 1024
        if avail_token.isdigit():
            avail = int(avail_token) * 1024
        percent = None
        match = re.match(r"^(\d+)%$", percent_token)
        if match:
            percent = int(match.group(1))
        entries.append(MountEntry(filesystem, mount, size, used, avail, percent))
    return entries


def pick_data_mount(entries: List[MountEntry]) -> Optional[MountEntry]:
    """Choose the mount that backs /data (falls back to the largest real one)."""
    for entry in entries:
        if entry.mount == "/data":
            return entry
    real = [e for e in entries if not e.is_pseudo and (e.size_bytes or 0) > 0]
    if not real:
        return None
    return max(real, key=lambda e: e.size_bytes or 0)
def parse_uptime(text: str) -> Optional[float]:
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)", (text or "").strip())
    return float(match.group(1)) if match else None


def parse_ip_addr(text: str) -> List[Tuple[str, str]]:
    """Return ``[(interface, ipv4)]`` from ``ip -f inet addr`` output."""
    results: List[Tuple[str, str]] = []
    current = ""
    for raw in (text or "").splitlines():
        header = re.match(r"^\d+:\s+([^:@\s]+)", raw.strip())
        if header:
            current = header.group(1)
        inet = re.search(r"inet\s+(\d{1,3}(?:\.\d{1,3}){3})", raw)
        if inet:
            results.append((current or "interface", inet.group(1)))
    return results


def parse_wifi_status(text: str) -> Dict[str, Optional[str]]:
    """Extract SSID / signal / link speed from ``dumpsys wifi`` (best effort)."""
    info: Dict[str, Optional[str]] = {"ssid": None, "rssi": None,
                                      "link_speed": None, "frequency": None}
    text = text or ""
    match = re.search(r'SSID:\s*"?([^",]+)"?', text)
    if match:
        ssid = match.group(1).strip()
        if ssid and ssid not in ("<unknown ssid>", "0x"):
            info["ssid"] = ssid
    match = re.search(r"RSSI:\s*(-?\d+)", text)
    if match:
        info["rssi"] = match.group(1) + " dBm"
    match = re.search(r"Link speed:\s*(\d+)", text)
    if match:
        info["link_speed"] = match.group(1) + " Mbps"
    match = re.search(r"Frequency:\s*(\d+)", text)
    if match:
        info["frequency"] = match.group(1) + " MHz"
    return info


def derive_fire_os(props: Dict[str, str]) -> Tuple[str, bool]:
    """Return ``(label, derived)`` for the Fire OS version."""
    for key in ("ro.build.version.name", "ro.build.version.fireos", "ro.build.display.id"):
        value = (props.get(key) or "").strip()
        if value.lower().startswith("fire os"):
            return value, False
    api = safe_int(props.get("ro.build.version.sdk"), 0)
    if api >= 30:
        return "Fire OS 8", True
    if api >= 28:
        return "Fire OS 7", True
    if api >= 25:
        return "Fire OS 6", True
    if api >= 22:
        return "Fire OS 5", True
    return "Unknown", True


# -------------------------------------------------------------------- snapshot
@dataclass
class DeviceSnapshot:
    """Everything we could read about the connected Fire TV Cube."""

    collected_at: float = field(default_factory=time.time)
    name: str = ""
    manufacturer: str = ""
    brand: str = ""
    model_code: str = ""
    model_name: str = ""
    generation: str = ""
    codename: str = ""
    model_identified: bool = False
    fire_os: str = ""
    fire_os_derived: bool = True
    android_version: str = ""
    api_level: int = 0
    build_display: str = ""
    build_incremental: str = ""
    build_fingerprint: str = ""
    cpu_abi: str = ""
    cpu_abilist: str = ""
    board: str = ""
    hardware: str = ""
    ram_total_kb: Optional[int] = None
    ram_available_kb: Optional[int] = None
    storage_total_bytes: Optional[int] = None
    storage_used_bytes: Optional[int] = None
    storage_avail_bytes: Optional[int] = None
    storage_mount: str = ""
    uptime_seconds: Optional[float] = None
    ip_address: str = ""
    interfaces: List[Tuple[str, str]] = field(default_factory=list)
    connection_type: str = ""
    wifi_ssid: Optional[str] = None
    wifi_rssi: Optional[str] = None
    wifi_link_speed: Optional[str] = None
    wifi_frequency: Optional[str] = None
    serial_masked: str = ""
    serial_full: str = ""
    props: Dict[str, str] = field(default_factory=dict)
    unsupported: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        if self.name and self.name not in ("AFT", "unknown"):
            return self.name
        return "Fire TV Cube"

    @property
    def model_title(self) -> str:
        if self.model_name:
            return self.model_name
        if self.model_code:
            return f"{self.model_code} (unrecognised model code)"
        return "Unrecognised model"

    @property
    def storage_percent(self) -> Optional[float]:
        total = self.storage_total_bytes
        used = self.storage_used_bytes
        if not total or used is None or total <= 0:
            return None
        return max(0.0, min(100.0, used / total * 100.0))

    def summary_line(self) -> str:
        bits = [self.model_title]
        if self.fire_os:
            bits.append(self.fire_os + (" (derived)" if self.fire_os_derived else ""))
        if self.ip_address:
            bits.append(self.ip_address)
        return "  \u2022  ".join(bits)

    def as_dict(self) -> Dict[str, object]:
        data = {
            key: value for key, value in self.__dict__.items() if key not in ("props",)
        }
        data["props"] = dict(self.props)
        return data


def _mask_serial(serial: str) -> str:
    serial = (serial or "").strip()
    if len(serial) <= 4:
        return serial or "Unavailable"
    return "\u2026" + serial[-4:]


def collect_device(client: AdbClient, progress=None) -> DeviceSnapshot:
    """Read a full snapshot of the connected device with read-only calls only."""

    def step(message: str) -> None:
        if progress:
            try:
                progress(message)
            except Exception:  # pragma: no cover - a UI callback must never break us
                pass

    snapshot = DeviceSnapshot()

    step("Reading device properties\u2026")
    props_result = client.shell("getprop", timeout=30)
    props = parse_props(props_result.stdout) if props_result.ok else {}
    if not props:
        snapshot.errors.append("Could not read system properties (getprop failed).")
    snapshot.props = props

    def prop(*keys: str, default: str = "") -> str:
        for key in keys:
            value = (props.get(key) or "").strip()
            if value:
                return value
        return default

    snapshot.model_code = prop("ro.product.model")
    snapshot.codename = prop("ro.product.device")
    snapshot.manufacturer = prop("ro.product.manufacturer")
    snapshot.brand = prop("ro.product.brand")
    snapshot.android_version = prop("ro.build.version.release")
    snapshot.api_level = safe_int(prop("ro.build.version.sdk"), 0)
    snapshot.build_display = prop("ro.build.display.id", "ro.build.id")
    snapshot.build_incremental = prop("ro.build.version.incremental")
    snapshot.build_fingerprint = prop("ro.build.fingerprint")
    snapshot.cpu_abi = prop("ro.product.cpu.abi")
    snapshot.cpu_abilist = prop("ro.product.cpu.abilist")
    snapshot.board = prop("ro.board.platform")
    snapshot.hardware = prop("ro.hardware")

    model_info = catalog.describe_model(snapshot.model_code, snapshot.codename)
    if model_info:
        snapshot.model_name = model_info.marketing_name
        snapshot.generation = model_info.generation
        snapshot.model_identified = True
    snapshot.name = prop("ro.product.name", "ro.product.model",
                         default=snapshot.model_code or "Fire TV Cube")

    snapshot.fire_os, snapshot.fire_os_derived = derive_fire_os(props)

    serial = prop("ro.serialno", "ro.boot.serialno")
    if serial and serial.lower() not in ("unknown", "0"):
        snapshot.serial_full = serial
        snapshot.serial_masked = _mask_serial(serial)
    else:
        snapshot.serial_masked = "Not exposed by Fire OS"
    step("Reading memory information\u2026")
    mem_result = client.shell("cat /proc/meminfo", timeout=20)
    if mem_result.ok:
        memory = parse_meminfo(mem_result.stdout)
        snapshot.ram_total_kb = memory["total_kb"]
        snapshot.ram_available_kb = memory["available_kb"]
    if snapshot.ram_total_kb is None:
        snapshot.unsupported.append("Installed RAM (device did not return /proc/meminfo)")

    step("Reading storage information\u2026")
    df_result = client.shell("df", timeout=25)
    if df_result.ok and df_result.stdout.strip():
        mounts = parse_df(df_result.stdout)
        data_mount = pick_data_mount(mounts)
        if data_mount:
            snapshot.storage_total_bytes = data_mount.size_bytes
            snapshot.storage_used_bytes = data_mount.used_bytes
            snapshot.storage_avail_bytes = data_mount.avail_bytes
            snapshot.storage_mount = data_mount.mount
        else:
            snapshot.unsupported.append("Storage capacity (no usable mount reported by df)")
    else:
        snapshot.errors.append("Could not read storage information (df failed).")
        snapshot.unsupported.append("Storage capacity")

    step("Reading uptime\u2026")
    uptime_result = client.shell("cat /proc/uptime", timeout=15)
    if uptime_result.ok:
        snapshot.uptime_seconds = parse_uptime(uptime_result.stdout)
    if snapshot.uptime_seconds is None:
        snapshot.unsupported.append("Device uptime")

    step("Reading network information\u2026")
    ip_result = client.shell("ip -f inet addr", timeout=20)
    if ip_result.ok:
        snapshot.interfaces = parse_ip_addr(ip_result.stdout)
    else:
        ifconfig = client.shell("ifconfig", timeout=20)
        if ifconfig.ok:
            pairs: List[Tuple[str, str]] = []
            current = ""
            for line in ifconfig.stdout.splitlines():
                head = re.match(r"^(\w+)\s+Link encap", line.strip())
                if head:
                    current = head.group(1)
                addr = re.search(r"inet addr:(\d{1,3}(?:\.\d{1,3}){3})", line)
                if addr:
                    pairs.append((current, addr.group(1)))
            snapshot.interfaces = pairs
        else:
            snapshot.unsupported.append("Network interface list")

    real_interfaces = [(n, ip) for n, ip in snapshot.interfaces if not ip.startswith("127.")]
    if real_interfaces:
        preferred = None
        for name, ip in real_interfaces:
            if name.startswith(("wlan", "wl")):
                preferred = (name, ip)
                break
        if preferred is None:
            for name, ip in real_interfaces:
                if name.startswith(("eth", "en")):
                    preferred = (name, ip)
                    break
        preferred = preferred or real_interfaces[0]
        snapshot.ip_address = preferred[1]
        name = preferred[0]
        if name.startswith(("wlan", "wl")):
            snapshot.connection_type = f"Wi-Fi ({name})"
        elif name.startswith(("eth", "en")):
            snapshot.connection_type = f"Ethernet ({name})"
        else:
            snapshot.connection_type = name
    else:
        snapshot.connection_type = "Unknown"

    # When ADB is connected over the network, that address is authoritative.
    if client.serial and ":" in client.serial:
        host = client.serial.rsplit(":", 1)[0]
        if re.match(r"^\d{1,3}(?:\.\d{1,3}){3}$", host):
            snapshot.ip_address = host

    step("Reading Wi-Fi details\u2026")
    wifi_result = client.shell(
        'dumpsys wifi | grep -E "SSID|RSSI|Link speed|Frequency" | head -n 20', timeout=25
    )
    if wifi_result.ok and wifi_result.stdout.strip():
        wifi = parse_wifi_status(wifi_result.stdout)
        snapshot.wifi_ssid = wifi["ssid"]
        snapshot.wifi_rssi = wifi["rssi"]
        snapshot.wifi_link_speed = wifi["link_speed"]
        snapshot.wifi_frequency = wifi["frequency"]
    else:
        snapshot.unsupported.append("Wi-Fi signal details (blocked by this Fire OS build)")

    return snapshot
