# Fire TV Cube Manager — Talk to Manager

The assistant (1.1.0 onwards) operates the manager itself. It is not a chat window
bolted onto the side: it interprets an instruction, builds a typed plan, asks for
approval, runs the plan through the application's own ADB and operations layer,
and then re-reads the device before reporting anything.

## What it can do

| Request | What the manager actually performs |
| --- | --- |
| "Check my Fire TV Cube" | Reads the device snapshot (model, Fire OS, API, RAM, storage) |
| "List my installed apps" | Refreshes the package inventory and summarises it |
| "Open Netflix" | Resolves the package from the catalogue and launches it |
| "Check Kodi" | Reads the installed Kodi version and the active skin from the device |
| "Update Kodi to the latest stable version" | Compares with the official mirror, backs up userdata, downloads and installs only if a newer **stable** build exists |
| "Set up the best Kodi dashboard with a skin" | Everything above plus skin research, downloading, staging and verification |

### SIDELOAD requests (1.2.0, extended in 1.3.0)

| Request | What the manager actually performs |
| --- | --- |
| "Show the top ten streaming apps" | Reads the catalog and reports each entry with its real state |
| "Show applications that support torrent playback" | Filters the catalog by a real capability (only Stremio qualifies) |
| "Show applications that support downloads" / "… live tv" | Same filter for VLC, MX Player, Kodi (downloads) and Pluto TV, Plex, Jellyfin, TiviMate (live TV) |
| "Install Stremio" / "Install VLC" | Resolves the official package, validates it, and installs **after approval** |
| "Update my streaming applications" | Updates only what is installed and has a newer official build |
| "Show Stremio add-ons" / "Show Jellyfin add-ons" | Reports the real add-on support; says plainly when there is none |
| "Set up Stremio" / "Install recommended components for vlc" | Builds the configuration plan and reports it; installs nothing on its own |
| "Which streaming add-ons need updates?" | Re-checks the installed applications against their official sources |

`set up …` is deliberately read-only: the plan lists what the manager could
install (that part still needs the approval dialog) and what happens on the
television. Use **SET UP APPLICATION** on the card to approve the package step.

## How the safety model works

* The planner can only emit capability names that exist in
  `app/assistant/executor.py: AssistantEngine.CAPABILITIES`. There is no path
  from text, or from an AI model, to a raw shell command.
* Every capability validates its own inputs: package names must be installed,
  downloads must come from `mirrors.kodi.tv`, files stay inside the private
  application folders.
* Read-only research runs first and is displayed; **change steps only run after
  you approve them** with the checkbox in the approval dialog.
* A step that cannot be automated (Kodi only installs add-ons from its own
  interface) is reported as **manual** with exact remote-control instructions.
  It is never reported as done.
* Verification reads the device again — for the skin that means the
  `lookandfeel.skin` value inside `guisettings.xml`, not a file copy.

## Voice input

`app/voice.py` drives the Windows speech engine (`System.Speech`) through a small
PowerShell helper, so recognition is local and needs no package install and no
cloud service. If Windows has no recogniser or no microphone, the page says so
and the text box keeps working. Speech is transcribed into the instruction box so
you can correct it before sending.

## Optional AI model

Off by default. `app/assistant/ai.py` can ask an OpenAI-compatible endpoint to
confirm which intent a sentence belongs to; the answer must be one of the
existing intents and is ignored on any error. Settings keys: `ai_provider`,
`ai_endpoint`, `ai_model`, `ai_api_key`.

## Official sources only

Kodi builds come from `https://mirrors.kodi.tv/releases/android/<arch>/` and
skins from the official add-on repository for the installed Kodi branch. The
application picks `armeabi-v7a`/`arm64-v8a` from the device's reported ABIs,
ignores alpha/beta/rc builds, and refuses any download from another host.
Third-party repositories already on a device are never touched.
