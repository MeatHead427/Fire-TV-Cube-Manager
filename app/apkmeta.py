"""Read-only APK inspection plus a guarded installer.

The APK's binary ``AndroidManifest.xml`` is decoded with a small AXML reader, and
the zip directory is opened to check native library ABIs.  Nothing is executed
and signature files are reported as *present*, never as verified.
"""

from __future__ import annotations

import hashlib
import logging
import os
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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


def inspect_apk(path: Path) -> ApkInfo:
    """Inspect an APK file: manifest fields, ABIs, signature files, hash."""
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
                for element, attrs in elements:
                    if element == "manifest":
                        info.package = str(attrs.get("package", ""))
                        info.version_name = str(attrs.get("versionName", ""))
                        code = attrs.get("versionCode", 0)
                        info.version_code = int(code) if isinstance(code, int) else 0
                    elif element == "uses-sdk":
                        minimum = attrs.get("minSdkVersion", 0)
                        target = attrs.get("targetSdkVersion", 0)
                        info.min_sdk = int(minimum) if isinstance(minimum, int) else 0
                        info.target_sdk = int(target) if isinstance(target, int) else 0
                    elif element == "application":
                        label = attrs.get("label")
                        if isinstance(label, int):
                            info.label_resource = f"@0x{label:08x}"
                        elif isinstance(label, str):
                            info.label_resource = label
                info.parsed = bool(info.package)
                if not info.parsed:
                    info.error = "Manifest decoded but no package name was found."
            else:
                info.error = "No AndroidManifest.xml inside the file."
    except (zipfile.BadZipFile, OSError, AxmlError) as exc:
        info.error = f"Not a readable APK/ZIP: {exc}"
    return info


@dataclass
class InstallResult:
    ok: bool
    verified: bool
    package: str
    command: str
    output: str
    detail: str


def install_apk(client: AdbClient, apk_path: Path, reinstall: bool = False,
                allow_downgrade: bool = False, timeout: float = 600) -> InstallResult:
    """Install an APK and verify the device really reports the package."""
    info = inspect_apk(apk_path)
    args = ["install"]
    if reinstall:
        args.append("-r")
    if allow_downgrade:
        args.append("-d")
    args.append(str(apk_path))
    result: AdbResult = client.run(args, timeout=timeout)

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

    return InstallResult(
        ok=result.ok, verified=verified, package=info.package,
        command=result.command, output=result.summary(900), detail=detail,
    )

# --END--