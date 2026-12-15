"""Safety classification for every package (GREEN / YELLOW / RED / GRAY).

The engine never treats "adb allowed it" as evidence of safety.  It combines what
the device reports (install path, flags, enabled state), what the reference
catalogue knows, and how well the Fire OS version is understood.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from . import catalog
from .deviceinfo import DeviceSnapshot
from .packages import PackageInfo

GREEN = "GREEN"
YELLOW = "YELLOW"
RED = "RED"
GRAY = "GRAY"

ACTION_UNINSTALL = "uninstall"
ACTION_UNINSTALL_USER = "uninstall-user"
ACTION_DISABLE = "disable"
ACTION_ENABLE = "enable"
ACTION_RESTORE = "restore"
ACTION_REVERT_UPDATES = "revert-updates"
ACTION_OPEN = "open"

#: Patterns that mark a package as device-critical on any Fire OS version.
_CRITICAL_ALWAYS = tuple(
    re.compile(pattern) for pattern in (
        r"^android$",
        r"^com\.android\.systemui$",
        r"^com\.android\.providers\.",
        r"^com\.android\.packageinstaller$",
        r"^com\.android\.permissioncontroller$",
        r"^com\.android\.shell$",
        r"^com\.android\.defcontainer$",
        r"^com\.android\.settings$",
        r"\.inputmethod",
        r"\.ime$",
        r"storm\.lightning",
        r"\.software\.ota",
        r"forcedotaupdater",
        r"^com\.android\.bluetooth",
    )
)

#: Patterns that only mark *system* packages as critical.
_CRITICAL_SYSTEM_ONLY = tuple(
    re.compile(pattern) for pattern in (
        r"launcher",
        r"\.settings(\.v2)?$",
        r"keyboard",
        r"\.drm",
        r"widevine",
        r"^com\.amazon\.dcp$",
        r"\.identity",
        r"accessibility",
        r"\.account",
        r"\.authenticator",
        r"wifiservice",
    )
)


@dataclass
class Assessment:
    """Everything the interface needs to explain one package's risk."""

    level: str
    headline: str
    reasons: List[str] = field(default_factory=list)
    consequences: List[str] = field(default_factory=list)
    recovery: List[str] = field(default_factory=list)
    recommended_action: str = ""
    can_uninstall: bool = False
    can_uninstall_user: bool = False
    can_disable: bool = False
    can_enable: bool = False
    can_restore: bool = False
    can_open: bool = True
    confidence: str = "high"          # high | medium | low
    notes: List[str] = field(default_factory=list)

    @property
    def is_protected(self) -> bool:
        return self.level == RED

    def allowed_actions(self) -> List[str]:
        actions: List[str] = []
        if self.can_open:
            actions.append(ACTION_OPEN)
        if self.can_uninstall:
            actions.append(ACTION_UNINSTALL)
        if self.can_uninstall_user:
            actions.append(ACTION_UNINSTALL_USER)
        if self.can_disable:
            actions.append(ACTION_DISABLE)
        if self.can_enable:
            actions.append(ACTION_ENABLE)
        if self.can_restore:
            actions.append(ACTION_RESTORE)
        return actions


def _critical_match(package: str, is_system: bool) -> Optional[str]:
    for pattern in _CRITICAL_ALWAYS:
        if pattern.search(package):
            return pattern.pattern
    if is_system:
        for pattern in _CRITICAL_SYSTEM_ONLY:
            if pattern.search(package):
                return pattern.pattern
    return None


def _fire_os_context(snapshot: Optional[DeviceSnapshot]) -> Dict[str, object]:
    if snapshot is None:
        return {"known": False, "label": "unknown", "api": 0}
    return {
        "known": bool(snapshot.api_level) and not snapshot.fire_os_derived,
        "label": snapshot.fire_os or "unknown",
        "api": snapshot.api_level or 0,
    }
