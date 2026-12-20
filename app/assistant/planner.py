"""Turn an interpretation into an ordered, typed plan.

The planner is deliberately boring: it knows a handful of safe workflows and
emits only capability names the executor implements.  Nothing here can express
"run this shell command".
"""

from __future__ import annotations

from . import nlu
from .model import CHANGE, MANUAL, RESEARCH, VERIFY, Plan, StepSpec

#: Shown to the user whenever a Kodi workflow is planned.
OFFICIAL_ONLY_NOTE = (
    "Only software published in Kodi's official add-on repository or on "
    "mirrors.kodi.tv is ever installed. Third-party repositories on the device are "
    "left untouched.")


def _connect_step() -> StepSpec:
    return StepSpec("connect", "Confirm the Fire TV Cube connection",
                    "device.connect", RESEARCH,
                    note="Reuses the connection the application already holds.")


def _kodi_build(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.KODI_BUILD,
        summary="Prepare the Kodi dashboard: read the installed version, back up the "
                "settings, update Kodi only if a newer stable build exists, install "
                "the best official skin, activate it, verify the skin from Kodi's own "
                "log, then report the real content sources a dashboard can use.",
        understood=list(interpretation.understood),
        notes=[OFFICIAL_ONLY_NOTE,
               "Skin activation is verified from kodi.log; if the new skin does not "
               "load, the previous settings file is restored automatically.",
               "Menu and widget layouts belong to the skin, so they stay a guided "
               "step on the television."],
        source="local rules",
    )
    plan.steps = [
        _connect_step(),
        StepSpec("kodi_detect", "Read the installed Kodi version", "kodi.detect"),
        StepSpec("kodi_release", "Research the newest stable Kodi build for this device",
                 "kodi.release"),
        StepSpec("kodi_backup", "Create a recoverable backup of Kodi settings",
                 "kodi.backup", CHANGE,
                 note="Streams .kodi/userdata into a verified local .tar.gz."),
        StepSpec("kodi_download", "Download the newer stable build (only if needed)",
                 "kodi.download_update", CHANGE),
        StepSpec("kodi_install", "Install the newer stable build (only if needed)",
                 "kodi.install_update", CHANGE,
                 note="Reinstall keeps userdata; the version is re-read afterwards."),
        StepSpec("skin_research", "Select the best working official skin",
                 "kodi.skin_research"),
        StepSpec("skin_download", "Download the skin package", "kodi.skin_download",
                 CHANGE),
        StepSpec("skin_install", "Install the skin on the device", "kodi.skin_install",
                 CHANGE,
                 note="Unpacks the package into Kodi's add-ons folder while Kodi is "
                      "stopped, then lets Kodi register it."),
        StepSpec("dependencies", "Install any missing skin dependencies",
                 "kodi.dependencies", CHANGE,
                 note="Only the packages the skin declares are installed, and only "
                      "from Kodi's official repository."),
        StepSpec("skin_activate", "Activate the skin and restart Kodi",
                 "kodi.skin_activate", CHANGE,
                 note="Writes lookandfeel.skin, restarts Kodi and verifies the load "
                      "from kodi.log. The previous settings are restored on failure."),
        StepSpec("addons_report", "Report the enabled content sources", "kodi.addons"),
        StepSpec("dashboard", "Report the dashboard sources and menus", "kodi.dashboard"),
        StepSpec("screenshot", "Capture the TV screen as evidence",
                 "device.screenshot", VERIFY),
        StepSpec("summary", "Report what the device now shows", "device.summary", VERIFY),
    ]
    return plan




