"""Executing and *verifying* changes on the Fire TV Cube.

Rules enforced here (defence in depth - the UI also checks them):
  * RED packages are never touched;
  * only reversible operations are used for system packages;
  * system partitions are never modified and no root method is used;
  * every result is re-read from the device before it is reported;
  * a batch stops immediately if the device stops responding.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import risk
from .adbutil import AdbClient
from .deviceinfo import DeviceSnapshot
from .history import HistoryStore, OperationRecord, now_iso
from .packages import PackageInfo

log = logging.getLogger(__name__)

ACTION_LABELS = {
    risk.ACTION_UNINSTALL: "Uninstall application",
    risk.ACTION_UNINSTALL_USER: "Remove for user 0 (reversible)",
    risk.ACTION_DISABLE: "Disable application",
    risk.ACTION_ENABLE: "Enable application",
    risk.ACTION_RESTORE: "Restore for user 0",
    risk.ACTION_OPEN: "Open application",
    risk.ACTION_REVERT_UPDATES: "Revert application updates",
    "trim-caches": "Trim application caches",
    "tweak-setting": "Apply Fire TV setting tweak",
    "force-stop": "Stop background app",
}


@dataclass
class OperationResult:
    package: str
    label: str
    action: str
    command: str
    return_code: int
    output: str
    verified: bool
    verification_detail: str
    before_state: str
    recovery: str = ""
    after_state: str = ""
    record_id: Optional[int] = None
    aborted: bool = False

    @property
    def ok(self) -> bool:
        return self.verified and not self.aborted

    def headline(self) -> str:
        if self.aborted:
            return "Not attempted"
        if self.verified:
            return "Verified"
        if self.return_code == 0:
            return "Sent, not verified"
        return "Failed"


def describe_state(pkg: Optional[PackageInfo]) -> str:
    if pkg is None:
        return "not installed"
    bits = [pkg.status_label.lower()]
    if pkg.version_name:
        bits.append(f"v{pkg.version_name}")
    if pkg.is_system:
        bits.append("system app")
    return ", ".join(bits)


def build_plan(packages: Sequence[PackageInfo],
               assessments: Dict[str, risk.Assessment],
               requested: str = "auto") -> List[Tuple[PackageInfo, str, risk.Assessment]]:
    """Turn a user selection into safe, per-package actions.

    ``requested`` may be ``auto`` (safest recommended action) or one of the
    explicit action ids.  Anything the classification forbids is excluded.
    """
    plan: List[Tuple[PackageInfo, str, risk.Assessment]] = []
    for pkg in packages:
        assessment = assessments.get(pkg.name) or risk.classify(pkg)
        if assessment.level == risk.RED:
            continue
        action = ""
        if requested != "auto":
            if requested in assessment.allowed_actions():
                action = requested
        else:
            if assessment.can_uninstall:
                action = risk.ACTION_UNINSTALL
            elif assessment.can_uninstall_user:
                action = risk.ACTION_UNINSTALL_USER
            elif assessment.can_disable:
                action = risk.ACTION_DISABLE
            elif assessment.can_restore:
                action = risk.ACTION_RESTORE
        if action:
            plan.append((pkg, action, assessment))
    return plan
class DeviceOperations:
    """Runs package operations and records verified outcomes."""

    def __init__(self, client: AdbClient, history: Optional[HistoryStore] = None) -> None:
        self.client = client
        self.history = history

    # ----------------------------------------------------------- verification
    def installed_names(self, extra_args: str = "") -> Optional[set]:
        result = self.client.shell(f"pm list packages {extra_args}".strip(), timeout=60)
        if not result.ok:
            return None
        names = set()
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("package:"):
                names.add(line[len("package:"):].strip())
        return names

    # ------------------------------------------------------------- execution
    def run_action(self, pkg: PackageInfo, action: str,
                   assessment: Optional[risk.Assessment],
                   snapshot: Optional[DeviceSnapshot],
                   batch_id: str = "", force: bool = False) -> OperationResult:
        assessment = assessment or risk.classify(pkg, snapshot)
        batch_id = batch_id or uuid.uuid4().hex[:12]
        before = describe_state(pkg)
        recovery_text = " ".join(assessment.recovery[:2]) if assessment.recovery else ""

        if assessment.level == risk.RED:
            return OperationResult(
                package=pkg.name, label=pkg.label, action=action, command="",
                return_code=-1, output="Blocked by the safety classifier.",
                verified=False, verification_detail="Refused: package is protected.",
                before_state=before, recovery=recovery_text, aborted=True,
            )
        if not force and action not in assessment.allowed_actions():
            return OperationResult(
                package=pkg.name, label=pkg.label, action=action, command="",
                return_code=-1, output="This action is not offered for this package.",
                verified=False, verification_detail="Refused: action not supported.",
                before_state=before, recovery=recovery_text, aborted=True,
            )

        if action == risk.ACTION_OPEN:
            result = self._open_app(pkg)
        elif action == risk.ACTION_UNINSTALL:
            result = self._uninstall(pkg, full=True)
        elif action == risk.ACTION_UNINSTALL_USER:
            result = self._uninstall(pkg, full=False)
        elif action == risk.ACTION_REVERT_UPDATES:
            result = self._uninstall(pkg, full=True, revert=True)
        elif action == risk.ACTION_DISABLE:
            result = self._disable(pkg)
        elif action == risk.ACTION_ENABLE:
            result = self._enable(pkg)
        elif action == risk.ACTION_RESTORE:
            result = self._restore(pkg)
        else:
            result = OperationResult(
                package=pkg.name, label=pkg.label, action=action, command="",
                return_code=-1, output=f"Unknown action '{action}'.",
                verified=False, verification_detail="Unsupported action.",
                before_state=before, aborted=True,
            )

        result.recovery = recovery_text
        result.before_state = before
        if self.history and not result.aborted:
            self._record(result, pkg, action, snapshot, batch_id)
        return result
    # --------------------------------------------------------------- actions
    def _uninstall(self, pkg: PackageInfo, full: bool, revert: bool = False) -> OperationResult:
        command = f"pm uninstall {pkg.name}" if full else f"pm uninstall --user 0 {pkg.name}"
        result = self.client.shell(command, timeout=120)
        installed = self.installed_names()
        still_there = None if installed is None else (pkg.name in installed)

        if revert:
            verified = bool(still_there) and result.ok
            detail = (
                "Updates removed; the original system version is back."
                if verified else
                "The revert command ran but the package state could not be confirmed."
            )
            after = "reverted to system version" if verified else "unchanged"
        elif full:
            verified = installed is not None and not still_there and result.ok
            detail = (
                "Package is no longer installed on the device."
                if verified else
                "The device still lists this package; removal was not confirmed."
            )
            after = "not installed" if verified else "unchanged"
        else:
            recoverable = self.installed_names("-u") or set()
            verified = installed is not None and not still_there and result.ok
            if verified:
                detail = (
                    "Removed for user 0; the system copy remains, so it can be restored."
                    if pkg.name in recoverable else
                    "Removed for user 0 (system copy state could not be confirmed)."
                )
            else:
                detail = "The device still lists this package for user 0."
            after = "removed for user 0" if verified else "unchanged"

        action_id = (
            risk.ACTION_REVERT_UPDATES if revert
            else (risk.ACTION_UNINSTALL if full else risk.ACTION_UNINSTALL_USER)
        )
        return OperationResult(
            package=pkg.name, label=pkg.label, action=action_id,
            command=result.command, return_code=result.returncode,
            output=result.summary(600), verified=verified,
            verification_detail=detail, before_state="", after_state=after,
        )

    def _disable(self, pkg: PackageInfo) -> OperationResult:
        result = self.client.shell(f"pm disable-user --user 0 {pkg.name}", timeout=60)
        disabled = self.installed_names("-d")
        verified = bool(disabled is not None and pkg.name in disabled)
        return OperationResult(
            package=pkg.name, label=pkg.label, action="disable",
            command=result.command, return_code=result.returncode,
            output=result.summary(600), verified=verified,
            verification_detail=(
                "Package appears in the disabled list." if verified else
                "The package is not listed as disabled; the change was not confirmed."
            ),
            before_state="", after_state="disabled" if verified else "unchanged",
        )

    def _enable(self, pkg: PackageInfo) -> OperationResult:
        result = self.client.shell(f"pm enable --user 0 {pkg.name}", timeout=60)
        if not result.ok:
            fallback = self.client.shell(f"pm enable {pkg.name}", timeout=60)
            if fallback.ok:
                result = fallback
        disabled = self.installed_names("-d")
        verified = bool(disabled is not None and pkg.name not in disabled)
        return OperationResult(
            package=pkg.name, label=pkg.label, action="enable",
            command=result.command, return_code=result.returncode,
            output=result.summary(600), verified=verified,
            verification_detail=(
                "Package is no longer in the disabled list." if verified else
                "The package still appears disabled; the change was not confirmed."
            ),
            before_state="", after_state="enabled" if verified else "unchanged",
        )

    def _restore(self, pkg: PackageInfo) -> OperationResult:
        result = self.client.shell(f"pm install-existing --user 0 {pkg.name}", timeout=120)
        installed = self.installed_names()
        verified = bool(installed is not None and pkg.name in installed)
        return OperationResult(
            package=pkg.name, label=pkg.label, action="restore",
            command=result.command, return_code=result.returncode,
            output=result.summary(600), verified=verified,
            verification_detail=(
                "Package is installed again for user 0." if verified else
                "The package is still not listed as installed."
            ),
            before_state="", after_state="installed" if verified else "unchanged",
        )

    def _open_app(self, pkg: PackageInfo) -> OperationResult:
        result = self.client.shell(
            f"monkey -p {pkg.name} -c android.intent.category.LAUNCHER 1", timeout=45
        )
        text = (result.stdout or "") + (result.stderr or "")
        verified = "Events injected" in text
        return OperationResult(
            package=pkg.name, label=pkg.label, action="open",
            command=result.command, return_code=result.returncode,
            output=result.summary(600), verified=verified,
            verification_detail=(
                "Launch request accepted by the device." if verified else
                "The device did not confirm the launch."
            ),
            before_state="", after_state="launch requested",
        )
    # ------------------------------------------------------------ batch/plan
    def execute_plan(self, plan: Sequence[Tuple[PackageInfo, str, risk.Assessment]],
                     snapshot: Optional[DeviceSnapshot],
                     progress: Optional[Callable[[int, int, str], None]] = None,
                     should_stop: Optional[Callable[[], bool]] = None) -> List[OperationResult]:
        """Run a reviewed plan, stopping if the device stops responding."""
        batch_id = uuid.uuid4().hex[:12]
        results: List[OperationResult] = []
        total = len(plan)
        for index, (pkg, action, assessment) in enumerate(plan, start=1):
            if should_stop and should_stop():
                break
            if progress:
                try:
                    progress(index, total, f"{ACTION_LABELS.get(action, action)}: {pkg.label}")
                except Exception:  # pragma: no cover
                    pass
            if not self.client.is_ready(timeout=15):
                results.append(OperationResult(
                    package=pkg.name, label=pkg.label, action=action, command="",
                    return_code=-1,
                    output="Device stopped responding; batch stopped to stay safe.",
                    verified=False,
                    verification_detail="Batch aborted before this package was changed.",
                    before_state=describe_state(pkg), aborted=True,
                ))
                break
            results.append(self.run_action(pkg, action, assessment, snapshot, batch_id))
        return results

    # ------------------------------------------------------------- recording
    def _record(self, result: OperationResult, pkg: PackageInfo, action: str,
                snapshot: Optional[DeviceSnapshot], batch_id: str) -> None:
        if self.history is None:
            return
        record = OperationRecord(
            batch_id=batch_id,
            timestamp=now_iso(),
            device_model=(snapshot.model_title if snapshot else ""),
            fire_os=(snapshot.fire_os if snapshot else ""),
            api_level=(snapshot.api_level if snapshot else 0),
            package=pkg.name,
            package_label=pkg.label,
            action=action,
            command=result.command,
            before_state=result.before_state,
            return_code=result.return_code,
            output=result.output,
            verified=result.verified,
            verification_detail=result.verification_detail,
            recovery=result.recovery,
        )
        try:
            result.record_id = self.history.record(record)
        except Exception as exc:  # pragma: no cover - a log failure must not hide the result
            log.warning("Could not record operation: %s", exc)

    def record_custom(self, *, package: str, label: str, action: str, command: str,
                      return_code: int, output: str, verified: bool,
                      verification_detail: str, recovery: str = "",
                      before_state: str = "", snapshot: Optional[DeviceSnapshot] = None,
                      batch_id: str = "") -> Optional[int]:
        """Record a non-package maintenance or tweak operation into HistoryStore."""
        if self.history is None:
            return None
        record = OperationRecord(
            batch_id=batch_id or uuid.uuid4().hex[:12],
            timestamp=now_iso(),
            device_model=(snapshot.model_title if snapshot else ""),
            fire_os=(snapshot.fire_os if snapshot else ""),
            api_level=(snapshot.api_level if snapshot else 0),
            package=package,
            package_label=label,
            action=action,
            command=command,
            before_state=before_state,
            return_code=return_code,
            output=output,
            verified=verified,
            verification_detail=verification_detail,
            recovery=recovery,
        )
        try:
            return self.history.record(record)
        except Exception as exc:  # pragma: no cover - a log failure must not hide the result
            log.warning("Could not record custom operation: %s", exc)
            return None

    # ------------------------------------------------------------ maintenance
    def trim_caches(self, target_free: str = "950G",
                    snapshot: Optional[DeviceSnapshot] = None,
                    batch_id: str = "") -> OperationResult:
        """Ask Android to trim all app caches (never touches app data)."""
        result = self.client.shell(f"pm trim-caches {target_free}", timeout=180)
        verified = result.ok and "error" not in (result.stdout + result.stderr).lower()
        detail = (
            "The device accepted the cache trim request (caches only, no app data)."
            if verified else
            "The device did not accept the cache trim request."
        )
        op_result = OperationResult(
            package="(all applications)", label="Application caches",
            action="trim-caches", command=result.command,
            return_code=result.returncode, output=result.summary(600),
            verified=verified,
            verification_detail=detail,
            before_state="", after_state="caches trimmed" if verified else "unchanged",
        )
        op_result.record_id = self.record_custom(
            package=op_result.package, label=op_result.label, action=op_result.action,
            command=op_result.command, return_code=op_result.return_code,
            output=op_result.output, verified=op_result.verified,
            verification_detail=op_result.verification_detail,
            recovery="Temporary caches regenerate automatically when apps run.",
            snapshot=snapshot, batch_id=batch_id,
        )
        return op_result

    def measure_storage(self) -> Dict[str, Optional[int]]:
        """Return total/used/available bytes for /data (None when unknown)."""
        from .deviceinfo import parse_df, pick_data_mount

        result = self.client.shell("df /data", timeout=30)
        if not result.ok:
            return {"total": None, "used": None, "available": None}
        entries = parse_df(result.stdout)
        mount = pick_data_mount(entries)
        if mount is None:
            return {"total": None, "used": None, "available": None}
        return {
            "total": mount.size_bytes,
            "used": mount.used_bytes,
            "available": mount.avail_bytes,
        }
