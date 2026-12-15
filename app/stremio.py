"""Stremio domain support: detection, add-on inventory, Torrentio, cleanup planning.

Everything here is evidence-bound:

* detection reads Android's own package data;
* the add-on inventory comes from the prefs file inside a **user-confirmed**
  ``adb backup`` (the app is not debuggable, so its private data is otherwise
  unreadable) or from the owner's guided input - never from a guess;
* Torrentio is verified by fetching its real manifest and by parsing the
  configuration segment of the add-on URL it was installed with;
* secrets (``authKey``, debrid API keys) are redacted before anything is logged,
  displayed or written to a report.
"""

from __future__ import annotations

import io
import json
import logging
import re
import tarfile
import time
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

PACKAGE = "com.stremio.one"
MAIN_ACTIVITY = "com.stremio.one/com.stremio.tv.MainActivity"
TORRENTIO_HOST = "torrentio.strem.fun"
TORRENTIO_ID = "com.stremio.torrentio.addon"
USER_AGENT = "FireTVCubeManager/1.5 (+stremio-verification)"

#: Configuration tokens Torrentio (and similar stream add-ons) use for paid
#: debrid services.  Their presence means an optional paid integration is wired
#: up - not that the add-on itself is paid-only.
DEBRID_TOKENS = ("realdebrid", "alldebrid", "premiumize", "debridlink",
                 "easydebrid", "offcloud", "torbox", "putio", "highway")

#: Add-ons whose *only* purpose is a subscription streaming service.  A service's
#: Android app is never one of these; these are Stremio catalog/stream add-ons.
PAID_ONLY_HINTS = {
    "netflix": "Netflix subscription",
    "disneyplus": "Disney+ subscription",
    "disney.plus": "Disney+ subscription",
    "primevideo": "Prime Video subscription",
    "prime.video": "Prime Video subscription",
    "hbo": "HBO Max subscription",
    "hmax": "HBO Max subscription",
    "appletv": "Apple TV+ subscription",
    "paramountplus": "Paramount+ subscription",
    "peacock": "Peacock subscription",
    "hulu": "Hulu subscription",
}

#: Components Stremio itself needs; they are never offered for removal.
CORE_IDS = ("com.linvo.cinemeta", "org.stremio.localFiles", "org.stremio.OpenSubtitles",
            "com.stremio.opensubtitles", "org.stremio.vodo")

_MANIFEST_RE = re.compile(r"https?://[^\s\"'<>,)]+/manifest\.json", re.IGNORECASE)
_VERSION_RE = re.compile(r"versionName=([^\s\r\n]+)")
_CODE_RE = re.compile(r"versionCode=(\d+)")
_TARGET_RE = re.compile(r"targetSdk=(\d+)")
_MIN_RE = re.compile(r"minSdk=(\d+)")


# --------------------------------------------------------------------- detection
@dataclass
class StremioInstall:
    installed: bool = False
    version: str = ""
    version_code: int = 0
    min_sdk: int = 0
    target_sdk: int = 0
    abi: str = ""
    enabled: bool = False
    allow_backup: bool = False
    data_dir: str = ""
    installer: str = ""
    activity: str = ""
    first_install: str = ""
    error: str = ""

    @property
    def compatible(self) -> bool:
        """Fire OS 7 here is API 28; a package needing more cannot run."""
        return not self.min_sdk or self.min_sdk <= 28

    @property
    def backup_supported(self) -> bool:
        return self.installed and self.allow_backup

    def summary(self) -> str:
        if self.error:
            return self.error
        if not self.installed:
            return f"Stremio ({PACKAGE}) is not installed on this device."
        return (f"Stremio {self.version or 'unknown version'} "
                f"(code {self.version_code or '?'}, targetSdk {self.target_sdk or '?'}, "
                f"{self.abi or 'unknown ABI'}) is installed and "
                f"{'enabled' if self.enabled else 'disabled'}.")


