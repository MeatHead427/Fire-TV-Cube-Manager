"""Non-intrusive local-network discovery for a Fire TV Cube.

We only ever do three harmless things:
  1. read the Windows routing/ARP tables (no traffic at all),
  2. open a TCP connection to the ADB port (5555) of nearby addresses,
  3. ask the already-running adb server for mDNS-registered debug services.

No credentials are guessed, nothing on the network is modified, and no packet is
sent anywhere except a plain TCP handshake on the ADB port.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import logging
import os
import re
import socket
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
DEFAULT_ADB_PORT = 5555
MAX_SCAN_ADDRESSES = 4096

#: Adapter names that are almost certainly virtual (VirtualBox, Hyper-V, VPN...).
_VIRTUAL_HINTS = (
    "virtualbox", "vmware", "hyper-v", "vethernet", "loopback", "tap-", "tun",
    "wireguard", "zerotier", "tailscale", "npcap", "bluetooth",
)

#: Amazon Technologies OUI prefixes. Used *only* as a soft hint - never as proof.
_AMAZON_OUI = (
    "00-1A-22", "0C-47-C9", "10-40-F3", "18-74-2E", "1C-12-B0", "28-EF-01",
    "34-D2-70", "38-F7-3D", "40-B4-CD", "44-65-0D", "4C-EF-C0", "50-DC-E7",
    "5C-41-52", "68-37-E9", "68-54-71", "6C-56-97", "74-C2-46", "78-E1-03",
    "84-D6-D0", "88-71-E5", "9C-8E-99", "A0-02-DC", "AC-63-BE", "B4-7C-9C",
    "C8-2A-C3", "F0-27-2D", "F0-81-73", "FC-65-DE",
)


@dataclass
class NetworkInterface:
    name: str
    address: str
    prefix: int
    is_virtual: bool = False

    @property
    def network(self) -> ipaddress.IPv4Network:
        return ipaddress.IPv4Network(f"{self.address}/{self.prefix}", strict=False)

    def describe(self) -> str:
        kind = "virtual adapter" if self.is_virtual else "network adapter"
        return f"{self.address}/{self.prefix} ({self.name}, {kind})"


@dataclass
class ArpEntry:
    ip: str
    mac: str


@dataclass
class HostCandidate:
    ip: str
    port: int = DEFAULT_ADB_PORT
    adb_port_open: bool = False
    mac: str = ""
    interface: str = ""
    on_virtual_adapter: bool = False
    amazon_hint: bool = False
    source: str = "scan"

    @property
    def target(self) -> str:
        return f"{self.ip}:{self.port}"

    def score(self) -> int:
        score = 0
        if self.adb_port_open:
            score += 100
        if self.amazon_hint:
            score += 25
        if self.mac:
            score += 5
        if not self.on_virtual_adapter:
            score += 10
        if self.source in ("arp", "mdns"):
            score += 3
        return score

    def describe(self) -> str:
        bits = [self.target]
        bits.append("ADB port open" if self.adb_port_open else "ADB port closed")
        if self.mac:
            bits.append(self.mac)
        if self.amazon_hint:
            bits.append("Amazon MAC prefix")
        if self.on_virtual_adapter:
            bits.append("virtual adapter")
        return "  |  ".join(bits)


def _run_hidden(command: Sequence[str], timeout: float = 12) -> str:
    try:
        done = subprocess.run(
            list(command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            stdin=subprocess.DEVNULL,
        )
        return (done.stdout or "") + (done.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.debug("helper %s failed: %s", command, exc)
        return ""


def _mask_to_prefix(mask: str) -> Optional[int]:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return None


def local_interfaces() -> List[NetworkInterface]:
    """Parse ``ipconfig`` output so link-local and virtual adapters are known."""
    text = _run_hidden(["ipconfig"])
    interfaces: List[NetworkInterface] = []
    current_name = ""
    pending_address: Optional[str] = None

    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped:
            continue
        # Adapter header lines are not indented and end with a colon.
        if raw[:1] not in (" ", "\t") and stripped.endswith(":") and len(stripped) < 120:
            current_name = stripped.rstrip(":").strip()

        match = re.search(r"IPv4 Address[^:]*:\s*([0-9.]+)", stripped)
        if match:
            pending_address = match.group(1)
            continue

        match = re.search(r"Subnet Mask[^:]*:\s*([0-9.]+)", stripped)
        if match and pending_address:
            prefix = _mask_to_prefix(match.group(1))
            if prefix is not None:
                name = current_name or "adapter"
                lowered = name.lower()
                virtual = (
                    any(hint in lowered for hint in _VIRTUAL_HINTS)
                    or pending_address.startswith("169.254.")
                    or pending_address.startswith("127.")
                )
                interfaces.append(NetworkInterface(name, pending_address, prefix, virtual))
            pending_address = None

    unique: List[NetworkInterface] = []
    seen = set()
    for iface in interfaces:
        key = (iface.address, iface.prefix)
        if key not in seen:
            seen.add(key)
            unique.append(iface)
    return unique
def primary_interfaces() -> List[NetworkInterface]:
    """Real (non-virtual) adapters, smallest subnet first (fastest to scan)."""
    interfaces = local_interfaces()
    usable = [i for i in interfaces if not i.is_virtual]
    return sorted(usable, key=lambda i: i.network.num_addresses)


def arp_table() -> List[ArpEntry]:
    """Known neighbours from the Windows ARP cache (no network traffic)."""
    text = _run_hidden(["arp", "-a"])
    entries: List[ArpEntry] = []
    for line in text.splitlines():
        match = re.match(
            r"^\s*(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9A-Fa-f]{2}(?:[-:][0-9A-Fa-f]{2}){5})",
            line,
        )
        if match:
            entries.append(ArpEntry(match.group(1), match.group(2).upper().replace(":", "-")))
    return entries


def is_amazon_oui(mac: str) -> bool:
    prefix = (mac or "").upper().replace(":", "-")[:8]
    return prefix in _AMAZON_OUI


def interface_for_ip(ip: str, interfaces: Iterable[NetworkInterface]) -> Optional[NetworkInterface]:
    try:
        address = ipaddress.IPv4Address(ip)
    except ValueError:
        return None
    for iface in interfaces:
        if address in iface.network:
            return iface
    return None


def _addresses_for(iface: NetworkInterface, cap: int = MAX_SCAN_ADDRESSES) -> List[str]:
    net = iface.network
    hosts = list(net.hosts())
    own = ipaddress.IPv4Address(iface.address)
    if len(hosts) > cap:
        base = ipaddress.IPv4Address(int(own) & 0xFFFFFF00)
        window = ipaddress.IPv4Network(f"{base}/24", strict=False)
        hosts = [h for h in window.hosts() if h != own]
    else:
        hosts = [h for h in hosts if h != own]
    return [str(h) for h in hosts]


def tcp_probe(ip: str, port: int = DEFAULT_ADB_PORT, timeout: float = 0.45) -> bool:
    """True when a TCP connection to ``ip:port`` is accepted."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            return sock.connect_ex((ip, port)) == 0
    except OSError:
        return False