def _kodi_update(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.KODI_UPDATE,
        summary="Compare the installed Kodi with the newest stable build and only "
                "install when the mirror offers something newer.",
        understood=list(interpretation.understood),
        notes=[OFFICIAL_ONLY_NOTE,
               "Pre-release builds (alpha/beta/rc) are never installed."],
    )
    plan.steps = [
        _connect_step(),
        StepSpec("kodi_detect", "Read the installed Kodi version", "kodi.detect"),
        StepSpec("kodi_release", "Research the newest stable Kodi build for this device",
                 "kodi.release"),
        StepSpec("kodi_backup", "Create a recoverable backup of Kodi settings",
                 "kodi.backup", CHANGE),
        StepSpec("kodi_download", "Download the newer stable build (only if needed)",
                 "kodi.download_update", CHANGE),
        StepSpec("kodi_install", "Install the newer stable build (only if needed)",
                 "kodi.install_update", CHANGE),
        StepSpec("summary", "Report the version the device now reports",
                 "device.summary", VERIFY),
    ]
    return plan


def _kodi_info(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.KODI_INFO,
                summary="Read the Kodi installation and report it, without changing "
                        "anything.",
                understood=list(interpretation.understood))
    plan.steps = [
        _connect_step(),
        StepSpec("kodi_detect", "Read the installed Kodi version", "kodi.detect"),
        StepSpec("skin_verify", "Read the skin Kodi is currently using",
                 "kodi.skin_verify", VERIFY),
        StepSpec("summary", "Report the Kodi state", "device.summary", VERIFY),
    ]
    return plan


def _app_open(interpretation: nlu.Interpretation) -> Plan:
    label = interpretation.app_label or interpretation.package
    plan = Plan(instruction=interpretation.raw, intent=nlu.APP_OPEN,
                summary=f"Launch {label} on the Fire TV Cube.",
                understood=list(interpretation.understood))
    plan.steps = [
        _connect_step(),
        StepSpec("open", f"Launch {label}", "app.open", CHANGE,
                 parameters={"package": interpretation.package}),
        StepSpec("summary", "Confirm the launch request", "device.summary", VERIFY),
    ]
    return plan


def _app_inventory(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.APP_INVENTORY,
                summary="Refresh and summarise the installed applications.",
                understood=list(interpretation.understood))
    plan.steps = [
        _connect_step(),
        StepSpec("inventory", "Read the installed application list", "app.inventory"),
        StepSpec("summary", "Summarise the inventory", "device.summary", VERIFY),
    ]
    return plan


def _device_info(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.DEVICE_INFO,
                summary="Read the connected Fire TV Cube and report it.",
                understood=list(interpretation.understood))
    plan.steps = [
        _connect_step(),
        StepSpec("device", "Read the device information", "device.info"),
        StepSpec("summary", "Report the device", "device.summary", VERIFY),
    ]
    return plan


def _device_clean(interpretation: nlu.Interpretation) -> Plan:
    preset_key = interpretation.capability_filter or "recommended"
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.DEVICE_CLEAN,
        summary=f"Inspect installed packages, preview the '{preset_key}' Fire TV "
                "cleanup plan, apply reversible disabling/cache trim after approval, "
                "and verify on the device.",
        understood=list(interpretation.understood),
        notes=[
            "Protected Fire OS components (launcher, settings, input, networking, DRM) "
            "are never modified.",
            "Every package change uses reversible disabling (pm disable-user --user 0).",
        ],
    )
    plan.steps = [
        _connect_step(),
        StepSpec("inventory", "Read installed packages", "app.inventory"),
        StepSpec("clean_preview", "Preview Fire TV cleanup candidates",
                 "device.clean_preview", RESEARCH, parameters={"preset": preset_key}),
        StepSpec("clean_apply", "Apply reviewed Fire TV cleanup",
                 "device.clean_apply", CHANGE, parameters={"preset": preset_key},
                 note="Exports an inventory snapshot first and verifies every change."),
        StepSpec("summary", "Verify device state after cleanup",
                 "device.summary", VERIFY),
    ]
    return plan


def _stremio_status(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.STREMIO_STATUS,
                summary="Read the installed Stremio and report it, without changing "
                        "anything.",
                understood=list(interpretation.understood),
                notes=["The add-on list lives in Stremio's private data and in the "
                       "account; it is only readable after Android writes a backup the "
                       "owner approves on the television."])
    plan.steps = [
        _connect_step(),
        StepSpec("stremio_status", "Read the Stremio installation",
                 "stremio.status"),
        StepSpec("summary", "Report the Stremio state", "device.summary", VERIFY),
    ]
    return plan