def parse_package_dump(text: str) -> Dict[str, str]:
    """Read the fields we care about out of ``dumpsys package``."""
    data: Dict[str, str] = {}
    for key, pattern in (("version", _VERSION_RE), ("version_code", _CODE_RE),
                         ("target_sdk", _TARGET_RE), ("min_sdk", _MIN_RE)):
        match = pattern.search(text or "")
        if match:
            data[key] = match.group(1)
    flag_line = re.search(r"flags=\[([^\]]*)\]", text or "")
    if flag_line:
        data["flags"] = flag_line.group(1)
    for key, pattern in (("abi", r"primaryCpuAbi=([^\s]+)"),
                         ("data_dir", r"dataDir=([^\s]+)"),
                         ("installer", r"installerPackageName=([^\s]+)"),
                         ("first_install", r"firstInstallTime=([^\r\n]+)"),
                         ("enabled", r"enabled=(\d)")):
        match = re.search(pattern, text or "")
        if match:
            data[key] = match.group(1).strip()
    return data


def detect(client) -> StremioInstall:
    """Read the installed Stremio straight from the package manager."""
    install = StremioInstall()
    if not getattr(client, "serial", ""):
        install.error = "No device is connected."
        return install
    listing = client.shell(f"pm list packages {PACKAGE}", timeout=45)
    names = {line.strip().replace("package:", "")
             for line in (listing.stdout or "").splitlines() if line.strip()}
    if PACKAGE not in names:
        return install
    install.installed = True
    dump = client.shell(f"dumpsys package {PACKAGE}", timeout=90)
    data = parse_package_dump(dump.stdout or "")
    install.version = data.get("version", "")
    install.version_code = int(data.get("version_code", "0") or 0)
    install.min_sdk = int(data.get("min_sdk", "0") or 0)
    install.target_sdk = int(data.get("target_sdk", "0") or 0)
    install.abi = data.get("abi", "")
    install.data_dir = data.get("data_dir", "")
    install.installer = data.get("installer", "")
    install.first_install = data.get("first_install", "")
    install.allow_backup = "ALLOW_BACKUP" in data.get("flags", "")
    install.enabled = data.get("enabled", "0") == "0"   # 0 = enabled, 3 = disabled
    resolved = client.shell(
        f"cmd package resolve-activity --brief {PACKAGE}", timeout=45).stdout or ""
    for line in resolved.splitlines():
        if "/" in line and PACKAGE in line:
            install.activity = line.strip()
    if not install.activity:
        install.activity = MAIN_ACTIVITY
    return install


def is_running(client) -> bool:
    return bool(client.shell(f"pidof {PACKAGE}", timeout=20).stdout.strip())


def launch(client, wait_seconds: float = 20.0) -> Tuple[bool, str]:
    """Start Stremio's TV activity and confirm it is really running."""
    if is_running(client):
        return True, "Stremio is already running."
    started = client.shell(f"am start -W -n {MAIN_ACTIVITY}", timeout=90)
    text = (started.stdout or "") + (started.stderr or "")
    if "Error" in text or started.returncode not in (0, None):
        return False, f"The launch request was rejected: {text.strip()[:200]}"
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if is_running(client):
            status = re.search(r"Status:\s*(\w+)", text)
            return True, (f"Stremio is running "
                          f"(launch status: {status.group(1) if status else 'started'}).")
        time.sleep(1.0)
    return False, "Android accepted the launch request but Stremio is not running."




# --------------------------------------------------------------- backup handling
BACKUP_MAGIC = b"ANDROID BACKUP"


def read_backup_header(path: Path) -> Tuple[bool, int, str, str]:
    """(ok, compressed, encryption, error) from an ``adb backup`` archive."""
    try:
        with open(Path(path), "rb") as handle:
            head = handle.read(4096)
    except OSError as exc:
        return False, 0, "", f"The backup file could not be read: {exc}"
    if not head.startswith(BACKUP_MAGIC):
        return False, 0, "", ("The file is not an Android backup (no ANDROID BACKUP "
                              "header); the device probably refused the request.")
    lines = head.split(b"\n", 4)
    if len(lines) < 4:
        return False, 0, "", "The backup header is incomplete."
    try:
        version = int(lines[1].strip() or b"1")
    except ValueError:
        version = 1
    compressed = lines[2].strip() == b"1"
    encryption = lines[3].strip().decode("ascii", "replace") or "none"
    if version not in (1, 2, 3, 4, 5):
        return False, 0, encryption, f"Unexpected backup version {version}."
    return True, 1 if compressed else 0, encryption, ""