def mdns_adb_services(adb_runner: Optional[Callable[[], str]] = None) -> List[Tuple[str, int, str]]:
    """Ask the local adb server for mDNS debug services (best effort).

    Returns ``[(ip, port, name)]``. Most Fire OS builds do not advertise over
    mDNS, so an empty list is completely normal and not an error.
    """
    if adb_runner is None:
        return []
    try:
        output = adb_runner() or ""
    except Exception as exc:  # pragma: no cover - defensive
        log.debug("mdns query failed: %s", exc)
        return []
    found: List[Tuple[str, int, str]] = []
    for raw in output.splitlines():
        line = raw.strip()
        if "_adb" not in line:
            continue
        match = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})", line)
        name = line.split()[0] if line.split() else "adb-service"
        if match:
            found.append((match.group(1), int(match.group(2)), name))
    return found

def scan_network(
    ports: Sequence[int] = (DEFAULT_ADB_PORT,),
    timeout: float = 0.45,
    workers: int = 192,
    progress: Optional[Callable[[int, int, str], None]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> List[HostCandidate]:
    """Scan the local subnet(s) for hosts that answer on the ADB port.

    The ARP cache is inspected first (instant, zero traffic), then a bounded
    concurrent sweep of the real subnet is performed.
    """
    interfaces = local_interfaces()
    real = [i for i in interfaces if not i.is_virtual]
    scan_ifaces = real or interfaces

    arp = arp_table()
    arp_by_ip: Dict[str, ArpEntry] = {entry.ip: entry for entry in arp}
    results: Dict[str, HostCandidate] = {}

    def note_ip(ip: str, source: str) -> HostCandidate:
        iface = interface_for_ip(ip, interfaces)
        entry = arp_by_ip.get(ip)
        candidate = HostCandidate(
            ip=ip,
            mac=entry.mac if entry else "",
            amazon_hint=is_amazon_oui(entry.mac) if entry else False,
            interface=iface.name if iface else "",
            on_virtual_adapter=bool(iface and iface.is_virtual),
            source=source,
        )
        results[ip] = candidate
        return candidate

    # 1) ARP cache - instant and also yields MAC based Amazon hints.
    arp_targets: List[str] = []
    for entry in arp:
        try:
            addr = ipaddress.IPv4Address(entry.ip)
        except ValueError:
            continue
        if addr.is_multicast or addr.is_loopback or addr.is_unspecified or entry.ip.endswith(".255"):
            continue
        iface = interface_for_ip(entry.ip, interfaces)
        if iface is not None and entry.ip == str(iface.network.broadcast_address):
            continue
        note_ip(entry.ip, "arp")
        if iface is not None and not iface.is_virtual:
            arp_targets.append(entry.ip)

    # 2) Probe ARP-cached local hosts first, then bounded sweep of the real subnet(s).
    subnet_targets: List[str] = []
    for iface in scan_ifaces:
        subnet_targets.extend(_addresses_for(iface))
    targets = list(dict.fromkeys(arp_targets + subnet_targets))
    total = len(targets)
    done = 0
    if progress:
        progress(0, total, "Checking addresses\u2026")

    def probe(ip: str) -> Optional[str]:
        for port in ports:
            if tcp_probe(ip, port, timeout):
                return f"{ip}:{port}"
        return None

    if targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(8, min(workers, 256))) as pool:
            futures = {pool.submit(probe, ip): ip for ip in targets}
            for future in concurrent.futures.as_completed(futures):
                done += 1
                if should_stop and should_stop():
                    for pending in futures:
                        pending.cancel()
                    break
                ip = futures[future]
                try:
                    hit = future.result()
                except Exception:  # pragma: no cover - defensive
                    hit = None
                if hit:
                    candidate = results.get(ip) or note_ip(ip, "scan")
                    candidate.adb_port_open = True
                    candidate.port = int(hit.split(":")[1])
                if progress and (done % 16 == 0 or done == total):
                    progress(min(done, total), total, "Checking addresses\u2026")

    return sorted(results.values(), key=lambda c: (-c.score(), c.ip))


def discover_hosts(
    progress: Optional[Callable[[int, int, str], None]] = None,
    adb_mdns_runner: Optional[Callable[[], str]] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> List[HostCandidate]:
    """Full discovery pass, ordered with the most promising host first."""
    candidates = scan_network(progress=progress, should_stop=should_stop)

    for ip, port, _name in mdns_adb_services(adb_mdns_runner):
        existing = next((c for c in candidates if c.ip == ip), None)
        if existing is None:
            iface = interface_for_ip(ip, local_interfaces())
            candidates.append(
                HostCandidate(
                    ip=ip,
                    port=port,
                    adb_port_open=True,
                    interface=iface.name if iface else "",
                    on_virtual_adapter=bool(iface and iface.is_virtual),
                    source="mdns",
                )
            )
        else:
            existing.adb_port_open = True
            existing.port = port
            if existing.source == "scan":
                existing.source = "mdns"

    candidates.sort(key=lambda c: (-c.score(), c.ip))
    return candidates
