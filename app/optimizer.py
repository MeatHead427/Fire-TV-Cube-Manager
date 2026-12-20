"""Remote-ADB TV Optimizer engine (inspired by TROYPOINT TV Optimizer).

Designed strictly for remote ADB against an Amazon Fire TV Cube or Stick:
  * 100% Python standard library — zero external runtime dependencies.
  * Never uses ``su``, ``pm clear``, ``/system`` writes, or touches ``risk.RED``.
  * Every file deletion strictly validates ``/sdcard/...`` paths and verifies
    removal by re-checking the device.
  * Never fabricates telemetry, ping, VPN, or download-speed measurements.
"""

from __future__ import annotations

import ipaddress
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import cleaner, risk
from .adbutil import AdbClient
from .deviceinfo import DeviceSnapshot
from .formatting import human_bytes
from .operations import DeviceOperations, OperationResult
from .packages import PackageInfo

# ------------------------------------------------------------------ VPN tools
KNOWN_VPN_PACKAGES: Dict[str, str] = {
    "com.surfshark.vpnclient.android": "Surfshark VPN",
    "com.nordvpn.android": "NordVPN",
    "com.expressvpn.vpn": "ExpressVPN",
    "com.ixolit.ipvanish": "IPVanish VPN",
    "ch.protonvpn.android": "Proton VPN",
    "net.mullvad.mullvadvpn": "Mullvad VPN",
    "com.wireguard.android": "WireGuard",
    "net.openvpn.openvpn": "OpenVPN Connect",
    "com.tailscale.ipn": "Tailscale",
    "de.mobileconcepts.cyberghost": "CyberGhost VPN",
    "com.privateinternetaccess.android": "Private Internet Access",
    "com.windscribe.vpn": "Windscribe VPN",
    "com.adguard.vpn": "AdGuard VPN",
}

_TUNNEL_IFACE_RE = re.compile(r"^\d+:\s+((?:tun|wg|ppp|ipsec)[A-Za-z0-9._-]*)\b")
_DEFAULT_GW_RE = re.compile(r"\bdefault\s+via\s+(\d{1,3}(?:\.\d{1,3}){3})\b")
_PING_LOSS_RE = re.compile(r"(\d+(?:\.\d+)?)%\s+packet\s+loss", re.IGNORECASE)
_PING_RTT_RE = re.compile(
    r"(?:rtt|round-trip)\s+min/avg/max/(?:mdev|stddev)\s*=\s*"
    r"([0-9.]+)/([0-9.]+)/([0-9.]+)/([0-9.]+)",
    re.IGNORECASE,
)
_MEM_TOTAL_RE = re.compile(r"^MemTotal:\s+(\d+)\s+kB", re.MULTILINE)
_MEM_AVAIL_RE = re.compile(r"^MemAvailable:\s+(\d+)\s+kB", re.MULTILINE)
_MEM_FREE_RE = re.compile(r"^MemFree:\s+(\d+)\s+kB", re.MULTILINE)
_FOCUSED_PKG_RE = re.compile(
    r"(?:mCurrentFocus|mFocusedApp|mResumedActivity|topResumedActivity)"
    r"[^\n]*?\s([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)/"
)
_WIFI_SSID_RE = re.compile(r'\bSSID:\s*"?([^",\n]+)"?')
_WIFI_RSSI_RE = re.compile(r"\bRSSI:\s*(-?\d+)")
_WIFI_LINK_RE = re.compile(r"\bLink speed:\s*(\d+)\s*Mbps", re.IGNORECASE)
_LS_FILE_RE = re.compile(
    r"^(-[rwxstST-]{9})\S*\s+\d+\s+\S+\s+\S+\s+(\d+)\s+"
    r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?|\w+\s+\d+\s+[\d:]+)\s+(.+)$"
)

SAFE_SCAN_DIRS: Tuple[str, ...] = (
    "/sdcard/Download",
    "/sdcard/Downloader",
    "/sdcard/Movies",
    "/sdcard/Documents",
)

PING_TARGETS: Tuple[Tuple[str, str], ...] = (
    ("1.1.1.1", "Cloudflare DNS"),
    ("8.8.8.8", "Google DNS"),
    ("www.amazon.com", "Amazon Streaming Edge"),
)

