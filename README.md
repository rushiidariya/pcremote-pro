# R Control v3.0.0 — Windows Desktop Suite + iPhone App

## What's New in v3.0.0
- **Branded "R Control"** with your gold ornate **R** logo (`IMG_3739.jpg`) as the `.exe` icon, System Tray icon, animated Splash Screen, and iOS Home Screen icon.
- **Liquid Glass Desktop GUI** powered by Windows Edge WebView2 (`pywebview`), featuring your **Liquid Glass Digital Clock with SVG Displacement Filters** and **Liquid Glass Range Slider**.
- **First-Run Setup & Startup App**: Automatically registers as a Windows Startup App and prompts on first launch to create a **Desktop Shortcut** and add **R Control** to the **Windows Start Menu & Companion Flyout**.
- **Full Phone Link-Style Workspace & Keyboard Shortcuts**: Calls (`Ctrl+1`), Messages (`Ctrl+2`), Photos (`Ctrl+3` + full lightbox shortcuts), Apps (`Ctrl+4`), iPhone Screen / AirPlay (`Ctrl+P`), PC Remote, General Settings (`Ctrl+,`), Mobile Devices (Add/Switch/Remove), Features, Additional Settings, Start Menu Personalization, and Keyboard Shortcuts modal (`Ctrl+.`).
- **AirPlay Screen Mirroring Bridge**: Launch your compiled `AirPlayServer.exe` (from `AirPlayServer-master`) directly from the **iPhone Screen** tab.

## Build & Run
1. **Local Windows Build:** Unzip `r-control-v3.0.zip`, open `windows-receiver/`, and double-click **`build_exe.bat`** to generate `dist\R Control.exe`.
2. **GitHub Actions Cloud Build:** Copy these files into your `rushiidariya/pcremote-pro` repo and push (`git add . && git commit -m "R Control v3.0" && git push`). Download **`R-Control-Windows-EXE`** and **`R-Control-iOS-IPA`** from the **Actions** tab.

## Email Login Pairing + Android App
Pairing is now email login: any device where you log in with your email
becomes your device, **after you approve it on the laptop**. PIN/QR stays as
a fallback, so the paired iPhone keeps working.
1. Laptop R bar: `set email` — set your email + password once (only a
   PBKDF2 hash is stored; nothing hardcoded).
2. On the device: install the Android APK (`android/`, Samsung Flip 5) or
   open `http://<laptop-ip>:8765/login`, log in with email + password or a
   one-time code (emailed if SMTP is configured, otherwise shown on the
   laptop via R bar `login code`).
3. Laptop R bar: `pending` then `approve <id>`. Manage devices only from
   the laptop: `devices`, `remove device <id>` (revokes access instantly).
Full design, security notes and APK build steps: `docs/email-login.md` and
`android/README.md`. To build the APK in GitHub Actions, copy
`docs/android-apk-workflow.yml` to `.github/workflows/android-apk.yml` once;
after that every release also carries `R-Control-Android-vX.Y.Z.apk`, and
the Android app auto-updates from GitHub Releases like Windows (launch +
manual check, verified download, Android installer confirmation — never
silent; release-keystore secrets needed for seamless updates, see
`docs/email-login.md`).

## Phone Control (laptop → Android) + Wear OS Watch
The laptop can control the approved Android phone (Flip 5): live screen,
tap/swipe/type, notifications read/reply, files, clipboard, device
info/find-ring/lock. Everything is **default OFF** and double-gated
(laptop R-bar toggle + phone toggle + Android consent dialogs), the agent
shows a persistent notification, and `phone kill` stops everything
instantly. Only email-login approved devices work — the legacy PIN is
refused here. R bar: `phone status`, `phone screen on`, `phone open`
(viewer page), `phone kill`, `watch message <text>`.
The Galaxy Watch 4 gets its own Wear OS app (`wear/`): R notifications,
attendance location, status, voice commands to R (safe allowlist), and
login approval only if you enable `phone watch approve on` (default OFF).
Design, security notes and exact Flip 5 / Watch 4 install steps:
`docs/phone-watch-control.md`.

