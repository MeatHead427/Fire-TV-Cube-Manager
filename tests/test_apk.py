"""Tests for the APK inspector, including a synthetic binary manifest."""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path

from app.apkmeta import AxmlError, inspect_apk, parse_axml

RES_STRING_POOL = 0x0001
RES_XML = 0x0003
RES_XML_START = 0x0102
TYPE_STRING = 0x03
TYPE_INT = 0x10
NO_ENTRY = 0xFFFFFFFF

STRINGS = [
    "manifest", "package", "versionName", "versionCode",
    "uses-sdk", "minSdkVersion", "targetSdkVersion",
    "com.example.demo", "1.2.3",
]


def _string_pool(strings):
    offsets, data = [], b""
    for text in strings:
        encoded = text.encode("utf-16-le")
        offsets.append(len(data))
        data += struct.pack("<H", len(text)) + encoded + b"\x00\x00"
    header_size = 28
    strings_start = header_size + 4 * len(strings)
    size = strings_start + len(data)
    header = struct.pack("<HHI", RES_STRING_POOL, header_size, size)
    meta = struct.pack("<IIIII", len(strings), 0, 0, strings_start, 0)
    blob = b"".join(struct.pack("<I", offset) for offset in offsets)
    return header + meta + blob + data


def _element(name_index, attributes):
    attr_blob = b""
    for name, raw, dtype, value in attributes:
        attr_blob += struct.pack("<III", NO_ENTRY, name, raw)
        attr_blob += struct.pack("<HBBI", 8, 0, dtype, value)
    ext = struct.pack("<II", NO_ENTRY, name_index)
    ext += struct.pack("<HHHHHH", 20, 20, len(attributes), 0, 0, 0)
    size = 8 + 8 + len(ext) + len(attr_blob)
    node = struct.pack("<HHI", RES_XML_START, 8, size) + struct.pack("<II", 1, NO_ENTRY)
    return node + ext + attr_blob


def build_manifest() -> bytes:
    pool = _string_pool(STRINGS)
    manifest_attrs = [
        (1, 7, TYPE_STRING, 7),    # package = "com.example.demo"
        (2, 8, TYPE_STRING, 8),    # versionName = "1.2.3"
        (3, 0, TYPE_INT, 120),     # versionCode = 120
    ]
    sdk_attrs = [
        (5, 0, TYPE_INT, 24),      # minSdkVersion
        (6, 0, TYPE_INT, 33),      # targetSdkVersion
    ]
    body = pool + _element(0, manifest_attrs) + _element(4, sdk_attrs)
    return struct.pack("<HHI", RES_XML, 8, 8 + len(body)) + body


def test_parse_axml_reads_manifest_fields():
    elements = parse_axml(build_manifest())
    names = [element for element, _attrs in elements]
    assert names == ["manifest", "uses-sdk"]
    manifest_attrs = dict(elements[0][1])
    assert manifest_attrs["package"] == "com.example.demo"
    assert manifest_attrs["versionName"] == "1.2.3"
    assert manifest_attrs["versionCode"] == 120
    sdk_attrs = dict(elements[1][1])
    assert sdk_attrs["minSdkVersion"] == 24
    assert sdk_attrs["targetSdkVersion"] == 33


def test_parse_axml_rejects_non_xml():
    try:
        parse_axml(b"not a manifest")
    except AxmlError:
        return
    raise AssertionError("AxmlError was not raised")


def make_apk(target: Path, *, with_native: bool = True,
             with_signature: bool = True) -> Path:
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("AndroidManifest.xml", build_manifest())
        archive.writestr("resources.arsc", b"\x00" * 16)
        if with_native:
            archive.writestr("lib/arm64-v8a/libdemo.so", b"\x7fELF")
        if with_signature:
            archive.writestr("META-INF/CERT.RSA", b"\x30\x82")
    return target


def test_inspect_apk_reports_manifest_and_abis(tmp_path):
    apk = make_apk(tmp_path / "demo.apk")
    info = inspect_apk(apk)
    assert info.parsed is True
    assert info.package == "com.example.demo"
    assert info.version_name == "1.2.3"
    assert info.min_sdk == 24
    assert info.abis == ["arm64-v8a"]
    assert info.has_native_libs is True
    assert info.has_resources is True
    assert info.signature_files == ["META-INF/CERT.RSA"]
    assert len(info.sha256) == 64
    assert info.size_bytes > 0