def backup_payload(path: Path) -> Optional[bytes]:
    """The tar payload of an ``adb backup`` file (decompressed when needed)."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    marker = data.find(BACKUP_MAGIC)
    for _ in range(4):                       # magic, version, compression, encryption
        if marker == -1:
            return None
        marker = data.find(b"\n", marker + 1)
    if marker == -1:
        return None
    payload = data[marker + 1:]
    ok, compressed, _encryption, _error = read_backup_header(path)
    if ok and compressed:
        try:
            return zlib.decompress(payload)
        except zlib.error:
            return payload
    return payload


def prefs_documents(payload: bytes) -> List[Tuple[str, str]]:
    """``(member name, text)`` for every XML document inside the backup tar."""
    documents: List[Tuple[str, str]] = []
    try:
        with tarfile.open(fileobj=io.BytesIO(payload)) as archive:
            for member in archive:
                if not member.isfile() or not member.name.endswith(".xml"):
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    continue
                documents.append((member.name,
                                  extracted.read().decode("utf-8", "replace")))
                if len(documents) >= 200:
                    break
    except (tarfile.TarError, OSError, EOFError):
        return []
    return documents


def extract_addon_urls(documents: Iterable[str]) -> List[str]:
    """Every add-on manifest URL found in the preference documents."""
    urls: List[str] = []
    for text in documents:
        for match in _MANIFEST_RE.finditer(text or ""):
            url = match.group(0).rstrip("\\/\"'")
            if url not in urls:
                urls.append(url)
    return urls


DEBRID_VALUE_RE = re.compile(
    r"\b(" + "|".join(DEBRID_TOKENS) + r")=([^|/\"'&\s]+)", re.IGNORECASE)
AUTH_KEY_RE = re.compile(
    r'((?:authKey|auth_key|token|api[_-]?key)"?\s*[:=]\s*"?)([^"<\s&]+)', re.IGNORECASE)
AUTH_XML_RE = re.compile(
    r'(name="(?:authKey|auth_key|token|api[_-]?key)"[^>]*>)([^<]+)', re.IGNORECASE)


def redact(text: str) -> str:
    """Remove debrid API keys and account tokens from anything printable."""
    cleaned = DEBRID_VALUE_RE.sub(lambda m: f"{m.group(1)}=<redacted>", text or "")
    cleaned = AUTH_XML_RE.sub(lambda m: f"{m.group(1)}<redacted>", cleaned)
    return AUTH_KEY_RE.sub(lambda m: f"{m.group(1)}<redacted>", cleaned)


def debrid_providers(url: str) -> List[str]:
    """Paid debrid providers wired into an add-on URL's configuration segment."""
    found: List[str] = []
    for match in DEBRID_VALUE_RE.finditer(url or ""):
        name = match.group(1).lower()
        if name not in found:
            found.append(name)
    return found


def addon_base(url: str) -> str:
    return (url or "").split("#")[0].replace("/manifest.json", "").rstrip("/")


def addon_host(url: str) -> str:
    match = re.match(r"https?://([^/:]+)", url or "")
    return match.group(1).lower() if match else ""


def is_torrentio(url: str) -> bool:
    return TORRENTIO_HOST in addon_host(url) or "torrentio" in (url or "").lower()


# ------------------------------------------------------------------- add-on data
CATEGORIES = ("free", "optional-paid", "paid-only", "core", "unknown")


