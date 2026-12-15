"""Local speech-to-text through the Windows voice engine.

Windows ships a complete offline recogniser (``System.Speech``).  Driving it
through a tiny PowerShell script means microphone support needs no pip package,
no download and no cloud service.  When the machine has no microphone or no
recogniser installed the status says so; voice input is then simply unavailable
and the text box still works.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from . import paths

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000

_STATUS_SCRIPT = r"""
param([string]$OutFile = "")
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Speech
} catch {
    "ERROR=The System.Speech assembly is not available" | Set-Content -Encoding UTF8 $OutFile
    exit 0
}
$infos = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
"ENGINE_COUNT=" + $infos.Count | Set-Content -Encoding UTF8 $OutFile
foreach ($info in $infos) {
    "RECOGNIZER=" + $info.Id + "|" + $info.Culture.Name + "|" + $info.Description |
        Add-Content -Encoding UTF8 $OutFile
}
try {
    $mics = Get-CimInstance Win32_SoundDevice | Select-Object -ExpandProperty Name
    foreach ($mic in $mics) { "SOUND=" + $mic | Add-Content -Encoding UTF8 $OutFile }
} catch {
    "SOUND_ERROR=could not enumerate sound devices" | Add-Content -Encoding UTF8 $OutFile
}
"""

_LISTEN_SCRIPT = r"""
param([int]$Timeout = 12, [string]$OutFile = "")
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
try {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $engine.SetInputToDefaultAudioDevice()
} catch {
    "ERROR=" + $_.Exception.Message | Set-Content -Encoding UTF8 $OutFile
    exit 0
}
try {
    $result = $engine.Recognize([TimeSpan]::FromSeconds($Timeout))
} catch {
    "ERROR=" + $_.Exception.Message | Set-Content -Encoding UTF8 $OutFile
    exit 0
} finally {
    try { $engine.Dispose() } catch { }
}
if ($null -eq $result) {
    "STATE=NONE" | Set-Content -Encoding UTF8 $OutFile
    "TEXT=" | Add-Content -Encoding UTF8 $OutFile
    exit 0
}
"STATE=DONE" | Set-Content -Encoding UTF8 $OutFile
"CONFIDENCE=" + $result.Confidence | Add-Content -Encoding UTF8 $OutFile
"TEXT=" + $result.Text | Add-Content -Encoding UTF8 $OutFile
"""


@dataclass
class VoiceStatus:
    available: bool = False
    detail: str = ""
    recognizers: List[str] = field(default_factory=list)
    microphones: List[str] = field(default_factory=list)


@dataclass
class VoiceResult:
    ok: bool = False
    text: str = ""
    confidence: float = 0.0
    detail: str = ""


_status_cache: Optional[VoiceStatus] = None



def _powershell() -> str:
    candidate = Path(os.environ.get("SystemRoot", r"C:\Windows")) / \
        "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate) if candidate.exists() else "powershell.exe"


def _write_script(name: str, body: str) -> Path:
    """Write a helper script once, inside the app's private cache folder."""
    paths.ensure_dirs()
    target = paths.CACHE_DIR / name
    try:
        if not target.exists() or target.read_text(encoding="utf-8") != body:
            target.write_text(body, encoding="utf-8")
    except OSError as exc:  # pragma: no cover
        log.warning("Could not write %s: %s", target, exc)
    return target


def _run_script(script: Path, arguments: List[str], timeout: float) -> tuple:
    command = [_powershell(), "-NoProfile", "-NonInteractive",
               "-ExecutionPolicy", "Bypass", "-File", str(script)] + arguments
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=timeout,
            creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            stdin=subprocess.DEVNULL)
        return completed.returncode, completed.stdout or "", completed.stderr or ""
    except (subprocess.TimeoutExpired, OSError) as exc:
        return -1, "", str(exc)


def _read_result(path: Path) -> dict:
    values: dict = {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return values
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            values.setdefault(key, value.strip())
    return values


def _read_result_multi(path: Path) -> tuple[dict, List[str], List[str]]:
    values: dict = {}
    recognizers: List[str] = []
    sounds: List[str] = []
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return values, recognizers, sounds
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        val = value.strip()
        if not key:
            continue
        if key == "RECOGNIZER" and val:
            recognizers.append(val)
        elif key == "SOUND" and val:
            sounds.append(val)
        else:
            values.setdefault(key, val)
    return values, recognizers, sounds



def status(force: bool = False) -> VoiceStatus:
    """Report whether real speech recognition is usable on this computer."""
    global _status_cache
    if _status_cache is not None and not force:
        return _status_cache
    if os.name != "nt":
        _status_cache = VoiceStatus(False, "Speech recognition needs Windows.")
        return _status_cache
    script = _write_script("voice_status.ps1", _STATUS_SCRIPT)
    out_file = Path(tempfile.gettempdir()) / f"ftv_voice_status_{uuid.uuid4().hex[:8]}.txt"
    code, _out, err = _run_script(script, ["-OutFile", str(out_file)], timeout=60)
    values, recognizers, microphones = _read_result_multi(out_file)
    try:
        out_file.unlink()
    except OSError:
        pass
    if values.get("ERROR"):
        _status_cache = VoiceStatus(False, values["ERROR"], recognizers, microphones)
    elif code != 0 and not values:
        _status_cache = VoiceStatus(
            False, f"The speech helper could not run (exit {code}). {err.strip()[:160]}",
            [], [])
    elif int(values.get("ENGINE_COUNT", "0") or 0) <= 0:
        _status_cache = VoiceStatus(
            False, "Windows has no speech recogniser installed for this language.",
            [], microphones)
    elif not microphones:
        _status_cache = VoiceStatus(
            False, "No microphone or sound input device was found.", recognizers, [])
    else:
        names = ", ".join(item.split("|")[2] if "|" in item else item
                          for item in recognizers[:2])
        _status_cache = VoiceStatus(
            True, f"Ready: {names}. Input device: {microphones[0]}.", recognizers,
            microphones)
    return _status_cache


def listen(timeout_seconds: int = 12) -> VoiceResult:
    """Record one utterance and return the recognised text."""
    current = status()
    if not current.available:
        return VoiceResult(False, "", 0.0, current.detail)
    script = _write_script("voice_listen.ps1", _LISTEN_SCRIPT)
    out_file = Path(tempfile.gettempdir()) / f"ftv_voice_{uuid.uuid4().hex[:8]}.txt"
    _run_script(script, ["-Timeout", str(int(timeout_seconds)), "-OutFile", str(out_file)],
                timeout=timeout_seconds + 40)
    values = _read_result(out_file)
    try:
        out_file.unlink()
    except OSError:
        pass
    if values.get("ERROR"):
        return VoiceResult(False, "", 0.0, values["ERROR"])
    text = values.get("TEXT", "").strip()
    if values.get("STATE") == "NONE" or not text:
        return VoiceResult(False, "", 0.0,
                           "No speech was recognised. Try again a little closer to the "
                           "microphone.")
    try:
        confidence = float(values.get("CONFIDENCE", "0") or 0)
    except ValueError:
        confidence = 0.0
    return VoiceResult(True, text, confidence,
                       f"Recognised with {confidence * 100:.0f}% confidence.")
