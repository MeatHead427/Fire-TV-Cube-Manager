"""Read-only APK inspection plus a guarded installer.

The APK's binary ``AndroidManifest.xml`` is decoded with a small AXML reader, and
the zip directory is opened to check native library ABIs.  Nothing is executed
and signature files are reported as *present*, never as verified.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import struct
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .adbutil import AdbClient, AdbResult

log = logging.getLogger(__name__)

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_ELEMENT_TYPE = 0x0102
TYPE_STRING = 0x03
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12


class AxmlError(ValueError):
    """Raised when an AndroidManifest.xml blob cannot be decoded."""


def _u8len(data: bytes, pos: int) -> Tuple[int, int]:
    first = data[pos]
    if first & 0x80:
        second = data[pos + 1]
        return ((first & 0x7F) << 8) | second, pos + 2
    return first, pos + 1


def _u16len(data: bytes, pos: int) -> Tuple[int, int]:
    first = struct.unpack_from("<H", data, pos)[0]
    if first & 0x8000:
        second = struct.unpack_from("<H", data, pos + 2)[0]
        return ((first & 0x7FFF) << 16) | second, pos + 4
    return first, pos + 2


def _read_string_pool(data: bytes, offset: int) -> Tuple[List[str], int]:
    chunk_type, header_size, chunk_size = struct.unpack_from("<HHI", data, offset)
    if chunk_type != RES_STRING_POOL_TYPE:
        raise AxmlError(f"expected string pool, found type 0x{chunk_type:04x}")
    string_count, _style_count, flags, strings_start, _styles_start = struct.unpack_from(
        "<IIIII", data, offset + 8
    )
    is_utf8 = bool(flags & 0x100)
    offsets = []
    position = offset + header_size
    for _ in range(string_count):
        offsets.append(struct.unpack_from("<I", data, position)[0])
        position += 4

    base = offset + strings_start
    strings: List[str] = []
    for string_offset in offsets:
        pos = base + string_offset
        try:
            if is_utf8:
                _n, pos = _u8len(data, pos)          # UTF-16 length (unused)
                n, pos = _u8len(data, pos)           # UTF-8 byte length
                raw = data[pos:pos + n]
                strings.append(raw.decode("utf-8", "replace"))
            else:
                n, pos = _u16len(data, pos)
                raw = data[pos:pos + n * 2]
                strings.append(raw.decode("utf-16-le", "replace"))
        except (IndexError, struct.error):
            strings.append("")
    return strings, chunk_size


def parse_axml(data: bytes) -> List[Tuple[str, Dict[str, object]]]:
    """Decode an Android binary XML file into ``[(element, {attr: value})]``."""
    if len(data) < 8:
        raise AxmlError("file too small to be binary XML")
    chunk_type, header_size, total_size = struct.unpack_from("<HHI", data, 0)
    if chunk_type != RES_XML_TYPE:
        raise AxmlError(f"not binary XML (type 0x{chunk_type:04x})")

    strings: List[str] = []
    elements: List[Tuple[str, Dict[str, object]]] = []
    offset = header_size
    end = min(total_size, len(data))

    def string_at(index: int) -> str:
        if 0 <= index < len(strings):
            return strings[index]
        return ""

    while offset + 8 <= end:
        c_type, c_header, c_size = struct.unpack_from("<HHI", data, offset)
        if c_size < 8 or offset + c_size > len(data):
            break
        if c_type == RES_STRING_POOL_TYPE:
            pool, _ = _read_string_pool(data, offset)
            strings.extend(pool)
        elif c_type == RES_XML_START_ELEMENT_TYPE:
            # ResXMLTree_node (16) + ResXMLTree_attrExt (20) then attributes
            try:
                _line, _comment = struct.unpack_from("<II", data, offset + 8)
                ns_index, name_index = struct.unpack_from("<II", data, offset + 16)
                attr_start, attr_size, attr_count = struct.unpack_from(
                    "<HHH", data, offset + 24
                )
            except struct.error:
                break
            element_name = string_at(name_index)
            attributes: Dict[str, object] = {}
            attr_base = offset + 16 + attr_start
            for index in range(attr_count):
                entry = attr_base + index * attr_size
                if entry + 20 > offset + c_size:
                    break
                try:
                    _a_ns, a_name, a_raw = struct.unpack_from("<III", data, entry)
                    _size, _res0, a_type, a_data = struct.unpack_from(
                        "<HBBI", data, entry + 12
                    )
                except struct.error:
                    break
                key = string_at(a_name)
                if not key:
                    continue
                if a_type == TYPE_STRING:
                    value: object = string_at(a_data)
                elif a_type in (TYPE_INT_DEC, TYPE_INT_HEX):
                    value = a_data
                elif a_type == TYPE_INT_BOOLEAN:
                    value = bool(a_data)
                else:
                    value = a_data
                attributes[key] = value
            elements.append((element_name, attributes))
        offset += c_size
    return elements
@dataclass
class ApkInfo:
    """What can be learned about an APK file without running it."""

    path: Path
    size_bytes: int = 0
    sha256: str = ""
    package: str = ""
    version_name: str = ""
    version_code: int = 0
    min_sdk: int = 0
    target_sdk: int = 0
    label_resource: str = ""
    abis: List[str] = field(default_factory=list)
    has_native_libs: bool = False
    has_resources: bool = False
    signature_files: List[str] = field(default_factory=list)
    parsed: bool = False
    error: str = ""
    is_bundle: bool = False
    bundle_type: str = ""
    split_apks: List[str] = field(default_factory=list)
    obb_files: List[str] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return self.package or self.path.name

    def compatibility_issues(self, api_level: int, supported_abis: List[str]) -> List[str]:
        """Human readable compatibility problems for a specific device."""
        issues: List[str] = []
        if self.min_sdk and api_level and self.min_sdk > api_level:
            issues.append(
                f"Requires Android API {self.min_sdk}, but the device reports API {api_level}."
            )
        if self.has_native_libs and self.abis and supported_abis:
            if not set(self.abis) & set(supported_abis):
                issues.append(
                    "Bundles native libraries for " + ", ".join(self.abis)
                    + " but the device supports " + ", ".join(supported_abis) + "."
                )
        if not self.parsed:
            issues.append("The manifest could not be read, so compatibility is unverified.")
        if not self.signature_files:
            issues.append(
                "No signature block (META-INF/*.RSA|DSA|EC) found. Android refuses "
                "unsigned packages."
            )
        return issues


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


BUNDLE_EXTENSIONS = (".xapk", ".apkm", ".apks")
_KNOWN_ABIS = ("arm64-v8a", "armeabi-v7a", "armeabi", "x86_64", "x86")


def _apply_manifest_elements(info: ApkInfo, elements: List[Tuple[str, Dict[str, object]]]) -> None:
    for element, attrs in elements:
        if element == "manifest":
            info.package = str(attrs.get("package", "")) or info.package
            info.version_name = str(attrs.get("versionName", "")) or info.version_name
            code = attrs.get("versionCode", 0)
            if isinstance(code, int) and code:
                info.version_code = code
        elif element == "uses-sdk":
            minimum = attrs.get("minSdkVersion", 0)
            target = attrs.get("targetSdkVersion", 0)
            if isinstance(minimum, int) and minimum:
                info.min_sdk = minimum
            if isinstance(target, int) and target:
                info.target_sdk = target
        elif element == "application":
            label = attrs.get("label")
            if isinstance(label, int):
                info.label_resource = f"@0x{label:08x}"
            elif isinstance(label, str):
                info.label_resource = label


def _choose_base_split(split_names: Sequence[str], manifest_json: dict) -> str:
    """Pick the base APK inside an XAPK/APKM/APKS bundle."""
    if not split_names:
        return ""
    pkg_name = str(manifest_json.get("package_name") or "").strip()
    split_entries = manifest_json.get("split_apks")
    if isinstance(split_entries, list):
        for entry in split_entries:
            if isinstance(entry, dict) and entry.get("id") == "base":
                fname = str(entry.get("file") or "")
                for candidate in split_names:
                    if candidate == fname or candidate.endswith("/" + fname):
                        return candidate
    for candidate in split_names:
        base_name = Path(candidate).name.lower()
        if base_name == "base.apk":
            return candidate
    if pkg_name:
        target = f"{pkg_name.lower()}.apk"
        for candidate in split_names:
            if Path(candidate).name.lower() == target:
                return candidate
    non_config = [c for c in split_names if not Path(c).name.lower().startswith(("config.", "split_config."))]
    return non_config[0] if non_config else split_names[0]


def _inspect_bundle(archive: zipfile.ZipFile, names: List[str], info: ApkInfo) -> None:
    split_apks = sorted(n for n in names if n.lower().endswith(".apk"))
    obb_files = sorted(n for n in names if n.lower().endswith(".obb"))
    info.is_bundle = True
    info.bundle_type = info.path.suffix.lower().lstrip(".") or "xapk"
    info.split_apks = split_apks
    info.obb_files = obb_files

    manifest_json: dict = {}
    for name in names:
        if Path(name).name.lower() == "manifest.json":
            try:
                raw_json = json.loads(archive.read(name).decode("utf-8", "replace"))
                if isinstance(raw_json, dict):
                    manifest_json = raw_json
            except (ValueError, OSError):
                manifest_json = {}
            break

    if manifest_json:
        info.package = str(manifest_json.get("package_name") or "") or info.package
        info.version_name = str(manifest_json.get("version_name") or "") or info.version_name
        vcode = manifest_json.get("version_code")
        if str(vcode or "").isdigit():
            info.version_code = int(vcode)
        msdk = manifest_json.get("min_sdk_version")
        if str(msdk or "").isdigit():
            info.min_sdk = int(msdk)

    base_entry = _choose_base_split(split_apks, manifest_json)
    abis = set()
    sig_files: List[str] = []
    for entry in split_apks:
        try:
            blob = archive.read(entry)
            with zipfile.ZipFile(io.BytesIO(blob)) as inner:
                inner_names = inner.namelist()
                for iname in inner_names:
                    if iname.startswith("lib/") and iname.count("/") >= 2:
                        abis.add(iname.split("/")[1])
                    if iname.startswith("META-INF/") and iname.upper().endswith((".RSA", ".DSA", ".EC")):
                        if iname not in sig_files:
                            sig_files.append(iname)
                    if iname == "resources.arsc":
                        info.has_resources = True
                if entry == base_entry and "AndroidManifest.xml" in inner_names:
                    elements = parse_axml(inner.read("AndroidManifest.xml"))
                    _apply_manifest_elements(info, elements)
        except (zipfile.BadZipFile, OSError, AxmlError) as exc:
            if entry == base_entry:
                info.error = f"Could not inspect base split {entry}: {exc}"

    info.abis = sorted(abis)
    info.has_native_libs = bool(abis)
    info.signature_files = sig_files
    info.parsed = bool(info.package)
    if not info.parsed and not info.error:
        info.error = "Bundle decoded but no package name was found."


def inspect_apk(path: Path) -> ApkInfo:
    """Inspect an APK or XAPK/APKM/APKS bundle: manifest, ABIs, signatures, hash."""
    path = Path(path)
    info = ApkInfo(path=path)
    try:
        info.size_bytes = path.stat().st_size
    except OSError as exc:
        info.error = f"Cannot read file: {exc}"
        return info

    try:
        info.sha256 = _sha256_of(path)
    except OSError as exc:
        info.error = f"Cannot hash file: {exc}"

    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            embedded_apks = [n for n in names if n.lower().endswith(".apk")]
            is_bundle_file = (
                path.suffix.lower() in BUNDLE_EXTENSIONS
                or ("AndroidManifest.xml" not in names and bool(embedded_apks))
            )
            if is_bundle_file and embedded_apks:
                _inspect_bundle(archive, names, info)
                return info

            abis = set()
            for name in names:
                if name.startswith("lib/") and name.count("/") >= 2:
                    abis.add(name.split("/")[1])
                if name.startswith("META-INF/") and name.upper().endswith((".RSA", ".DSA", ".EC")):
                    info.signature_files.append(name)
                if name == "resources.arsc":
                    info.has_resources = True
            info.abis = sorted(abis)
            info.has_native_libs = bool(abis)
            if "AndroidManifest.xml" in names:
                elements = parse_axml(archive.read("AndroidManifest.xml"))
                _apply_manifest_elements(info, elements)
                info.parsed = bool(info.package)
                if not info.parsed:
                    info.error = "Manifest decoded but no package name was found."
            else:
                info.error = "No AndroidManifest.xml inside the file."
    except (zipfile.BadZipFile, OSError, AxmlError) as exc:
        info.error = f"Not a readable APK/ZIP: {exc}"
    return info


def _split_abi_tag(entry_name: str) -> str:
    """Return the Android ABI encoded in a split APK filename, if any."""
    lowered = Path(entry_name).name.lower().replace("-", "_")
    mapping = (
        ("arm64_v8a", "arm64-v8a"),
        ("armeabi_v7a", "armeabi-v7a"),
        ("armeabi", "armeabi"),
        ("x86_64", "x86_64"),
        ("x86", "x86"),
    )
    for token, abi in mapping:
        if f"config.{token}" in lowered or f"split_{token}" in lowered or f".{token}." in lowered:
            return abi
    return ""


def _filter_bundle_splits(
    split_entries: Sequence[str],
    device_abis: Optional[Sequence[str]],
) -> List[str]:
    if not device_abis:
        return list(split_entries)
    allowed = {a.strip() for a in device_abis if a.strip()}
    if not allowed:
        return list(split_entries)
    abi_splits = [(entry, _split_abi_tag(entry)) for entry in split_entries]
    present_abis = {abi for _e, abi in abi_splits if abi}
    if not present_abis:
        return list(split_entries)
    matching = [entry for entry, abi in abi_splits if not abi or abi in allowed]
    # Keep at least one ABI split if the caller's list had none in common (so adb reports clearly).
    has_matched_abi = any(abi in allowed for _e, abi in abi_splits if abi)
    if not has_matched_abi:
        return list(split_entries)
    return matching


@dataclass
class InstallResult:
    ok: bool
    verified: bool
    package: str
    command: str
    output: str
    detail: str


def install_apk(
    client: AdbClient,
    apk_path: Path,
    reinstall: bool = False,
    allow_downgrade: bool = False,
    timeout: float = 600,
    device_abis: Optional[Sequence[str]] = None,
) -> InstallResult:
    """Install an APK or XAPK/APKM/APKS bundle and verify via pm list packages."""
    apk_path = Path(apk_path)
    info = inspect_apk(apk_path)
    flags: List[str] = []
    if reinstall:
        flags.append("-r")
    if allow_downgrade:
        flags.append("-d")

    if info.is_bundle and info.split_apks:
        chosen_splits = _filter_bundle_splits(info.split_apks, device_abis)
        with tempfile.TemporaryDirectory(prefix="ftv-xapk-") as tmpdir:
            extracted_paths: List[str] = []
            try:
                with zipfile.ZipFile(apk_path) as archive:
                    for idx, entry in enumerate(chosen_splits):
                        safe_name = f"{idx:02d}-{Path(entry).name}"
                        out_file = Path(tmpdir) / safe_name
                        out_file.write_bytes(archive.read(entry))
                        extracted_paths.append(str(out_file))
            except (zipfile.BadZipFile, OSError) as exc:
                return InstallResult(
                    ok=False, verified=False, package=info.package,
                    command="install-multiple",
                    output=str(exc),
                    detail=f"Could not extract bundle splits: {exc}",
                )
            args = ["install-multiple", *flags, *extracted_paths]
            result: AdbResult = client.run(args, timeout=timeout)
    else:
        args = ["install", *flags, str(apk_path)]
        result = client.run(args, timeout=timeout)

    verified = False
    if info.package:
        listing = client.shell(f"pm list packages {info.package}", timeout=60)
        installed = any(
            line.strip() == f"package:{info.package}" for line in listing.stdout.splitlines()
        )
        if installed and result.ok:
            detail = f"{info.package} is installed on the device."
            verified = True
        elif installed:
            detail = f"{info.package} is installed, but adb reported an error."
        else:
            detail = f"The device does not list {info.package} after the install."
    else:
        detail = "The package name was unknown, so installation could not be verified."

    if info.is_bundle and info.obb_files:
        detail += (
            f" Note: this bundle contains {len(info.obb_files)} OBB file(s) that may "
            "need manual copy to /sdcard/Android/obb/ if required by the app."
        )

    return InstallResult(
        ok=result.ok, verified=verified, package=info.package,
        command=result.command, output=result.summary(900), detail=detail,
    )

# --END--