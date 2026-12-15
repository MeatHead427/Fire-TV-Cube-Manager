# Security Policy

## Safety & Privacy Architecture

Fire TV Cube Manager is built with strict local-only and non-destructive defaults:

* **No root / no signature bypass:** All device interactions use standard ADB commands exposed by Fire OS.
* **No telemetry:** The desktop app sends zero analytics, telemetry, or crash reports anywhere.
* **Optional AI is off by default:** Talk to Manager runs deterministically offline (`app/assistant/nlu.py`). An OpenAI-compatible endpoint is only contacted if you explicitly configure and enable `ai_provider` in settings.
* **Secret redaction:** Stremio/Torrentio debrid API keys (`realdebrid=`, `alldebrid=`, `premiumize=`, etc.) and `authKey` values are redacted before display, logging, or diagnostic export (`app/stremio.py`).
* **Local storage only:** Settings, SQLite history, snapshots, downloads, and screenshots live exclusively inside `%LOCALAPPDATA%\FireTVCubeManager`.

## Reporting a Vulnerability

If you discover a security or privacy issue (for example, unescaped ADB arguments, credential leakage in logs/exports, or unsafe package classification), please open a private security advisory on GitHub or open an issue without posting sensitive keys/tokens.
