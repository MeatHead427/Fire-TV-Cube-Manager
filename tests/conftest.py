"""Make the project importable from the tests without installation."""

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(autouse=True)
def _offline_and_private_state(tmp_path_factory, monkeypatch):
    """Keep the suite offline and stop it writing into the real user profile.

    * The SIDELOAD page refreshes the catalog when it is first shown.  Tests must
      never reach stremio.com, mirrors.kodi.tv or GitHub, so that automatic pass
      is switched off here and exercised explicitly with a stubbed resolver in
      ``test_gui_layout.py``.
    * Catalog state normally lives in ``%LOCALAPPDATA%``.  Redirecting it keeps a
      test run from overwriting the cache a real user relies on offline.
    """
    from app import streaming

    state_file = tmp_path_factory.mktemp("catalog-state") / "catalog-state.json"
    monkeypatch.setattr(streaming, "state_path", lambda: state_file, raising=False)

    # The catalog file itself also lives in %LOCALAPPDATA%.  ``load_catalog``
    # captured that path as a default argument, so the module function is
    # wrapped instead of relying on the attribute: every call without an
    # explicit path reads and writes a private temporary copy.  That keeps the
    # suite from upgrading (or rewriting) a real user's catalog file, and it
    # makes the card count the same on every machine.
    real_load_catalog = streaming.load_catalog
    catalog_file = tmp_path_factory.mktemp("catalog") / "streaming-apps.json"

    def _isolated_load_catalog(path=None, write_if_missing=True):
        return real_load_catalog(path or catalog_file, write_if_missing)

    monkeypatch.setattr(streaming, "load_catalog", _isolated_load_catalog,
                        raising=False)
    try:
        from app.ui.pages import sideload_page
    except Exception:  # pragma: no cover - Tk unavailable
        return
    monkeypatch.setattr(sideload_page, "AUTO_REFRESH_ON_SHOW", False, raising=False)
