"""Automated Fire TV cleaner, bloatware/paid-service presets, tweaks and remote keys.

Safety rules enforced here:
  * Never touches ``risk.RED`` protected packages (launcher, settings, input,
    networking, DRM/Widevine, ``com.amazon.firebat`` or ``com.amazon.tv.ime``).
  * Every package change is reversible (``pm disable-user --user 0`` / ``pm enable``)
    and never wipes user data with ``pm clear``.
  * Performance tweaks write only documented Android ``settings`` keys and
    read them back immediately to verify the change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from . import catalog, risk
from .adbutil import AdbClient
from .deviceinfo import DeviceSnapshot
from .operations import DeviceOperations
from .packages import PackageInfo


# --------------------------------------------------------------------- presets
@dataclass(frozen=True)
class CleanPreset:
    """One selectable routine in the 'Clean My Fire TV' dropdown menu."""

    key: str
    label: str
    description: str
    include_telemetry: bool = False
    include_bloatware: bool = False
    include_paid_services: bool = False
    trim_caches: bool = False
    speed_boost: bool = False
    stop_background: bool = False
    restore_disabled: bool = False


CLEAN_PRESETS: Tuple[CleanPreset, ...] = (
    CleanPreset(
        key="recommended",
        label="Recommended Clean (Bloatware + Ads + Telemetry + Caches)",
        description=(
            "Safely disables Amazon bloatware, promotional feeds, and telemetry/ACR "
            "trackers (reversible), then trims all application caches. Keeps Prime "
            "Video, Alexa, Equipment Control, Launcher, and your streaming apps."
        ),
        include_telemetry=True,
        include_bloatware=True,
        trim_caches=True,
    ),
    CleanPreset(
        key="bloatware",
        label="Remove Amazon Bloatware Only",
        description=(
            "Disables preinstalled Amazon optional apps, shopping hubs, tutorials, "
            "and ambient screensaver bloat. Reversible at any time."
        ),
        include_bloatware=True,
    ),
    CleanPreset(
        key="telemetry",
        label="Strip Telemetry, Tracking & Ads Only",
        description=(
            "Disables background metrics, crash/log reporters, ACR viewing-habit "
            "tracking, and ad/promo pipelines while keeping Equipment Control intact."
        ),
        include_telemetry=True,
    ),
    CleanPreset(
        key="paid_services",
        label="Remove Paid Streaming Services",
        description=(
            "Finds installed subscription streaming apps (Netflix, Hulu, Disney+, "
            "Max, Peacock, Paramount+, Apple TV+, Starz, Showtime, ESPN+, Prime "
            "Video, etc.) so you can disable the ones you do not want."
        ),
        include_paid_services=True,
    ),
    CleanPreset(
        key="full_clean",
        label="Full Clean (Bloatware + Paid Services + Caches + Speed Boost)",
        description=(
            "Runs Recommended Clean plus Paid Streaming Services, trims all caches, "
            "and sets UI animations to snappy 0.5x. Review and untick any service "
            "you want to keep before applying."
        ),
        include_telemetry=True,
        include_bloatware=True,
        include_paid_services=True,
        trim_caches=True,
        speed_boost=True,
    ),
    CleanPreset(
        key="maintenance",
        label="Quick Maintenance (Trim Caches + Stop Background Apps)",
        description=(
            "Disables zero apps. Trims temporary caches across all applications and "
            "force-stops idle third-party background apps to free RAM and storage."
        ),
        trim_caches=True,
        stop_background=True,
    ),
    CleanPreset(
        key="restore_all",
        label="Undo Clean — Restore Disabled Packages",
        description=(
            "Lists all currently disabled packages on the Fire TV Cube so you can "
            "re-enable all or selected ones in a single step."
        ),
        restore_disabled=True,
    ),
)

PRESET_BY_KEY: Dict[str, CleanPreset] = {preset.key: preset for preset in CLEAN_PRESETS}
PRESET_BY_LABEL: Dict[str, CleanPreset] = {preset.label: preset for preset in CLEAN_PRESETS}


def get_preset(key_or_label: str) -> CleanPreset:
    token = (key_or_label or "").strip()
    if token in PRESET_BY_KEY:
        return PRESET_BY_KEY[token]
    if token in PRESET_BY_LABEL:
        return PRESET_BY_LABEL[token]
    return CLEAN_PRESETS[0]


@dataclass
class CleanCandidate:
    package: PackageInfo
    action: str
    reason: str
    assessment: risk.Assessment
    safety_tier: str = "Safe"


@dataclass
class CleanPlan:
    preset: CleanPreset
    candidates: List[CleanCandidate] = field(default_factory=list)
    trim_caches: bool = False
    speed_boost: bool = False
    stop_background_packages: List[str] = field(default_factory=list)

    @property
    def package_plan(self) -> List[Tuple[PackageInfo, str, risk.Assessment]]:
        return [(item.package, item.action, item.assessment) for item in self.candidates]

    def summary_lines(self) -> List[str]:
        lines = [f"Routine: {self.preset.label}"]
        if self.candidates:
            verb = "re-enable" if self.preset.restore_disabled else "disable (reversible)"
            lines.append(f"Packages to {verb}: {len(self.candidates)}")
        else:
            lines.append("Packages to change: 0")
        if self.trim_caches:
            lines.append("Cache maintenance: trim application caches (pm trim-caches)")
        if self.speed_boost:
            lines.append("Performance tweak: set UI animation scales to 0.5x")
        if self.stop_background_packages:
            lines.append(
                f"Background cleanup: force-stop {len(self.stop_background_packages)} "
                "idle user app(s)"
            )
        return lines


def _candidate_reason(pkg_name: str, preset: CleanPreset) -> str:
    if preset.restore_disabled:
        return "Disabled package"
    if preset.include_telemetry and pkg_name in catalog.TELEMETRY_AD_PACKAGES:
        return "Telemetry & Ads"
    if preset.include_bloatware and pkg_name in catalog.BLOATWARE_PACKAGES:
        return "Amazon Bloatware"
    if preset.include_paid_services and pkg_name in catalog.PAID_SERVICE_PACKAGES:
        return "Paid Streaming Service"
    return ""


def _safety_tier_for(reason: str, assessment: risk.Assessment) -> str:
    if reason in ("Telemetry & Ads", "Amazon Bloatware", "Disabled Package"):
        return "Safe"
    if reason == "Paid Streaming Service":
        return "Moderate"
    if assessment.level == risk.YELLOW:
        return "Advanced"
    return "Safe"


def build_clean_candidates(
    preset_key: str,
    packages: Sequence[PackageInfo],
    assessments: Optional[Dict[str, risk.Assessment]] = None,
    snapshot: Optional[DeviceSnapshot] = None,
    whitelist: Optional[Sequence[str]] = None,
) -> CleanPlan:
    """Build a safe, reversible cleanup plan for ``preset_key``."""
    from .optimizer import KNOWN_VPN_PACKAGES

    preset = get_preset(preset_key)
    assess_map = assessments or {}
    protected_stop = set(whitelist or ()) | set(KNOWN_VPN_PACKAGES.keys())
    candidates: List[CleanCandidate] = []
    stop_pkgs: List[str] = []

    for pkg in packages:
        assessment = assess_map.get(pkg.name) or risk.classify(pkg, snapshot)
        if preset.restore_disabled:
            if not pkg.enabled and not pkg.uninstalled_for_user and assessment.can_enable:
                candidates.append(CleanCandidate(
                    package=pkg,
                    action=risk.ACTION_ENABLE,
                    reason="Disabled Package",
                    assessment=assessment,
                    safety_tier="Safe",
                ))
            continue

        # Never touch RED protected components under any clean preset.
        if assessment.level == risk.RED or pkg.uninstalled_for_user:
            continue

        if preset.stop_background and not pkg.is_system and pkg.enabled and not pkg.stopped:
            if assessment.level in (risk.GREEN, risk.YELLOW) and pkg.name not in protected_stop:
                stop_pkgs.append(pkg.name)

        if not pkg.enabled or not assessment.can_disable:
            continue

        reason = _candidate_reason(pkg.name, preset)
        if reason:
            candidates.append(CleanCandidate(
                package=pkg,
                action=risk.ACTION_DISABLE,
                reason=reason,
                assessment=assessment,
                safety_tier=_safety_tier_for(reason, assessment),
            ))

    candidates.sort(key=lambda item: (item.reason, item.package.label.lower()))
    return CleanPlan(
        preset=preset,
        candidates=candidates,
        trim_caches=preset.trim_caches,
        speed_boost=preset.speed_boost,
        stop_background_packages=stop_pkgs,
    )


# ---------------------------------------------------------- performance tweaks
TWEAK_ANIMATION_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("Normal (1.0x — Default)", "1.0"),
    ("Snappy (0.5x — Recommended)", "0.5"),
    ("Instant (0.0x — Off)", "0.0"),
)

TWEAK_SLEEP_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("10 minutes", "600000"),
    ("20 minutes (Default)", "1200000"),
    ("30 minutes", "1800000"),
    ("1 hour", "3600000"),
    ("Never sleep (0)", "0"),
)

TWEAK_SCREENSAVER_OPTIONS: Tuple[Tuple[str, str], ...] = (
    ("5 minutes", "300000"),
    ("10 minutes", "600000"),
    ("15 minutes", "900000"),
    ("30 minutes", "1800000"),
    ("Never (2147483647)", "2147483647"),
)


@dataclass
class DeviceTweaks:
    window_animation_scale: str = ""
    transition_animation_scale: str = ""
    animator_duration_scale: str = ""
    sleep_timeout: str = ""
    screen_off_timeout: str = ""

    def animation_summary(self) -> str:
        values = [self.window_animation_scale, self.transition_animation_scale,
                  self.animator_duration_scale]
        clean = [v for v in values if v and v != "null"]
        if not clean:
            return "Unknown"
        if len(set(clean)) == 1:
            return f"{clean[0]}x"
        return "/".join(clean)

    def summary(self) -> str:
        return (
            f"Animations: {self.animation_summary()}  \u2022  "
            f"Sleep timeout: {self.sleep_timeout or 'unknown'} ms  \u2022  "
            f"Screen/Ambient timeout: {self.screen_off_timeout or 'unknown'} ms"
        )


@dataclass
class TweakResult:
    setting: str
    namespace: str
    value: str
    verified: bool
    observed: str
    command: str
    output: str


def _clean_setting_value(raw: str) -> str:
    text = (raw or "").strip()
    if text.lower() == "null":
        return ""
    return text


def read_device_tweaks(adb: AdbClient) -> DeviceTweaks:
    """Read current animation, sleep and screen-off settings over ADB."""
    def get_one(namespace: str, key: str) -> str:
        res = adb.shell(f"settings get {namespace} {key}", timeout=15)
        return _clean_setting_value(res.stdout) if res.ok else ""

    return DeviceTweaks(
        window_animation_scale=get_one("global", "window_animation_scale"),
        transition_animation_scale=get_one("global", "transition_animation_scale"),
        animator_duration_scale=get_one("global", "animator_duration_scale"),
        sleep_timeout=get_one("secure", "sleep_timeout"),
        screen_off_timeout=get_one("system", "screen_off_timeout"),
    )


def _normalize_scale(value: str) -> str:
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return (value or "").strip()


def apply_device_tweaks(
    adb: AdbClient,
    operations: Optional[DeviceOperations] = None,
    snapshot: Optional[DeviceSnapshot] = None,
    *,
    animation_scale: Optional[str] = None,
    sleep_timeout: Optional[str] = None,
    screen_off_timeout: Optional[str] = None,
    batch_id: str = "",
) -> List[TweakResult]:
    """Apply and verify reversible Android ``settings put`` tweaks."""
    targets: List[Tuple[str, str, str, str]] = []
    if animation_scale is not None:
        val = str(animation_scale).strip()
        for key, label in (
            ("window_animation_scale", "Window animation scale"),
            ("transition_animation_scale", "Transition animation scale"),
            ("animator_duration_scale", "Animator duration scale"),
        ):
            targets.append(("global", key, val, label))
    if sleep_timeout is not None:
        targets.append(("secure", "sleep_timeout", str(sleep_timeout).strip(), "Sleep timeout"))
    if screen_off_timeout is not None:
        targets.append(("system", "screen_off_timeout", str(screen_off_timeout).strip(),
                        "Screen / screensaver timeout"))

    results: List[TweakResult] = []
    for namespace, key, val, label in targets:
        put_res = adb.shell(f"settings put {namespace} {key} {val}", timeout=15)
        get_res = adb.shell(f"settings get {namespace} {key}", timeout=15)
        observed = _clean_setting_value(get_res.stdout) if get_res.ok else ""
        if namespace == "global":
            verified = put_res.ok and _normalize_scale(observed) == _normalize_scale(val)
        else:
            verified = put_res.ok and observed == val
        item = TweakResult(
            setting=key,
            namespace=namespace,
            value=val,
            verified=verified,
            observed=observed,
            command=put_res.command,
            output=put_res.summary(240),
        )
        results.append(item)
        if operations is not None:
            operations.record_custom(
                package=f"settings.{namespace}.{key}",
                label=label,
                action="tweak-setting",
                command=put_res.command,
                return_code=put_res.returncode,
                output=put_res.summary(300),
                verified=verified,
                verification_detail=(
                    f"Device confirmed {key}={observed}."
                    if verified else
                    f"Expected {val}, device reported '{observed or 'empty'}'."
                ),
                recovery="Use Restore Defaults on Clean & Optimize to revert.",
                snapshot=snapshot,
                batch_id=batch_id,
            )
    return results


def restore_default_tweaks(
    adb: AdbClient,
    operations: Optional[DeviceOperations] = None,
    snapshot: Optional[DeviceSnapshot] = None,
    batch_id: str = "",
) -> List[TweakResult]:
    """Restore standard Fire TV defaults (1.0x animations, 20m sleep, 5m screen)."""
    return apply_device_tweaks(
        adb, operations, snapshot,
        animation_scale="1.0",
        sleep_timeout="1200000",
        screen_off_timeout="300000",
        batch_id=batch_id,
    )


# --------------------------------------------------------------- virtual remote
REMOTE_KEYS: Dict[str, str] = {
    "UP": "KEYCODE_DPAD_UP",
    "DOWN": "KEYCODE_DPAD_DOWN",
    "LEFT": "KEYCODE_DPAD_LEFT",
    "RIGHT": "KEYCODE_DPAD_RIGHT",
    "SELECT": "KEYCODE_DPAD_CENTER",
    "BACK": "KEYCODE_BACK",
    "HOME": "KEYCODE_HOME",
    "MENU": "KEYCODE_MENU",
    "PLAY_PAUSE": "KEYCODE_MEDIA_PLAY_PAUSE",
    "REWIND": "KEYCODE_MEDIA_REWIND",
    "FAST_FORWARD": "KEYCODE_MEDIA_FAST_FORWARD",
    "VOL_UP": "KEYCODE_VOLUME_UP",
    "VOL_DOWN": "KEYCODE_VOLUME_DOWN",
    "MUTE": "KEYCODE_VOLUME_MUTE",
    "WAKE": "KEYCODE_WAKEUP",
    "SLEEP": "KEYCODE_SLEEP",
}