def test_inspect_apk_detects_missing_signature(tmp_path):
    apk = make_apk(tmp_path / "unsigned.apk", with_signature=False)
    info = inspect_apk(apk)
    assert info.signature_files == []
    issues = info.compatibility_issues(28, ["arm64-v8a", "armeabi-v7a"])
    assert any("signature" in issue.lower() for issue in issues)


def test_compatibility_reports_api_and_abi_mismatch(tmp_path):
    apk = make_apk(tmp_path / "demo.apk")
    info = inspect_apk(apk)
    issues = info.compatibility_issues(21, ["armeabi-v7a"])
    assert any("API" in issue for issue in issues)
    assert any("native libraries" in issue for issue in issues)


def test_compatible_apk_has_no_issues(tmp_path):
    apk = make_apk(tmp_path / "demo.apk")
    info = inspect_apk(apk)
    assert info.compatibility_issues(28, ["arm64-v8a"]) == []


def test_inspect_apk_handles_missing_file(tmp_path):
    info = inspect_apk(tmp_path / "nope.apk")
    assert info.error and not info.parsed


def test_inspect_apk_handles_non_zip(tmp_path):
    path = tmp_path / "broken.apk"
    path.write_bytes(b"this is not a zip file")
    info = inspect_apk(path)
    assert info.error and not info.parsed


def make_xapk(target: Path) -> Path:
    import io
    import json

    def _build_split(include_manifest: bool, abi: str = "") -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as inner:
            if include_manifest:
                inner.writestr("AndroidManifest.xml", build_manifest())
            if abi:
                inner.writestr(f"lib/{abi}/libdemo.so", b"\x7fELF")
            inner.writestr("META-INF/CERT.RSA", b"\x30\x82")
        return buf.getvalue()

    manifest_json = {
        "xapk_version": 2,
        "package_name": "com.example.demo",
        "version_name": "1.2.3",
        "version_code": "120",
        "split_apks": [
            {"file": "com.example.demo.apk", "id": "base"},
            {"file": "config.armeabi_v7a.apk", "id": "config.armeabi_v7a"},
            {"file": "config.arm64_v8a.apk", "id": "config.arm64_v8a"},
        ],
    }
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("manifest.json", json.dumps(manifest_json))
        archive.writestr("com.example.demo.apk", _build_split(True))
        archive.writestr("config.armeabi_v7a.apk", _build_split(False, "armeabi-v7a"))
        archive.writestr("config.arm64_v8a.apk", _build_split(False, "arm64-v8a"))
        archive.writestr("Android/obb/com.example.demo/main.120.com.example.demo.obb", b"obb")
    return target


def test_inspect_xapk_bundle_and_install_multiple(tmp_path):
    from app.adbutil import AdbResult
    from app.apkmeta import install_apk

    xapk = make_xapk(tmp_path / "demo.xapk")
    info = inspect_apk(xapk)
    assert info.is_bundle is True
    assert info.bundle_type == "xapk"
    assert info.parsed is True
    assert info.package == "com.example.demo"
    assert info.version_name == "1.2.3"
    assert sorted(info.abis) == ["arm64-v8a", "armeabi-v7a"]
    assert len(info.split_apks) == 3
    assert len(info.obb_files) == 1

    captured = {}

    class FakeClient:
        def run(self, args, timeout=600):
            captured["args"] = list(args)
            return AdbResult("adb " + " ".join(args), 0, "Success", "")

        def shell(self, cmd, timeout=60):
            return AdbResult(cmd, 0, "package:com.example.demo\n", "")

    res = install_apk(FakeClient(), xapk, reinstall=True, device_abis=["arm64-v8a"])
    assert res.verified is True
    assert captured["args"][0] == "install-multiple"
    assert "-r" in captured["args"]
    joined = " ".join(captured["args"])
    assert "com.example.demo.apk" in joined
    assert "config.arm64_v8a.apk" in joined
    assert "config.armeabi_v7a.apk" not in joined
    assert "OBB" in res.detail