def _stremio_addons(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.STREMIO_ADDONS,
                summary="List the Stremio add-ons with their payment model, and keep "
                        "free and unknown add-ons out of any removal list.",
                understood=list(interpretation.understood),
                notes=["An add-on is only called paid-only when its identity says so; "
                       "an optional paid integration is reported as optional."])
    plan.steps = [
        _connect_step(),
        StepSpec("stremio_status", "Read the Stremio installation", "stremio.status"),
        StepSpec("stremio_inventory", "Read the add-on inventory",
                 "stremio.inventory"),
        StepSpec("summary", "Report the add-ons", "device.summary", VERIFY),
    ]
    return plan


def _stremio_torrentio(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.STREMIO_TORRENTIO,
                summary="Verify Torrentio: its manifest, its resources and whether a "
                        "paid debrid service is configured in it.",
                understood=list(interpretation.understood),
                notes=["Torrentio is never removed or replaced by this manager."])
    plan.steps = [
        _connect_step(),
        StepSpec("stremio_status", "Read the Stremio installation", "stremio.status"),
        StepSpec("stremio_inventory", "Read the add-on inventory", "stremio.inventory"),
        StepSpec("stremio_torrentio", "Verify Torrentio", "stremio.torrentio"),
    ]
    return plan


def _stremio_cleanup(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.STREMIO_CLEANUP,
                summary="Prepare a reviewed list of paid-only add-ons and paid debrid "
                        "integrations, then verify Torrentio is still intact.",
                understood=list(interpretation.understood),
                notes=["Removal is account-wide and needs the owner's approval.",
                       "Stremio has no supported API the manager may use to delete "
                       "account add-ons, so the removal itself happens in Stremio's own "
                       "add-on screen; the manager prepares and verifies it.",
                       "Unknown add-ons are never proposed for removal."])
    plan.steps = [
        _connect_step(),
        StepSpec("stremio_status", "Read the Stremio installation", "stremio.status"),
        StepSpec("stremio_inventory", "Read the add-on inventory", "stremio.inventory"),
        StepSpec("stremio_torrentio", "Verify Torrentio", "stremio.torrentio"),
        StepSpec("stremio_cleanup", "Prepare the removal list", "stremio.cleanup", CHANGE,
                 parameters={"approved": False},
                 note="Approval is required before anything is changed."),
        StepSpec("stremio_report", "Write the diagnostic report", "stremio.report"),
    ]
    return plan


def _kodi_addons(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.KODI_ADDONS,
                summary="Read the add-ons installed in Kodi and report them by "
                        "category (video, torrent, live TV, subtitles, metadata, "
                        "skins and repositories) with their enabled state.",
                understood=list(interpretation.understood),
                notes=["The list comes from Kodi's own add-on database and each "
                       "add-on.xml, so a skin is never reported as a video source."])
    plan.steps = [
        _connect_step(),
        StepSpec("kodi_detect", "Read the installed Kodi version", "kodi.detect"),
        StepSpec("kodi_addons", "Inspect the installed add-ons", "kodi.addons"),
    ]
    return plan


def _kodi_skins(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.KODI_SKINS,
                summary="List the skins published in Kodi's official add-on "
                        "repository for the installed Kodi branch.",
                understood=list(interpretation.understood),
                notes=["Only official skins are listed; activation is verified "
                       "afterwards."])
    plan.steps = [
        _connect_step(),
        StepSpec("kodi_detect", "Read the installed Kodi version", "kodi.detect"),
        StepSpec("kodi_skins", "List the official skins for that version",
                 "kodi.skins"),
    ]
    return plan


def _sideload_catalog_step() -> StepSpec:
    return StepSpec("catalog", "Read the featured catalog and the device state",
                    "sideload.catalog")


