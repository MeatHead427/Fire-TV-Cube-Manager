"""History store must accept writes from worker threads.

Operations are executed on a worker thread; the original connection refused
those writes with "SQLite objects created in a thread can only be used in that
same thread", so verified changes never reached the history page.
"""

from __future__ import annotations

import threading

from app.history import HistoryStore, OperationRecord, now_iso


def make_record(package: str = "com.example.demo") -> OperationRecord:
    return OperationRecord(
        batch_id="testbatch", timestamp=now_iso(), device_model="Fire TV Cube",
        fire_os="Fire OS 7", api_level=28, package=package, package_label="Demo",
        action="disable", command="pm disable-user --user 0 " + package,
        before_state="enabled", return_code=0, output="ok", verified=True,
        verification_detail="Package appears in the disabled list.", recovery="enable",
    )


def test_record_from_a_worker_thread_is_persisted(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    errors = []

    def worker() -> None:
        try:
            store.record(make_record())
        except Exception as exc:  # noqa: BLE001 - the failure is the assertion
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=10)

    assert errors == []
    assert store.count_operations() == 1
    rows = store.operations()
    assert rows[0]["package"] == "com.example.demo"
    store.close()


def test_concurrent_writes_from_several_threads(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    errors = []

    def worker(index: int) -> None:
        try:
            store.record(make_record(f"com.example.app{index}"))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert errors == []
    assert store.count_operations() == 6
    store.close()
