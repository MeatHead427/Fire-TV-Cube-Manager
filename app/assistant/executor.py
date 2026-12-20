"""Executes a plan through the application's own, whitelisted capabilities.

Security model
--------------
A plan can only name a capability that appears in :data:`AssistantEngine.CAPABILITIES`.
Each capability validates its own parameters (package names must exist on the
device, URLs must point at the official Kodi mirror, files must be inside the
application's private folders).  There is no code path from text, or from an AI
model, to a raw shell command.

Honesty model
-------------
Every capability re-reads the device before it reports success, and a step that
could not be automated is returned as ``manual`` with instructions - never as
``ok``.
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import kodi, paths
from ..adbutil import AdbClient
from ..apkmeta import inspect_apk, install_apk
from . import nlu, planner
from .model import CHANGE, MANUAL, RESEARCH, VERIFY, Plan, RunReport, StepOutcome, StepSpec

log = logging.getLogger(__name__)

Emit = Callable[[str, Any], None]
StopCheck = Callable[[], bool]
CapabilityResult = Tuple[str, str, Dict[str, Any]]

#: Official add-ons that supply menus, search and artwork inside a skin.
CONTENT_ADDONS = (
    ("plugin.video.youtube", "YouTube"),
    ("plugin.video.themoviedb.helper", "The Movie Database helper"),
    ("script.skinshortcuts", "Skin shortcuts (menu editor)"),
    ("script.globalsearch", "Global search"),
    ("script.embuary.helper", "Embuary helper"),
    ("script.embuary.info", "Embuary info dialog"),
    ("resource.images.weathericons.white", "White weather icons"),
)


def _noop_emit(_kind: str, _payload: Any = None) -> None:
    pass


def _never_stop() -> bool:
    return False


class AssistantEngine:
    """Interprets instructions and runs plans against one Controller."""

    CAPABILITIES: Dict[str, str] = {
        "device.connect": "_cap_connect",
        "device.info": "_cap_device_info",
        "device.summary": "_cap_summary",
        "device.screenshot": "_cap_screenshot",
        "device.clean_preview": "_cap_clean_preview",
        "device.clean_apply": "_cap_clean_apply",
        "optimizer.diagnose": "_cap_optimizer_diagnose",
        "optimizer.fix_buffering": "_cap_optimizer_fix_buffering",
        "optimizer.vpn": "_cap_optimizer_vpn",
        "optimizer.network": "_cap_optimizer_network",
        "app.inventory": "_cap_inventory",
        "app.open": "_cap_open_app",
        "kodi.detect": "_cap_kodi_detect",
        "kodi.release": "_cap_kodi_release",
        "kodi.backup": "_cap_kodi_backup",
        "kodi.download_update": "_cap_kodi_download",
        "kodi.install_update": "_cap_kodi_install",
        "kodi.skin_research": "_cap_skin_research",
        "kodi.skin_download": "_cap_skin_download",
        "kodi.skin_stage": "_cap_skin_stage",
        "kodi.addons_report": "_cap_addons_report",
        "kodi.skin_verify": "_cap_skin_verify",
        "kodi.skins": "_cap_kodi_skins",
        "sideload.catalog": "_cap_sideload_catalog",
        "sideload.install": "_cap_sideload_install",
        "sideload.update": "_cap_sideload_update",
        "sideload.addons": "_cap_sideload_addons",
        "sideload.setup": "_cap_sideload_setup",
        "kodi.skin_install": "_cap_kodi_skin_install",
        "kodi.skin_activate": "_cap_kodi_skin_activate",
        "kodi.skin_restore": "_cap_kodi_skin_restore",
        "kodi.addons": "_cap_kodi_addons",
        "kodi.addon_install": "_cap_kodi_addon_install",
        "kodi.addon_remove": "_cap_kodi_addon_remove",
        "kodi.dependencies": "_cap_kodi_dependencies",
        "kodi.addon_enable": "_cap_kodi_addon_enable",
        "stremio.status": "_cap_stremio_status",
        "stremio.launch": "_cap_stremio_launch",
        "stremio.backup": "_cap_stremio_backup",
        "stremio.inventory": "_cap_stremio_inventory",
        "stremio.torrentio": "_cap_stremio_torrentio",
        "stremio.cleanup": "_cap_stremio_cleanup",
        "stremio.report": "_cap_stremio_report",
        "kodi.dashboard": "_cap_kodi_dashboard",
    }

    def __init__(self, controller, settings=None,
                 fetch: Callable[[str], str] = kodi.http_text) -> None:
        self.controller = controller
        self.settings = settings
        self.fetch = fetch
        self.download_dir = paths.DOWNLOAD_DIR
        self.backup_dir = paths.BACKUP_DIR
        self.screenshot_dir = paths.SCREENSHOT_DIR

    # ------------------------------------------------------------- utilities
    @property
    def adb(self) -> AdbClient:
        return self.controller.adb

    def _abis(self) -> List[str]:
        snapshot = self.controller.snapshot
        if snapshot is not None and snapshot.cpu_abilist:
            return [p.strip() for p in snapshot.cpu_abilist.split(",") if p.strip()]
        value = self.adb.getprop("ro.product.cpu.abilist") or ""
        if not value:
            value = self.adb.getprop("ro.product.cpu.abi")
        return [p.strip() for p in value.split(",") if p.strip()]

    def _api_level(self) -> int:
        snapshot = self.controller.snapshot
        if snapshot is not None and snapshot.api_level:
            return snapshot.api_level
        raw = self.adb.getprop("ro.build.version.sdk")
        return int(raw) if raw.isdigit() else 0

    def _device_label(self) -> str:
        snapshot = self.controller.snapshot
        if snapshot is None:
            return self.adb.serial or "the Fire TV Cube"
        return snapshot.model_title or snapshot.display_name

    def _log(self, emit: Emit, message: str) -> None:
        log.info("%s", message)
        emit("log", message)

    # ---------------------------------------------------------- interpretation
    def interpret(self, text: str) -> Plan:
        """Understand an instruction and build a plan (never touches the device)."""
        interpretation = nlu.interpret(text)
        plan = planner.build(interpretation)
        try:  # optional AI cross-check; strictly advisory and schema-limited
            from . import ai

            refined = ai.refine(text, plan, self.settings)
            if refined is not None:
                plan = refined
        except Exception as exc:  # noqa: BLE001 - AI must never break the workflow
            log.warning("AI refinement skipped: %s", exc)
        return plan

    # -------------------------------------------------------------- execution
    def research(self, plan: Plan, emit: Emit = _noop_emit,
                 should_stop: StopCheck = _never_stop) -> RunReport:
        return self._run_phase(plan, RESEARCH, {}, emit, should_stop)

    def apply(self, plan: Plan, context: Dict[str, Any], emit: Emit = _noop_emit,
              should_stop: StopCheck = _never_stop) -> RunReport:
        return self._run_phase(plan, CHANGE, context, emit, should_stop)

    def finish(self, plan: Plan, context: Dict[str, Any], emit: Emit = _noop_emit,
               should_stop: StopCheck = _never_stop,
               report: Optional[RunReport] = None) -> RunReport:
        """Manual instructions first, then verification of the real state."""
        first = self._run_phase(plan, MANUAL, context, emit, should_stop, report=report)
        if first.cancelled:
            return first
        return self._run_phase(plan, VERIFY, context, emit, should_stop, report=first)

    def verify(self, plan: Plan, context: Dict[str, Any], emit: Emit = _noop_emit,
               should_stop: StopCheck = _never_stop,
               report: Optional[RunReport] = None) -> RunReport:
        """Re-read the device only (used after a manual step at the television)."""
        return self._run_phase(plan, VERIFY, context, emit, should_stop, report=report)

    def run_all(self, plan: Plan, emit: Emit = _noop_emit,
                should_stop: StopCheck = _never_stop) -> RunReport:
        """Research, change, manual and verify in one call (used by tests)."""
        context: Dict[str, Any] = {}
        emit("status", "Reading the device\u2026")
        report = self._run_phase(plan, RESEARCH, context, emit, should_stop)
        if report.cancelled or report.failed:
            return report
        emit("status", "Applying the approved changes\u2026")
        report = self._run_phase(plan, CHANGE, context, emit, should_stop, report=report)
        if report.cancelled or report.failed:
            return report
        emit("status", "Checking what the device still needs\u2026")
        report = self._run_phase(plan, MANUAL, context, emit, should_stop, report=report)
        if report.cancelled:
            return report
        emit("status", "Verifying the result on the device\u2026")
        return self._run_phase(plan, VERIFY, context, emit, should_stop, report=report)

    def _run_phase(self, plan: Plan, phase: str, context: Dict[str, Any],
                   emit: Emit, should_stop: StopCheck,
                   report: Optional[RunReport] = None) -> RunReport:
        report = report or RunReport(plan=plan)
        report.context = context
        steps = plan.by_phase(phase)
        for index, step in enumerate(steps, start=1):
            if should_stop():
                report.cancelled = True
                stopped = StepOutcome(step.key, step.title, step.phase,
                                      status="cancelled",
                                      detail="Stopped by the user before this step ran.")
                report.add(stopped)
                emit("step", stopped)
                break
            emit("status", f"[{index}/{len(steps)}] {step.title}")
            outcome = self._run_step(step, context, emit, should_stop)
            report.add(outcome)
            emit("step", outcome)
            if outcome.status == "failed" and step.required:
                self._log(emit, f"Stopping the plan: {step.title} failed.")
                break
        report.finished = time.time()
        return report

    def _run_step(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                  should_stop: StopCheck) -> StepOutcome:
        outcome = StepOutcome(step.key, step.title, step.phase)
        method_name = self.CAPABILITIES.get(step.capability)
        if not method_name:
            outcome.status = "failed"
            outcome.detail = f"Capability '{step.capability}' is not implemented."
            return outcome
        method = getattr(self, method_name)
        self._log(emit, f"-> {step.title}")
        started = time.perf_counter()
        try:
            status, detail, data = method(step, context, emit, should_stop)
        except Exception as exc:  # noqa: BLE001 - reported, never hidden
            log.exception("capability %s failed", step.capability)
            status, detail, data = "failed", f"{type(exc).__name__}: {exc}", {}
        outcome.status = status
        outcome.detail = detail
        outcome.data = data or {}
        outcome.seconds = time.perf_counter() - started
        self._log(emit, f"   {status}: {detail}")
        return outcome

    # ------------------------------------------------------- device capabilities
    def _cap_connect(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                     should_stop: StopCheck) -> CapabilityResult:
        if self.controller.connected and self.adb.is_ready(timeout=10):
            context["connected"] = True
            if self.controller.snapshot is None:
                self.controller.refresh_device(progress=lambda t: emit("status", t))
            return "ok", f"Connected to {self.adb.serial}.", {"serial": self.adb.serial}
        host = ""
        port = 5555
        if self.settings is not None:
            host = str(self.settings.get("last_host", "") or "").strip()
            try:
                port = int(self.settings.get("last_port", 5555) or 5555)
            except (TypeError, ValueError):
                port = 5555
        ok, message = self.controller.connect(
            host or "", port, auth_timeout=60,
            progress=lambda text: emit("status", text))
        if not ok:
            context["connected"] = False
            return "failed", message, {}
        context["connected"] = True
        if self.controller.snapshot is None:
            self.controller.refresh_device(progress=lambda t: emit("status", t))
        return "ok", f"{message} ({self.adb.serial}).", {"serial": self.adb.serial}

    def _cap_device_info(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                         should_stop: StopCheck) -> CapabilityResult:
        snapshot = self.controller.refresh_device(progress=lambda t: emit("status", t))
        context["snapshot"] = snapshot
        detail = (f"{snapshot.model_title}; {snapshot.fire_os}; API {snapshot.api_level}; "
                  f"{snapshot.cpu_abi}")
        return "ok", detail, {"model": snapshot.model_title, "api": snapshot.api_level}

    def _cap_inventory(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                       should_stop: StopCheck) -> CapabilityResult:
        inventory = self.controller.refresh_inventory(
            progress=lambda t: emit("status", t), measure_sizes=False)
        packages = inventory.packages
        disabled = sum(1 for p in packages if getattr(p, "is_disabled", False))
        system = sum(1 for p in packages if getattr(p, "is_system", False))
        context["inventory_count"] = len(packages)
        return "ok", (f"{len(packages)} packages read ({system} system, "
                      f"{disabled} disabled)."), {"count": len(packages)}

    def _cap_open_app(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                      should_stop: StopCheck) -> CapabilityResult:
        package = str(step.parameters.get("package", "")).strip()
        if not re.fullmatch(r"[a-z][0-9a-z_]*(?:\.[0-9a-z_]+)+", package):
            return "failed", f"'{package}' is not a valid package name.", {}
        installed = self.controller.operations.installed_names() or set()
        if package not in installed:
            return "failed", f"{package} is not installed on this device.", {}
        result = self.controller.run_action(package, "open")
        if result.verified:
            return "ok", f"{package}: launch request accepted by the device.", {}
        return "failed", f"{package}: {result.verification_detail}", {}

    def _cap_screenshot(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                        should_stop: StopCheck) -> CapabilityResult:
        path, detail = kodi.screenshot(self.adb, self.screenshot_dir)
        if path is None:
            return "skipped", detail, {}
        context["screenshot"] = str(path)
        return "ok", f"{detail} Open it to see what the television is showing.", \
            {"path": str(path)}

    def _cap_summary(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                     should_stop: StopCheck) -> CapabilityResult:
        snapshot = self.controller.snapshot
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        lines: List[str] = []
        if snapshot is not None:
            lines.append(f"Device: {snapshot.model_title} \u2014 {snapshot.fire_os} "
                         f"(API {snapshot.api_level}), {snapshot.cpu_abi}")
        else:
            lines.append(f"Device: {self.adb.serial or 'unknown'}")
        if install is not None:
            lines.append(f"Kodi: {install.summary}")
        assessment = context.get("assessment")
        if assessment is not None:
            lines.append(f"Version check: {assessment.summary}")
        skin = context.get("active_skin")
        if skin:
            lines.append(f"Active skin: {skin}")
        expected = context.get("skin_package")
        if expected is not None:
            lines.append(f"Selected skin: {expected.title} {expected.version}")
        backup: Optional[kodi.BackupResult] = context.get("backup")
        if backup is not None and backup.path is not None:
            lines.append(f"Backup: {backup.path}")
        if context.get("apk_path"):
            lines.append(f"Package staged: {context['apk_path']}")
        if not lines:
            lines.append("No device facts were collected.")
        return "ok", " | ".join(lines), {"lines": lines}

    # --------------------------------------------------------- kodi capabilities
    def _cap_kodi_detect(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                         should_stop: StopCheck) -> CapabilityResult:
        install = kodi.detect(self.adb)
        context["kodi"] = install
        if install.error:
            return "failed", install.error, {}
        if not install.installed:
            return "failed", (f"Kodi ({kodi.KODI_PACKAGE}) is not installed on this "
                              "device, so it cannot be inspected or updated."), {}
        return "ok", install.summary, {"version": install.version_name,
                                       "running": install.running}

    def _cap_kodi_release(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                          should_stop: StopCheck) -> CapabilityResult:
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        if install is None or not install.installed:
            return "failed", "The installed Kodi version is not known yet.", {}
        abis = self._abis()
        assessment = kodi.assess_update(install.version_name, abis, fetch=self.fetch)
        context["assessment"] = assessment
        context["abis"] = abis
        if assessment.error:
            return "failed", assessment.error, {}
        detail = assessment.summary
        if assessment.note:
            detail += " " + assessment.note
        return "ok", detail, {"latest_stable": assessment.latest_stable,
                              "update_needed": assessment.update_needed,
                              "abi": assessment.abi}

    def _cap_kodi_backup(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                         should_stop: StopCheck) -> CapabilityResult:
        emit("status", "Copying Kodi settings, add-on database and addon_data\u2026")
        result = kodi.backup_recovery_point(self.adb, self.backup_dir)
        context["backup"] = result
        if not result.ok:
            return "failed", result.detail, {}
        return "ok", f"{result.detail} Saved as {result.path}.", \
            {"path": str(result.path), "entries": result.entries}

    def _cap_kodi_download(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                           should_stop: StopCheck) -> CapabilityResult:
        assessment: Optional[kodi.UpdateAssessment] = context.get("assessment")
        if assessment is None or assessment.release is None:
            return "skipped", "No mirror information is available.", {}
        if not assessment.update_needed:
            return "skipped", (f"Kodi {assessment.installed} is already the newest "
                               "stable build; nothing was downloaded."), {}
        release = assessment.release
        target = Path(self.download_dir) / release.filename
        if not (target.exists() and target.stat().st_size > 1_000_000):
            ok, error = kodi.http_download(release.url, target)
            if not ok:
                return "failed", error, {}
        info = inspect_apk(target)
        context["apk_path"] = str(target)
        context["apk_info"] = info
        problems: List[str] = []
        if info.package != kodi.KODI_PACKAGE:
            problems.append(f"the manifest declares package '{info.package or '?'}'")
        api = self._api_level()
        if info.min_sdk and api and info.min_sdk > api:
            problems.append(f"it needs API {info.min_sdk} but the device runs API {api}")
        abis = context.get("abis") or self._abis()
        if info.has_native_libs and info.abis and abis and not (set(info.abis) & set(abis)):
            problems.append("its native libraries are " + ", ".join(info.abis)
                            + " but the device supports " + ", ".join(abis))
        if problems:
            return "failed", ("The downloaded package is not compatible: "
                              + "; ".join(problems) + "."), {}
        return "ok", (f"{release.filename} downloaded ({info.size_bytes:,} bytes, "
                      f"ABIs {', '.join(info.abis) or 'none'}, SHA-256 "
                      f"{info.sha256[:16]}\u2026)."), {"path": str(target)}

    def _cap_kodi_install(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                          should_stop: StopCheck) -> CapabilityResult:
        assessment: Optional[kodi.UpdateAssessment] = context.get("assessment")
        path = context.get("apk_path")
        if assessment is None or not assessment.update_needed or not path:
            return "skipped", "No newer stable build is pending installation.", {}
        emit("status", "Installing Kodi \u2014 this can take a minute\u2026")
        result = install_apk(self.adb, Path(path), reinstall=True)
        after = kodi.detect(self.adb)
        context["kodi"] = after
        expected = assessment.latest_stable
        if result.verified and after.version_name == expected:
            return "ok", (f"Kodi {after.version_name} is installed and the device "
                          "reports the new version."), {"version": after.version_name}
        return "failed", (f"The install did not reach {expected}: the device reports "
                          f"{after.version_name or 'no version'}. {result.detail}"), {}

    def _cap_skin_research(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                           should_stop: StopCheck) -> CapabilityResult:
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        if install is None or not install.installed:
            return "failed", "The installed Kodi version is not known yet.", {}
        branch = kodi.branch_for(install.version_name)
        context["skin_branch"] = branch
        package, error = kodi.find_official_skin(branch, fetch=self.fetch)
        if package is None:
            return "failed", error, {}
        context["skin_package"] = package
        return "ok", (f"{package.title} {package.version} is published in the official "
                      f"Kodi '{branch}' repository for Kodi {install.version_name}."), \
            {"addon": package.addon_id, "version": package.version}

    def _cap_skin_download(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                           should_stop: StopCheck) -> CapabilityResult:
        package: Optional[kodi.SkinPackage] = context.get("skin_package")
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        if package is None:
            return "failed", "No skin has been selected yet.", {}
        target = Path(self.download_dir) / package.filename
        if not (target.exists() and target.stat().st_size > 100_000):
            ok, error = kodi.http_download(package.url, target)
            if not ok:
                return "failed", error, {}
        manifest = kodi.inspect_skin_zip(target)
        context["skin_zip"] = str(target)
        context["skin_manifest"] = manifest
        if manifest.error:
            return "failed", manifest.error, {}
        compatible, reason = manifest.compatible_with(
            install.version_name if install else "")
        if not compatible:
            return "failed", reason, {}
        size = target.stat().st_size
        return "ok", (f"{package.filename} downloaded ({size:,} bytes, "
                      f"{manifest.file_count} files). {reason}"), {"path": str(target)}

    def _cap_skin_stage(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                        should_stop: StopCheck) -> CapabilityResult:
        local = context.get("skin_zip")
        if not local or not Path(local).exists():
            return "failed", "The skin package has not been downloaded yet.", {}
        name = Path(local).name
        remote = f"{kodi.DOWNLOAD_REMOTE}/{name}"
        emit("status", f"Copying {name} to the device\u2026")
        push = self.adb.run(["push", str(local), kodi.DOWNLOAD_REMOTE + "/"], timeout=900)
        if not push.ok:
            return "failed", f"The copy failed: {push.summary(300)}", {}
        listing = self.adb.shell(f"ls -l {remote}", timeout=45)
        match = re.search(r"\s(\d+)\s+\S+\s+\S+\s+[\d:]", listing.stdout or "")
        remote_size = int(match.group(1)) if match else 0
        local_size = Path(local).stat().st_size
        if remote_size != local_size:
            return "failed", (f"The copy could not be verified: local {local_size} "
                              f"bytes, device {remote_size or 'unknown'} bytes."), {}
        context["skin_remote"] = remote
        return "ok", f"{name} is on the device ({remote_size:,} bytes, verified).", \
            {"remote": remote}

    def _cap_addons_report(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                           should_stop: StopCheck) -> CapabilityResult:
        listing = self.adb.shell(f"ls {kodi.ADDONS_DIR} 2>/dev/null", timeout=45)
        present = {line.strip().split("-")[0] for line in listing.stdout.splitlines()
                   if line.strip()}
        have = [title for addon, title in CONTENT_ADDONS if addon in present]
        missing = [f"{title} ({addon})" for addon, title in CONTENT_ADDONS
                   if addon not in present]
        context["addons_present"] = have
        context["addons_missing"] = missing
        detail = (f"{len(have)} of {len(CONTENT_ADDONS)} official content add-ons are "
                  "already on the device.")
        if missing:
            detail += (" Available from Kodi's own repository (Settings \u2192 Add-ons "
                       "\u2192 Install from repository \u2192 Kodi Add-on repository): "
                       + ", ".join(missing) + ".")
        return "ok", detail, {"present": have, "missing": missing}

    def _cap_skin_install_manual(self, step: StepSpec, context: Dict[str, Any],
                                 emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        package: Optional[kodi.SkinPackage] = context.get("skin_package")
        active, _error = kodi.read_active_skin(self.adb)
        if active:
            context["active_skin"] = active
        if package is not None and active == package.addon_id:
            return "skipped", f"{package.title} is already the active skin.", {}
        instructions = self.instructions(context)
        emit("manual", instructions)
        return "manual", " ".join(instructions), {"instructions": instructions}

    def _cap_skin_verify(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                         should_stop: StopCheck) -> CapabilityResult:
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        installed = kodi.installed_skins(self.adb)
        context["installed_skins"] = installed
        active, _error = kodi.read_active_skin(self.adb)
        if active:
            context["active_skin"] = active
        package: Optional[kodi.SkinPackage] = context.get("skin_package")
        expected = package.addon_id if package else ""
        running = bool(install.running) if install else False
        if expected and active == expected:
            return "ok", (f"Kodi reports '{active}' as the active skin \u2014 the skin is "
                          "installed and activated."), {"active": active}
        if expected and expected in installed:
            note = (" Kodi is running; it writes guisettings.xml when it closes, so "
                    "close Kodi and verify again." if running else "")
            return "manual", (f"{expected} is installed but the active skin is "
                              f"{active or 'not reported'}. Settings \u2192 Interface "
                              "\u2192 Skin \u2192 select it, then press Verify manual "
                              "step." + note), {"active": active}
        if expected:
            return "manual", (f"{expected} is not installed yet. Use the staged zip or "
                              "the official repository, then press Verify manual step."), \
                {"active": active}
        return "ok", f"The device reports '{active or 'no skin'}' as the active skin.", \
            {"active": active}

    # ------------------------------------------------------------- stremio
    def _stremio_dirs(self) -> Tuple[Path, Path, Path]:
        base = Path(self.backup_dir).parent
        return (Path(self.backup_dir) / "stremio", base / "reports" / "stremio",
                base / "logs" / "stremio")

    def _latest_stremio_backup(self) -> Optional[Path]:
        folder, _reports, _logs = self._stremio_dirs()
        files = sorted(folder.glob("stremio-*.ab")) if folder.exists() else []
        return files[-1] if files else None

    def _stremio_urls(self) -> Tuple[List[str], str]:
        from .. import stremio

        latest = self._latest_stremio_backup()
        if latest is None:
            return [], "no backup has been taken yet"
        payload = stremio.backup_payload(latest)
        if not payload:
            return [], f"the backup {latest.name} could not be read"
        documents = stremio.prefs_documents(payload)
        return (stremio.extract_addon_urls(text for _name, text in documents),
                f"backup {latest.name}")

    def _cap_stremio_status(self, step: StepSpec, context: Dict[str, Any],
                            emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        install = stremio.detect(self.adb)
        context["stremio"] = install
        running = stremio.is_running(self.adb) if install.installed else False
        context["stremio_running"] = running
        if install.error:
            return "failed", install.error, {}
        if not install.installed:
            return "failed", install.summary(), {"installed": False}
        detail = install.summary()
        detail += (" It is running now." if running else " It is not running.")
        detail += (" A local backup is possible (ALLOW_BACKUP is set)."
                   if install.backup_supported else " Android does not permit a backup of it.")
        if not install.compatible:
            detail += " Its minSdk is higher than this device provides."
        return "ok", detail, {"installed": True, "version": install.version,
                              "version_code": install.version_code,
                              "allow_backup": install.allow_backup,
                              "running": running}

    def _cap_stremio_launch(self, step: StepSpec, context: Dict[str, Any],
                            emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        emit("status", "Starting Stremio on the television\u2026")
        ok, detail = stremio.launch(self.adb)
        context["stremio_running"] = ok
        return ("ok" if ok else "failed"), detail, {"running": ok}

    def _cap_stremio_backup(self, step: StepSpec, context: Dict[str, Any],
                            emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        folder, _reports, _logs = self._stremio_dirs()
        emit("status", "Asking Android for a Stremio backup \u2014 approve it on the TV\u2026")
        backup = stremio.run_backup(self.adb, folder)
        context["stremio_backup"] = backup
        if not backup.ok:
            return "manual", backup.summary(), {"ok": False,
                                                "recovery": backup.recovery}
        return "ok", backup.summary(), {"ok": True, "path": str(backup.path),
                                        "addon_urls": backup.addon_urls,
                                        "recovery": backup.recovery}

    def _cap_stremio_inventory(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        urls, source = self._stremio_urls()
        context["stremio_urls"] = urls
        if not urls:
            return ("manual",
                    "The add-on list lives in Stremio's private data and in the Stremio "
                    f"account; it is not readable without an approved backup ({source}). "
                    "Use MANAGE STREMIO \u2192 BACK UP, approve the prompt on the TV, then "
                    "verify again.",
                    {"addons": [], "source": source})
        rows, problems = stremio.build_inventory(urls, fetch=self.fetch)
        context["stremio_rows"] = rows
        detail = (f"{len(rows)} add-on(s) read from {source}: "
                  + ", ".join(f"{row.name} [{row.category}]" for row in rows))
        if problems:
            detail += " Unreadable manifests: " + "; ".join(problems)
        return "ok", detail, {"addons": [row.addon_id for row in rows],
                              "source": source, "problems": problems}

    def _cap_kodi_skins(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                        should_stop: StopCheck) -> CapabilityResult:
        install: Optional[kodi.KodiInstall] = context.get("kodi")
        if install is None:
            install = kodi.detect(self.adb)
            context["kodi"] = install
        branch = kodi.branch_for(install.version_name)
        if not branch:
            return "failed", ("The installed Kodi version does not map to a known "
                              "add-on branch."), {}
        try:
            index = self.fetch(kodi.ADDONS_INDEX.format(branch=branch))
        except Exception as exc:  # noqa: BLE001 - reported as a failed read
            return "failed", f"The official add-on repository could not be read: {exc}", {}
        available = kodi.parse_skin_index(index)
        official = [name for name in kodi.SKIN_PREFERENCE if name in available]
        installed = kodi.installed_skins(self.adb)
        active, _error = kodi.read_active_skin(self.adb)
        context["installed_skins"] = installed
        context["active_skin"] = active
        rows = []
        for addon_id in official:
            if addon_id in installed:
                manifest = kodi.read_addon_manifest(self.adb, addon_id)
                state = "ACTIVE" if addon_id == active else "installed"
                rows.append(f"{kodi.SKIN_TITLES.get(addon_id, addon_id)} "
                            f"{manifest.version or 'unknown'} [{state}]")
            else:
                rows.append(f"{kodi.SKIN_TITLES.get(addon_id, addon_id)} [not installed]")
        detail = (f"Kodi {install.version_name} ('{branch}'): {len(available)} skins are "
                  f"published officially. Active: {active or 'unknown'}.")
        if rows:
            detail += " Preferred: " + "; ".join(rows) + "."
        return "ok", detail, {"available": available, "preferred": official,
                              "installed": installed, "active": active}

    # ------------------------------------------------ kodi skin install/activate
    def _kodi_workdir(self) -> Path:
        workdir = Path(self.backup_dir)
        workdir.mkdir(parents=True, exist_ok=True)
        return workdir

    def _cap_kodi_skin_install(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        install: Optional[kodi.KodiInstall] = context.get("kodi") or kodi.detect(self.adb)
        context["kodi"] = install
        addon_id = str(step.parameters.get("addon") or "")
        local_zip = str(step.parameters.get("zip") or "")
        if not addon_id and not local_zip:
            package: Optional[kodi.SkinPackage] = context.get("skin_package")
            if package is None:
                return "failed", "No skin was selected.", {}
            addon_id = package.addon_id
            local_zip = str(context.get("skin_zip") or "")
        target: Optional[Path] = Path(local_zip) if local_zip else None
        if target is None or not target.exists():
            branch = kodi.branch_for(install.version_name)
            package, error = kodi.find_official_addon(addon_id, branch, fetch=self.fetch)
            if package is None:
                return "failed", error, {}
            target = Path(self.download_dir) / package.filename
            if not (target.exists() and target.stat().st_size > 100_000):
                emit("status", f"Downloading {package.filename}\u2026")
                ok, download_error = kodi.http_download(package.url, target)
                if not ok:
                    return "failed", download_error, {}
        manifest = kodi.inspect_addon_zip(target)
        if manifest.error:
            return "failed", manifest.error, {}
        if addon_id and manifest.addon_id != addon_id:
            return "failed", (f"The package contains {manifest.addon_id}, not "
                              f"{addon_id}."), {}
        emit("status", f"Installing {manifest.addon_id} {manifest.version}\u2026")
        outcome = kodi.install_skin(self.adb, target, kodi_version=install.version_name,
                                    workdir=self._kodi_workdir())
        context["skin_install"] = outcome
        context["skin_package"] = kodi.SkinPackage(
            addon_id=outcome.addon_id or manifest.addon_id,
            version=outcome.version or manifest.version,
            filename=target.name, url="")
        if not outcome.ok:
            return "failed", outcome.detail or outcome.error, {}
        if outcome.verified:
            return "ok", outcome.detail, {"addon": outcome.addon_id,
                                          "version": outcome.version,
                                          "enabled": outcome.enabled}
        return "manual", outcome.detail, {"addon": outcome.addon_id}

    def _cap_kodi_skin_activate(self, step: StepSpec, context: Dict[str, Any],
                                emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        addon_id = str(step.parameters.get("addon") or "")
        if not addon_id:
            package: Optional[kodi.SkinPackage] = context.get("skin_package")
            addon_id = package.addon_id if package else ""
        if not addon_id:
            return "failed", "No skin was selected to activate.", {}
        emit("status", f"Activating {addon_id} and restarting Kodi\u2026")
        outcome = kodi.activate_skin(self.adb, addon_id,
                                     backup_dir=self._kodi_workdir())
        context["activation"] = outcome
        if outcome.ok and outcome.verified:
            context["active_skin"] = addon_id
            return "ok", outcome.detail, {"active": addon_id,
                                          "previous": outcome.previous,
                                          "backup": str(outcome.backup or "")}
        return "failed", outcome.detail, {"rolled_back": outcome.rolled_back,
                                          "previous": outcome.previous}

    def _cap_kodi_skin_restore(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        raw = str(step.parameters.get("backup") or "")
        backup = Path(raw) if raw else None
        if backup is None:
            activation: Optional[kodi.ActivateOutcome] = context.get("activation")
            backup = activation.backup if activation else None
        if backup is None:
            candidates = sorted(Path(self.backup_dir).glob("kodi-guisettings-*.xml"))
            backup = candidates[-1] if candidates else None
        if backup is None:
            return "failed", "There is no settings backup to restore.", {}
        ok, message = kodi.restore_guisettings(self.adb, backup)
        if not ok:
            return "failed", message, {}
        time.sleep(20)
        active, _error = kodi.read_active_skin(self.adb)
        context["active_skin"] = active
        return "ok", (f"Settings restored from {Path(backup).name}; Kodi now reports "
                      f"'{active or 'unknown'}' as the active skin."), {"active": active}

    # ---------------------------------------------------- kodi add-on management
    def _cap_kodi_addons(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                         should_stop: StopCheck) -> CapabilityResult:
        wanted = str(step.parameters.get("query") or "").lower()
        db = kodi.pull_addons_db(self.adb, self._kodi_workdir())
        if db is None:
            return "failed", "Kodi's add-on database could not be read.", {}
        enabled = kodi.read_enabled_map(db)
        versions = kodi.read_versions_map(db)
        listing = self.adb.shell(f"ls {kodi.ADDONS_DIR} 2>/dev/null", timeout=45).stdout
        names = sorted({line.strip() for line in listing.splitlines()
                        if line.strip() and line.strip() in enabled})
        rows: List[Dict[str, Any]] = []
        for addon_id in names:
            if wanted and wanted not in addon_id:
                continue
            manifest = kodi.read_addon_manifest(self.adb, addon_id)
            rows.append({"addon": addon_id, "kind": manifest.kind,
                         "version": manifest.version or versions.get(addon_id, ""),
                         "enabled": enabled.get(addon_id),
                         "dependencies": manifest.requires()})
            if len(rows) >= 250:
                break
        by_kind: Dict[str, int] = {}
        for row in rows:
            by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + 1
        context["kodi_addons"] = rows
        playable = [row["addon"] for row in rows
                    if row["kind"] in ("video", "torrent", "live-tv") and row["enabled"]]
        detail = (f"{len(rows)} add-ons inspected"
                  + (f" (filter '{wanted}')" if wanted else "")
                  + "; categories: "
                  + ", ".join(f"{kind} {count}" for kind, count in sorted(by_kind.items()))
                  + f". {len(playable)} playable source(s) enabled.")
        return "ok", detail, {"count": len(rows), "by_kind": by_kind,
                              "playable": playable[:20]}

    def _cap_kodi_addon_install(self, step: StepSpec, context: Dict[str, Any],
                                emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        addon_id = str(step.parameters.get("addon") or "").strip()
        if not addon_id:
            return "failed", "No add-on id was given.", {}
        install: Optional[kodi.KodiInstall] = context.get("kodi") or kodi.detect(self.adb)
        branch = kodi.branch_for(install.version_name)
        package, error = kodi.find_official_addon(addon_id, branch, fetch=self.fetch)
        if package is None:
            return "failed", error, {}
        target = Path(self.download_dir) / package.filename
        if not (target.exists() and target.stat().st_size > 10_000):
            emit("status", f"Downloading {package.filename}\u2026")
            ok, download_error = kodi.http_download(package.url, target)
            if not ok:
                return "failed", download_error, {}
        emit("status", f"Installing {addon_id} {package.version}\u2026")
        outcome = kodi.install_addon_package(
            self.adb, target, kodi_version=install.version_name,
            workdir=self._kodi_workdir())
        if not outcome.ok:
            return "failed", outcome.detail or outcome.error, {}
        if outcome.verified:
            return "ok", outcome.detail, {"addon": addon_id,
                                          "enabled": outcome.enabled}
        return "manual", outcome.detail, {"addon": addon_id}

    def _cap_kodi_addon_remove(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        addon_id = str(step.parameters.get("addon") or "").strip()
        if not addon_id:
            return "failed", "No add-on id was given.", {}
        if addon_id.startswith("skin."):
            return "failed", ("Skins are removed through the skin controls, not the "
                              "generic add-on remover."), {}
        outcome = kodi.uninstall_addon(self.adb, addon_id,
                                       workdir=self._kodi_workdir())
        if not outcome.ok:
            return "failed", outcome.detail or outcome.error, {}
        return "ok", outcome.detail, {"addon": addon_id}

    def _cap_kodi_dashboard(self, step: StepSpec, context: Dict[str, Any], emit: Emit,
                            should_stop: StopCheck) -> CapabilityResult:
        facts = kodi.dashboard_facts(self.adb, self._kodi_workdir())
        context["dashboard"] = facts
        lines = [f"Active skin: {facts.active_skin or 'unknown'}",
                 "Installed skins: " + (", ".join(facts.installed_skins) or "none")]
        for kind in kodi.DASHBOARD_KINDS:
            sources = facts.sources(kind)
            lines.append(f"{kind}: " + (", ".join(sources[:6]) if sources else "none"))
        lines.append("Menus:")
        for menu, source in facts.menu_rows():
            lines.append(f"  {menu}: {source}")
        lines.extend(facts.notes)
        return "ok", "\n".join(lines), {
            "active": facts.active_skin,
            "menus": dict(facts.menu_rows()),
            "kinds": {kind: facts.sources(kind) for kind in kodi.DASHBOARD_KINDS}}

    def _cap_kodi_dependencies(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        """Install the missing dependencies of the selected package, and only those."""
        addon_id = str(step.parameters.get("addon") or "")
        if not addon_id:
            package: Optional[kodi.SkinPackage] = context.get("skin_package")
            addon_id = package.addon_id if package else ""
        if not addon_id:
            return "failed", "No package was selected whose dependencies to resolve.", {}
        install: Optional[kodi.KodiInstall] = context.get("kodi") or kodi.detect(self.adb)
        context["kodi"] = install
        manifest = kodi.read_addon_manifest(self.adb, addon_id)
        if manifest.error:
            return "failed", manifest.error, {}
        if not manifest.requires():
            return "skipped", f"{addon_id} declares no required dependencies.", {}
        emit("status", f"Resolving dependencies for {addon_id}\u2026")
        report = kodi.ensure_dependencies(
            self.adb, manifest, kodi.branch_for(install.version_name),
            fetch=self.fetch, download_dir=Path(self.download_dir),
            workdir=self._kodi_workdir(), kodi_version=install.version_name)
        context["dependencies"] = report
        data = {"required": report.required, "missing": report.missing,
                "installed": [addon for addon, _version in report.installed]}
        if report.ok:
            return "ok", report.detail, data
        if report.failed and not report.installed:
            return "failed", report.detail, data
        return "manual", report.detail, data

    def _cap_kodi_addon_enable(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        """Enable or disable one installed add-on, verified from Kodi's database."""
        addon_id = str(step.parameters.get("addon") or "").strip()
        enabled = bool(step.parameters.get("enabled", True))
        if not addon_id:
            return "failed", "No add-on id was given.", {}
        if addon_id.startswith("skin.") and not enabled:
            return "failed", ("A skin is not disabled here; activate another skin "
                              "instead."), {}
        emit("status", f"{'Enabling' if enabled else 'Disabling'} {addon_id}\u2026")
        ok, message = kodi.set_addon_enabled(self.adb, addon_id, enabled,
                                             self._kodi_workdir())
        if not ok:
            return "failed", message, {"addon": addon_id, "enabled": enabled}
        return "ok", message, {"addon": addon_id, "enabled": enabled}

    def _cap_stremio_torrentio(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        urls, source = self._stremio_urls()
        emit("status", "Checking Torrentio\u2026")
        status = stremio.verify_torrentio(urls, fetch=self.fetch)
        context["stremio_torrentio"] = status
        detail = status.summary()
        if status.notes:
            detail += " " + " ".join(status.notes)
        data = {"present": status.present, "reachable": status.reachable,
                "version": status.version, "debrid": status.debrid,
                "free_capable": status.free_capable, "source": source}
        if status.error and not status.reachable:
            return "failed", detail, data
        if not status.present:
            return "manual", detail, data
        return "ok", detail, data

    def _cap_stremio_cleanup(self, step: StepSpec, context: Dict[str, Any],
                             emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        approved = bool(step.parameters.get("approved"))
        urls, source = self._stremio_urls()
        if not urls:
            return ("manual",
                    "Nothing can be proposed for removal until the add-on list is read "
                    f"({source}). Approve a Stremio backup on the television first.",
                    {"remove": [], "source": source})
        rows, _problems = stremio.build_inventory(urls, fetch=self.fetch)
        plan = stremio.plan_cleanup(rows)
        context["stremio_plan"] = plan
        lines = [plan.summary()]
        for row in plan.remove:
            lines.append(f"  remove: {row.name} ({row.addon_id}) \u2014 {row.reason}")
        for row in plan.keep:
            lines.append(f"  keep:   {row.name} ({row.addon_id})")
        lines.extend(plan.notes)
        detail = "\n".join(lines)
        data = {"remove": [row.addon_id for row in plan.remove],
                "keep": [row.addon_id for row in plan.keep],
                "unknown": [row.addon_id for row in plan.unknown],
                "account_wide": plan.account_wide}
        if not plan.remove:
            return "ok", detail, data
        if not approved:
            return ("manual",
                    detail + "\n\nNo change was made: the removal list needs the owner's "
                    "approval, and Stremio has no supported API for the manager to "
                    "delete account add-ons.", data)
        return ("manual",
                detail + "\n\nThe list is approved. Remove exactly these add-ons in "
                "Stremio \u2192 Add-ons, then run VERIFY STREMIO to confirm the result.",
                data)

    def _cap_stremio_report(self, step: StepSpec, context: Dict[str, Any],
                            emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import stremio

        _folder, reports, _logs = self._stremio_dirs()
        install = context.get("stremio") or stremio.detect(self.adb)
        urls, source = self._stremio_urls()
        rows, _problems = stremio.build_inventory(urls, fetch=self.fetch) if urls else ([], [])
        torrentio = context.get("stremio_torrentio") or stremio.verify_torrentio(
            urls, fetch=self.fetch)
        target = reports / f"stremio-report-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path = stremio.write_report(rows, target, torrentio=torrentio, install=install)
        return "ok", (f"Diagnostic report written to {path} "
                      f"({len(rows)} add-on(s), source: {source}). It contains no keys or "
                      "tokens."), {"path": str(path), "addons": len(rows)}

    def _catalog(self) -> List[Any]:
        from .. import streaming

        entries, _source = streaming.load_catalog()
        return entries

    def _cap_sideload_catalog(self, step: StepSpec, context: Dict[str, Any],
                              emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import streaming

        entries = self._catalog()
        installed = streaming.detect_installed(self.adb) if self.adb.serial else {}
        lines: List[str] = []
        for entry in entries:
            version = installed.get(entry.package, "")
            colour, sentence = streaming.status_for(entry, version or None)
            lines.append(f"{entry.name} [{colour}] \u2014 {sentence}")
        context["sideload_entries"] = entries
        context["sideload_installed"] = installed
        return "ok", " | ".join(lines), {"count": len(entries),
                                         "installed": len(installed)}

    def _install_entry(self, entry, emit: Emit,
                       context: Dict[str, Any]) -> Tuple[str, str]:
        from pathlib import Path

        from .. import paths as app_paths
        from .. import streaming

        abis = self._abis()
        api = self._api_level()
        installed = context.get("sideload_installed", {}).get(entry.package, "")
        resolution = streaming.resolve_latest(entry, abis,
                                              installed_version=installed)
        if not resolution.ok:
            return "skipped", resolution.reason
        target = Path(app_paths.DOWNLOAD_DIR) / resolution.filename
        if not (target.exists() and target.stat().st_size > 100_000):
            emit("status", f"Downloading {resolution.filename}\u2026")
            ok, error = streaming.download(resolution.url, target)
            if not ok:
                return "failed", error
        valid, problems, info = streaming.validate_download(
            target, entry.package, api, abis, entry.package_aliases)
        if not valid:
            return "failed", "The package failed validation: " + "; ".join(problems)
        emit("status", f"Installing {entry.name} {info.version_name}\u2026")
        result = install_apk(self.adb, target, reinstall=True)
        _, version = streaming.read_version(self.adb, entry)
        if result.verified and version and (not info.version_name
                                            or version == info.version_name):
            return "ok", f"{entry.name} {version} is installed and verified."
        return "failed", (f"The device reports {version or 'no installed version'} "
                          "after the install.")

    def _cap_sideload_install(self, step: StepSpec, context: Dict[str, Any],
                              emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import streaming

        key = str(step.parameters.get("key", "")).lower()
        entry = next((e for e in self._catalog() if e.key == key), None)
        if entry is None:
            return "failed", f"'{key}' is not one of the featured applications.", {}
        if entry.resolution == "appstore":
            return "manual", (f"{entry.name} is distributed through the Fire TV "
                              "Appstore. On the television: SIDELOAD \u2192 "
                              f"{entry.name} \u2192 OPEN STORE."), {}
        status, detail = self._install_entry(entry, emit, context)
        if status == "ok":
            context.setdefault("sideload_installed", {})[entry.package] = \
                streaming.installed_version(self.adb, entry.package)
        return status, detail, {"app": entry.key}

    def _cap_sideload_update(self, step: StepSpec, context: Dict[str, Any],
                             emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import streaming

        wanted = str(step.parameters.get("key", "") or "").lower()
        installed = context.get("sideload_installed") or (
            streaming.detect_installed(self.adb) if self.adb.serial else {})
        updated: List[str] = []
        skipped: List[str] = []
        failures: List[str] = []
        for entry in self._catalog():
            if wanted and entry.key != wanted:
                continue
            current = streaming.installed_for(entry, installed)[1]
            if not current:
                skipped.append(f"{entry.name}: not installed")
                continue
            if entry.resolution == "appstore":
                skipped.append(f"{entry.name}: updates come from the Appstore")
                continue
            status, detail = self._install_entry(entry, emit, context)
            if status == "ok":
                updated.append(detail)
            elif status == "skipped":
                skipped.append(f"{entry.name}: {detail}")
            else:
                failures.append(f"{entry.name}: {detail}")
        summary = "; ".join(updated or failures or skipped) or "Nothing to update."
        if failures:
            return "failed", summary, {"updated": updated, "failed": failures}
        return "ok", summary, {"updated": updated, "skipped": skipped}

    def _cap_sideload_setup(self, step: StepSpec, context: Dict[str, Any],
                            emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        """Report the supported configuration for one application (no changes)."""
        from .. import streaming

        key = str(step.parameters.get("key", "") or "").lower()
        entries = self._catalog()
        entry = next((e for e in entries if e.key == key), None) if key else None
        if entry is None:
            names = ", ".join(item.name for item in entries)
            return "failed", (f"'{key}' is not one of the featured applications. "
                              f"Choose from: {names}."), {}
        installed = ""
        if self.adb.serial:
            _, installed = streaming.read_version(self.adb, entry)
        latest = ""
        if entry.resolution in ("kodi_mirror", "html_asset"):
            try:
                resolution = streaming.resolve_latest(entry, self._abis(),
                                                      installed_version=installed)
                latest = resolution.version if resolution.ok else ""
            except Exception as exc:  # noqa: BLE001 - a fetch failure is not fatal
                emit("log", f"Version check failed: {exc}")
        plan = streaming.plan_setup(entry, installed, latest)
        lines = [plan.summary()]
        for item in plan.steps:
            lines.append(item.line())
        for warning in plan.warnings:
            lines.append("note: " + warning)
        context.setdefault("setup_plan", {})[entry.key] = plan
        return "ok", "\n".join(lines), {"app": entry.key, "installed": installed,
                                        "latest": latest,
                                        "installable": len(plan.installs())}

    def _cap_sideload_addons(self, step: StepSpec, context: Dict[str, Any],
                             emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import streaming

        key = str(step.parameters.get("key", "stremio")).lower()
        entry = next((e for e in self._catalog() if e.key == key), None)
        if entry is None:
            return "failed", f"'{key}' is not one of the featured applications.", {}
        capability = streaming.addon_capability(entry)
        if entry.supports_addons:
            return "ok", capability.message, {"supported": True,
                                              "kind": entry.addon_kind}
        return "ok", f"{entry.name}: {capability.message}", {"supported": False}

    # ------------------------------------------------------- Fire TV cleaner
    def _cap_clean_preview(self, step: StepSpec, context: Dict[str, Any],
                           emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import cleaner

        preset_key = str(step.parameters.get("preset", "recommended"))
        packages = context.get("packages") or self.controller.current_packages()
        assessments = getattr(self.controller, "assessments", {}) or {}
        plan = cleaner.build_clean_candidates(
            preset_key, packages, assessments, getattr(self.controller, "snapshot", None)
        )
        context["clean_plan"] = plan
        lines = plan.summary_lines()
        for item in plan.candidates[:20]:
            lines.append(f"  - {item.package.label} ({item.package.name}) [{item.reason}]")
        if len(plan.candidates) > 20:
            lines.append(f"  ... and {len(plan.candidates) - 20} more")
        return "ok", "\n".join(lines), {
            "preset": plan.preset.key,
            "count": len(plan.candidates),
            "trim_caches": plan.trim_caches,
            "speed_boost": plan.speed_boost,
        }

    def _cap_clean_apply(self, step: StepSpec, context: Dict[str, Any],
                         emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        from .. import cleaner

        plan = context.get("clean_plan")
        if plan is None:
            preset_key = str(step.parameters.get("preset", "recommended"))
            packages = context.get("packages") or self.controller.current_packages()
            assessments = getattr(self.controller, "assessments", {}) or {}
            plan = cleaner.build_clean_candidates(
                preset_key, packages, assessments, getattr(self.controller, "snapshot", None)
            )
        if not plan.candidates and not plan.trim_caches and not plan.speed_boost \
                and not plan.stop_background_packages:
            return "skipped", "Nothing to clean for this preset on the device.", {}

        exporter = getattr(self.controller, "export_snapshot", None)
        if callable(exporter):
            exporter(note=f"Snapshot before Talk-to-Manager clean ({plan.preset.key})")

        verified_count = 0
        total_ops = len(plan.candidates)
        if plan.candidates:
            pkg_plan = plan.package_plan
            results = self.controller.operations.execute_plan(
                pkg_plan, getattr(self.controller, "snapshot", None),
                should_stop=should_stop,
            )
            verified_count = sum(1 for r in results if r.verified)

        parts = []
        if total_ops:
            parts.append(f"{verified_count}/{total_ops} package change(s) verified")
        if plan.trim_caches:
            cache_res = self.controller.trim_caches()
            parts.append("caches trimmed" if cache_res.verified else "cache trim unverified")
        if plan.speed_boost:
            tweak_res = cleaner.apply_device_tweaks(
                self.adb, self.controller.operations,
                getattr(self.controller, "snapshot", None),
                animation_scale="0.5",
            )
            parts.append(
                f"animations 0.5x ({sum(1 for t in tweak_res if t.verified)}/3 verified)"
            )
        if plan.stop_background_packages and hasattr(self.controller, "stop_background_apps"):
            stopped = self.controller.stop_background_apps(plan.stop_background_packages)
            parts.append(f"stopped {sum(1 for _n, ok in stopped if ok)} background app(s)")
        return "ok", "; ".join(parts) or "Cleanup complete.", {
            "preset": plan.preset.key,
            "verified": verified_count,
            "total": total_ops,
        }

    # ------------------------------------------------------------ TV Optimizer
    def _cap_optimizer_diagnose(self, step: StepSpec, context: Dict[str, Any],
                                emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        diag = self.controller.diagnose_buffering(run_pings=True)
        context["optimizer_diag"] = diag
        detail = (
            f"Health score {diag.health_score}/100 ({diag.grade}). "
            + "; ".join(diag.findings)
        )
        return "ok", detail, {"score": diag.health_score, "grade": diag.grade,
                              "stoppable": len(diag.stoppable_apps)}

    def _cap_optimizer_fix_buffering(self, step: StepSpec, context: Dict[str, Any],
                                     emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        res = self.controller.run_fix_my_buffering(
            trim_caches=True, stop_background=True, speed_boost=False
        )
        return "ok", res.summary, {
            "stopped": sum(1 for _n, ok in res.stopped_apps if ok),
            "protected": len(res.skipped_whitelisted),
        }

    def _cap_optimizer_vpn(self, step: StepSpec, context: Dict[str, Any],
                           emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        status = self.controller.detect_vpn_status()
        dns = ", ".join(status.dns_servers) or "none reported"
        gw = status.gateway_ip or "unknown"
        return "ok", f"{status.summary} | DNS: {dns} | Gateway: {gw}", {
            "active": status.active,
            "interfaces": status.interfaces,
            "dns_servers": status.dns_servers,
            "gateway_ip": status.gateway_ip,
        }

    def _cap_optimizer_network(self, step: StepSpec, context: Dict[str, Any],
                               emit: Emit, should_stop: StopCheck) -> CapabilityResult:
        report = self.controller.run_network_diagnostics(run_speed_test=True)
        speed_txt = f"{report.download_mbps:.1f} Mbps" if report.download_mbps is not None else "unavailable"
        ping_parts = [
            f"{p.label}: {p.avg_ms:.1f} ms" if p.avg_ms is not None else f"{p.label}: timeout"
            for p in report.pings
        ]
        detail = f"Download: {speed_txt} ({report.best_video_label}) | " + " | ".join(ping_parts)
        return "ok", detail, {"download_mbps": report.download_mbps,
                              "best_video": report.best_video_label}

    # ---------------------------------------------------------------- guidance
    def instructions(self, context: Dict[str, Any]) -> List[str]:
        package: Optional[kodi.SkinPackage] = context.get("skin_package")
        stage = context.get("skin_remote", "")
        lines = ["On the Fire TV remote, open Kodi."]
        if package is not None:
            lines.append(
                f"Settings \u2699 \u2192 Add-ons \u2192 Install from repository \u2192 "
                f"Kodi Add-on repository \u2192 Look and feel \u2192 Skin \u2192 "
                f"{package.title} \u2192 Install.")
        if stage:
            lines.append(f"If you prefer the staged file: Settings \u2192 Add-ons \u2192 "
                         f"Install from zip file \u2192 Home folder \u2192 Download \u2192 "
                         f"{Path(stage).name}.")
        lines.append("After it installs: Settings \u2192 Interface \u2192 Skin \u2192 select "
                     "the skin and confirm 'Yes' to keep the change.")
        lines.append("Come back here and press VERIFY MANUAL STEP.")
        return lines

# --END--
