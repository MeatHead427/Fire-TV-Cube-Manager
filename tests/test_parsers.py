"""Unit tests for the pure parsing helpers (no device required)."""

from __future__ import annotations

from app.deviceinfo import (MountEntry, derive_fire_os, parse_df, parse_ip_addr,
                            parse_meminfo, parse_props, parse_size_token,
                            parse_uptime, parse_wifi_status, pick_data_mount)
from app.formatting import human_bytes, human_duration, title_from_package
from app.packages import (parse_diskstats, parse_dumpsys_packages,
                          parse_pm_list_paths, parse_package_set)

GETPROP_SAMPLE = """[ro.product.model]: [AFTGAZL]
[ro.product.manufacturer]: [Amazon]
[ro.build.version.sdk]: [28]
[ro.build.version.name]: [Fire OS 7.6.5.2]
[ro.product.device]: [gazelle]
[ro.serialno]: [G0W1AB1234567890]
"""


def test_parse_props():
    props = parse_props(GETPROP_SAMPLE)
    assert props["ro.product.model"] == "AFTGAZL"
    assert props["ro.build.version.sdk"] == "28"
    assert props["ro.product.device"] == "gazelle"


def test_parse_meminfo():
    sample = ("MemTotal:        1900000 kB\nMemFree:          300000 kB\n"
              "MemAvailable:     900000 kB\n")
    memory = parse_meminfo(sample)
    assert memory["total_kb"] == 1900000
    assert memory["free_kb"] == 300000
    assert memory["available_kb"] == 900000


def test_parse_meminfo_without_available():
    memory = parse_meminfo("MemTotal: 1000 kB\nMemFree: 200 kB\n")
    assert memory["available_kb"] == 200


def test_parse_df_one_k_blocks():
    sample = (
        "Filesystem      1K-blocks     Used Available Use% Mounted on\n"
        "/dev/block/dm-0   5707104  3500000  2207104  61% /data\n"
        "tmpfs              944576     1200   943376   0% /dev\n"
    )
    entries = parse_df(sample)
    assert len(entries) == 2
    data = entries[0]
    assert data.mount == "/data"
    assert data.size_bytes == 5707104 * 1024
    assert data.used_bytes == 3500000 * 1024
    assert data.use_percent == 61


def test_parse_df_human_readable():
    sample = ("Filesystem       Size  Used Avail Use% Mounted on\n"
              "/dev/block/dm-0  5.3G  3.3G  2.0G  62% /data\n")
    entry = parse_df(sample)[0]
    assert entry.size_bytes == int(5.3 * 1024 ** 3)
    assert entry.mount == "/data"


def test_pick_data_mount_prefers_data():
    entries = [
        MountEntry("tmpfs", "/dev", 100, 10, 90, 10),
        MountEntry("/dev/block/dm-0", "/data", 500, 200, 300, 40),
        MountEntry("/dev/block/dm-1", "/storage", 900, 200, 700, 22),
    ]
    chosen = pick_data_mount(entries)
    assert chosen is not None and chosen.mount == "/data"


def test_parse_size_token():
    assert parse_size_token("1024") == 1024
    assert parse_size_token("512K") == 512 * 1024
    assert parse_size_token("1.5G") == int(1.5 * 1024 ** 3)
    assert parse_size_token("bogus") is None


def test_parse_uptime():
    assert parse_uptime("1234.56 999.00") == 1234.56
    assert parse_uptime("") is None


def test_parse_ip_addr():
    sample = (
        "1: lo: <LOOPBACK,UP> mtu 65536\n"
        "    inet 127.0.0.1/8 scope host lo\n"
        "2: wlan0: <BROADCAST,MULTICAST,UP> mtu 1500\n"
        "    inet 192.168.1.50/24 brd 192.168.1.255 scope global wlan0\n"
    )
    pairs = parse_ip_addr(sample)
    assert ("lo", "127.0.0.1") in pairs
    assert ("wlan0", "192.168.1.50") in pairs


def test_parse_wifi_status():
    sample = ('mWifiInfo SSID: "HomeNetwork", BSSID: 00:11:22:33:44:55\n'
              "RSSI: -55, Link speed: 433Mbps, Frequency: 5180MHz\n")
    info = parse_wifi_status(sample)
    assert info["ssid"] == "HomeNetwork"
    assert info["rssi"] == "-55 dBm"
    assert info["link_speed"] == "433 Mbps"
    assert info["frequency"] == "5180 MHz"


def test_derive_fire_os_prefers_reported_value():
    label, derived = derive_fire_os({"ro.build.version.name": "Fire OS 7.6.5.2"})
    assert label == "Fire OS 7.6.5.2"
    assert derived is False


def test_derive_fire_os_falls_back_to_api_level():
    label, derived = derive_fire_os({"ro.build.version.sdk": "30"})
    assert label == "Fire OS 8"
    assert derived is True
def test_parse_pm_list_paths():
    sample = (
        "package:/system/priv-app/FireTVLauncher/FireTVLauncher.apk=com.amazon.tv.launcher\n"
        "package:/data/app/~~abc123==/com.example.app-1/base.apk=com.example.app\n"
    )
    paths = parse_pm_list_paths(sample)
    assert paths["com.amazon.tv.launcher"].startswith("/system/priv-app")
    assert paths["com.example.app"].startswith("/data/app")