SPEED_TEST_URL = "https://speed.cloudflare.com/__down?bytes=6000000"
SPEED_TEST_MAX_SECONDS = 6.0

_FORBIDDEN_PATH_CHARS = set(";|&$`'\"<>\n\r\t\x00")


def detect_installed_vpns(packages: Sequence[PackageInfo]) -> List[Tuple[str, str]]:
    """Return ``[(package_name, label)]`` for known VPN clients installed."""
    found: List[Tuple[str, str]] = []
    for pkg in packages:
        if pkg.name in KNOWN_VPN_PACKAGES and not pkg.uninstalled_for_user:
            found.append((pkg.name, KNOWN_VPN_PACKAGES[pkg.name]))
    found.sort(key=lambda item: item[1].lower())
    return found


def is_private_lan_ip(ip_text: str) -> bool:
    """Return True only when ``ip_text`` is a valid private/LAN IPv4 address."""
    raw = (ip_text or "").strip()
    try:
        addr = ipaddress.IPv4Address(raw)
    except ValueError:
        return False
    return addr.is_private and not addr.is_loopback and not addr.is_link_local


@dataclass
class VpnStatus:
    active: bool = False
    interfaces: List[str] = field(default_factory=list)
    transport_vpn: bool = False
    dns_servers: List[str] = field(default_factory=list)
    gateway_ip: str = ""
    installed_vpns: List[Tuple[str, str]] = field(default_factory=list)
    summary: str = "VPN status unknown"


def detect_vpn_status(
    adb: AdbClient,
    packages: Sequence[PackageInfo] = (),
) -> VpnStatus:
    """Inspect active VPN tunnels, DNS servers and default gateway over ADB."""
    interfaces: List[str] = []
    ip_out = adb.shell_stdout("ip -o addr show", timeout=15)
    for line in ip_out.splitlines():
        match = _TUNNEL_IFACE_RE.match(line.strip())
        if match:
            name = match.group(1)
            if name not in interfaces:
                interfaces.append(name)

    conn_out = adb.shell_stdout("dumpsys connectivity", timeout=20)
    transport_vpn = "TRANSPORT_VPN" in conn_out

    dns_servers: List[str] = []
    for key in ("net.dns1", "net.dns2", "net.dns3", "net.dns4"):
        val = adb.getprop(key, timeout=8).strip()
        if val and val not in dns_servers:
            dns_servers.append(val)

    gateway_ip = ""
    route_out = adb.shell_stdout("ip route show", timeout=12)
    gw_match = _DEFAULT_GW_RE.search(route_out)
    if gw_match:
        gateway_ip = gw_match.group(1)

    installed_vpns = detect_installed_vpns(packages)
    active = bool(interfaces) or transport_vpn

    if active:
        via = ", ".join(interfaces) if interfaces else "Android TRANSPORT_VPN"
        summary = f"VPN ACTIVE ({via})"
    elif installed_vpns:
        names = ", ".join(label for _pkg, label in installed_vpns[:3])
        summary = f"VPN OFF — installed: {names}"
    else:
        summary = "VPN OFF (no tunnel detected)"

    return VpnStatus(
        active=active,
        interfaces=interfaces,
        transport_vpn=transport_vpn,
        dns_servers=dns_servers,
        gateway_ip=gateway_ip,
        installed_vpns=installed_vpns,
        summary=summary,
    )


# ------------------------------------------------------------- live telemetry
@dataclass
class LiveTelemetry:
    ram_total_kb: int = 0
    ram_avail_kb: int = 0
    ram_used_pct: Optional[float] = None
    storage_total_bytes: int = 0
    storage_used_bytes: int = 0
    storage_avail_bytes: int = 0
    storage_used_pct: Optional[float] = None
    cpu_load_1m: Optional[float] = None
    foreground_package: str = ""
    wifi_ssid: str = ""
    wifi_rssi_dbm: Optional[int] = None
    wifi_link_mbps: Optional[int] = None
    vpn: VpnStatus = field(default_factory=VpnStatus)


