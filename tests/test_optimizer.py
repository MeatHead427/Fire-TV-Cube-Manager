"""Unit tests for app.optimizer and cleaner whitelist integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from app import cleaner, optimizer, risk
from app.adbutil import AdbResult
from app.deviceinfo import DeviceSnapshot
from app.operations import OperationResult
from app.packages import PackageInfo


class FakeAdb:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.commands: List[List[str]] = []
        self.shell_cmds: List[str] = []

    def _make_result(self, key: str, cmd: str) -> AdbResult:
        val = self.responses.get(key)
        if callable(val):
            return val(cmd)
        if isinstance(val, AdbResult):
            return val
        if isinstance(val, tuple):
            out, rc = val
            return AdbResult(command=cmd, returncode=rc, stdout=out, stderr="")
        if isinstance(val, str):
            return AdbResult(command=cmd, returncode=0, stdout=val, stderr="")
        return AdbResult(command=cmd, returncode=0, stdout="", stderr="")

    def shell(self, command: str, timeout: float = 30) -> AdbResult:
        self.shell_cmds.append(command)
        for prefix, _val in self.responses.items():
            if command == prefix or command.startswith(prefix):
                return self._make_result(prefix, f"adb shell {command}")
        return AdbResult(command=f"adb shell {command}", returncode=0, stdout="", stderr="")

    def shell_stdout(self, command: str, timeout: float = 30) -> str:
        res = self.shell(command, timeout=timeout)
        return res.stdout if res.ok else ""

    def getprop(self, prop: str, timeout: float = 12) -> str:
        return self.shell_stdout(f"getprop {prop}", timeout=timeout).strip()

    def run(self, args, timeout: float = 30, use_serial: bool = True) -> AdbResult:
        arg_list = [str(a) for a in args]
        self.commands.append(arg_list)
        joined = " ".join(arg_list)
        if joined in self.responses:
            return self._make_result(joined, f"adb {joined}")
        for prefix in sorted(self.responses, key=len, reverse=True):
            if joined.startswith(prefix):
                return self._make_result(prefix, f"adb {joined}")
        return AdbResult(command=f"adb {joined}", returncode=0, stdout="", stderr="")


def _sample_snapshot() -> DeviceSnapshot:
    return DeviceSnapshot(
        name="AFTGAZL",
        model_code="AFTGAZL",
        model_name="Fire TV Cube",
        fire_os="Fire OS 7",
        api_level=28,
        cpu_abi="arm64-v8a",
    )


def _sample_packages() -> List[PackageInfo]:
    return [
        PackageInfo(name="com.surfshark.vpnclient.android", label="Surfshark",
                    is_system=False, enabled=True, stopped=False,
                    code_path="/data/app/com.surfshark.vpnclient.android/base.apk"),
        PackageInfo(name="com.example.stream", label="Stream App",
                    is_system=False, enabled=True, stopped=False,
                    code_path="/data/app/com.example.stream/base.apk"),
        PackageInfo(name="com.example.keep", label="Keep Me",
                    is_system=False, enabled=True, stopped=False,
                    code_path="/data/app/com.example.keep/base.apk"),
        PackageInfo(name="com.amazon.tv.launcher", label="Fire TV Home",
                    is_system=True, is_privileged=True, enabled=True, stopped=False,
                    code_path="/system/priv-app/launcher/launcher.apk"),
    ]


def test_parse_ping_output_normal_loss_and_malformed():
    normal = (
        "PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.\n"
        "4 packets transmitted, 4 received, 0% packet loss, time 3004ms\n"
        "rtt min/avg/max/mdev = 10.2/14.5/19.8/3.1 ms\n"
    )
    res = optimizer.parse_ping_output(normal, "1.1.1.1", "Cloudflare DNS")
    assert res.ok is True
    assert res.min_ms == 10.2
    assert res.avg_ms == 14.5
    assert res.max_ms == 19.8
    assert res.loss_pct == 0.0

    lost = (
        "4 packets transmitted, 0 received, 100% packet loss, time 3000ms\n"
    )
    res_lost = optimizer.parse_ping_output(lost, "8.8.8.8", "Google DNS")
    assert res_lost.ok is False
    assert res_lost.avg_ms is None
    assert res_lost.loss_pct == 100.0

    bad = optimizer.parse_ping_output("unexpected garbage output", "1.1.1.1", "Bad")
    assert bad.ok is False
    assert bad.avg_ms is None


def test_evaluate_video_formats_tiers():
    high = optimizer.evaluate_video_formats(55.0, 18.0)
    assert [f.supported for f in high] == [True, True, True, True]

    mid = optimizer.evaluate_video_formats(18.0, 120.0)
    assert [f.supported for f in mid] == [False, True, True, True]
    assert "high ping" in mid[1].note.lower()

    low = optimizer.evaluate_video_formats(2.0, 20.0)
    assert all(not f.supported for f in low)

    offline = optimizer.evaluate_video_formats(None, None)
    assert all(not f.supported for f in offline)


def test_detect_vpn_status_tunnels_dns_gateway_and_apps():
    adb = FakeAdb({
        "ip -o addr show": (
            "1: lo    inet 127.0.0.1/8 scope host lo\n"
            "15: tun0    inet 10.8.0.2/24 scope global tun0\n"
            "16: wg0    inet 10.9.0.2/32 scope global wg0\n"
        ),
        "dumpsys connectivity": "NetworkAgentInfo [VPN () - 101] TRANSPORT_VPN CONNECTED",
        "getprop net.dns1": "10.8.0.1",
        "getprop net.dns2": "1.1.1.1",
        "ip route show": "default via 192.168.1.1 dev wlan0 proto dhcp\n",
    })
    status = optimizer.detect_vpn_status(adb, _sample_packages())
    assert status.active is True
    assert status.interfaces == ["tun0", "wg0"]
    assert status.transport_vpn is True
    assert status.dns_servers == ["10.8.0.1", "1.1.1.1"]
    assert status.gateway_ip == "192.168.1.1"
    assert ("com.surfshark.vpnclient.android", "Surfshark VPN") in status.installed_vpns
    assert optimizer.is_private_lan_ip(status.gateway_ip) is True
    assert optimizer.is_private_lan_ip("8.8.8.8") is False
    assert optimizer.is_private_lan_ip("127.0.0.1") is False


def test_diagnose_buffering_scores_and_recommendations():
    adb = FakeAdb({
        "cat /proc/meminfo": "MemTotal: 1900000 kB\nMemAvailable: 180000 kB\n",
        "df -k /data": "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/data 5000000 4600000 400000 92% /data\n",
        "cat /proc/loadavg": "1.42 1.10 0.95 2/400 1234",
        "dumpsys window windows": "  mCurrentFocus=Window{1 u0 com.stremio.one/MainActivity}\n",
        "dumpsys wifi": 'mWifiInfo SSID: "HomeWiFi", RSSI: -76, Link speed: 144Mbps\n',
        "ip -o addr show": "",
        "dumpsys connectivity": "",
        "ip route show": "default via 192.168.1.1 dev wlan0\n",
        "settings get global window_animation_scale": "1.0",
        "ping -c 4 -W 2 1.1.1.1": (
            "4 packets transmitted, 3 received, 25% packet loss, time 3000ms\n"
            "rtt min/avg/max/mdev = 20.0/35.0/50.0/5.0 ms\n"
        ),
        "ping -c 4 -W 2 www.amazon.com": (
            "4 packets transmitted, 4 received, 0% packet loss, time 3000ms\n"
            "rtt min/avg/max/mdev = 12.0/16.0/20.0/2.0 ms\n"
        ),
    })
    diag = optimizer.diagnose_buffering(
        adb, _sample_snapshot(), _sample_packages(), whitelist=["com.example.keep"], run_pings=True
    )
    assert diag.health_score < 60
    assert diag.telemetry.foreground_package == "com.stremio.one"
    assert diag.telemetry.wifi_rssi_dbm == -76
    assert diag.stoppable_apps == ["com.example.stream"]
    assert "com.surfshark.vpnclient.android" in diag.whitelisted_protected
    assert "com.example.keep" in diag.whitelisted_protected
    assert "com.amazon.tv.launcher" not in diag.stoppable_apps
    assert len(diag.findings) >= 4
    assert len(diag.recommendations) >= 4


def test_run_fix_my_buffering_respects_whitelist_and_reports_delta():
    mem_calls = {"n": 0}

    def mem_resp(cmd):
        mem_calls["n"] += 1
        avail = 300000 if mem_calls["n"] == 1 else 620000
        return AdbResult(cmd, 0, f"MemTotal: 1900000 kB\nMemAvailable: {avail} kB\n", "")

    adb = FakeAdb({"cat /proc/meminfo": mem_resp})
    pkgs = _sample_packages()

    @dataclass
    class FakeOps:
        def record_custom(self, **kwargs):
            pass

    class FakeController:
        def __init__(self):
            self.adb = adb
            self.snapshot = _sample_snapshot()
            self.operations = FakeOps()
            self.stopped: List[str] = []
            self._storage_calls = 0

        def current_packages(self):
            return pkgs

        def assessment(self, name):
            pkg = next(p for p in pkgs if p.name == name)
            return risk.classify(pkg, self.snapshot)

        def measure_storage(self):
            self._storage_calls += 1
            return {"available": 1_000_000_000 if self._storage_calls == 1 else 1_250_000_000}

        def trim_caches(self, batch_id=""):
            return OperationResult(
                package="all", label="Caches", action="trim-caches",
                command="pm trim-caches", return_code=0, output="ok",
                verified=True, verification_detail="Trimmed.",
                before_state="",
            )

        def stop_background_apps(self, packages, batch_id=""):
            self.stopped.extend(packages)
            return [(p, True) for p in packages]

    ctrl = FakeController()
    res = optimizer.run_fix_my_buffering(
        ctrl, whitelist=["com.example.keep"], trim_caches=True, stop_background=True
    )
    assert ctrl.stopped == ["com.example.stream"]
    assert "com.surfshark.vpnclient.android" in res.skipped_whitelisted
    assert "com.example.keep" in res.skipped_whitelisted
    assert "com.amazon.tv.launcher" not in ctrl.stopped
    assert res.ram_before_kb == 300000
    assert res.ram_after_kb == 620000
    assert "caches trimmed" in res.summary
    assert "RAM" in res.summary


def test_scan_storage_junk_and_safe_deletion():
    ls_download = (
        "total 1024\n"
        "-rw-rw---- 1 root sdcard_rw 12345678 2026-12-10 12:00 old-app.apk\n"
        "-rw-rw---- 1 root sdcard_rw 60000000 2026-12-10 12:01 big-video.mp4\n"
        "-rw-rw---- 1 root sdcard_rw 2048 2026-12-10 12:02 notes.txt\n"
    )
    ls_downloader = (
        "-rw-rw---- 1 root sdcard_rw 9876543 2026-12-11 08:30 bundle.xapk\n"
    )
    adb = FakeAdb({
        "shell ls -la /sdcard/Download": ls_download,
        "shell ls -la /sdcard/Downloader": ls_downloader,
        "shell ls -la /sdcard/Movies": "",
        "shell ls -la /sdcard/Documents": "",
        "shell rm -f -- /sdcard/Download/old-app.apk": ("", 0),
        "shell ls -d -- /sdcard/Download/old-app.apk": ("No such file", 1),
    })

    items = optimizer.scan_storage_junk(adb, min_large_mb=50)
    by_name = {i.name: i for i in items}
    assert set(by_name) == {"old-app.apk", "big-video.mp4", "bundle.xapk"}
    assert by_name["old-app.apk"].category == "Leftover APK"
    assert by_name["bundle.xapk"].category == "Leftover XAPK"
    assert by_name["big-video.mp4"].category == "Large File"

    # Reject dangerous paths outright.
    for bad in (
        "/system/app/test.apk",
        "/data/app/test.apk",
        "/sdcard/Download/../secret.txt",
        "/sdcard/Android/data/org.xbmc.kodi/files.db",
        "/sdcard/Download/a.apk; rm -rf /",
        "/sdcard/Download/",
    ):
        assert optimizer.validate_safe_sdcard_path(bad) is False

    res = optimizer.delete_storage_files(
        adb, None, None,
        ["/sdcard/Download/old-app.apk", "/system/bin/sh", "/sdcard/Download/../x.apk"],
    )
    assert res[0][1] is True
    assert res[1][1] is False
    assert res[2][1] is False


def test_cleaner_whitelist_excludes_custom_and_vpn_packages():
    plan = cleaner.build_clean_candidates(
        "maintenance",
        _sample_packages(),
        snapshot=_sample_snapshot(),
        whitelist=["com.example.keep"],
    )
    assert plan.stop_background_packages == ["com.example.stream"]


def test_controller_sideloaded_packages_and_backup_apk(tmp_path):
    from app.controller import Controller
    from app.history import HistoryStore
    from app.packages import InventoryResult
    from app.settings import Settings

    settings = Settings(tmp_path / "settings.json")
    store = HistoryStore(tmp_path / "history.db")
    try:
        ctrl = Controller(settings, store)
        ctrl.inventory = InventoryResult(packages=[
            PackageInfo(name="com.example.sideload", label="My Sideload",
                        is_system=False, enabled=True, code_path="/data/app/x/base.apk"),
            PackageInfo(name="com.amazon.storeapp", label="Store App",
                        is_system=False, enabled=True, installer="com.amazon.venezia",
                        code_path="/data/app/y/base.apk"),
            PackageInfo(name="com.stremio.one", label="Stremio",
                        is_system=False, enabled=True, installer="com.amazon.venezia",
                        code_path="/data/app/z/base.apk"),
            PackageInfo(name="com.amazon.tv.launcher", label="Launcher",
                        is_system=True, enabled=True, code_path="/system/priv-app/l.apk"),
        ])

        sl = [p.name for p in ctrl.sideloaded_packages()]
        assert sl == ["com.example.sideload", "com.stremio.one"]

        all_user = [p.name for p in ctrl.sideloaded_packages(include_all_user=True)]
        assert all_user == ["com.example.sideload", "com.amazon.storeapp", "com.stremio.one"]

        # backup_package_apk rejects invalid package names immediately.
        bad_path, bad_msg = ctrl.backup_package_apk("bad;rm -rf /")
        assert bad_path is None
        assert "Invalid" in bad_msg

        # backup_package_apk pulls base.apk cleanly when valid and connected.
        pulled = {}

        class PullAdb:
            serial = "192.168.1.50:5555"

            def shell(self, cmd, timeout=20):
                assert cmd == "pm path com.example.sideload"
                return AdbResult(cmd, 0,
                                 "package:/data/app/x/split_config.arm64.apk\n"
                                 "package:/data/app/x/base.apk\n", "")

            def pull(self, remote, target, timeout=180):
                pulled["remote"] = remote
                target.write_bytes(b"PK\x03\x04" + b"\x00" * 2048)
                return AdbResult(f"adb pull {remote} {target}", 0, "1 file pulled", "")

        ctrl.adb = PullAdb()
        out_path, msg = ctrl.backup_package_apk("com.example.sideload")
        assert out_path is not None and out_path.exists()
        assert pulled["remote"] == "/data/app/x/base.apk"
        assert "backed up" in msg.lower()
        out_path.unlink(missing_ok=True)
    finally:
        store.close()
