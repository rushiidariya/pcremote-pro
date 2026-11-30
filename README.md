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