def _parse_meminfo(raw: str) -> Tuple[int, int]:
    total = 0
    avail = 0
    m_total = _MEM_TOTAL_RE.search(raw or "")
    if m_total:
        total = int(m_total.group(1))
    m_avail = _MEM_AVAIL_RE.search(raw or "")
    if m_avail:
        avail = int(m_avail.group(1))
    else:
        m_free = _MEM_FREE_RE.search(raw or "")
        if m_free:
            avail = int(m_free.group(1))
    return total, avail


def _parse_df_data(raw: str) -> Tuple[int, int, int]:
    for line in (raw or "").splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[1].isdigit() and parts[2].isdigit() and parts[3].isdigit():
            return int(parts[1]) * 1024, int(parts[2]) * 1024, int(parts[3]) * 1024
    return 0, 0, 0


def _read_foreground_package(adb: AdbClient) -> str:
    for cmd in ("dumpsys window windows", "dumpsys activity activities"):
        out = adb.shell_stdout(cmd, timeout=15)
        for line in out.splitlines():
            if any(tok in line for tok in ("mCurrentFocus", "mFocusedApp",
                                           "topResumedActivity", "mResumedActivity")):
                match = _FOCUSED_PKG_RE.search(line)
                if match:
                    return match.group(1)
    return ""


def _read_wifi_info(adb: AdbClient) -> Tuple[str, Optional[int], Optional[int]]:
    out = adb.shell_stdout("dumpsys wifi", timeout=15)
    ssid = ""
    rssi: Optional[int] = None
    link: Optional[int] = None
    for line in out.splitlines():
        if "mWifiInfo" in line or "SSID:" in line:
            if not ssid:
                m_ssid = _WIFI_SSID_RE.search(line)
                if m_ssid and m_ssid.group(1) not in ("<unknown ssid>", "0x"):
                    ssid = m_ssid.group(1).strip()
            if rssi is None:
                m_rssi = _WIFI_RSSI_RE.search(line)
                if m_rssi:
                    val = int(m_rssi.group(1))
                    if -120 <= val <= -10:
                        rssi = val
            if link is None:
                m_link = _WIFI_LINK_RE.search(line)
                if m_link:
                    link = int(m_link.group(1))
        if ssid and rssi is not None and link is not None:
            break
    return ssid, rssi, link


def collect_live_telemetry(
    adb: AdbClient,
    packages: Sequence[PackageInfo] = (),
) -> LiveTelemetry:
    """Read live RAM, storage, CPU load, foreground app, Wi-Fi and VPN status."""
    mem_raw = adb.shell_stdout("cat /proc/meminfo", timeout=12)
    ram_total, ram_avail = _parse_meminfo(mem_raw)
    ram_used_pct = (
        round(((ram_total - ram_avail) / ram_total) * 100.0, 1)
        if ram_total > 0 else None
    )

    df_raw = adb.shell_stdout("df -k /data", timeout=12)
    s_total, s_used, s_avail = _parse_df_data(df_raw)
    s_used_pct = round((s_used / s_total) * 100.0, 1) if s_total > 0 else None

    load_1m: Optional[float] = None
    load_raw = adb.shell_stdout("cat /proc/loadavg", timeout=10).strip()
    if load_raw:
        first = load_raw.split()[0]
        try:
            load_1m = float(first)
        except ValueError:
            load_1m = None

    fg_pkg = _read_foreground_package(adb)
    ssid, rssi, link_mbps = _read_wifi_info(adb)
    vpn = detect_vpn_status(adb, packages)

    return LiveTelemetry(
        ram_total_kb=ram_total,
        ram_avail_kb=ram_avail,
        ram_used_pct=ram_used_pct,
        storage_total_bytes=s_total,
        storage_used_bytes=s_used,
        storage_avail_bytes=s_avail,
        storage_used_pct=s_used_pct,
        cpu_load_1m=load_1m,
        foreground_package=fg_pkg,
        wifi_ssid=ssid,
        wifi_rssi_dbm=rssi,
        wifi_link_mbps=link_mbps,
        vpn=vpn,
    )