def test_parse_package_set():
    sample = "package:com.a\npackage:com.b\n"
    assert parse_package_set(sample) == {"com.a", "com.b"}


DUMPSYS_SAMPLE = """Packages:
  Package [com.example.app] (1a2b3c):
    userId=10123
    pkg=Package{4d5e6f com.example.app}
    codePath=/data/app/~~xyz==/com.example.app-1
    primaryCpuAbi=arm64-v8a
    flags=[ HAS_CODE ALLOW_CLEAR_USER_DATA ]
    privateFlags=[ PRIVATE_FLAG_IS_RESOURCE_OVERLAY ]
    dataDir=/data/user/0/com.example.app
    firstInstallTime=2024-01-02 03:04:05
    lastUpdateTime=2024-02-03 04:05:06
    installerPackageName=com.amazon.venezia
    versionCode=42 minSdk=22 targetSdk=28
    versionName=1.4.2
    User 0: ceDataInode=1234 installed=true hidden=false suspended=false stopped=false notLaunched=false enabled=0
  Package [com.android.shell] (9f8e7d):
    userId=2000
    codePath=/system/framework/framework-res.apk
    flags=[ SYSTEM HAS_CODE ]
    versionCode=28 minSdk=28 targetSdk=28
    versionName=9
    User 0: installed=true hidden=false suspended=false stopped=false enabled=3
"""


def test_parse_dumpsys_packages():
    parsed = parse_dumpsys_packages(DUMPSYS_SAMPLE)
    assert set(parsed) == {"com.example.app", "com.android.shell"}

    app = parsed["com.example.app"]
    assert app["versionName"] == "1.4.2"
    assert app["version_code"] == 42
    assert app["min_sdk"] == 22
    assert app["target_sdk"] == 28
    assert app["installerPackageName"] == "com.amazon.venezia"
    assert app["primaryCpuAbi"] == "arm64-v8a"
    assert "HAS_CODE" in app["flags"]
    assert app["users"][0]["installed"] is True
    assert app["users"][0]["enabled_state"] == 0

    shell = parsed["com.android.shell"]
    assert "SYSTEM" in shell["flags"]
    assert shell["users"][0]["enabled_state"] == 3


def test_parse_diskstats():
    sample = (
        "Latency: 0ms\n"
        "App Size: 1\n"
        "1|com.example.app|10485760\n"
        "2|com.android.shell|2048\n"
        "Data Size: 1\n"
        "1|com.example.app|5242880\n"
        "Cache Size: 1\n"
        "1|com.example.app|1048576\n"
    )
    sizes = parse_diskstats(sample)
    assert sizes["com.example.app"]["app"] == 10485760
    assert sizes["com.example.app"]["data"] == 5242880
    assert sizes["com.example.app"]["cache"] == 1048576


def test_human_bytes():
    assert human_bytes(None) == "Unavailable"
    assert human_bytes(0) == "0 B"
    assert human_bytes(1024) == "1.00 KB"
    assert human_bytes(5 * 1024 ** 3).endswith("GB")


def test_human_duration():
    # Seconds are only shown when nothing larger applies, which keeps uptime readable.
    assert human_duration(3661) == "1 hr, 1 min"
    assert human_duration(45) == "45 sec"
    assert human_duration(90061) == "1 day, 1 hr, 1 min"
    assert human_duration(None) == "Unavailable"


def test_title_from_package():
    assert title_from_package("com.example.myapp") == "Myapp"
    assert title_from_package("com.amazon.avod.thirdpartyclient") == "Thirdpartyclient"
    assert title_from_package("") == "Unknown"


def test_parse_diskstats_fire_os_parallel_arrays():
    """Real Fire OS 7.6.8.8 layout captured from the user's Fire TV Cube."""
    sample = (
        "Latency: 1ms [512B Data Write]\n"
        "Data-Free: 6553072K / 12680724K total = 51% free\n"
        "App Size: 2419675136\n"
        "App Data Size: 3746836480\n"
        "App Cache Size: 2238271488\n"
        'Package Names: ["com.a","com.b","com.c"]\n'
        "App Sizes: [111,222,333]\n"
        "App Data Sizes: [10,20,30]\n"
        "Cache Sizes: [1,2,3]\n"
    )
    sizes = parse_diskstats(sample)
    assert sizes["com.a"] == {"app": 111, "data": 10, "cache": 1}
    assert sizes["com.c"] == {"app": 333, "data": 30, "cache": 3}


def test_parse_diskstats_ignores_truncated_arrays():
    sample = (
        'Package Names: ["com.a","com.b"]\n'
        "App Sizes: [111]\n"
    )
    sizes = parse_diskstats(sample)
    assert sizes["com.a"]["app"] == 111
    # No size was reported for com.b, so it must not appear with invented values.
    assert "com.b" not in sizes
    assert "data" not in sizes["com.a"]


def test_model_lookup_for_reported_cube_code():
    from app.catalog import describe_model

    reported = describe_model("AFTR", "raven")
    assert reported is not None
    assert "2nd Generation" in reported.marketing_name
    by_codename = describe_model("", "raven")
    assert by_codename == reported
    assert describe_model("UNKNOWNCODE", "") is None