## R Input Control (cursor + keyboard + touchscreen for R)
Tell R `R control on` and R can use the cursor, keyboard and the
touchscreen (real Windows touch injection, tap/swipe/pinch); a banner
shows while it is on. `stop`, Esc, or your own mouse/keyboard/touch
pauses R instantly. Default OFF, localhost-only token API, audit log
without typed text. Commands: `cursor 500 300`, `type …`,
`touch tap 500 300`, `swipe …`. Details: `docs/r-input-control.md`.

## SSH Server (built-in)
R Control includes an embedded SSH server (paramiko) — no Windows OpenSSH install or admin rights needed. It is **off by default**.
1. Click the water drop and type `ssh on` (or open the legacy UI → **PC Remote** view → **SSH Server** card → **Turn On SSH**).
2. Connect from any device on the same Wi-Fi using the command shown there, e.g. `ssh <username>@<pc-ip> -p 2222`, with the password shown in the card (regenerable).
3. You get a PowerShell shell; SFTP file access to your home folder works on the same port. Optional public-key auth: add keys to `%APPDATA%\RControl\authorized_keys`.
4. Turn it off with `ssh off` in the bar (or the same card) when done. If Windows Firewall blocks it, run `windows-receiver/install_firewall_rule.ps1` once as Administrator (Private networks only).

## R Water Drop UI
R Control now opens only as a small floating round water drop (no full window, no buttons). Click the drop for the search bar; everything happens through the bar:
- `full screen` — full view; `floating` — back to the drop
- `ssh on` / `ssh off` / `ssh status` — built-in SSH server (below)
- `pairing` — pairing PIN + QR (legacy window); `update check` / `update kar`
- `wallpaper badal` — change the drop background; `default wallpaper` resets it
- `legacy` — previous full GUI (PC Remote, settings, photos, AirPlay, SSH card); also in the tray menu
- `close the water drop` — hides the drop; **Ctrl+Space** (or tray → Show Water Drop) brings it back
- Drag the drop to move it. Outside click closes the bar back to the drop.

Security: the desktop API (`/api/desktop/*` — PIN, SSH, settings, updater, email-login approvals and device management) only answers localhost callers, so only the laptop can approve or remove devices; passwords are PBKDF2-hashed and device tokens SHA-256-hashed at rest; the updater only downloads installers from this repo's own GitHub releases; file uploads are capped at 1 GiB.

## R Drop Share (AirDrop / HarmonyOS-style) + R Ecosystem
Nearby file sharing between paired R devices: pick a file, nearby
devices appear, receiver accepts, then it transfers with progress —
photos to `Pictures\R Control`, files to `Downloads\R Control`, text
saved as `.txt`, nothing auto-opens. Tell R `share` / `airdrop on` /
`airdrop off`, drag a file onto the drop, right-click in Explorer →
**Send with R 💧**, or share from any app on Android/iPhone
(share-sheet target / Share Extension). Paired devices only, accept
prompt always, size/disk/rate limits. Full design + security:
`docs/r-drop-share.md`.
Widgets on every platform (Windows drop, Android App Widget, iPhone
WidgetKit, Linux/Kali floating widget, Wear OS tile, TV leanback)
and the honest per-platform feature matrix: `docs/r-ecosystem.md`.
**R DeX:** tell R `dex` for a Samsung DeX-style desktop workspace on
the big screen — windowed R panels (share, devices, media, photos,
notifications), taskbar, drag-to-share. It is the R workspace +
continuity layer, not full Android-app DeX parity (that needs Samsung
firmware/Android desktop APIs; iPhone cannot do it). See
`docs/r-ecosystem.md`.

**R Multi Control:** tell R `multi control` — Samsung Multi
Control-style edge-crossing: arrange the phone beside the laptop
screen in R DeX, push the cursor past that edge to control the
Android phone (double-gated, Accessibility consent on phone, Esc /
`multi control off` disconnects), clipboard + drag-drop continuity.
iPhone gets R-workspace focus + continuity only (iOS limits). Our
own implementation — no Samsung app/account, works on Windows 10.
See `docs/r-ecosystem.md`.