# ------------------------------------------- network speed / ping / formats
@dataclass
class PingResult:
    host: str
    label: str
    ok: bool = False
    avg_ms: Optional[float] = None
    min_ms: Optional[float] = None
    max_ms: Optional[float] = None
    loss_pct: Optional[float] = None
    raw: str = ""


def parse_ping_output(raw: str, host: str, label: str) -> PingResult:
    """Parse Android/Linux ``ping -c 4 -W 2`` output safely."""
    text = (raw or "").strip()
    loss_pct: Optional[float] = None
    m_loss = _PING_LOSS_RE.search(text)
    if m_loss:
        try:
            loss_pct = float(m_loss.group(1))
        except ValueError:
            loss_pct = None

    min_ms: Optional[float] = None
    avg_ms: Optional[float] = None
    max_ms: Optional[float] = None
    m_rtt = _PING_RTT_RE.search(text)
    if m_rtt:
        try:
            min_ms = float(m_rtt.group(1))
            avg_ms = float(m_rtt.group(2))
            max_ms = float(m_rtt.group(3))
        except ValueError:
            min_ms = avg_ms = max_ms = None

    ok = avg_ms is not None and (loss_pct is None or loss_pct < 100.0)
    return PingResult(
        host=host,
        label=label,
        ok=ok,
        avg_ms=avg_ms,
        min_ms=min_ms,
        max_ms=max_ms,
        loss_pct=loss_pct,
        raw=text,
    )


@dataclass
class VideoFormatLimit:
    format_name: str
    min_mbps: float
    supported: bool
    note: str


def evaluate_video_formats(
    download_mbps: Optional[float],
    avg_ping_ms: Optional[float] = None,
) -> List[VideoFormatLimit]:
    """Evaluate streaming quality headroom from measured speed and latency."""
    tiers = (
        ("4K HDR / Dolby Vision", 25.0),
        ("4K SDR (2160p)", 15.0),
        ("1080p Full HD", 5.0),
        ("720p HD", 3.0),
    )
    high_ping = avg_ping_ms is not None and avg_ping_ms > 100.0
    items: List[VideoFormatLimit] = []
    for name, threshold in tiers:
        if download_mbps is None:
            items.append(VideoFormatLimit(
                format_name=name,
                min_mbps=threshold,
                supported=False,
                note="Speed not measured (offline or blocked).",
            ))
            continue
        supported = download_mbps >= threshold
        if supported and high_ping:
            note = f"Bandwidth OK ({download_mbps:.1f} Mbps), high ping ({avg_ping_ms:.0f} ms) may delay seeks."
        elif supported:
            note = f"Ready ({download_mbps:.1f} Mbps vs {threshold:.0f} Mbps min)."
        else:
            note = f"Needs {threshold:.0f} Mbps (measured {download_mbps:.1f} Mbps)."
        items.append(VideoFormatLimit(
            format_name=name,
            min_mbps=threshold,
            supported=supported,
            note=note,
        ))
    return items


@dataclass
class NetworkReport:
    pings: List[PingResult] = field(default_factory=list)
    download_mbps: Optional[float] = None
    download_source: str = ""
    gateway_ip: str = ""
    dns_servers: List[str] = field(default_factory=list)
    vpn: VpnStatus = field(default_factory=VpnStatus)
    video_formats: List[VideoFormatLimit] = field(default_factory=list)
    best_video_label: str = "Unknown"
    error: str = ""


def _measure_pc_download_mbps(
    url: str = SPEED_TEST_URL,
    max_seconds: float = SPEED_TEST_MAX_SECONDS,
) -> Tuple[Optional[float], str]:
    """Run a bounded stdlib download test from this PC."""
    total_bytes = 0
    started = time.perf_counter()
    req = urllib.request.Request(url, headers={"User-Agent": "FireTVCubeManager/1.7"})
    try:
        with urllib.request.urlopen(req, timeout=max_seconds) as resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if time.perf_counter() - started >= max_seconds:
                    break
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        return None, f"Speed test unavailable: {exc}"

    elapsed = max(0.001, time.perf_counter() - started)
    if total_bytes < 16384:
        return None, "Speed test returned insufficient data."
    mbps = (total_bytes * 8.0) / elapsed / 1_000_000.0
    return round(mbps, 2), (
        "LAN internet download (measured from this PC; ping measured directly on Fire TV)"
    )