@dataclass
class AddonRow:
    addon_id: str = ""
    name: str = ""
    version: str = ""
    url: str = ""              # redacted, safe to display and store
    host: str = ""
    resources: List[str] = field(default_factory=list)
    types: List[str] = field(default_factory=list)
    category: str = "unknown"
    reason: str = ""
    debrid: List[str] = field(default_factory=list)
    reachable: bool = False
    error: str = ""

    @property
    def torrent(self) -> bool:
        text = f"{self.addon_id} {self.host}".lower()
        return "torrent" in text or bool({"stream"} & set(self.resources))

    def payment_text(self) -> str:
        return {"free": "no payment required", "optional-paid": "optional paid service",
                "paid-only": "requires a paid subscription", "core": "core component",
                "unknown": "not established"}[self.category]


def fetch_manifest(url: str, timeout: float = 12.0,
                   fetch: Optional[Callable[[str], str]] = None
                   ) -> Tuple[Optional[dict], str]:
    """Fetch one add-on manifest. HTTPS only; nothing is sent beyond the URL."""
    if not url.lower().startswith("https://"):
        return None, "Refusing to contact an add-on over plain HTTP."
    if fetch is not None:
        try:
            return json.loads(fetch(url)), ""
        except (ValueError, OSError) as exc:
            return None, f"The manifest could not be read: {exc}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(2_000_000).decode("utf-8", "replace")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return None, f"The manifest could not be fetched: {exc}"
    try:
        return json.loads(body), ""
    except ValueError as exc:
        return None, f"The response was not JSON: {exc}"


def classify_addon(addon_id: str, host: str, url: str,
                   resources: Sequence[str]) -> Tuple[str, str, List[str]]:
    """(category, reason, debrid providers) for one add-on."""
    text = f"{addon_id} {host}".lower()
    debrid = debrid_providers(url)
    if addon_id in CORE_IDS:
        return "core", "Stremio needs this component; it is never removed.", debrid
    for hint, label in PAID_ONLY_HINTS.items():
        if hint in text:
            return ("paid-only",
                    f"This add-on only serves content from {label}; without that "
                    "subscription it has nothing to offer.", debrid)
    if debrid:
        return ("optional-paid",
                "Works without a paid service, and a paid debrid integration is "
                "currently configured: " + ", ".join(debrid) + ".", debrid)
    if "stream" in {item.lower() for item in resources}:
        return "free", "Provides streams without a configured paid integration.", debrid
    return "free", "No paid requirement was declared in its manifest.", debrid


def build_inventory(urls: Sequence[str], fetch: Optional[Callable[[str], str]] = None
                    ) -> Tuple[List[AddonRow], List[str]]:
    """Turn add-on URLs into verified rows (one manifest fetch each)."""
    rows: List[AddonRow] = []
    problems: List[str] = []
    for url in urls:
        manifest, error = fetch_manifest(url, fetch=fetch)
        row = AddonRow(url=redact(url), host=addon_host(url))
        if manifest is None:
            row.error = error
            row.addon_id = "unknown"
            row.name = addon_host(url) or url
            row.category = "unknown"
            row.reason = ("Its manifest could not be read, so its payment model is "
                          "unknown and it must not be removed.")
            rows.append(row)
            problems.append(f"{addon_host(url) or url}: {error}")
            continue
        row.reachable = True
        row.addon_id = str(manifest.get("id", "")) or addon_host(url)
        row.name = str(manifest.get("name", "")) or row.addon_id
        row.version = str(manifest.get("version", ""))
        resources = manifest.get("resources") or []
        names = []
        for item in resources:
            if isinstance(item, dict):
                names.append(str(item.get("name", "")))
            elif isinstance(item, str):
                names.append(item)
        row.resources = [name for name in names if name]
        types = manifest.get("types") or []
        row.types = [str(item) for item in types if isinstance(item, str)]
        category, reason, debrid = classify_addon(row.addon_id, row.host, url,
                                                  row.resources)
        row.category, row.reason, row.debrid = category, reason, debrid
        if is_torrentio(url):
            row.reason = "Torrentio is the required stream provider and is never removed. " + row.reason
        rows.append(row)
    return rows, problems

    return TORRENTIO_HOST in addon_host(url) or "torrentio" in (url or "").lower()



