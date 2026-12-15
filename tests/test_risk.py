"""Tests for the safety classifier and the plan builder."""

from __future__ import annotations

from app import risk
from app.deviceinfo import DeviceSnapshot
from app.operations import build_plan
from app.packages import PackageInfo


def make_package(name: str, *, system: bool = False, enabled: bool = True,
                 code_path: str = "/data/app/demo/base.apk", **kwargs) -> PackageInfo:
    return PackageInfo(
        name=name,
        label=kwargs.pop("label", name),
        is_system=system,
        enabled=enabled,
        code_path=code_path,
        version_name=kwargs.pop("version_name", "1.0"),
        **kwargs,
    )


def test_known_launcher_is_protected():
    pkg = make_package("com.amazon.tv.launcher", system=True,
                       code_path="/system/priv-app/launcher.apk")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.RED
    assert assessment.can_uninstall is False
    assert assessment.can_disable is False
    assert "Fire TV Home" in assessment.headline


def test_shell_package_is_protected():
    pkg = make_package("com.android.shell", system=True,
                       code_path="/system/priv-app/shell.apk")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.RED


def test_user_application_is_green():
    pkg = make_package("com.example.demo")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.GREEN
    assert assessment.can_uninstall is True
    assert assessment.can_disable is True


def test_disabled_user_application_is_yellow_and_enableable():
    pkg = make_package("com.example.demo", enabled=False)
    assessment = risk.classify(pkg)
    assert assessment.level == risk.YELLOW
    assert assessment.can_enable is True


def test_unknown_system_package_is_yellow_with_reversible_actions():
    pkg = make_package("com.vendor.mystery", system=True,
                       code_path="/system/app/mystery.apk")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.YELLOW
    assert assessment.can_uninstall is False
    assert assessment.can_uninstall_user is True
    assert assessment.can_disable is True


def test_updated_system_app_offers_no_full_uninstall():
    pkg = make_package("com.vendor.mystery", system=True, is_updated_system=True,
                       code_path="/data/app/com.vendor.mystery/base.apk")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.YELLOW
    assert assessment.can_uninstall is False


def test_package_without_metadata_is_gray():
    pkg = make_package("com.example.blank", code_path="", version_name="")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.GRAY
    assert assessment.can_uninstall is False


def test_third_party_name_containing_launcher_is_not_protected():
    pkg = make_package("com.example.launcherpro")
    assessment = risk.classify(pkg)
    assert assessment.level == risk.GREEN


def test_confirmed_fire_os_raises_confidence():
    pkg = make_package("com.vendor.mystery", system=True,
                       code_path="/system/app/mystery.apk")
    snapshot = DeviceSnapshot(fire_os="Fire OS 7.6.5.2", fire_os_derived=False, api_level=28)
    assessment = risk.classify(pkg, snapshot)
    assert assessment.confidence == "medium"


def test_derived_fire_os_lowers_confidence():
    pkg = make_package("com.vendor.mystery", system=True,
                       code_path="/system/app/mystery.apk")
    snapshot = DeviceSnapshot(fire_os="Fire OS 7", fire_os_derived=True, api_level=28)
    assessment = risk.classify(pkg, snapshot)
    assert assessment.confidence == "low"


def test_build_plan_skips_red_packages():
    packages = [
        make_package("com.amazon.tv.launcher", system=True,
                     code_path="/system/priv-app/launcher.apk"),
        make_package("com.example.demo"),
    ]
    assessments = risk.classify_all(packages)
    plan = build_plan(packages, assessments)
    names = [pkg.name for pkg, _action, _assessment in plan]
    assert "com.amazon.tv.launcher" not in names
    assert names == ["com.example.demo"]


def test_build_plan_uses_user_removal_for_system_apps():
    packages = [make_package("com.vendor.mystery", system=True,
                             code_path="/system/app/mystery.apk")]
    assessments = risk.classify_all(packages)
    plan = build_plan(packages, assessments)
    assert plan and plan[0][1] == risk.ACTION_UNINSTALL_USER


def test_summarise_counts_levels():
    packages = [make_package("com.example.demo"),
                make_package("com.amazon.tv.launcher", system=True,
                             code_path="/system/priv-app/launcher.apk")]
    counts = risk.summarise(risk.classify_all(packages).values())
    assert counts[risk.GREEN] == 1
    assert counts[risk.RED] == 1