def _sideload_list(interpretation: nlu.Interpretation) -> Plan:
    filtered = interpretation.capability_filter
    plan = Plan(instruction=interpretation.raw, intent=nlu.SIDELOAD_LIST,
                summary=("Show the featured streaming applications with their "
                         "real state on this Cube." if not filtered else
                         "Show the featured applications that really support "
                         f"{filtered.replace('supports_', '').replace('_', ' ')}."),
                understood=list(interpretation.understood),
                notes=["Only official sources are used; store-only apps are opened "
                       "on the television."])
    plan.steps = [_connect_step(), _sideload_catalog_step()]
    return plan


def _sideload_install(interpretation: nlu.Interpretation) -> Plan:
    key = interpretation.app_key or interpretation.package
    plan = Plan(instruction=interpretation.raw, intent=nlu.SIDELOAD_INSTALL,
                summary=f"Install {key or 'the requested application'} from its "
                        "official source, after your approval.",
                understood=list(interpretation.understood),
                notes=["The package is validated (id, architecture, signature) before "
                       "anything is installed."])
    if not key:
        plan.missing.append("No featured application was named.")
        plan.notes.append("Try \u201cinstall Stremio\u201d.")
        return plan
    plan.steps = [
        _connect_step(),
        _sideload_catalog_step(),
        StepSpec("install", f"Install {key}", "sideload.install", CHANGE,
                 parameters={"key": key}),
        StepSpec("summary", "Report what the device now has", "device.summary", VERIFY),
    ]
    return plan


def _sideload_update(interpretation: nlu.Interpretation) -> Plan:
    key = interpretation.app_key
    plan = Plan(instruction=interpretation.raw, intent=nlu.SIDELOAD_UPDATE,
                summary=("Check the featured applications for newer official builds "
                         "and install them after approval."),
                understood=list(interpretation.understood))
    plan.steps = [
        _connect_step(),
        _sideload_catalog_step(),
        StepSpec("update", "Update the installed applications", "sideload.update",
                 CHANGE, parameters={"key": key}),
        StepSpec("summary", "Report the resulting versions", "device.summary", VERIFY),
    ]
    return plan


def _sideload_addons(interpretation: nlu.Interpretation) -> Plan:
    key = interpretation.app_key or "stremio"
    plan = Plan(instruction=interpretation.raw, intent=nlu.SIDELOAD_ADDONS,
                summary=f"Explain the real add-on support for {key}.",
                understood=list(interpretation.understood))
    plan.steps = [
        _sideload_catalog_step(),
        StepSpec("addons", "Read the add-on capability", "sideload.addons",
                 RESEARCH, parameters={"key": key}),
    ]
    return plan


def _sideload_setup(interpretation: nlu.Interpretation) -> Plan:
    key = interpretation.app_key or ""
    plan = Plan(instruction=interpretation.raw, intent=nlu.SIDELOAD_SETUP,
                summary=(f"Prepare a supported, lightweight configuration for "
                         f"{key or 'the selected application'} and show exactly what "
                         "would change."),
                understood=list(interpretation.understood),
                notes=["Nothing is installed by this plan; it reports the steps and "
                       "the manager's own installable part, then asks for approval."])
    plan.steps = [
        _connect_step(),
        _sideload_catalog_step(),
        StepSpec("setup", "Build the configuration plan", "sideload.setup",
                 RESEARCH, parameters={"key": key}),
    ]
    if not key:
        plan.notes.append("Name an application, for example \u201cset up Stremio\u201d.")
    return plan


def _optimizer_fix_buffering(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.OPTIMIZER_FIX_BUFFERING,
        summary="Diagnose buffering causes, then trim caches and stop idle "
                "non-whitelisted user apps (VPN clients stay protected).",
        understood=list(interpretation.understood),
        notes=[
            "Whitelisted apps and auto-detected VPN clients are never force-stopped.",
            "Protected Fire OS components are never modified.",
        ],
    )
    plan.steps = [
        _connect_step(),
        StepSpec("inventory", "Read installed packages", "app.inventory"),
        StepSpec("diagnose", "Diagnose buffering & measure RAM/storage",
                 "optimizer.diagnose", RESEARCH),
        StepSpec("fix_buffering", "Trim caches & stop idle background apps",
                 "optimizer.fix_buffering", CHANGE),
        StepSpec("summary", "Report device state after optimization",
                 "device.summary", VERIFY),
    ]
    return plan