# ---------------------------------------------------------------------- Torrentio
@dataclass
class TorrentioStatus:
    present: bool = False
    url: str = ""
    addon_id: str = ""
    name: str = ""
    version: str = ""
    reachable: bool = False
    resources: List[str] = field(default_factory=list)
    types: List[str] = field(default_factory=list)
    debrid: List[str] = field(default_factory=list)
    configured: bool = False
    free_capable: bool = False
    service_version: str = ""
    notes: List[str] = field(default_factory=list)
    error: str = ""

    def summary(self) -> str:
        if not self.present:
            return ("Torrentio is not configured in this Stremio account as far as the "
                    "collected inventory shows."
                    + (f" {self.error}" if self.error else ""))
        state = "reachable" if self.reachable else "not reachable"
        paid = ("paid integration configured: " + ", ".join(self.debrid)) if self.debrid \
            else "no paid debrid integration configured"
        return (f"Torrentio {self.version or '(version unknown)'} is installed, "
                f"{state}, {paid}.")


TORRENTIO_MANIFEST = f"https://{TORRENTIO_HOST}/manifest.json"


def verify_torrentio(urls: Sequence[str],
                     fetch: Optional[Callable[[str], str]] = None) -> TorrentioStatus:
    """Check the installed Torrentio (or the service itself when none is listed)."""
    status = TorrentioStatus()
    installed = [url for url in urls if is_torrentio(url)]
    target = installed[0] if installed else TORRENTIO_MANIFEST
    status.present = bool(installed)
    status.url = redact(target)
    status.debrid = debrid_providers(target)
    manifest, error = fetch_manifest(target, fetch=fetch)
    if manifest is None:
        status.error = error
        status.notes.append("The Torrentio manifest could not be read; treat its state "
                            "as unknown rather than working.")
        return status
    status.reachable = True
    status.addon_id = str(manifest.get("id", "")) or TORRENTIO_ID
    status.name = str(manifest.get("name", "Torrentio"))
    status.version = str(manifest.get("version", ""))
    status.service_version = status.version
    status.resources = [str(item.get("name", "")) if isinstance(item, dict) else str(item)
                        for item in manifest.get("resources") or []]
    status.types = [str(item) for item in manifest.get("types") or []]
    hints = manifest.get("behaviorHints") or {}
    status.configured = bool(hints.get("configurationRequired"))
    status.debrid = debrid_providers(target)
    status.free_capable = not status.debrid and not status.configured
    if not status.present:
        status.notes.append("The Torrentio service answers, but no Torrentio add-on was "
                            "found in the inventory, so it may not be installed in this "
                            "Stremio account.")
    if status.debrid:
        status.notes.append("A paid debrid integration is configured in the installed "
                            "URL. Removing it is an account-wide change and needs "
                            "approval.")
    elif status.present:
        status.notes.append("No paid debrid integration is configured: this is the free "
                            "Torrentio configuration.")
    if status.configured:
        status.notes.append("The service reports that configuration is required.")
    return status


# ------------------------------------------------------------------------- cleanup
@dataclass
class CleanupPlan:
    remove: List[AddonRow] = field(default_factory=list)
    keep: List[AddonRow] = field(default_factory=list)
    unknown: List[AddonRow] = field(default_factory=list)
    protected: List[AddonRow] = field(default_factory=list)
    account_wide: bool = True
    notes: List[str] = field(default_factory=list)

    def approved_ids(self) -> List[str]:
        return [row.addon_id for row in self.remove]

    def summary(self) -> str:
        if not self.remove:
            return ("No paid-only add-on was found that could be offered for removal. "
                    + (self.notes[0] if self.notes else ""))
        return (f"{len(self.remove)} paid-only add-on(s) proposed for removal: "
                + ", ".join(row.name for row in self.remove)
                + f". {len(self.keep)} add-on(s) kept, {len(self.unknown)} unknown left "
                  "untouched.")


