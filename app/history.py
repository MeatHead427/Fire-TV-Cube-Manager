"""Local change history and inventory snapshots (SQLite + JSON/CSV exports).

Nothing here talks to the device; it only records what already happened so a
change can be reviewed, explained and (where possible) reversed later.
"""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import json
import logging
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence

from . import paths
from .formatting import csv_escape
from .packages import PackageInfo

log = logging.getLogger(__name__)


def now_iso() -> str:
    return _dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def _stamp_for_filename() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S")


SCHEMA = """
CREATE TABLE IF NOT EXISTS operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT,
    timestamp TEXT NOT NULL,
    device_model TEXT,
    fire_os TEXT,
    api_level INTEGER,
    package TEXT,
    package_label TEXT,
    action TEXT,
    command TEXT,
    before_state TEXT,
    return_code INTEGER,
    output TEXT,
    verified INTEGER,
    verification_detail TEXT,
    recovery TEXT
);
CREATE INDEX IF NOT EXISTS idx_operations_package ON operations(package);
CREATE INDEX IF NOT EXISTS idx_operations_time ON operations(timestamp);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    device_model TEXT,
    fire_os TEXT,
    path TEXT,
    package_count INTEGER,
    sha256 TEXT,
    note TEXT
);
"""


@dataclass
class OperationRecord:
    """One attempted change on the device, with its verified outcome."""

    batch_id: str
    timestamp: str
    device_model: str
    fire_os: str
    api_level: int
    package: str
    package_label: str
    action: str
    command: str
    before_state: str
    return_code: int
    output: str
    verified: bool
    verification_detail: str
    recovery: str
    id: Optional[int] = None

    @property
    def succeeded(self) -> bool:
        return self.verified and self.return_code == 0

    def outcome_label(self) -> str:
        if self.succeeded:
            return "Verified success"
        if self.return_code == 0:
            return "Command accepted, not verified"
        return "Failed"


class HistoryStore:
    """Small, dependency-free SQLite store inside the private app folder.

    Operations run on worker threads, so the connection is opened with
    ``check_same_thread=False`` and every access is serialised with a lock.
    Without this, SQLite refuses the write and verified changes would be missing
    from the history even though they happened.
    """

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else paths.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    # ------------------------------------------------------------- recording
    def record(self, record: OperationRecord) -> int:
        with self._lock:
            cursor = self._conn.execute(
                """INSERT INTO operations
                   (batch_id, timestamp, device_model, fire_os, api_level, package,
                    package_label, action, command, before_state, return_code, output,
                    verified, verification_detail, recovery)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    record.batch_id, record.timestamp, record.device_model,
                    record.fire_os, record.api_level, record.package,
                    record.package_label, record.action, record.command,
                    record.before_state, record.return_code, record.output,
                    1 if record.verified else 0, record.verification_detail,
                    record.recovery,
                ),
            )
            self._conn.commit()
        record.id = int(cursor.lastrowid)
        return record.id

    def record_snapshot(self, snapshot_path: Path, device_model: str, fire_os: str,
                        package_count: int, sha256: str, note: str = "") -> int:
        with self._lock:
            cursor = self._conn.execute(
                """INSERT INTO snapshots
                   (timestamp, device_model, fire_os, path, package_count, sha256, note)
                   VALUES (?,?,?,?,?,?,?)""",
                (now_iso(), device_model, fire_os, str(snapshot_path), package_count,
                 sha256, note),
            )
            self._conn.commit()
        return int(cursor.lastrowid)

    # --------------------------------------------------------------- queries
    def operations(self, limit: int = 500, package: str = "") -> List[sqlite3.Row]:
        with self._lock:
            if package:
                cursor = self._conn.execute(
                    "SELECT * FROM operations WHERE package = ? ORDER BY id DESC LIMIT ?",
                    (package, limit),
                )
            else:
                cursor = self._conn.execute(
                    "SELECT * FROM operations ORDER BY id DESC LIMIT ?", (limit,)
                )
            return list(cursor.fetchall())

    def get_operation(self, record_id: int) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM operations WHERE id = ?", (int(record_id),)
            ).fetchone()

    def operations_for_batch(self, batch_id: str) -> List[sqlite3.Row]:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT * FROM operations WHERE batch_id = ? ORDER BY id", (batch_id,)
            )
            return list(cursor.fetchall())

    def snapshots(self, limit: int = 100) -> List[sqlite3.Row]:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT * FROM snapshots ORDER BY id DESC LIMIT ?", (limit,)
            )
            return list(cursor.fetchall())

    def count_operations(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM operations").fetchone()
            return int(row["n"]) if row else 0

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.close()
            except sqlite3.Error:
                pass
def export_inventory(packages: Sequence[PackageInfo], device_model: str,
                     fire_os: str, api_level: int, folder: Optional[Path] = None,
                     note: str = "") -> Path:
    """Write a JSON inventory snapshot and return its path.

    This is a *package inventory*, not a device backup: it records what was
    installed so a later session can tell what changed.
    """
    target_dir = Path(folder) if folder else paths.INVENTORY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = _stamp_for_filename()
    path = target_dir / f"inventory-{stamp}.json"
    payload = {
        "generated": now_iso(),
        "application": f"{paths.APP_NAME} {paths.VERSION}",
        "device_model": device_model,
        "fire_os": fire_os,
        "api_level": api_level,
        "note": note or (
            "Package inventory only. This is not a full device backup: it does not "
            "contain application data, APK files or system images."
        ),
        "packages": [
            {
                "package": pkg.name,
                "label": pkg.label,
                "label_source": pkg.label_source,
                "version_name": pkg.version_name,
                "version_code": pkg.version_code,
                "installer": pkg.installer,
                "code_path": pkg.code_path,
                "is_system": pkg.is_system,
                "is_updated_system": pkg.is_updated_system,
                "enabled": pkg.enabled,
                "uninstalled_for_user": pkg.uninstalled_for_user,
                "category": pkg.category,
                "size_bytes": pkg.size_bytes,
                "size_source": pkg.size_source,
            }
            for pkg in packages
        ],
    }
    text = json.dumps(payload, indent=2)
    path.write_text(text, encoding="utf-8")
    return path


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def export_operations_csv(records: Iterable[object], target: Optional[Path] = None) -> Path:
    """Export change history to CSV (UTF-8 with BOM so Excel shows it correctly)."""
    rows = list(records)
    if target is None:
        target = paths.EXPORT_DIR / f"change-history-{_stamp_for_filename()}.csv"
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    headers = [
        "id", "timestamp", "batch_id", "device_model", "fire_os", "api_level",
        "package", "package_label", "action", "command", "before_state",
        "return_code", "verified", "verification_detail", "recovery", "output",
    ]
    with open(target, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for row in rows:
            getter = row.__getitem__ if isinstance(row, dict) else (lambda key, r=row: r[key])
            values = []
            for header in headers:
                try:
                    value = getter(header)
                except (KeyError, IndexError, TypeError):
                    value = ""
                values.append(csv_escape("" if value is None else str(value)))
            writer.writerow(values)
    return target


def export_operations_json(records: Iterable[object], target: Optional[Path] = None) -> Path:
    rows = [dict(row) for row in records]
    if target is None:
        target = paths.EXPORT_DIR / f"change-history-{_stamp_for_filename()}.json"
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated": now_iso(),
        "application": f"{paths.APP_NAME} {paths.VERSION}",
        "operations": rows,
    }
    target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return target