def run_network_diagnostics(
    adb: AdbClient,
    packages: Sequence[PackageInfo] = (),
    *,
    run_speed_test: bool = True,
    progress: Optional[Callable[[str], None]] = None,
) -> NetworkReport:
    """Measure VPN/DNS, Fire TV ping latencies, download speed, and video limits."""
    if progress:
        progress("Checking VPN tunnel, DNS servers and router gateway\u2026")
    vpn = detect_vpn_status(adb, packages)

    pings: List[PingResult] = []
    for host, label in PING_TARGETS:
        if progress:
            progress(f"Pinging {label} ({host}) from Fire TV\u2026")
        res = adb.shell(f"ping -c 4 -W 2 {host}", timeout=20)
        pings.append(parse_ping_output(res.combined, host, label))

    download_mbps: Optional[float] = None
    download_source = "Speed test skipped."
    error = ""
    if run_speed_test:
        if progress:
            progress("Measuring internet download speed (bounded 6s test)\u2026")
        download_mbps, source_msg = _measure_pc_download_mbps()
        download_source = source_msg
        if download_mbps is None:
            error = source_msg

    valid_avgs = [p.avg_ms for p in pings if p.avg_ms is not None]
    avg_ping = round(sum(valid_avgs) / len(valid_avgs), 1) if valid_avgs else None
    video_formats = evaluate_video_formats(download_mbps, avg_ping)

    best_video = "Unknown"
    if download_mbps is not None:
        supported = [v.format_name for v in video_formats if v.supported]
        best_video = supported[0] if supported else "Constrained (< 3 Mbps)"

    return NetworkReport(
        pings=pings,
        download_mbps=download_mbps,
        download_source=download_source,
        gateway_ip=vpn.gateway_ip,
        dns_servers=list(vpn.dns_servers),
        vpn=vpn,
        video_formats=video_formats,
        best_video_label=best_video,
        error=error,
    )


# --------------------------------------------------------- Fix My Buffering
@dataclass
class BufferingDiagnosis:
    health_score: int
    grade: str
    telemetry: LiveTelemetry
    animation_scale: str
    stoppable_apps: List[str] = field(default_factory=list)
    whitelisted_protected: List[str] = field(default_factory=list)
    pings: List[PingResult] = field(default_factory=list)
    findings: List[str] = field(default_factory=list)
    recommendations: List[str] = field(default_factory=list)


def _health_grade(score: int) -> str:
    if score >= 90:
        return "Excellent"
    if score >= 75:
        return "Good"
    if score >= 55:
        return "Fair"
    return "Needs Tuning"