def plan_cleanup(rows: Sequence[AddonRow], keep_torrentio: bool = True) -> CleanupPlan:
    """Decide what may be removed.  Unknown and core add-ons are never offered."""
    plan = CleanupPlan()
    for row in rows:
        name = f"{row.addon_id} {row.host}".lower()
        if row.category == "core":
            plan.protected.append(row)
            continue
        if keep_torrentio and (is_torrentio(row.host) or "torrentio" in name):
            plan.protected.append(row)
            plan.keep.append(row)
            continue
        if row.category == "paid-only":
            plan.remove.append(row)
        elif row.category == "unknown":
            plan.unknown.append(row)
        else:
            plan.keep.append(row)
    plan.notes.append("Stremio keeps add-ons in the account, not only on this device, "
                      "so removing one here changes every device signed in to it.")
    plan.notes.append("The manager cannot delete account add-ons through a supported "
                      "API; it prepares and verifies the list, and the removal itself is "
                      "done in Stremio's own add-on screen.")
    if plan.unknown:
        plan.notes.append(f"{len(plan.unknown)} add-on(s) have an unknown payment model "
                          "and are deliberately left alone.")
    return plan


def report_rows(rows: Sequence[AddonRow]) -> List[Dict[str, str]]:
    """Plain, redacted rows for a report file."""
    return [{"id": row.addon_id, "name": row.name, "version": row.version,
             "category": row.category, "payment": row.payment_text(),
             "host": row.host, "url": redact(row.url),
             "debrid": ", ".join(row.debrid), "resources": ", ".join(row.resources),
             "reachable": "yes" if row.reachable else "no",
             "reason": row.reason, "error": row.error} for row in rows]


