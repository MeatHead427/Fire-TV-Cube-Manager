"""Multi-device Fire TV clone engine (100% Python stdlib, reversible & safe).

Captures a profile from one source ('Master') Amazon Fire TV Cube or Stick and
applies it across any number of target Fire TV devices — verifying APK ABI/API
compatibility per target and never disabling protected ``risk.RED`` packages.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import apkmeta, cleaner, kodi, packages, paths, risk
from .adbutil import AdbClient

_STORE_INSTALLERS = frozenset({
    "com.amazon.venezia",
    "com.amazon.ftv.appstore",
    "com.amazon.device.software.ota",
    "com.amazon.tv.settings.v2",
    "com.android.vending",
})


@dataclass
class CloneOptions:
    clone_apps: bool = True
    clone_update_sideload_controls: bool = True
    clone_tweaks: bool = True
    clone_disabled_bloatware: bool = True
    clone_kodi_skin: bool = True
    skip_existing_same_or_newer: bool = True


@dataclass
class ClonedAppRecord:
    package: str
    label: str
    version_name: str = ""
    version_code: Optional[int] = None
    apk_files: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "package": self.package,
            "label": self.label,
            "version_name": self.version_name,
            "version_code": self.version_code,
            "apk_files": list(self.apk_files),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "ClonedAppRecord":
        raw_code = data.get("version_code")
        return cls(
            package=str(data.get("package", "")),
            label=str(data.get("label", "")),
            version_name=str(data.get("version_name", "")),
            version_code=int(raw_code) if isinstance(raw_code, int) else None,
            apk_files=[str(p) for p in (data.get("apk_files") or [])],
        )


@dataclass
class CloneProfile:
    source_serial: str
    source_model: str
    source_fire_os: str
    created: str
    apps: List[ClonedAppRecord] = field(default_factory=list)
    tweaks: cleaner.DeviceTweaks = field(default_factory=cleaner.DeviceTweaks)
    protections: cleaner.UpdateSideloadState = field(
        default_factory=cleaner.UpdateSideloadState
    )
    disabled_packages: List[str] = field(default_factory=list)
    kodi_active_skin: str = ""
    profile_dir: Optional[Path] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "source_serial": self.source_serial,
            "source_model": self.source_model,
            "source_fire_os": self.source_fire_os,
            "created": self.created,
            "apps": [app.to_dict() for app in self.apps],
            "tweaks": {
                "window_animation_scale": self.tweaks.window_animation_scale,
                "transition_animation_scale": self.tweaks.transition_animation_scale,
                "animator_duration_scale": self.tweaks.animator_duration_scale,
                "sleep_timeout": self.tweaks.sleep_timeout,
                "screen_off_timeout": self.tweaks.screen_off_timeout,
            },
            "protections": {
                "ota_disable_auto_update": self.protections.ota_disable_auto_update,
                "auto_offload_threshold": self.protections.auto_offload_threshold,
                "ota_bg_restricted": dict(self.protections.ota_bg_restricted),
                "install_non_market_apps": self.protections.install_non_market_apps,
                "package_verifier_enable": self.protections.package_verifier_enable,
                "verifier_verify_adb_installs": self.protections.verifier_verify_adb_installs,
                "installer_permissions": dict(self.protections.installer_permissions),
            },
            "disabled_packages": list(self.disabled_packages),
            "kodi_active_skin": self.kodi_active_skin,
        }

    def save(self, path: Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(target)
        return target

    @classmethod
    def load(cls, path: Path) -> "CloneProfile":
        source_path = Path(path)
        raw = json.loads(source_path.read_text(encoding="utf-8"))
        tw = raw.get("tweaks") or {}
        pr = raw.get("protections") or {}
        return cls(
            source_serial=str(raw.get("source_serial", "")),
            source_model=str(raw.get("source_model", "")),
            source_fire_os=str(raw.get("source_fire_os", "")),
            created=str(raw.get("created", "")),
            apps=[ClonedAppRecord.from_dict(item) for item in (raw.get("apps") or [])
                  if isinstance(item, dict)],
            tweaks=cleaner.DeviceTweaks(
                window_animation_scale=str(tw.get("window_animation_scale", "")),
                transition_animation_scale=str(tw.get("transition_animation_scale", "")),
                animator_duration_scale=str(tw.get("animator_duration_scale", "")),
                sleep_timeout=str(tw.get("sleep_timeout", "")),
                screen_off_timeout=str(tw.get("screen_off_timeout", "")),
            ),
            protections=cleaner.UpdateSideloadState(
                ota_disable_auto_update=str(pr.get("ota_disable_auto_update", "")),
                auto_offload_threshold=str(pr.get("auto_offload_threshold", "")),
                ota_bg_restricted={
                    str(k): bool(v) for k, v in (pr.get("ota_bg_restricted") or {}).items()
                },
                install_non_market_apps=str(pr.get("install_non_market_apps", "")),
                package_verifier_enable=str(pr.get("package_verifier_enable", "")),
                verifier_verify_adb_installs=str(pr.get("verifier_verify_adb_installs", "")),
                installer_permissions={
                    str(k): str(v) for k, v in (pr.get("installer_permissions") or {}).items()
                },
            ),
            disabled_packages=[str(p) for p in (raw.get("disabled_packages") or [])],
            kodi_active_skin=str(raw.get("kodi_active_skin", "")),
            profile_dir=source_path.parent,
        )


@dataclass
class DeviceCloneReport:
    serial: str
    label: str
    apps_installed: List[str] = field(default_factory=list)
    apps_skipped: List[str] = field(default_factory=list)
    apps_failed: List[str] = field(default_factory=list)
    tweaks_verified: int = 0
    tweaks_total: int = 0
    protections_verified: int = 0
    protections_total: int = 0
    bloatware_disabled: int = 0
    kodi_skin_applied: str = ""
    errors: List[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{self.label}:"]
        if self.apps_installed or self.apps_skipped or self.apps_failed:
            parts.append(
                f"apps {len(self.apps_installed)} installed / "
                f"{len(self.apps_skipped)} skipped / {len(self.apps_failed)} failed"
            )
        if self.protections_total:
            parts.append(f"controls {self.protections_verified}/{self.protections_total}")
        if self.tweaks_total:
            parts.append(f"tweaks {self.tweaks_verified}/{self.tweaks_total}")
        if self.bloatware_disabled:
            parts.append(f"bloatware {self.bloatware_disabled} disabled")
        if self.kodi_skin_applied:
            parts.append(f"Kodi skin {self.kodi_skin_applied}")
        if self.errors:
            parts.append(f"{len(self.errors)} error(s)")
        return " ".join(parts)


def _is_sideloaded_user_pkg(pkg: packages.PackageInfo) -> bool:
    if pkg.is_system or pkg.uninstalled_for_user:
        return False
    if pkg.name.startswith("com.amazon.tv.") and ".overlay." in pkg.name:
        return False
    installer = (pkg.installer or "").strip()
    return ("Likely sideloaded" in pkg.installation_source
            or installer not in _STORE_INSTALLERS)


def _remote_apk_paths(adb: AdbClient, package: str) -> List[str]:
    res = adb.shell(f"pm path {package}", timeout=20)
    if not res.ok:
        return []
    found: List[str] = []
    for raw in (res.stdout or "").splitlines():
        line = raw.strip()
        if line.startswith("package:"):
            remote = line[len("package:"):].strip()
            if remote:
                found.append(remote)
    return found


def capture_clone_profile(
    adb: AdbClient,
    work_dir: Optional[Path] = None,
    options: Optional[CloneOptions] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> CloneProfile:
    """Capture a reusable clone profile from the source Fire TV device."""
    opts = options or CloneOptions()
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base_dir = Path(work_dir) if work_dir is not None else (paths.CLONE_DIR / f"clone-{stamp}")
    base_dir.mkdir(parents=True, exist_ok=True)

    source_serial = adb.serial or ""
    source_model = (adb.getprop("ro.product.model") or "").strip()
    source_fire_os = (adb.getprop("ro.build.version.name") or "").strip()

    if progress:
        progress(f"Reading inventory from source {source_model or source_serial}\u2026")
    inventory = packages.collect_inventory(adb)

    cloned_apps: List[ClonedAppRecord] = []
    if opts.clone_apps:
        apks_root = base_dir / "apks"
        for pkg in inventory.packages:
            if not _is_sideloaded_user_pkg(pkg):
                continue
            remote_paths = _remote_apk_paths(adb, pkg.name)
            if not remote_paths:
                continue
            pkg_dir = apks_root / pkg.name
            pkg_dir.mkdir(parents=True, exist_ok=True)
            pulled: List[str] = []
            for idx, remote in enumerate(remote_paths):
                filename = Path(remote).name or f"split_{idx}.apk"
                if not filename.lower().endswith(".apk"):
                    filename = f"{filename}.apk"
                local_file = pkg_dir / filename
                if progress:
                    progress(f"Pulling {pkg.display_label} ({filename})\u2026")
                res = adb.pull(remote, local_file, timeout=240)
                if res.ok and local_file.exists() and local_file.stat().st_size > 1024:
                    pulled.append(str(local_file))
            if pulled:
                cloned_apps.append(ClonedAppRecord(
                    package=pkg.name,
                    label=pkg.display_label,
                    version_name=pkg.version_name or "",
                    version_code=pkg.version_code,
                    apk_files=pulled,
                ))

    tweaks = cleaner.read_device_tweaks(adb) if opts.clone_tweaks else cleaner.DeviceTweaks()
    protections = (
        cleaner.read_update_sideload_state(adb)
        if opts.clone_update_sideload_controls
        else cleaner.UpdateSideloadState()
    )

    disabled_pkgs: List[str] = []
    if opts.clone_disabled_bloatware:
        for pkg in inventory.packages:
            if pkg.enabled or pkg.uninstalled_for_user:
                continue
            assessment = risk.classify(pkg)
            if assessment.level != risk.RED:
                disabled_pkgs.append(pkg.name)
        disabled_pkgs.sort()

    kodi_skin = ""
    if opts.clone_kodi_skin and any(p.name == "org.xbmc.kodi" for p in inventory.packages):
        try:
            active_skin, _note = kodi.read_active_skin(adb)
            if (active_skin
                    and active_skin != "skin.estuary"
                    and active_skin in kodi.SKIN_TITLES):
                kodi_skin = active_skin
        except Exception:  # noqa: BLE001
            kodi_skin = ""

    profile = CloneProfile(
        source_serial=source_serial,
        source_model=source_model,
        source_fire_os=source_fire_os,
        created=_dt.datetime.now().replace(microsecond=0).isoformat(),
        apps=cloned_apps,
        tweaks=tweaks,
        protections=protections,
        disabled_packages=disabled_pkgs,
        kodi_active_skin=kodi_skin,
        profile_dir=base_dir,
    )
    profile.save(base_dir / "profile.json")
    return profile


def _target_abis(adb: AdbClient) -> List[str]:
    raw = (adb.getprop("ro.product.cpu.abilist") or adb.getprop("ro.product.cpu.abi") or "").strip()
    return [part.strip() for part in raw.split(",") if part.strip()]


def _target_api(adb: AdbClient) -> int:
    raw = (adb.getprop("ro.build.version.sdk") or "").strip()
    return int(raw) if raw.isdigit() else 0


def _same_or_newer(target_pkg: packages.PackageInfo, app: ClonedAppRecord) -> bool:
    if (isinstance(target_pkg.version_code, int)
            and isinstance(app.version_code, int)
            and app.version_code > 0):
        return target_pkg.version_code >= app.version_code
    if target_pkg.version_name and app.version_name:
        return target_pkg.version_name.strip() == app.version_name.strip()
    return False


def apply_clone_profile(
    profile: CloneProfile,
    target_adb: AdbClient,
    options: Optional[CloneOptions] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> DeviceCloneReport:
    """Apply a captured ``CloneProfile`` safely to one target Fire TV device."""
    opts = options or CloneOptions()
    serial = target_adb.serial or ""
    model = (target_adb.getprop("ro.product.model") or "").strip()
    label = f"{model} ({serial})" if model else serial
    report = DeviceCloneReport(serial=serial, label=label)

    if progress:
        progress(f"Reading target device {label}\u2026")
    target_api = _target_api(target_adb)
    target_abis = _target_abis(target_adb)
    target_inv = packages.collect_inventory(target_adb)
    target_by_name = {pkg.name: pkg for pkg in target_inv.packages}

    # 1. Sideloaded apps
    if opts.clone_apps:
        for app in profile.apps:
            existing = target_by_name.get(app.package)
            if (opts.skip_existing_same_or_newer
                    and existing is not None
                    and not existing.uninstalled_for_user
                    and _same_or_newer(existing, app)):
                report.apps_skipped.append(f"{app.label} (already {existing.version_name or 'installed'})")
                continue

            files = [Path(p) for p in app.apk_files if Path(p).is_file()]
            if not files:
                report.apps_failed.append(f"{app.label} (APK file missing)")
                continue

            base_apk = next((f for f in files if f.name.lower() == "base.apk"), files[0])
            info = apkmeta.inspect_apk(base_apk)
            if info.min_sdk and target_api and info.min_sdk > target_api:
                report.apps_skipped.append(
                    f"{app.label} (requires API {info.min_sdk}, target is API {target_api})"
                )
                continue
            if info.has_native_libs and info.abis and target_abis:
                if not (set(info.abis) & set(target_abis)):
                    report.apps_skipped.append(
                        f"{app.label} (incompatible ABI {','.join(info.abis)})"
                    )
                    continue

            if progress:
                progress(f"[{label}] Installing {app.label}\u2026")
            if len(files) == 1:
                inst = apkmeta.install_apk(
                    target_adb, files[0], reinstall=True, device_abis=target_abis
                )
                if inst.verified:
                    report.apps_installed.append(app.label)
                else:
                    report.apps_failed.append(f"{app.label} ({inst.detail})")
            else:
                res = target_adb.run(
                    ["install-multiple", "-r", *[str(f) for f in files]], timeout=240
                )
                verified = bool(res.ok and _remote_apk_paths(target_adb, app.package))
                if verified:
                    report.apps_installed.append(app.label)
                else:
                    report.apps_failed.append(f"{app.label} ({res.summary(120)})")

    # 2. Performance & display tweaks
    if opts.clone_tweaks:
        anim = (
            profile.tweaks.window_animation_scale
            or profile.tweaks.transition_animation_scale
            or profile.tweaks.animator_duration_scale
            or None
        )
        sleep_to = profile.tweaks.sleep_timeout or None
        screen_to = profile.tweaks.screen_off_timeout or None
        if anim or sleep_to or screen_to:
            if progress:
                progress(f"[{label}] Applying performance & display tweaks\u2026")
            tw_results = cleaner.apply_device_tweaks(
                target_adb,
                animation_scale=anim,
                sleep_timeout=sleep_to,
                screen_off_timeout=screen_to,
            )
            report.tweaks_total = len(tw_results)
            report.tweaks_verified = sum(1 for r in tw_results if r.verified)

    # 3. Auto-update & sideload controls
    if opts.clone_update_sideload_controls:
        if progress:
            progress(f"[{label}] Applying auto-update & sideload protection controls\u2026")
        pr_results = []
        pr_results.extend(
            cleaner.apply_update_controls(
                target_adb, profile.protections.auto_updates_restricted
            )
        )
        pr_results.extend(
            cleaner.apply_sideload_controls(
                target_adb, profile.protections.sideload_unrestricted
            )
        )
        report.protections_total = len(pr_results)
        report.protections_verified = sum(1 for r in pr_results if r.verified)

    # 4. Safe disabled bloatware (re-classified strictly on the TARGET device)
    if opts.clone_disabled_bloatware and profile.disabled_packages:
        if progress:
            progress(f"[{label}] Applying safe disabled bloatware state\u2026")
        for pkg_name in profile.disabled_packages:
            if not re.match(r"^[A-Za-z0-9._]+$", pkg_name):
                continue
            target_pkg = target_by_name.get(pkg_name)
            if target_pkg is None or not target_pkg.enabled or target_pkg.uninstalled_for_user:
                continue
            assessment = risk.classify(target_pkg)
            if assessment.level == risk.RED or not assessment.can_disable:
                continue
            dis_res = target_adb.shell(f"pm disable-user --user 0 {pkg_name}", timeout=20)
            out_lo = (dis_res.combined or "").lower()
            if dis_res.ok and "disabled" in out_lo:
                report.bloatware_disabled += 1

    # 5. Active Kodi skin (if installed on target)
    if opts.clone_kodi_skin and profile.kodi_active_skin:
        kodi_present = bool(_remote_apk_paths(target_adb, "org.xbmc.kodi"))
        if kodi_present:
            if progress:
                progress(f"[{label}] Pushing Kodi skin {profile.kodi_active_skin}\u2026")
            try:
                skin_rep = kodi.push_skin_update_queue(
                    target_adb,
                    [profile.kodi_active_skin],
                    activate_skin_id=profile.kodi_active_skin,
                    download_dir=paths.DOWNLOAD_DIR,
                    backup_dir=paths.BACKUP_DIR,
                    progress=progress,
                )
                if skin_rep.activated:
                    report.kodi_skin_applied = profile.kodi_active_skin
                elif skin_rep.errors:
                    report.errors.extend(skin_rep.errors)
            except Exception as exc:  # noqa: BLE001
                report.errors.append(f"Kodi skin error: {exc}")

    return report


def clone_fire_tv_to_targets(
    adb_path: str,
    source_serial: str,
    target_serials: Sequence[str],
    *,
    options: Optional[CloneOptions] = None,
    work_dir: Optional[Path] = None,
    progress: Optional[Callable[[str], None]] = None,
) -> Tuple[CloneProfile, List[DeviceCloneReport]]:
    """Capture once from ``source_serial`` and apply to every target serial."""
    opts = options or CloneOptions()
    src_client = AdbClient(adb_path)
    src_client.serial = source_serial
    profile = capture_clone_profile(src_client, work_dir=work_dir, options=opts, progress=progress)

    reports: List[DeviceCloneReport] = []
    for target_serial in target_serials:
        if not target_serial or target_serial == source_serial:
            continue
        tgt_client = AdbClient(adb_path)
        tgt_client.serial = target_serial
        try:
            rep = apply_clone_profile(profile, tgt_client, options=opts, progress=progress)
        except Exception as exc:  # noqa: BLE001
            rep = DeviceCloneReport(serial=target_serial, label=target_serial, errors=[str(exc)])
        reports.append(rep)
    return profile, reports