def diagnose_buffering(
    adb: AdbClient,
    snapshot: Optional[DeviceSnapshot],
    packages: Sequence[PackageInfo],
    whitelist: Sequence[str],
    *,
    run_pings: bool = True,
) -> BufferingDiagnosis:
    """Diagnose buffering causes on a Fire TV Cube and score device health."""
    telemetry = collect_live_telemetry(adb, packages)
    tweaks = cleaner.read_device_tweaks(adb)
    anim_scale = tweaks.window_animation_scale or ""

    protected_set = set(whitelist) | set(KNOWN_VPN_PACKAGES.keys())
    stoppable_apps: List[str] = []
    whitelisted_protected: List[str] = []
    for pkg in packages:
        if pkg.is_system or not pkg.enabled or pkg.stopped or pkg.uninstalled_for_user:
            continue
        assessment = risk.classify(pkg, snapshot)
        if assessment.level == risk.RED:
            continue
        if pkg.name in protected_set:
            whitelisted_protected.append(pkg.name)
            continue
        stoppable_apps.append(pkg.name)

    pings: List[PingResult] = []
    if run_pings:
        for host, label in (PING_TARGETS[0], PING_TARGETS[2]):
            res = adb.shell(f"ping -c 4 -W 2 {host}", timeout=18)
            pings.append(parse_ping_output(res.combined, host, label))

    score = 100
    findings: List[str] = []
    recommendations: List[str] = []

    free_bytes = telemetry.storage_avail_bytes
    if free_bytes > 0:
        if free_bytes < 500 * 1024 * 1024:
            score -= 25
            findings.append(f"Critically low storage: {human_bytes(free_bytes)} free.")
            recommendations.append("Trim caches and delete leftover APKs/large files in Storage.")
        elif free_bytes < 1024 * 1024 * 1024:
            score -= 15
            findings.append(f"Low free storage: {human_bytes(free_bytes)} free (< 1 GB).")
            recommendations.append("Run Fix My Buffering to trim caches and reclaim space.")

    avail_ram_mb = telemetry.ram_avail_kb / 1024.0 if telemetry.ram_avail_kb else 0.0
    if telemetry.ram_total_kb > 0:
        if avail_ram_mb < 200:
            score -= 20
            findings.append(f"Very low available RAM: {avail_ram_mb:.0f} MB free.")
            recommendations.append("Force-stop idle background apps to free memory.")
        elif avail_ram_mb < 350:
            score -= 10
            findings.append(f"Low available RAM: {avail_ram_mb:.0f} MB free.")
            recommendations.append("Consider closing background streaming apps.")

    if telemetry.wifi_rssi_dbm is not None and telemetry.wifi_rssi_dbm < -70:
        score -= 15
        findings.append(
            f"Weak Wi-Fi signal ({telemetry.wifi_rssi_dbm} dBm"
            + (f", {telemetry.wifi_link_mbps} Mbps" if telemetry.wifi_link_mbps else "")
            + ")."
        )
        recommendations.append("Move closer to your router, use 5 GHz Wi-Fi, or Ethernet.")

    for ping in pings:
        if ping.loss_pct is not None and ping.loss_pct > 0:
            score -= 15
            findings.append(
                f"Packet loss to {ping.label} ({ping.host}): {ping.loss_pct:.0f}%."
            )
            recommendations.append("Restart your router/modem or switch to Ethernet to stop drops.")
            break
        if ping.avg_ms is not None and ping.avg_ms > 80:
            score -= 10
            findings.append(f"High ping to {ping.label} ({ping.avg_ms:.1f} ms).")
            recommendations.append("Check VPN server distance or network congestion.")
            break

    try:
        anim_val = float(anim_scale) if anim_scale else 1.0
    except ValueError:
        anim_val = 1.0
    if anim_val >= 1.0:
        score -= 5
        findings.append(f"Default UI animation speed ({anim_scale or '1.0'}x).")
        recommendations.append("Optional: set UI animation scales to 0.5x for snappier menus.")

    if len(stoppable_apps) > 5:
        score -= 10
        findings.append(
            f"{len(stoppable_apps)} active non-whitelisted background user app(s)."
        )
        recommendations.append("Run Fix My Buffering or Boost RAM to stop idle apps.")

    if not findings:
        findings.append("No major buffering bottlenecks detected on the Fire TV Cube.")
        recommendations.append("Everything looks healthy — keep VPN/favorite apps whitelisted.")

    score = max(0, min(100, score))
    return BufferingDiagnosis(
        health_score=score,
        grade=_health_grade(score),
        telemetry=telemetry,
        animation_scale=anim_scale,
        stoppable_apps=stoppable_apps,
        whitelisted_protected=whitelisted_protected,
        pings=pings,
        findings=findings,
        recommendations=recommendations,
    )


@dataclass
class BufferingFixResult:
    ram_before_kb: int = 0
    ram_after_kb: int = 0
    storage_before_bytes: Optional[int] = None
    storage_after_bytes: Optional[int] = None
    cache_result: Optional[OperationResult] = None
    stopped_apps: List[Tuple[str, bool]] = field(default_factory=list)
    skipped_whitelisted: List[str] = field(default_factory=list)
    tweak_results: List[cleaner.TweakResult] = field(default_factory=list)
    summary: str = ""


