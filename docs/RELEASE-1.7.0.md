# Fire TV Cube Manager 1.7.0 — TV Optimizer & Modern UI

Built to bring all the practical utilities popularized by **TROYPOINT TV Optimizer** directly into **Fire TV Cube Manager** over **remote ADB** (bypassing Amazon's local loopback ADB restriction on Fire OS while keeping 100% Python stdlib and full safety guarantees).

## What is new

### 1. New `TV Optimizer` page (first under Clean & Optimize)
- **Fix My Buffering (1-Click) & Buffering Diagnosis:** Scores Fire TV health (0–100) from free RAM, free storage, Wi-Fi RSSI, Cloudflare/Amazon ping latencies, UI animation scale, and active background user apps. Runs verified cache trim + non-whitelisted force-stop with before/after RAM and storage telemetry.
- **Live System Telemetry:** Dual color-coded RAM and `/data` storage meters, CPU 1-minute load average, foreground package name, Wi-Fi SSID/RSSI/link speed.
- **VPN Tools, Speed Test & Network Scanner:** Detects active VPN tunnel interfaces (`tun*`, `wg*`, `ppp*`, `ipsec*`) and Android `TRANSPORT_VPN`, reads `net.dns1..4` and default gateway IP, runs Fire TV ping checks (`1.1.1.1`, `8.8.8.8`, `www.amazon.com`), runs a bounded 6-second LAN download speed test with video format readiness (`4K HDR`, `4K SDR`, `1080p`, `720p`), scans LAN devices, and opens the validated private router admin IP in the browser.
- **Header VPN Status Pill & Disconnect Alerts:** Compact VPN status pill beside the connection pill; optional background disconnect alert when VPN drops while monitoring.
- **App Whitelist (Never Force-Stop):** Auto-detects and protects installed VPN clients plus custom user apps across Fix My Buffering, Boost RAM, Quick Maintenance, and Scheduled Automation.
- **Scheduled Maintenance (Automation):** Optional background maintenance interval (6h / 12h / 24h) while the app is open and connected, with configurable cache trim and background app stopping.

### 2. Storage Leftover APK/XAPK & Large File Scanner
- Added safe read-only scanning of `/sdcard/Download`, `/sdcard/Downloader`, `/sdcard/Movies`, and `/sdcard/Documents` for leftover `.apk`, `.xapk`/`.apkm`/`.apks`, `.zip`, and large files (>25 / >50 / >100 MB).
- Strict path validation rejects `..`, `/system`, `/data`, `/sdcard/Android/...`, and shell metacharacters. Every confirmed deletion is verified gone and recorded in Change History.

### 3. XAPK / APKM / APKS Split-APK Bundle Installer
- `Device Tools` now accepts `.apk`, `.xapk`, `.apkm`, and `.apks` bundles.
- `app/apkmeta.py` parses `manifest.json` + base APK `AndroidManifest.xml`, aggregates ABIs and signatures, notes bundled OBB files, filters ABI splits for the connected Fire TV Cube, and installs via `adb install-multiple` with `pm list packages` verification.

### 4. UI Modernization & Quick-Launch Dock
- Refined high-contrast dark theme (`#0B0F17` canvas, `#131B27` cards, emerald/cyan accents, optional top accent bars on `Card`, reusable `MeterRow` bars, `Success.TButton` and `Chip.TButton`).
- **Dashboard:** Added **TV Optimizer Quick Strip** (live RAM/Storage meters + 1-click actions) and customizable **Favorite Apps Quick-Launch Dock** (`FavoritesDialog`).
- **Device Tools:** Added compact Favorite Apps quick-launch strip and 1-click **ADB Command Chips** (`Top RAM`, `Running Apps`, `VPN Status`, `DNS Servers`, `Wi-Fi Signal`, `Foreground App`, `Storage df`, `Trim Caches`).
- **Clean & Optimize:** Added `Safety tier` (`Safe` / `Moderate` / `Advanced`) column in `CleanReviewDialog` and whitelist/VPN protection count.
- **Talk to Manager:** Added intents for `"fix my buffering"`, `"boost ram"`, `"check vpn"`, and `"speed test"`.
