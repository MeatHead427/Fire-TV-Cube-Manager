"""Thin, well-behaved wrapper around the Android Debug Bridge executable.

Design rules:
  * every call uses an argument list (never a shell string we build by hand);
  * a user-supplied ``-s <serial>`` is always used once a device is known;
  * Windows console windows are suppressed (CREATE_NO_WINDOW);
  * results carry the exact command, exit code, stdout and stderr so the UI can
    report failures honestly instead of guessing.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

log = logging.getLogger(__name__)

CREATE_NO_WINDOW = 0x08000000
DEFAULT_TIMEOUT = 30

#: Common locations checked when adb is not on PATH.
_CANDIDATE_DIRS = (
    r"C:\Tools\Android\platform-tools",
    r"C:\platform-tools",
    r"C:\Android\platform-tools",
    r"C:\android-sdk\platform-tools",
    r"C:\Program Files\Android\platform-tools",
    r"C:\Program Files (x86)\Android\platform-tools",
)


class AdbError(RuntimeError):
    """Raised when adb cannot be located at all."""


@dataclass(frozen=True)
class AdbResult:
    command: str
    returncode: int
    stdout: str
    stderr: str
    duration: float = 0.0

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def combined(self) -> str:
        out = self.stdout.strip()
        err = self.stderr.strip()
        if out and err:
            return out + "\n" + err
        return out or err

    def first_line(self) -> str:
        text = self.combined
        return text.splitlines()[0].strip() if text else ""

    def summary(self, limit: int = 500) -> str:
        text = self.combined or f"exit code {self.returncode}"
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) > limit:
            text = text[: limit - 1] + "\u2026"
        return text


def _adb_executable_name() -> str:
    return "adb.exe" if os.name == "nt" else "adb"


def _candidate_paths(override: Optional[str], extra_dirs: Iterable[str]) -> List[Path]:
    exe = _adb_executable_name()
    found: List[Path] = []

    def add(path_like) -> None:
        if not path_like:
            return
        p = Path(str(path_like))
        if p.is_dir():
            p = p / exe
        if p.is_file():
            found.append(p)

    if override:
        add(override)

    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        root = os.environ.get(env_key)
        if root:
            add(Path(root) / "platform-tools" / exe)

    which = shutil.which("adb")
    if which:
        add(which)

    local = os.environ.get("LOCALAPPDATA")
    if local:
        add(Path(local) / "Programs" / "Fire TV Cube Manager" / "platform-tools" / exe)
        add(Path(local) / "FireTVCubeManager" / "platform-tools" / exe)
        add(Path(local) / "Android" / "Sdk" / "platform-tools" / exe)

    for extra in extra_dirs:
        add(extra)

    for directory in _CANDIDATE_DIRS:
        add(directory)

    # Portable install: a vendored copy shipped beside the application.
    add(Path(__file__).resolve().parent.parent / "vendor" / "platform-tools" / exe)

    unique: List[Path] = []
    seen = set()
    for path in found:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def find_adb(override: Optional[str] = None, extra_dirs: Iterable[str] = ()) -> Optional[Path]:
    for candidate in _candidate_paths(override, extra_dirs):
        if candidate.is_file():
            return candidate
    return None
class AdbClient:
    """One ADB endpoint, optionally bound to a specific device serial."""

    def __init__(self, adb_path: Optional[str] = None, serial: Optional[str] = None) -> None:
        self._configured_path = adb_path or ""
        self._resolved: Optional[Path] = None
        self.serial = serial
        self.last_error: str = ""
        self._refresh_path()

    # ------------------------------------------------------------------ setup
    def _refresh_path(self) -> None:
        self._resolved = find_adb(self._configured_path or None)

    @property
    def path(self) -> Optional[Path]:
        if self._resolved is None or not self._resolved.is_file():
            self._refresh_path()
        return self._resolved

    @property
    def available(self) -> bool:
        return self.path is not None

    def set_adb_path(self, adb_path: str) -> None:
        self._configured_path = adb_path or ""
        self._refresh_path()

    # ----------------------------------------------------------------- runner
    def run(
        self,
        args: Sequence[str],
        timeout: float = DEFAULT_TIMEOUT,
        use_serial: bool = True,
    ) -> AdbResult:
        exe = self.path
        if exe is None:
            raise AdbError(
                "adb.exe was not found. Install Android SDK Platform Tools or choose the "
                "adb.exe path in Settings."
            )
        command: List[str] = [str(exe)]
        if use_serial and self.serial:
            command.extend(["-s", self.serial])
        command.extend(str(a) for a in args)
        rendered = " ".join(command)
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                stdin=subprocess.DEVNULL,
            )
            result = AdbResult(
                command=rendered,
                returncode=completed.returncode,
                stdout=completed.stdout or "",
                stderr=completed.stderr or "",
                duration=time.perf_counter() - started,
            )
        except subprocess.TimeoutExpired:
            result = AdbResult(
                command=rendered,
                returncode=-1,
                stdout="",
                stderr=f"Timed out after {timeout:.0f}s",
                duration=time.perf_counter() - started,
            )
        except OSError as exc:
            result = AdbResult(
                command=rendered,
                returncode=-2,
                stdout="",
                stderr=f"Could not start adb: {exc}",
                duration=time.perf_counter() - started,
            )
        log.debug("adb: %s -> %s (%.2fs)", rendered, result.returncode, result.duration)
        if not result.ok:
            self.last_error = result.summary()
        return result
    # ------------------------------------------------------------- primitives
    def version(self) -> AdbResult:
        return self.run(["version"], timeout=15, use_serial=False)

    def start_server(self) -> AdbResult:
        return self.run(["start-server"], timeout=25, use_serial=False)

    def kill_server(self) -> AdbResult:
        return self.run(["kill-server"], timeout=15, use_serial=False)

    def devices(self) -> List[Tuple[str, str]]:
        """Return ``[(serial, state)]`` for every attached or networked device."""
        result = self.run(["devices"], timeout=20, use_serial=False)
        entries: List[Tuple[str, str]] = []
        for raw in result.stdout.splitlines():
            line = raw.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                entries.append((parts[0], parts[1]))
        return entries

    def state(self, serial: Optional[str] = None) -> str:
        target = serial or self.serial
        for item_serial, item_state in self.devices():
            if item_serial == target:
                return item_state
        return "offline"

    def connect(self, host: str, port: int = 5555, timeout: float = 20) -> AdbResult:
        target = f"{host}:{int(port)}"
        result = self.run(["connect", target], timeout=timeout, use_serial=False)
        lowered = (result.stdout or "").lower()
        if result.ok and ("connected to" in lowered or "already connected" in lowered):
            self.serial = target
        return result

    def disconnect(self, timeout: float = 15) -> AdbResult:
        result = self.run(["disconnect"], timeout=timeout, use_serial=False)
        self.serial = None
        return result

    def shell(self, command: str, timeout: float = DEFAULT_TIMEOUT) -> AdbResult:
        return self.run(["shell", command], timeout=timeout)

    def shell_stdout(self, command: str, timeout: float = DEFAULT_TIMEOUT) -> str:
        result = self.shell(command, timeout=timeout)
        return result.stdout if result.ok else ""

    def pull(self, remote: str, local: Path, timeout: float = 180) -> AdbResult:
        return self.run(["pull", remote, str(local)], timeout=timeout)

    def exec_out_to_file(self, args: Sequence[str], target: Path,
                         timeout: float = 180) -> AdbResult:
        """Stream raw stdout (e.g. ``exec-out screencap -p``) into a binary file.

        ``run`` decodes to text, which corrupts binary payloads, so binary
        transfers get their own small runner with the same rules: argument list,
        no shell, suppressed console.
        """
        exe = self.path
        if exe is None:
            raise AdbError("adb.exe was not found; binary transfer is unavailable.")
        command: List[str] = [str(exe)]
        if self.serial:
            command.extend(["-s", self.serial])
        command.extend(["exec-out"] + [str(a) for a in args])
        rendered = " ".join(command)
        started = time.perf_counter()
        target = Path(target)
        try:
            with open(target, "wb") as handle:
                completed = subprocess.run(
                    command, stdout=handle, stderr=subprocess.PIPE,
                    timeout=timeout,
                    creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                    stdin=subprocess.DEVNULL,
                )
            stderr = (completed.stderr or b"").decode("utf-8", "replace")
            return AdbResult(command=rendered, returncode=completed.returncode,
                             stdout=str(target), stderr=stderr,
                             duration=time.perf_counter() - started)
        except (subprocess.TimeoutExpired, OSError) as exc:
            return AdbResult(command=rendered, returncode=-1, stdout="",
                             stderr=f"Binary transfer failed: {exc}",
                             duration=time.perf_counter() - started)

    # ------------------------------------------------------------ higher level
    def is_ready(self, timeout: float = 12) -> bool:
        """True when the bound device answers a trivial shell command."""
        if not self.serial:
            return False
        result = self.shell("echo ready", timeout=timeout)
        return result.ok and "ready" in result.stdout

    def getprop(self, prop: str, timeout: float = 12) -> str:
        result = self.shell(f"getprop {prop}", timeout=timeout)
        return result.stdout.strip() if result.ok else ""

    def all_props(self, timeout: float = 30) -> dict:
        result = self.shell("getprop", timeout=timeout)
        props: dict = {}
        if not result.ok:
            return props
        for line in result.stdout.splitlines():
            match = re.match(r"^\[(?P<key>[^\]]+)\]:\s*\[(?P<value>.*)\]$", line.strip())
            if match:
                props[match.group("key")] = match.group("value")
        return props

    def unauthorized_hint(self) -> str:
        text = (self.last_error or "").lower()
        if "unauthorized" in text:
            return (
                "The Fire TV Cube has not authorized this computer yet. On the TV, look "
                "for the 'Allow USB debugging?' prompt and choose Allow (tick 'Always "
                "allow from this computer')."
            )
        if "no devices" in text or "device not found" in text or "offline" in text:
            return (
                "The connection dropped. Make sure the Fire TV Cube is awake, on the same "
                "network and that ADB Debugging is still switched on."
            )
        return ""