def run_fix_my_buffering(
    controller,
    whitelist: Sequence[str],
    *,
    trim_caches: bool = True,
    stop_background: bool = True,
    speed_boost: bool = False,
    batch_id: str = "",
) -> BufferingFixResult:
    """One-click buffering optimizer: trims caches, stops idle apps, optional 0.5x."""
    adb: AdbClient = controller.adb
    _, ram_before = _parse_meminfo(adb.shell_stdout("cat /proc/meminfo", timeout=12))
    storage_before = controller.measure_storage().get("available")

    protected_set = set(whitelist) | set(KNOWN_VPN_PACKAGES.keys())
    candidates: List[str] = []
    skipped_whitelisted: List[str] = []

    for pkg in controller.current_packages():
        if pkg.is_system or not pkg.enabled or pkg.stopped or pkg.uninstalled_for_user:
            continue
        assessment = controller.assessment(pkg.name)
        if assessment.level == risk.RED:
            continue
        if pkg.name in protected_set:
            skipped_whitelisted.append(pkg.name)
            continue
        candidates.append(pkg.name)

    cache_result = None
    if trim_caches:
        cache_result = controller.trim_caches(batch_id=batch_id)

    stopped_apps: List[Tuple[str, bool]] = []
    if stop_background and candidates:
        stopped_apps = controller.stop_background_apps(candidates, batch_id=batch_id)

    tweak_results: List[cleaner.TweakResult] = []
    if speed_boost:
        tweak_results = cleaner.apply_device_tweaks(
            adb,
            controller.operations,
            controller.snapshot,
            animation_scale="0.5",
            batch_id=batch_id,
        )

    _, ram_after = _parse_meminfo(adb.shell_stdout("cat /proc/meminfo", timeout=12))
    storage_after = controller.measure_storage().get("available")

    parts: List[str] = []
    if cache_result is not None:
        parts.append("caches trimmed" if cache_result.verified else "cache trim unverified")
    if stopped_apps:
        ok_count = sum(1 for _name, ok in stopped_apps if ok)
        parts.append(f"stopped {ok_count}/{len(stopped_apps)} app(s)")
    if skipped_whitelisted:
        parts.append(f"protected {len(skipped_whitelisted)} whitelisted/VPN app(s)")
    if tweak_results:
        tw_ok = sum(1 for t in tweak_results if t.verified)
        parts.append(f"0.5x animations ({tw_ok}/{len(tweak_results)} verified)")
    if ram_before and ram_after:
        delta_mb = (ram_after - ram_before) / 1024.0
        parts.append(f"RAM {ram_before / 1024:.0f} MB \u2192 {ram_after / 1024:.0f} MB ({delta_mb:+.0f} MB)")
    if storage_before is not None and storage_after is not None:
        reclaimed = max(0, storage_after - storage_before)
        parts.append(f"storage reclaimed {human_bytes(reclaimed)}")

    return BufferingFixResult(
        ram_before_kb=ram_before,
        ram_after_kb=ram_after,
        storage_before_bytes=storage_before,
        storage_after_bytes=storage_after,
        cache_result=cache_result,
        stopped_apps=stopped_apps,
        skipped_whitelisted=skipped_whitelisted,
        tweak_results=tweak_results,
        summary="; ".join(parts) or "No optimization steps were requested.",
    )


# ------------------------------------ /sdcard leftover APK & large file scan
@dataclass
class StorageJunkItem:
    path: str
    name: str
    folder: str
    size_bytes: int
    category: str


def validate_safe_sdcard_path(path: str) -> bool:
    """Strictly allow deletion only of regular files inside ``/sdcard/...``."""
    raw = (path or "").strip()
    if not raw:
        return False
    if any(ch in _FORBIDDEN_PATH_CHARS for ch in raw):
        return False
    if ".." in raw.split("/"):
        return False
    if raw.endswith("/"):
        return False
    allowed_prefixes = ("/sdcard/", "/storage/emulated/0/")
    if not raw.startswith(allowed_prefixes):
        return False
    # Reject root folder paths themselves.
    normalized = raw.rstrip("/")
    protected_roots = set(SAFE_SCAN_DIRS) | {
        "/sdcard",
        "/storage/emulated/0",
        "/sdcard/Android",
        "/sdcard/Android/data",
        "/sdcard/Android/obb",
        "/storage/emulated/0/Android",
        "/storage/emulated/0/Android/data",
        "/storage/emulated/0/Android/obb",
    }
    if normalized in protected_roots:
        return False
    # Must be at least inside a subdirectory of /sdcard/
    if normalized.startswith("/sdcard/"):
        rel = normalized[len("/sdcard/"):]
    else:
        rel = normalized[len("/storage/emulated/0/"):]
    if not rel or rel.startswith("Android/"):
        return False
    return True


