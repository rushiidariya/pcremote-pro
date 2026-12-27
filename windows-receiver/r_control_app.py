"""
R Control - Native Windows Desktop App Launcher
Uses pywebview (Windows 11 built-in Edge WebView2) to render:
- R water drop (approved 2026-12-25): the software opens ONLY as a small
  floating round water drop; click it for the search bar, type
  "full screen" for the full view, "close the water drop" hides it and
  Ctrl+Space (global) brings it back. No extra buttons — everything
  through the bar.
- Legacy full Liquid Glass GUI at /desktop-legacy (PC Remote, pairing /
  QR / PIN, SSH card, settings, photos, AirPlay) — opened from the bar
  ("legacy" / "pairing" / "settings") or the tray menu, so no existing
  feature is lost.
- Windows System Tray icon, companion flyout, startup registration.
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
from server import (CONFIG, ICON_PATH, STATIC_DIR, app, get_live_mobile_dir,
                    share_dir, stage_local_paths)
from updater import check_for_update, download_and_apply_update, get_current_version
from windows_integration import (
    apply_window_taskbar_icon,
    get_persistent_icon_path,
    open_folder,
    refresh_existing_shortcuts,
    register_drop_share_context_menu,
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


# ---------- R water-drop floating window ----------
# Sizes (CSS px == window px at 100% scaling). The drop page itself is the
# approved HTML; this only sizes/positions its frameless window per state
# and never touches the server, pairing, SSH or updater behaviour.
DROP_SIZES = {
    "float": (260, 190),   # round floating drop only
    "bar": (780, 300),     # search bar (+ reply bubble room)
    "full": (1180, 780),   # only after the user says "full screen"
}


def _screen_size() -> tuple[int, int]:
    try:
        import ctypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
    except Exception:
        return 1920, 1080


class DropWindowApi:
    """JS bridge for r-drop.html (window.pywebview.api)."""

    def __init__(self, legacy_url: str) -> None:
        self._window = None
        self._legacy_url = legacy_url
        self._legacy_window = None
        self._mode = "float"
        sw, sh = _screen_size()
        w, h = DROP_SIZES["float"]
        self._x, self._y, self._w, self._h = (sw - w) // 2, sh - h - 70, w, h

    def bind(self, window) -> None:
        self._window = window

    # -- called from JS --
    def set_mode(self, mode: str) -> None:
        mode = str(mode or "float")
        win = self._window
        if win is None:
            return
        try:
            if mode == "hidden":
                self._mode = "hidden"
                win.hide()
                return
            w, h = DROP_SIZES.get(mode, DROP_SIZES["float"])
            sw, sh = _screen_size()
            w, h = min(w, sw - 20), min(h, sh - 20)
            # Anchor by bottom-centre so the drop stays where the user put it.
            cx, bottom = self._x + self._w // 2, self._y + self._h
            if mode == "full":
                x, y = (sw - w) // 2, max(10, (sh - h) // 2)
            else:
                x, y = cx - w // 2, bottom - h
            x = max(0, min(x, sw - w))
            y = max(0, min(y, sh - h))
            self._x, self._y, self._w, self._h = x, y, w, h
            self._mode = mode
            win.resize(w, h)
            win.move(x, y)
            win.show()
        except Exception:
            logger.exception("Drop window set_mode(%s) failed", mode)

    def move_by(self, delta) -> None:
        win = self._window
        if win is None:
            return
        try:
            dx, dy = int(delta[0]), int(delta[1])
            sw, sh = _screen_size()
            self._x = max(0, min(self._x + dx, sw - 60))
            self._y = max(0, min(self._y + dy, sh - 60))
            win.move(self._x, self._y)
        except Exception:
            pass

    def open_legacy(self) -> None:
        try:
            import webview

            if self._legacy_window is not None:
                try:
                    self._legacy_window.show()
                    return
                except Exception:
                    self._legacy_window = None
            self._legacy_window = webview.create_window(
                title="R Control",
                url=self._legacy_url,
                width=1180,
                height=780,
                min_size=(940, 640),
                background_color="#07090f",
                text_select=True,
            )
        except Exception:
            logger.exception("Opening legacy window failed")

    # -- called from tray / global hotkey --
    def show_drop(self) -> None:
        win = self._window
        if win is None:
            return
        try:
            win.show()
            win.evaluate_js("window.__rShowDrop && window.__rShowDrop()")
        except Exception:
            pass


def _start_global_hotkey(api: DropWindowApi) -> None:
    """Ctrl+Space brings the water drop back even when it is hidden.

    Best-effort: if registration fails (another app owns the hotkey), the
    tray menu "Show Water Drop" still works.
    """
    if sys.platform != "win32":
        return

    def _loop() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            MOD_CONTROL, VK_SPACE, WM_HOTKEY = 0x0002, 0x20, 0x0312
            if not user32.RegisterHotKey(None, 1, MOD_CONTROL, VK_SPACE):
                logger.warning("Ctrl+Space hotkey already in use; tray menu still works")
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    api.show_drop()
        except Exception:
            logger.exception("Global hotkey thread failed")

    threading.Thread(target=_loop, daemon=True).start()


def _share_paths_from_argv() -> list:
    """Explorer "Send with R" passes: --share "<path>" (once per item)."""
    paths = []
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg == "--share" and i + 1 < len(argv):
            paths.append(argv[i + 1])
    return paths


def _forward_share_to_running_instance(paths: list, port: int) -> bool:
    """If R Control is already running, hand it the files and exit —
    no second instance, no second drop window."""
    import json as _json
    import urllib.request

    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/desktop/drop-share/outgoing-from-paths",
            data=_json.dumps({"paths": paths}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception:
        return False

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
    share_paths = _share_paths_from_argv()
    if share_paths and _forward_share_to_running_instance(share_paths, port):
        return  # running instance staged it; phone gets the accept prompt

    # Explorer right-click "Send with R" (per-user, no admin).
    register_drop_share_context_menu(persisted_icon)

    runner = ServerRunner()
    runner.start(port)
    time.sleep(0.4)
    if share_paths:
        try:
            stage_local_paths(share_paths)
        except Exception:
            logger.exception("Staging --share files failed")

    # Seed editable live iPhone UI folder immediately & check GitHub Releases for .exe updates
    try:
        get_live_mobile_dir()
    except Exception:
        pass
    # Update notification & 1-click installer are shown directly inside the R Control desktop UI

    desktop_url = f"http://127.0.0.1:{port}/desktop"
    legacy_url = f"http://127.0.0.1:{port}/desktop-legacy"
    flyout_url = f"http://127.0.0.1:{port}/flyout"

    try:
        import webview

        # Opens ONLY as the floating round water drop (no full window).
        # Click -> search bar; "full screen" -> full view; the legacy full
        # GUI opens from the bar/tray. If the frameless window cannot be
        # created for any reason, fall back to a normal window so the app
        # (and its SSH/pairing server) always stays usable.
        drop_api = DropWindowApi(legacy_url)
        try:
            main_window = webview.create_window(
                title="R",
                url=desktop_url,
                width=drop_api._w,
                height=drop_api._h,
                x=drop_api._x,
                y=drop_api._y,
                frameless=True,
                on_top=True,
                resizable=False,
                background_color="#f3ead9",
                text_select=False,
                js_api=drop_api,
            )
        except Exception:
            logger.exception("Frameless drop window failed; using normal window")
            main_window = webview.create_window(
                title="R Control",
                url=desktop_url,
                width=1180,
                height=780,
                min_size=(940, 640),
                background_color="#f3ead9",
                text_select=True,
                js_api=drop_api,
            )
        drop_api.bind(main_window)
        _start_global_hotkey(drop_api)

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
                    drop_api.show_drop()

                def on_legacy(icon: object, item: object) -> None:
                    drop_api.open_legacy()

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
                    pystray.MenuItem("Show Water Drop (Ctrl+Space)", on_open, default=True),
                    pystray.MenuItem("Open Full UI (Legacy)", on_legacy),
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
                if apply_window_taskbar_icon("R", persisted_icon):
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