def write_report(rows: Sequence[AddonRow], destination: Path,
                 torrentio: Optional[TorrentioStatus] = None,
                 install: Optional[StremioInstall] = None) -> Path:
    """Write a redacted JSON report; it never contains keys or tokens."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, object] = {
        "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "package": PACKAGE,
        "install": ({"version": install.version, "version_code": install.version_code,
                     "target_sdk": install.target_sdk, "abi": install.abi,
                     "enabled": install.enabled, "allow_backup": install.allow_backup}
                    if install else {}),
        "addons": report_rows(rows),
    }
    if torrentio is not None:
        payload["torrentio"] = {
            "present": torrentio.present, "version": torrentio.version,
            "reachable": torrentio.reachable, "debrid": torrentio.debrid,
            "free_capable": torrentio.free_capable, "url": redact(torrentio.url),
            "notes": torrentio.notes}
    destination.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                           encoding="utf-8")
    return destination




# ------------------------------------------------------------- backup + snapshot
RECOVERY_LEVELS = ("FULLY SUPPORTED", "PARTIALLY SUPPORTED", "MANUAL ONLY", "UNAVAILABLE")


@dataclass
class StremioBackup:
    ok: bool = False
    path: Optional[Path] = None
    bytes_written: int = 0
    documents: int = 0
    addon_urls: int = 0
    detail: str = ""
    error: str = ""
    recovery: str = "UNAVAILABLE"

    def summary(self) -> str:
        if not self.ok:
            return self.error or self.detail or "No Stremio backup was produced."
        return (f"Backup saved to {self.path} ({self.bytes_written:,} bytes, "
                f"{self.documents} preference file(s), {self.addon_urls} add-on URL(s)). "
                f"Recovery: {self.recovery}.")


def run_backup(client, destination_dir: Path, timeout: float = 300.0) -> StremioBackup:
    """Ask Android for a Stremio backup; the owner must approve it on the television."""
    result = StremioBackup()
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = destination_dir / f"stremio-{stamp}.ab"
    if target.exists():
        target = destination_dir / f"stremio-{stamp}-{int(time.time())}.ab"
    command = client.run(["backup", "-f", str(target), "-noapk", "-nosystem", PACKAGE],
                         timeout=timeout)
    size = target.stat().st_size if target.exists() else 0
    result.path, result.bytes_written = target, size
    if command.returncode != 0:
        result.error = ("adb backup was not accepted: "
                        f"{(command.stderr or command.stdout or '').strip()[:200]}")
        result.recovery = "MANUAL ONLY"
        return result
    ok, _compressed, _encryption, error = read_backup_header(target)
    if not ok or size < 200:
        result.error = (error or "The backup is empty.") + (
            " Android only writes a backup after 'Back up my data' is confirmed on the "
            "television; nothing was changed.")
        result.recovery = "PARTIALLY SUPPORTED"
        return result
    payload = backup_payload(target)
    if not payload:
        result.error = "The backup payload could not be read back."
        result.recovery = "PARTIALLY SUPPORTED"
        return result
    documents = prefs_documents(payload)
    urls = extract_addon_urls(text for _name, text in documents)
    result.ok = True
    result.documents = len(documents)
    result.addon_urls = len(urls)
    result.detail = (f"{len(documents)} preference document(s); {len(urls)} add-on "
                     "URL(s) found.")
    result.recovery = "PARTIALLY SUPPORTED" if urls else "MANUAL ONLY"
    return result


@dataclass
class StremioSnapshot:
    install: StremioInstall = field(default_factory=StremioInstall)
    backup: Optional[StremioBackup] = None
    urls: List[str] = field(default_factory=list)
    rows: List[AddonRow] = field(default_factory=list)
    torrentio: TorrentioStatus = field(default_factory=TorrentioStatus)
    plan: CleanupPlan = field(default_factory=CleanupPlan)
    problems: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    source: str = "none"

    def by_category(self, category: str) -> List[AddonRow]:
        return [row for row in self.rows if row.category == category]

    def summary(self) -> str:
        lines = [self.install.summary()]
        if self.rows:
            counts = {name: len(self.by_category(name)) for name in CATEGORIES}
            lines.append(f"{len(self.rows)} add-on(s): "
                         + ", ".join(f"{name} {count}" for name, count in counts.items()
                                     if count))
        if self.source != "backup":
            lines.append("The add-on list was not readable from the device "
                         f"({self.source}); use the guided workflow in the manager.")
        lines.append(self.torrentio.summary())
        return " | ".join(line for line in lines if line)


def collect(client, *, backup_dir: Path, fetch: Optional[Callable[[str], str]] = None,
            want_backup: bool = True) -> StremioSnapshot:
    """One read-only pass: detection, add-ons, Torrentio, cleanup plan."""
    snapshot = StremioSnapshot()
    snapshot.install = detect(client)
    if not snapshot.install.installed:
        snapshot.source = "not installed"
        snapshot.torrentio = verify_torrentio([], fetch=fetch)
        return snapshot
    urls: List[str] = []
    if want_backup and snapshot.install.backup_supported:
        backup = run_backup(client, Path(backup_dir))
        snapshot.backup = backup
        if backup.ok and backup.path is not None:
            payload = backup_payload(backup.path)
            if payload:
                urls = extract_addon_urls(text for _name, text in prefs_documents(payload))
    if urls:
        snapshot.source = "backup"
        snapshot.notes.append("The add-on list was read from the prefs file inside the "
                              "approved Android backup.")
    else:
        snapshot.source = "guided"
        snapshot.notes.append("The add-on list could not be read from the device, so the "
                              "manager relies on the guided workflow (Stremio -> Add-ons) "
                              "and on manifest checks over the network.")
    snapshot.urls = urls
    if urls:
        snapshot.rows, snapshot.problems = build_inventory(urls, fetch=fetch)
    snapshot.torrentio = verify_torrentio(urls, fetch=fetch)
    snapshot.plan = plan_cleanup(snapshot.rows)
    if snapshot.torrentio.present and snapshot.torrentio.reachable:
        snapshot.notes.append("Torrentio answered with version "
                              f"{snapshot.torrentio.version or 'unknown'}.")
    return snapshot