def _classify_storage_file(name: str, folder: str, size_bytes: int, min_large_bytes: int) -> str:
    lowered = name.lower()
    if lowered.endswith(".apk"):
        return "Leftover APK"
    if lowered.endswith((".xapk", ".apkm", ".apks")):
        return "Leftover XAPK"
    if lowered.endswith(".zip") and folder in ("/sdcard/Download", "/sdcard/Downloader"):
        return "Leftover Archive"
    if size_bytes >= min_large_bytes:
        return "Large File"
    return ""


def scan_storage_junk(
    adb: AdbClient,
    min_large_mb: int = 50,
    scan_dirs: Sequence[str] = SAFE_SCAN_DIRS,
) -> List[StorageJunkItem]:
    """Scan safe ``/sdcard`` user folders for leftover APKs, XAPKs and large files."""
    min_large_bytes = max(1, int(min_large_mb)) * 1024 * 1024
    items: List[StorageJunkItem] = []
    seen_paths = set()

    for folder in scan_dirs:
        if not folder.startswith(("/sdcard/", "/storage/emulated/0/")):
            continue
        res = adb.run(["shell", "ls", "-la", folder], timeout=20)
        if not res.ok:
            continue
        for raw_line in res.stdout.splitlines():
            line = raw_line.strip()
            match = _LS_FILE_RE.match(line)
            if not match:
                continue
            size_bytes = int(match.group(2))
            name = match.group(4).strip()
            if name in (".", "..") or " -> " in name:
                continue
            full_path = f"{folder.rstrip('/')}/{name}"
            if full_path in seen_paths or not validate_safe_sdcard_path(full_path):
                continue
            category = _classify_storage_file(name, folder, size_bytes, min_large_bytes)
            if not category:
                continue
            seen_paths.add(full_path)
            items.append(StorageJunkItem(
                path=full_path,
                name=name,
                folder=folder,
                size_bytes=size_bytes,
                category=category,
            ))

    items.sort(key=lambda item: item.size_bytes, reverse=True)
    return items


def delete_storage_files(
    adb: AdbClient,
    operations: Optional[DeviceOperations],
    snapshot: Optional[DeviceSnapshot],
    file_paths: Sequence[str],
    batch_id: str = "",
) -> List[Tuple[str, bool, str]]:
    """Safely delete validated ``/sdcard`` files and verify each removal."""
    results: List[Tuple[str, bool, str]] = []
    for path in file_paths:
        if not validate_safe_sdcard_path(path):
            detail = "Rejected unsafe path outside allowed /sdcard user folders."
            results.append((path, False, detail))
            if operations is not None:
                operations.record_custom(
                    package=path,
                    label=path.rsplit("/", 1)[-1] or path,
                    action="delete-file",
                    command="(rejected before adb)",
                    return_code=-1,
                    output=detail,
                    verified=False,
                    verification_detail=detail,
                    recovery="Nothing was deleted.",
                    snapshot=snapshot,
                    batch_id=batch_id,
                )
            continue

        rm_res = adb.run(["shell", "rm", "-f", "--", path], timeout=20)
        check_res = adb.run(["shell", "ls", "-d", "--", path], timeout=12)
        verified = rm_res.ok and (not check_res.ok)
        detail = (
            "File deleted and verified gone."
            if verified else
            (f"Delete could not be verified: {rm_res.summary(160)}"
             if not rm_res.ok else "File still appears on device after rm.")
        )
        results.append((path, verified, detail))
        if operations is not None:
            operations.record_custom(
                package=path,
                label=path.rsplit("/", 1)[-1] or path,
                action="delete-file",
                command=rm_res.command,
                return_code=rm_res.returncode,
                output=rm_res.summary(240),
                verified=verified,
                verification_detail=detail,
                recovery="Re-download the file if needed later.",
                snapshot=snapshot,
                batch_id=batch_id,
            )
    return results
