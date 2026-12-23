"""
R Control v3.0 - Native Windows Desktop App Launcher
Uses pywebview (Windows 11 built-in Edge WebView2) to render:
- Animated Gold R Splash Screen (IMG_3739.jpg)
- Full Liquid Glass GUI (with SVG-filter digital clock + Liquid Glass range sliders)
- Windows System Tray icon (IMG_3739.jpg gold R) in the notification area overflow
- Floating Start-Menu Companion Flyout panel
- Automatic Startup App registration on Windows sign-in
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

# Guard stdout/stderr in PyInstaller --windowed mode
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# Handle --uninstall immediately before starting server or touching AppData
if "--uninstall" in sys.argv:
    from windows_integration import run_windows_uninstall
    run_windows_uninstall(quiet="--quiet" in sys.argv)
    sys.exit(0)

import uvicorn
from PIL import Image

from config import LOG_FILE, setup_logger
from server import CONFIG, ICON_PATH, STATIC_DIR, app, get_live_mobile_dir, share_dir
from updater import check_for_update, download_and_apply_update, get_current_version
from windows_integration import (
    apply_window_taskbar_icon,
    get_persistent_icon_path,
    open_folder,
    refresh_existing_shortcuts,
    register_windows_uninstaller,
    run_windows_uninstall,
    set_autostart,
    set_windows_app_id,
)

logger = setup_logger()


class BackgroundUvicornServer(uvicorn.Server):
    def install_signal_handlers(self) -> None:
        pass


class ServerRunner:
    def __init__(self) -> None:
        self.server: Optional[BackgroundUvicornServer] = None
        self.thread: Optional[threading.Thread] = None

    def start(self, port: int) -> None:
        uv_cfg = uvicorn.Config(
            app,
            host="0.0.0.0",
            port=port,
            log_config=None,
            log_level="warning",
            access_log=False,
        )
        self.server = BackgroundUvicornServer(uv_cfg)
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        try:
            if self.server:
                asyncio.run(self.server.serve())
        except Exception as exc:
            logger.exception("Server error: %s", exc)

    def stop(self) -> None:
        if self.server:
            self.server.should_exit = True


def load_tray_image() -> Image.Image:
    logo_jpg = STATIC_DIR / "desktop" / "logo.jpg"
    if logo_jpg.exists():
        return Image.open(logo_jpg).resize((64, 64), Image.Resampling.LANCZOS)
    if ICON_PATH.exists():
        return Image.open(ICON_PATH).resize((64, 64), Image.Resampling.LANCZOS)
    return Image.new("RGB", (64, 64), (18, 22, 32))



def background_auto_update_check(runner: ServerRunner, force_log: bool = False) -> None:
    try:
        info = check_for_update()
        if info.get("update_available") and info.get("download_url"):
            logger.info(
                "New R Control version %s available (current %s). Auto-updating...",
                info.get("latest_version"),
                info.get("current_version"),
            )
            res = download_and_apply_update(
                str(info["download_url"]),
                on_before_exit=lambda: runner.stop(),
            )
            if not res.get("ok"):
                logger.warning("Auto-update skipped: %s", res.get("error"))
        elif force_log:
            logger.info("R Control is up to date (v%s).", info.get("current_version"))
    except Exception as exc:
        logger.warning("Auto-update check failed: %s", exc)


def main() -> None:
    if "--uninstall" in sys.argv:
        run_windows_uninstall(quiet="--quiet" in sys.argv)
        return

    # Ensure Taskbar AppUserModelID, persistent Gold R icon, shortcuts, and Control Panel Uninstall entry
    set_windows_app_id()
    persisted_icon = get_persistent_icon_path(ICON_PATH)
    register_windows_uninstaller(get_current_version(), persisted_icon)
    refresh_existing_shortcuts(persisted_icon)

    # Ensure startup matches saved preference
    if CONFIG.get("settings", {}).get("general", {}).get("start_on_signin", True):
        set_autostart(True)

    port = int(CONFIG["port"])
    runner = ServerRunner()
    runner.start(port)
    time.sleep(0.4)

    # Seed editable live iPhone UI folder immediately & check GitHub Releases for .exe updates
    try:
        get_live_mobile_dir()
    except Exception:
        pass
    if getattr(sys, "frozen", False):
        def _delayed_update() -> None:
            time.sleep(5.0)
            background_auto_update_check(runner)
        threading.Thread(target=_delayed_update, daemon=True).start()

    desktop_url = f"http://127.0.0.1:{port}/desktop"
    flyout_url = f"http://127.0.0.1:{port}/flyout"

    try:
        import webview

        main_window = webview.create_window(
            title="R Control",
            url=desktop_url,
            width=1180,
            height=780,
            min_size=(940, 640),
            background_color="#07090f",
            text_select=True,
        )

        flyout_window_ref: dict[str, object] = {"win": None}

        def toggle_flyout() -> None:
            existing = flyout_window_ref.get("win")
            if existing is not None:
                try:
                    existing.show()  # type: ignore[attr-defined]
                    return
                except Exception:
                    flyout_window_ref["win"] = None
            flyout_window_ref["win"] = webview.create_window(
                title="R Control — Quick Companion",
                url=flyout_url,
                width=340,
                height=580,
                x=60,
                y=120,
                on_top=True,
                background_color="#0b0f17",
            )

        def start_tray() -> None:
            try:
                import pystray

                def on_open(icon: object, item: object) -> None:
                    try:
                        main_window.show()
                    except Exception:
                        pass

                def on_flyout(icon: object, item: object) -> None:
                    toggle_flyout()

                def on_share(icon: object, item: object) -> None:
                    open_folder(share_dir())

                def on_live_ui(icon: object, item: object) -> None:
                    open_folder(get_live_mobile_dir())

                def on_check_update(icon: object, item: object) -> None:
                    threading.Thread(
                        target=background_auto_update_check,
                        args=(runner, True),
                        daemon=True,
                    ).start()

                def on_logs(icon: object, item: object) -> None:
                    open_folder(LOG_FILE.parent)

                def on_quit(icon: pystray.Icon, item: object) -> None:
                    runner.stop()
                    icon.stop()
                    try:
                        main_window.destroy()
                    except Exception:
                        pass
                    os._exit(0)

                menu = pystray.Menu(
                    pystray.MenuItem("Open R Control", on_open, default=True),
                    pystray.MenuItem("Show Start Companion Panel", on_flyout),
                    pystray.MenuItem("Open Live iPhone UI Folder", on_live_ui),
                    pystray.MenuItem("Open Shared Folder", on_share),
                    pystray.MenuItem(f"Check for Updates (v{get_current_version()})", on_check_update),
                    pystray.MenuItem("Open Logs", on_logs),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("Quit R Control", on_quit),
                )
                tray = pystray.Icon(
                    "RControl",
                    load_tray_image(),
                    f"R Control v{get_current_version()} (Port {port})",
                    menu,
                )
                tray.run()
            except Exception as exc:
                logger.warning("Tray error: %s", exc)

        def on_closing() -> bool:
            # Minimize to system tray instead of exiting
            main_window.hide()
            return False

        main_window.events.closing += on_closing
        def _apply_icons_when_ready() -> None:
            for _ in range(25):
                if apply_window_taskbar_icon("R Control", persisted_icon):
                    break
                time.sleep(0.25)

        threading.Thread(target=start_tray, daemon=True).start()
        threading.Thread(target=_apply_icons_when_ready, daemon=True).start()
        webview.start(gui="edgechromium")
    except Exception as exc:
        logger.exception("WebView2 failed (%s), opening in default browser", exc)
        import webbrowser

        webbrowser.open(desktop_url)
        while True:
            time.sleep(1)


if __name__ == "__main__":
    main()