def classify(pkg: PackageInfo, snapshot: Optional[DeviceSnapshot] = None) -> Assessment:
    """Classify one package into GREEN / YELLOW / RED / GRAY."""
    os_info = _fire_os_context(snapshot)
    known = pkg.known or catalog.lookup(pkg.name)

    base_reasons: List[str] = []
    notes: List[str] = []
    if pkg.is_privileged:
        base_reasons.append("Installed in a privileged system directory")
    elif pkg.is_system:
        base_reasons.append("Installed in the system image")
    if pkg.is_updated_system:
        base_reasons.append("System app that has received an update in /data")
    if pkg.installation_source:
        base_reasons.append(f"Installation source: {pkg.installation_source}")

    # ------------------------------------------------------------- RED rules
    if known and known.risk == catalog.CRITICAL:
        return Assessment(
            level=RED,
            headline=f"{known.name} is a protected Fire TV component.",
            reasons=[known.note or "Required by Fire OS."] + base_reasons,
            consequences=[
                "Removing or disabling this component can stop the device from starting, "
                "break the home screen, or remove your ability to change settings or "
                "reinstall anything.",
            ],
            recovery=[
                "No removal action is offered for this package.",
                "If it is already disabled, use Enable to restore it.",
                "If it is already removed, restoring usually needs a factory reset.",
            ],
            recommended_action="Keep installed",
            can_disable=False,
            can_enable=not pkg.enabled,
            can_open=True,
            confidence="high",
            notes=[f"Reference category: {known.category}"],
        )

    critical_pattern = _critical_match(pkg.name, pkg.is_system)
    if critical_pattern:
        return Assessment(
            level=RED,
            headline="Matches a protected Fire OS component pattern.",
            reasons=[f"Package id matches the safety rule '{critical_pattern}'."] + base_reasons,
            consequences=[
                "This component is part of Fire OS boot, input, networking, accounts or "
                "package management. Changing it can leave the device unusable.",
            ],
            recovery=[
                "No removal action is offered.",
                "If it is disabled, use Enable to restore it.",
            ],
            recommended_action="Keep installed",
            can_disable=False,
            can_enable=not pkg.enabled,
            confidence="high",
        )

    # ---------------------------------------------------------- YELLOW rules
    if pkg.is_system or pkg.is_updated_system:
        if known and known.risk == catalog.HIGH:
            headline = f"{known.name}: system component, removal is risky."
            consequences = [
                "Fire OS may lose a feature that other parts of the system expect.",
                "The device may log errors or behave unpredictably afterwards.",
            ]
        elif known and known.risk == catalog.MEDIUM:
            headline = f"{known.name}: optional Amazon/system app."
            consequences = [
                "The related feature disappears from Fire TV until the package is restored.",
            ]
        else:
            headline = "System application that is not in the reference catalogue."
            consequences = [
                "Its exact role on this Fire OS version is not documented here, so only "
                "reversible actions are offered.",
            ]
            notes.append("Package not present in the local reference catalogue.")

        if pkg.is_updated_system:
            action = "Revert updates (the original system copy stays installed)"
            can_user, can_disable = False, True
        else:
            action = "Disable (reversible) or remove for user 0 (reversible)"
            can_user, can_disable = True, True

        return Assessment(
            level=YELLOW,
            headline=headline,
            reasons=base_reasons or ["System package"],
            consequences=consequences + [
                "Removal for the current user keeps the system copy, so it can be restored later.",
            ],
            recovery=[
                "Enable re-activates a disabled package.",
                "Restore for user 0 reinstalls the system copy (pm install-existing).",
                "A full uninstall of a system package is never attempted by this app.",
            ],
            recommended_action=action,
            can_uninstall=False,
            can_uninstall_user=can_user,
            can_disable=can_disable,
            can_enable=not pkg.enabled,
            can_restore=pkg.uninstalled_for_user,
            confidence="medium" if os_info["known"] else "low",
            notes=notes,
        )
    # ----------------------------------------------------- GREEN user apps
    if pkg.uninstalled_for_user:
        return Assessment(
            level=YELLOW,
            headline="Removed for this user but still recorded on the device.",
            reasons=base_reasons,
            consequences=["The app is not available to the current user."],
            recovery=["Restore reinstalls it for user 0 while the system copy remains."],
            recommended_action="Restore if you want it back",
            can_restore=True,
            can_enable=True,
            confidence="high",
        )

    if not pkg.enabled:
        return Assessment(
            level=YELLOW,
            headline="User application that is currently disabled.",
            reasons=base_reasons,
            consequences=["The app cannot be launched while it is disabled."],
            recovery=["Enable restores normal behaviour."],
            recommended_action="Enable, or uninstall to remove it completely",
            can_uninstall=True,
            can_uninstall_user=False,
            can_disable=False,
            can_enable=True,
            confidence="high",
        )

    if not pkg.code_path and not pkg.version_name:
        return Assessment(
            level=GRAY,
            headline="Not enough information to judge this package.",
            reasons=["The device did not report an install path, version or installer."],
            consequences=["Removal may have unknown side effects."],
            recovery=["No recovery action is offered because the state is unknown."],
            recommended_action="Leave unchanged until more information is available",
            can_disable=False,
            confidence="low",
        )

    return Assessment(
        level=GREEN,
        headline="Ordinary application installed by the user.",
        reasons=base_reasons or ["Installed outside the system image"],
        consequences=[
            "The application and its saved data are removed from the device.",
            "You can reinstall it later from the Amazon Appstore or its APK file.",
        ],
        recovery=[
            "Reinstall from the Amazon Appstore or from the original APK file.",
            "App data (sign-in sessions, preferences, downloads) is not recoverable.",
        ],
        recommended_action="Uninstall",
        can_uninstall=True,
        can_uninstall_user=False,
        can_disable=True,
        can_enable=False,
        confidence="high",
        notes=notes,
    )


def classify_all(packages: Iterable[PackageInfo],
                 snapshot: Optional[DeviceSnapshot] = None) -> Dict[str, Assessment]:
    return {pkg.name: classify(pkg, snapshot) for pkg in packages}


def summarise(assessments: Iterable[Assessment]) -> Dict[str, int]:
    counts = {GREEN: 0, YELLOW: 0, RED: 0, GRAY: 0}
    for assessment in assessments:
        counts[assessment.level] = counts.get(assessment.level, 0) + 1
    return counts
