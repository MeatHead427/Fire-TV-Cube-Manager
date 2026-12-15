"""Complete, honest package inventory built from read-only ``pm``/``dumpsys``.

The parsers are pure functions so they can be unit tested.  Everything the
device does not report stays ``None`` instead of being filled in with a guess.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import catalog
from .adbutil import AdbClient
from .formatting import safe_int, title_from_package

log = logging.getLogger(__name__)

SYSTEM_PREFIXES = ("/system", "/vendor", "/product", "/oem", "/system_ext", "/prism", "/odm")

#: Known store installers, used only when the device actually reports one.
INSTALLER_NAMES = {
    "com.amazon.venezia": "Amazon Appstore",
    "com.amazon.device.software.ota": "Preinstalled by Amazon",
    "com.android.vending": "Google Play Store",
    "com.amazon.ftv.appstore": "Amazon Appstore",
}

FILTER_ALL = "ALL APPLICATIONS"
FILTER_USER = "USER-INSTALLED"
FILTER_AMAZON = "AMAZON APPLICATIONS"
FILTER_SYSTEM = "SYSTEM APPLICATIONS"
FILTER_SIDELOADED = "SIDELOADED"
FILTER_DISABLED = "DISABLED"
FILTER_REMOVABLE = "POTENTIALLY REMOVABLE"
FILTER_PROTECTED = "PROTECTED SYSTEM COMPONENTS"
FILTER_BLOAT = "KNOWN BLOATWARE & ADS"
FILTER_PAID = "PAID STREAMING SERVICES"

FILTERS: Tuple[str, ...] = (
    FILTER_ALL, FILTER_USER, FILTER_AMAZON, FILTER_SYSTEM, FILTER_SIDELOADED,
    FILTER_DISABLED, FILTER_REMOVABLE, FILTER_PROTECTED, FILTER_BLOAT, FILTER_PAID,
)


# --------------------------------------------------------------- pure parsers
def parse_pm_list_paths(text: str) -> Dict[str, str]:
    """Parse ``pm list packages -f`` into ``{package: apk_path}``."""
    result: Dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:"):]
        if "=" in body:
            path, package = body.rsplit("=", 1)
            result[package.strip()] = path.strip()
        else:
            result[body.strip()] = ""
    return result


def parse_package_set(text: str) -> Set[str]:
    """Parse ``pm list packages`` output into a set of package ids."""
    packages: Set[str] = set()
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:"):]
        if "=" in body:
            body = body.rsplit("=", 1)[1]
        packages.add(body.strip())
    return packages


_DUMPSYS_KEYS = (
    "versionName", "versionCode", "codePath", "dataDir", "installerPackageName",
    "firstInstallTime", "lastUpdateTime", "primaryCpuAbi", "resourcePath",
    "originalPackageName", "userId", "timeStamp",
)


def _kv(text: str, key: str) -> Optional[str]:
    """Extract ``key=value`` from a free-form line (first match)."""
    match = re.search(rf"\b{key}=(\w+)", text)
    return match.group(1) if match else None


def parse_dumpsys_packages(text: str) -> Dict[str, Dict[str, object]]:
    """Parse ``dumpsys package packages`` into a per-package field dict.

    Returns ``{package: {field: value, "flags": set, "users": {user: state}}}``.
    """
    packages: Dict[str, Dict[str, object]] = {}
    current: Optional[str] = None
    block: Dict[str, object] = {}

    def flush() -> None:
        nonlocal current, block
        if current:
            packages[current] = block
        current = None
        block = {}

    for raw in (text or "").splitlines():
        line = raw.rstrip()
        header = re.match(r"^\s*Package \[(?P<name>[^\]]+)\]", line)
        if header:
            flush()
            current = header.group("name").strip()
            block = {"flags": set(), "users": {}}
            continue
        if current is None:
            continue

        stripped = line.strip()
        if stripped.startswith("Legacy system packages:") or stripped.startswith("Hidden system packages:"):
            flush()
            continue

        user = re.match(r"^User (?P<user>\d+):(?P<body>.*)$", stripped)
        if user:
            body = user.group("body")
            users = block.setdefault("users", {})
            users[int(user.group("user"))] = {
                "installed": _kv(body, "installed") != "false",
                "hidden": _kv(body, "hidden") == "true",
                "suspended": _kv(body, "suspended") == "true",
                "stopped": _kv(body, "stopped") == "true",
                "enabled_state": safe_int(_kv(body, "enabled") or 0),
            }
            continue

        flags = re.match(r"^(?:pkgFlags|flags|privateFlags)=\[(?P<body>.*)\]", stripped)
        if flags:
            for token in re.split(r"[\s,]+", flags.group("body")):
                if token:
                    block["flags"].add(token)  # type: ignore[union-attr]
            continue

        version = re.match(
            r"^versionCode=(?P<code>\d+)\s+minSdk=(?P<min>\d+)\s+targetSdk=(?P<target>\d+)",
            stripped,
        )
        if version:
            block["version_code"] = safe_int(version.group("code"))
            block["min_sdk"] = safe_int(version.group("min"))
            block["target_sdk"] = safe_int(version.group("target"))
            continue

        for key in _DUMPSYS_KEYS:
            if stripped.startswith(key + "="):
                block[key] = stripped[len(key) + 1:].strip()
                break

    flush()
    return packages


def parse_diskstats(text: str) -> Dict[str, Dict[str, int]]:
    """Parse ``dumpsys diskstats`` into ``{package: {app/data/cache: bytes}}``.

    Two layouts exist in the wild:

    * Fire OS 7 / Android 9 emit parallel arrays::

          Package Names: ["com.a","com.b"]
          App Sizes: [123,456]
          App Data Sizes: [7,8]
          Cache Sizes: [9,10]

    * some builds emit sections with ``index|package|bytes`` lines.

    Anything unrecognised is simply not reported rather than guessed.
    """
    sizes: Dict[str, Dict[str, int]] = {}

    names_match = re.search(r"^Package Names:\s*\[(.*?)\]\s*$", text or "",
                            re.MULTILINE | re.DOTALL)
    if names_match:
        packages = re.findall(r'"([^"]+)"', names_match.group(1))
        if packages:
            def number_array(label: str) -> List[int]:
                match = re.search(rf"^{re.escape(label)}:\s*\[(.*?)\]\s*$", text,
                                  re.MULTILINE | re.DOTALL)
                if not match:
                    return []
                return [safe_int(value, -1) for value in re.findall(r"\d+", match.group(1))]

            app_sizes = number_array("App Sizes")
            data_sizes = number_array("App Data Sizes")
            cache_sizes = number_array("Cache Sizes")

            for index, package in enumerate(packages):
                entry: Dict[str, int] = {}
                if index < len(app_sizes) and app_sizes[index] >= 0:
                    entry["app"] = app_sizes[index]
                if index < len(data_sizes) and data_sizes[index] >= 0:
                    entry["data"] = data_sizes[index]
                if index < len(cache_sizes) and cache_sizes[index] >= 0:
                    entry["cache"] = cache_sizes[index]
                if entry:
                    sizes[package] = entry
            return sizes

    section: Optional[str] = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        header = re.match(r"^(App|Data|Cache) Size\b", line)
        if header:
            section = header.group(1).lower()
            continue
        if section and re.match(r"^\d+\|", line):
            parts = line.split("|")
            if len(parts) >= 3:
                package = parts[1].strip()
                value = safe_int(parts[2], -1)
                if package and value >= 0:
                    sizes.setdefault(package, {})[section] = value
    return sizes


def parse_du_output(text: str) -> Dict[str, int]:
    """Parse ``du -sk`` output into ``{path: kilobytes}``."""
    result: Dict[str, int] = {}
    for raw in (text or "").splitlines():
        parts = raw.strip().split("\t")
        if len(parts) < 2:
            parts = raw.split(None, 1)
        if len(parts) >= 2:
            kb = safe_int(parts[0], -1)
            path = parts[1].strip()
            if kb >= 0 and path:
                result[path] = kb
    return result


# ------------------------------------------------------------------ inventory
@dataclass
class PackageInfo:
    """One installed (or partially removed) package on the device."""

    name: str
    label: str = ""
    label_source: str = "derived"      # catalog | device | derived
    known: Optional[catalog.KnownPackage] = None
    version_name: str = ""
    version_code: int = 0
    min_sdk: int = 0
    target_sdk: int = 0
    code_path: str = ""
    data_dir: str = ""
    installer: str = ""
    arch: str = ""
    is_system: bool = False
    is_third_party: bool = False
    is_updated_system: bool = False
    is_privileged: bool = False
    enabled: bool = True
    enabled_state: Optional[int] = None
    hidden: bool = False
    stopped: bool = False
    uninstalled_for_user: bool = False
    flags: Set[str] = field(default_factory=set)
    uid: int = 0
    first_install: str = ""
    last_update: str = ""
    size_bytes: Optional[int] = None
    size_source: str = ""              # diskstats | apk-only | ""
    cache_bytes: Optional[int] = None

    # ------------------------------------------------------------- properties
    @property
    def category(self) -> str:
        if self.known:
            return self.known.category
        return "Third-party App" if not self.is_system else "Uncategorised"

    @property
    def vendor(self) -> str:
        if self.known:
            return self.known.vendor
        if self.is_system:
            if self.name.startswith("com.amazon"):
                return "Amazon"
            if self.name.startswith(("com.android", "android")):
                return "Android"
            return "System"
        return "Third-party"

    @property
    def is_amazon(self) -> bool:
        return self.name.startswith("com.amazon") or self.vendor == "Amazon"

    @property
    def installation_source(self) -> str:
        installer = (self.installer or "").strip()
        if installer in INSTALLER_NAMES:
            return INSTALLER_NAMES[installer]
        if installer and installer not in ("null", "none"):
            return installer
        if self.is_system:
            return "Preinstalled in system image"
        if self.code_path.startswith("/data"):
            return "Likely sideloaded (no installer recorded)"
        return "Not reported by device"

    @property
    def location_label(self) -> str:
        if self.is_updated_system:
            return "System app (updated)"
        if self.is_privileged:
            return "Privileged system"
        if self.is_system:
            return "System"
        return "User app"

    @property
    def status_label(self) -> str:
        if self.uninstalled_for_user:
            return "Removed for user"
        if not self.enabled:
            return "Disabled"
        if self.stopped:
            return "Stopped"
        return "Enabled"

    @property
    def display_label(self) -> str:
        if self.label_source == "derived":
            return "\u2248 " + self.label
        return self.label

    def search_blob(self) -> str:
        return f"{self.label} {self.name}".lower()


@dataclass
class InventoryResult:
    """The result of one inventory pass."""

    packages: List[PackageInfo] = field(default_factory=list)
    collected_at: float = field(default_factory=time.time)
    notes: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    sizes_available: bool = False
    details_available: bool = False

    def by_name(self) -> Dict[str, PackageInfo]:
        return {p.name: p for p in self.packages}

    def counts(self) -> Dict[str, int]:
        counts = {
            "total": len(self.packages), "user": 0, "system": 0, "amazon": 0,
            "disabled": 0, "sideloaded": 0, "uninstalled": 0,
        }
        for pkg in self.packages:
            if pkg.is_system:
                counts["system"] += 1
            else:
                counts["user"] += 1
            if pkg.is_amazon:
                counts["amazon"] += 1
            if not pkg.enabled:
                counts["disabled"] += 1
            if "Likely sideloaded" in pkg.installation_source:
                counts["sideloaded"] += 1
            if pkg.uninstalled_for_user:
                counts["uninstalled"] += 1
        return counts


def _system_path(path: str) -> bool:
    return any(path.startswith(prefix) for prefix in SYSTEM_PREFIXES)


def collect_inventory(client: AdbClient, progress=None, measure_sizes: bool = True) -> InventoryResult:
    """Build the complete package inventory using read-only commands."""

    def step(message: str) -> None:
        if progress:
            try:
                progress(message)
            except Exception:  # pragma: no cover
                pass

    result = InventoryResult()

    step("Reading installed package list\u2026")
    listing = client.shell("pm list packages -f", timeout=90)
    paths = parse_pm_list_paths(listing.stdout) if listing.ok else {}
    if not paths:
        result.errors.append(
            "Could not list packages (pm list packages -f failed): " + listing.summary(160)
        )

    step("Reading package flags\u2026")
    system_set: Set[str] = set()
    third_set: Set[str] = set()
    disabled_set: Set[str] = set()
    unfiltered_set: Set[str] = set()

    system_result = client.shell("pm list packages -s", timeout=60)
    if system_result.ok:
        system_set = parse_package_set(system_result.stdout)
    else:
        result.notes.append("System package list unavailable; install paths used instead.")

    third_result = client.shell("pm list packages -3", timeout=60)
    if third_result.ok:
        third_set = parse_package_set(third_result.stdout)

    disabled_result = client.shell("pm list packages -d", timeout=60)
    if disabled_result.ok:
        disabled_set = parse_package_set(disabled_result.stdout)
    else:
        result.notes.append("Disabled package list unavailable.")

    unfiltered_result = client.shell("pm list packages -u", timeout=90)
    if unfiltered_result.ok:
        unfiltered_set = parse_package_set(unfiltered_result.stdout)

    step("Reading package details (this can take a few seconds)\u2026")
    details: Dict[str, Dict[str, object]] = {}
    details_result = client.shell("dumpsys package packages", timeout=180)
    if details_result.ok and details_result.stdout.strip():
        details = parse_dumpsys_packages(details_result.stdout)
        result.details_available = bool(details)
    else:
        result.notes.append(
            "Detailed package information was unavailable; versions and flags may be missing."
        )
    all_names = set(paths)
    all_names.update(system_set)
    all_names.update(third_set)
    all_names.update(disabled_set)
    all_names.update(details)
    uninstalled_names = unfiltered_set - set(paths)

    step(f"Building inventory for {len(all_names)} packages\u2026")
    packages: List[PackageInfo] = []
    for name in sorted(all_names):
        block = details.get(name, {}) or {}
        code_path = str(block.get("codePath") or paths.get(name) or "")
        block_flags = block.get("flags") or set()
        users = block.get("users") or {}

        known = catalog.lookup(name)
        if known:
            label, label_source = known.name, "catalog"
        else:
            label, label_source = title_from_package(name), "derived"

        is_system = name in system_set or _system_path(code_path) or "SYSTEM" in block_flags
        is_updated = bool(block.get("originalPackageName")) or "UPDATED_SYSTEM_APP" in block_flags
        is_privileged = "priv-app" in code_path or "PRIVILEGED" in block_flags

        user0 = users.get(0) if isinstance(users, dict) else None
        enabled = name not in disabled_set
        if isinstance(user0, dict):
            if user0.get("enabled_state") in (2, 3, 4):
                enabled = False

        package = PackageInfo(
            name=name,
            label=label,
            label_source=label_source,
            known=known,
            version_name=str(block.get("versionName") or ""),
            version_code=safe_int(block.get("version_code"), 0),
            min_sdk=safe_int(block.get("min_sdk"), 0),
            target_sdk=safe_int(block.get("target_sdk"), 0),
            code_path=code_path,
            data_dir=str(block.get("dataDir") or ""),
            installer=str(block.get("installerPackageName") or ""),
            arch=str(block.get("primaryCpuAbi") or ""),
            is_system=is_system,
            is_third_party=(name in third_set) or not is_system,
            is_updated_system=is_updated,
            is_privileged=is_privileged,
            enabled=enabled,
            enabled_state=user0.get("enabled_state") if isinstance(user0, dict) else None,
            hidden=bool(user0.get("hidden")) if isinstance(user0, dict) else False,
            stopped=bool(user0.get("stopped")) if isinstance(user0, dict) else False,
            uninstalled_for_user=name in uninstalled_names,
            flags=set(block_flags) if isinstance(block_flags, (set, frozenset, list)) else set(),
            uid=safe_int(block.get("userId"), 0),
            first_install=str(block.get("firstInstallTime") or ""),
            last_update=str(block.get("lastUpdateTime") or ""),
        )
        packages.append(package)

    if measure_sizes:
        step("Measuring application storage\u2026")
        disk_result = client.shell("dumpsys diskstats", timeout=90)
        size_map = parse_diskstats(disk_result.stdout) if disk_result.ok else {}
        if size_map:
            result.sizes_available = True
            for package in packages:
                entry = size_map.get(package.name)
                if not entry:
                    continue
                values = [v for v in (entry.get("app"), entry.get("data")) if v]
                if values:
                    package.size_bytes = sum(values)
                    package.size_source = "diskstats"
                if entry.get("cache"):
                    package.cache_bytes = entry["cache"]
        else:
            du_result = client.shell("du -sk /data/app 2>/dev/null", timeout=120)
            du_map = parse_du_output(du_result.stdout) if du_result.ok else {}
            prefix_map: Dict[str, PackageInfo] = {}
            for package in packages:
                if package.code_path.startswith("/data/app/"):
                    parts = package.code_path.split("/")
                    if len(parts) >= 5:
                        prefix_map["/".join(parts[:5])] = package
            measured = 0
            for path, kb in du_map.items():
                target = prefix_map.get(path)
                if target is not None:
                    target.size_bytes = kb * 1024
                    target.size_source = "apk-only"
                    measured += 1
            if measured:
                result.notes.append(
                    "Per-app sizes are APK sizes only (the device did not expose full data sizes)."
                )
            else:
                result.notes.append(
                    "The device did not report per-application storage sizes."
                )

    packages.sort(key=lambda p: (p.label.lower(), p.name))
    result.packages = packages
    return result


