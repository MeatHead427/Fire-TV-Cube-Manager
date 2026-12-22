"""Unit tests for the multi-device Fire TV clone engine (app/cloner.py)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from app import cloner, cleaner, packages
from app.adbutil import AdbResult
from app.apkmeta import InstallResult


def _build_test_apk(path: Path, package: str = "com.example.demo",
                    version_name: str = "1.0.0", version_code: int = 10,
                    min_sdk: int = 21) -> Path:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "_cloner_apk_fixture", Path(__file__).with_name("test_apk.py")
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", mod.build_manifest())
        zf.writestr("META-INF/CERT.RSA", "sig" * 400)
        zf.writestr("classes.dex", b"0" * 2048)
    return path


class _FakeCloneAdb:
    def __init__(self, serial: str, model: str, api: int, abis: str,
                 inv_packages, apk_paths=None, fixture_apk: Path | None = None):
        self.serial = serial
        self.model = model
        self.api = api
        self.abis = abis
        self._inv = inv_packages
        self.apk_paths = apk_paths or {}
        self.fixture_apk = fixture_apk
        self.settings = {
            ("global", "window_animation_scale"): "0.5",
            ("global", "transition_animation_scale"): "0.5",
            ("global", "animator_duration_scale"): "0.5",
            ("secure", "sleep_timeout"): "1200000",
            ("system", "screen_off_timeout"): "300000",
            ("global", "ota_disable_automatic_update"): "1",
            ("secure", "dyno_auto_app_offload_threshold"): "0",
            ("secure", "install_non_market_apps"): "1",
            ("global", "package_verifier_enable"): "0",
            ("global", "verifier_verify_adb_installs"): "0",
        }
        self.appops = {}
        self.disabled_calls = []
        self.installed_multi = []

    def getprop(self, name: str) -> str:
        return {
            "ro.product.model": self.model,
            "ro.build.version.name": "Fire OS 8.1.8.6",
            "ro.build.version.sdk": str(self.api),
            "ro.product.cpu.abilist": self.abis,
            "ro.product.cpu.abi": self.abis.split(",")[0],
        }.get(name, "")

    def shell(self, cmd: str, timeout: int = 20):
        parts = cmd.split()
        if parts[:2] == ["pm", "path"]:
            pkg = parts[2]
            paths = self.apk_paths.get(pkg, [])
            out = "".join(f"package:{p}\n" for p in paths)
            return AdbResult(["adb", "shell", cmd], 0, out, "")
        if parts[:2] == ["settings", "put"]:
            self.settings[(parts[2], parts[3])] = parts[4]
            return AdbResult(["adb", "shell", cmd], 0, "", "")
        if parts[:2] == ["settings", "get"]:
            return AdbResult(["adb", "shell", cmd], 0,
                             self.settings.get((parts[2], parts[3]), "null") + "\n", "")
        if parts[:2] == ["appops", "set"]:
            self.appops[(parts[2], parts[3])] = parts[4]
            return AdbResult(["adb", "shell", cmd], 0, "", "")
        if parts[:2] == ["appops", "get"]:
            mode = self.appops.get((parts[2], parts[3]), "ignore" if "ota" in parts[2] else "allow")
            return AdbResult(["adb", "shell", cmd], 0, f"{parts[3]}: {mode}\n", "")
        if parts[:3] == ["pm", "disable-user", "--user"]:
            pkg = parts[4]
            self.disabled_calls.append(pkg)
            return AdbResult(["adb", "shell", cmd], 0,
                             f"Package {pkg} new state: disabled-user\n", "")
        return AdbResult(["adb", "shell", cmd], 0, "", "")

    def pull(self, remote: str, local: Path, timeout: int = 240):
        if self.fixture_apk and self.fixture_apk.exists():
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(self.fixture_apk.read_bytes())
            return AdbResult(["adb", "pull", remote, str(local)], 0, "1 file pulled", "")
        return AdbResult(["adb", "pull", remote, str(local)], 1, "", "pull failed")

    def run(self, args, timeout: int = 240, use_serial: bool = True):
        if args and args[0] == "install-multiple":
            self.installed_multi.append(list(args))
            self.apk_paths["com.split.app"] = ["/data/app/com.split.app/base.apk"]
            return AdbResult(["adb", *args], 0, "Success\n", "")
        return AdbResult(["adb", *args], 0, "", "")


def test_capture_and_roundtrip_clone_profile(tmp_path, monkeypatch):
    fixture_apk = _build_test_apk(tmp_path / "fixture.apk")
    src_pkgs = [
        packages.PackageInfo(
            name="com.example.demo", label="Demo App", is_system=False,
            enabled=True, version_name="1.2.3", version_code=120,
            installer="link.unlinked", code_path="/data/app/demo/base.apk",
        ),
        packages.PackageInfo(
            name="com.amazon.tv.settings.v2.overlay.localisation.common",
            label="Overlay", is_system=False, enabled=True,
            installer="com.amazon.tv.settings.v2",
            code_path="/data/app/overlay/base.apk",
        ),
        packages.PackageInfo(
            name="com.amazon.tv.acr", label="ACR", is_system=True, enabled=False,
            code_path="/system/app/acr.apk",
        ),
        packages.PackageInfo(
            name="com.amazon.tv.launcher", label="Fire TV Home", is_system=True,
            enabled=False, code_path="/system/priv-app/launcher.apk",
        ),
    ]
    src_adb = _FakeCloneAdb(
        "192.168.4.29:5555", "AFTKRT", 30, "armeabi-v7a,armeabi",
        src_pkgs,
        apk_paths={"com.example.demo": ["/data/app/demo/base.apk"]},
        fixture_apk=fixture_apk,
    )
    monkeypatch.setattr(
        packages, "collect_inventory",
        lambda _adb: packages.InventoryResult(packages=src_pkgs),
    )

    profile = cloner.capture_clone_profile(
        src_adb, work_dir=tmp_path / "profile",
        options=cloner.CloneOptions(clone_kodi_skin=False),
    )
    assert [a.package for a in profile.apps] == ["com.example.demo"]
    assert "com.amazon.tv.acr" in profile.disabled_packages
    assert "com.amazon.tv.launcher" not in profile.disabled_packages

    saved = tmp_path / "profile" / "profile.json"
    assert saved.is_file()
    reloaded = cloner.CloneProfile.load(saved)
    assert reloaded.source_model == "AFTKRT"
    assert [a.package for a in reloaded.apps] == ["com.example.demo"]
    assert reloaded.protections.auto_updates_restricted is True
    assert reloaded.protections.sideload_unrestricted is True


def test_apply_clone_profile_safety_and_skip_logic(tmp_path, monkeypatch):
    fixture_apk = _build_test_apk(tmp_path / "demo.apk")
    profile = cloner.CloneProfile(
        source_serial="192.168.4.29:5555",
        source_model="AFTKRT",
        source_fire_os="Fire OS 8.1.8.6",
        created="2026-12-22T05:00:00",
        apps=[
            cloner.ClonedAppRecord(
                package="com.example.demo", label="Demo App",
                version_name="1.2.3", version_code=120,
                apk_files=[str(fixture_apk)],
            ),
            cloner.ClonedAppRecord(
                package="com.already.current", label="Already Current",
                version_name="2.0", version_code=200,
                apk_files=[str(fixture_apk)],
            ),
            cloner.ClonedAppRecord(
                package="com.too.new", label="Too New App",
                version_name="3.0", version_code=300,
                apk_files=[str(fixture_apk)],
            ),
        ],
        tweaks=cleaner.DeviceTweaks(
            window_animation_scale="0.5",
            transition_animation_scale="0.5",
            animator_duration_scale="0.5",
            sleep_timeout="1200000",
            screen_off_timeout="300000",
        ),
        protections=cleaner.UpdateSideloadState(
            ota_disable_auto_update="1",
            auto_offload_threshold="0",
            ota_bg_restricted={"com.amazon.device.software.ota": True},
            install_non_market_apps="1",
            package_verifier_enable="0",
            verifier_verify_adb_installs="0",
        ),
        # Intentionally sneak a RED package into disabled_packages to prove target guards it
        disabled_packages=["com.amazon.tv.acr", "com.amazon.tv.launcher"],
    )

    tgt_pkgs = [
        packages.PackageInfo(
            name="com.already.current", label="Already Current", is_system=False,
            enabled=True, version_name="2.0", version_code=200,
            code_path="/data/app/current/base.apk",
        ),
        packages.PackageInfo(
            name="com.amazon.tv.acr", label="ACR", is_system=True, enabled=True,
            code_path="/system/app/acr.apk",
        ),
        packages.PackageInfo(
            name="com.amazon.tv.launcher", label="Fire TV Home", is_system=True,
            enabled=True, code_path="/system/priv-app/launcher.apk",
        ),
    ]
    tgt_adb = _FakeCloneAdb("192.168.4.41:5555", "AFTR", 28, "armeabi-v7a,armeabi", tgt_pkgs)

    monkeypatch.setattr(
        packages, "collect_inventory",
        lambda _adb: packages.InventoryResult(packages=tgt_pkgs),
    )

    real_inspect = cloner.apkmeta.inspect_apk

    def fake_inspect(p: Path):
        info = real_inspect(p)
        if p == fixture_apk:
            # Make com.too.new test triggered via monkeypatch below
            return info
        return info

    monkeypatch.setattr(cloner.apkmeta, "inspect_apk", fake_inspect)
    monkeypatch.setattr(
        cloner.apkmeta, "install_apk",
        lambda client, apk_path, reinstall=False, device_abis=None: InstallResult(
            ok=True, verified=True, package="com.example.demo", detail="Installed",
            command="adb install -r", output="Success",
        ),
    )

    # Remove com.too.new APK mismatch test with dedicated file
    too_new = tmp_path / "toonew.apk"
    too_new.write_bytes(fixture_apk.read_bytes())
    profile.apps[2].apk_files = [str(too_new)]

    def fake_inspect_2(p: Path):
        info = real_inspect(p)
        if p == too_new:
            info.min_sdk = 33
        return info

    monkeypatch.setattr(cloner.apkmeta, "inspect_apk", fake_inspect_2)

    report = cloner.apply_clone_profile(
        profile, tgt_adb, options=cloner.CloneOptions(clone_kodi_skin=False),
    )
    assert report.apps_installed == ["Demo App"]
    assert any("Already Current" in s for s in report.apps_skipped)
    assert any("Too New App" in s for s in report.apps_skipped)
    assert report.tweaks_verified == report.tweaks_total == 5
    assert report.protections_verified == report.protections_total == 5
    assert tgt_adb.disabled_calls == ["com.amazon.tv.acr"]
    assert "com.amazon.tv.launcher" not in tgt_adb.disabled_calls


def test_clone_fire_tv_to_targets_skips_source(tmp_path, monkeypatch):
    seen = []

    monkeypatch.setattr(
        cloner, "capture_clone_profile",
        lambda adb, work_dir=None, options=None, progress=None: cloner.CloneProfile(
            source_serial=adb.serial, source_model="AFTKRT",
            source_fire_os="Fire OS 8", created="2026-12-22T05:00:00",
        ),
    )

    def fake_apply(profile, tgt_adb, options=None, progress=None):
        seen.append(tgt_adb.serial)
        return cloner.DeviceCloneReport(serial=tgt_adb.serial, label=tgt_adb.serial)

    monkeypatch.setattr(cloner, "apply_clone_profile", fake_apply)
    _prof, reports = cloner.clone_fire_tv_to_targets(
        "adb",
        "192.168.4.29:5555",
        ["192.168.4.29:5555", "192.168.4.41:5555", "192.168.4.55:5555"],
        work_dir=tmp_path,
    )
    assert seen == ["192.168.4.41:5555", "192.168.4.55:5555"]
    assert len(reports) == 2