def _optimizer_vpn(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.OPTIMIZER_VPN,
        summary="Check active VPN tunnel interfaces, DNS servers, and router gateway.",
        understood=list(interpretation.understood),
    )
    plan.steps = [
        _connect_step(),
        StepSpec("vpn_status", "Inspect VPN tunnel, DNS servers and gateway",
                 "optimizer.vpn", RESEARCH),
    ]
    return plan


def _optimizer_network(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(
        instruction=interpretation.raw,
        intent=nlu.OPTIMIZER_NETWORK,
        summary="Measure Fire TV ping latencies, download speed and video format readiness.",
        understood=list(interpretation.understood),
        notes=[
            "Ping latencies are measured directly on the Fire TV Cube; download "
            "speed is measured from this PC on the same LAN.",
        ],
    )
    plan.steps = [
        _connect_step(),
        StepSpec("network_test", "Run Fire TV ping & internet speed test",
                 "optimizer.network", RESEARCH),
    ]
    return plan


def _help(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.HELP,
                summary="Fire TV Cube Manager can check the device, inspect and "
                        "launch applications, and prepare, install and verify Kodi.",
                understood=["The user asked what the manager can do"])
    plan.notes = [
        "Try: \u201cCheck my Fire TV Cube\u201d.",
        "Try: \u201cUpdate Kodi to the latest stable version\u201d.",
        "Try: \u201cSet up the best Kodi dashboard with a skin\u201d.",
        "Try: \u201cOpen Netflix on the Cube\u201d.",
    ]
    return plan


def _unknown(interpretation: nlu.Interpretation) -> Plan:
    plan = Plan(instruction=interpretation.raw, intent=nlu.UNKNOWN,
                summary="I did not understand that instruction, so nothing was planned "
                        "and nothing will be changed.",
                missing=[f"Unrecognised words: {', '.join(interpretation.unmatched)}"]
                if interpretation.unmatched else [])
    plan.notes = ["Say or type \u201chelp\u201d to see supported instructions."]
    return plan


BUILDERS = {
    nlu.KODI_BUILD: _kodi_build,
    nlu.KODI_UPDATE: _kodi_update,
    nlu.KODI_INFO: _kodi_info,
    nlu.KODI_SKINS: _kodi_skins,
    nlu.KODI_ADDONS: _kodi_addons,
    nlu.STREMIO_STATUS: _stremio_status,
    nlu.STREMIO_ADDONS: _stremio_addons,
    nlu.STREMIO_TORRENTIO: _stremio_torrentio,
    nlu.STREMIO_CLEANUP: _stremio_cleanup,
    nlu.SIDELOAD_LIST: _sideload_list,
    nlu.SIDELOAD_INSTALL: _sideload_install,
    nlu.SIDELOAD_UPDATE: _sideload_update,
    nlu.SIDELOAD_ADDONS: _sideload_addons,
    nlu.SIDELOAD_SETUP: _sideload_setup,
    nlu.APP_OPEN: _app_open,
    nlu.APP_INVENTORY: _app_inventory,
    nlu.DEVICE_INFO: _device_info,
    nlu.DEVICE_CLEAN: _device_clean,
    nlu.OPTIMIZER_FIX_BUFFERING: _optimizer_fix_buffering,
    nlu.OPTIMIZER_VPN: _optimizer_vpn,
    nlu.OPTIMIZER_NETWORK: _optimizer_network,
    nlu.HELP: _help,
    nlu.UNKNOWN: _unknown,
}


def build(interpretation: nlu.Interpretation) -> Plan:
    """Build the plan for an interpretation (always returns a plan)."""
    builder = BUILDERS.get(interpretation.intent, _unknown)
    plan = builder(interpretation)
    plan.understood = list(dict.fromkeys(plan.understood))
    return plan
