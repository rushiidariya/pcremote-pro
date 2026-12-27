"""
R Control - FastAPI + WebSocket Backend Server
Serves:
- R water-drop UI at /desktop (floating drop -> search bar -> full view)
- Legacy full desktop GUI at /desktop-legacy (all existing features)
- Start Menu Companion Flyout at /flyout
- iPhone PWA at /
- Full REST + WebSocket API for PC Remote, Settings, Devices, Photos, Notifications, Calls/Messages/Apps, and AirPlay bridge
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import shutil
import socket
import sys
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List

from fastapi import (
    Body,
    Request,
    FastAPI,
    File,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.staticfiles import StaticFiles

from config import APP_DATA_DIR, load_config, regenerate_pin, save_config, setup_logger
from email_auth import AuthError, EmailAuth
from phone_control import PhoneControl, build_router as build_phone_router
from ssh_server import SSHServerManager
from discovery import DiscoveryBroadcaster, DiscoveryListener
from r_drop_share import DropShareError, DropShareManager, sanitize_filename
from input_controller import InputController
from r_input_control import RInputControl, RInputError, parse_r_command
from screen_stream import ScreenStreamer
from system_control import SystemController
from updater import check_for_update, download_and_apply_update, get_current_version
from windows_integration import (
    create_desktop_shortcut,
    create_start_menu_shortcut,
    auto_detect_airplay_exe,
    check_bonjour_status,
    install_bonjour_silent,
    launch_airplay_server,
    open_folder,
    open_windows_settings,
    set_autostart,
)

logger = setup_logger()
CONFIG = load_config()
# Email-login pairing: account, pending approvals, device tokens.
# Approval/device management is exposed only under /api/desktop/*, which
# the middleware below restricts to localhost (the laptop itself).
email_auth = EmailAuth(CONFIG, save_config, APP_DATA_DIR / "audit.log", logger)
# Phone control (laptop -> approved Android) + Wear OS companion.
# All capabilities default OFF; commands only from localhost desktop API;
# phone/watch must present an approved device token (legacy PIN refused).
phone_control = PhoneControl(
    APP_DATA_DIR / "phone_control.json",
    audit=lambda msg: email_auth.audit("phone_control", detail=msg),
)


def resource_path(relative: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / relative


STATIC_DIR = resource_path("static")
ICON_PATH = resource_path("r_control.ico")

app = FastAPI(title="R Control", version=get_current_version())
# CORS only for the local desktop UI origins. The iPhone PWA/app talk to
# this server same-origin / natively and do not need cross-origin access;
# a wildcard here would let any website in the user's browser call the API.
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class LocalhostDesktopApiMiddleware(BaseHTTPMiddleware):
    """Desktop API is local-only.

    /api/desktop/* exposes the pairing PIN, SSH controls, settings, photo
    files and the updater, and the server listens on the LAN for the
    iPhone. Those endpoints must therefore refuse every non-localhost
    caller (the desktop/drop UI always runs via 127.0.0.1). Mobile
    endpoints (/api/*, /ws/*) keep their PIN auth and are unaffected.
    """

    async def dispatch(self, request, call_next):
        if request.url.path.startswith("/api/desktop/"):
            host = request.client.host if request.client else ""
            if host not in ("127.0.0.1", "::1", "localhost"):
                return JSONResponse(
                    {"detail": "Desktop API is local-only"}, status_code=403
                )
        return await call_next(request)


app.add_middleware(LocalhostDesktopApiMiddleware)
app.include_router(build_phone_router(phone_control, email_auth, logger))

ssh_manager = SSHServerManager(CONFIG, APP_DATA_DIR, save_config, logger)
ssh_manager.maybe_autostart()  # only if user previously enabled SSH

inputs = InputController()
# R input control (cursor/keyboard/touch for R): default OFF, localhost
# desktop API + token header, Esc/physical input pauses instantly.
r_input = RInputControl(
    inputs, audit=lambda msg: email_auth.audit("r_input", detail=msg))


def _r_input_token() -> str:
    token_file = APP_DATA_DIR / "r_input_token.txt"
    try:
        tok = token_file.read_text().strip()
        if len(tok) >= 32:
            return tok
    except Exception:
        pass
    import secrets as _secrets
    tok = _secrets.token_hex(32)
    try:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        token_file.write_text(tok)
    except Exception:
        pass
    return tok
screen = ScreenStreamer()
sysctrl = SystemController()

def _drop_share_cfg() -> Dict[str, Any]:
    cfg = CONFIG.get("drop_share") or {}
    return cfg if isinstance(cfg, dict) else {}


def drop_share_enabled() -> bool:
    return bool(_drop_share_cfg().get("enabled", True))


drop_share = DropShareManager(
    photos_dir=Path(_drop_share_cfg().get(
        "photos_dir", str(Path.home() / "Pictures" / "R Control"))),
    downloads_dir=Path(_drop_share_cfg().get(
        "downloads_dir", str(Path.home() / "Downloads" / "R Control"))),
    staging_dir=APP_DATA_DIR / "drop-share-outgoing",
    enabled=drop_share_enabled,
    audit=lambda msg: email_auth.audit("drop_share", detail=msg),
)

discovery = DiscoveryBroadcaster(
    lambda: {
        "service": "r-control",
        "device_id": CONFIG.get("device_id", ""),
        "hostname": socket.gethostname(),
        "platform": "Windows",
        "ip": get_local_ip(),
        "port": int(CONFIG["port"]),
        "version": get_current_version(),
        "drop_share": {"enabled": drop_share_enabled(),
                       "accept_required": True},
    }
)
discovery.start()
discovery_listener = DiscoveryListener(lambda: str(CONFIG.get("device_id", "")))
discovery_listener.start()

# In-memory live notifications & activity feed
NOTIFICATIONS: List[Dict[str, Any]] = [
    {
        "id": "welcome-1",
        "app": "R Control",
        "title": "R Control v3.0 Ready",
        "body": "Connect your iPhone via QR code or AirPlay to sync photos, controls, and screen.",
        "time": "Just now",
        "unread": True,
    }
]
MESSAGES_LOG: List[Dict[str, Any]] = []
CALLS_LOG: List[Dict[str, Any]] = []
CONNECTED_CLIENTS: int = 0


def get_local_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


def current_pin() -> str:
    return str(CONFIG["pin"])


def share_dir() -> Path:
    p = Path(CONFIG["share_dir"])
    p.mkdir(parents=True, exist_ok=True)
    return p


def credential_ok(credential: str) -> bool:
    """Legacy PIN (already-paired iPhone keeps working) OR an approved
    email-login device token. Tokens are accepted in the same ``pin``
    parameter so every existing client/endpoint works unchanged."""
    credential = str(credential or "")
    if hmac.compare_digest(credential, current_pin()):
        return True
    return email_auth.verify_device_token(credential) is not None


def verify_pin(pin: str) -> None:
    if not credential_ok(pin):
        raise HTTPException(status_code=401, detail="Invalid PIN or device token")


# ---------- UI ROUTES ----------

@app.get("/", response_class=HTMLResponse)
async def serve_pwa() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/login", response_class=HTMLResponse)
async def serve_login_page() -> FileResponse:
    """Email-login pairing page for any browser/device on the network."""
    return FileResponse(STATIC_DIR / "login.html")


@app.get("/desktop", response_class=HTMLResponse)
async def serve_desktop_gui() -> FileResponse:
    """R water drop is the desktop UI now (approved 2026-12-25)."""
    drop = STATIC_DIR / "desktop" / "r-drop.html"
    if drop.exists():
        return FileResponse(drop)
    return FileResponse(STATIC_DIR / "desktop" / "desktop.html")


@app.get("/r", response_class=HTMLResponse)
async def serve_r_drop() -> FileResponse:
    return await serve_desktop_gui()


@app.get("/desktop/phone", response_class=HTMLResponse)
async def serve_phone_viewer(request: Request) -> FileResponse:
    """Laptop-only phone-control viewer (screen, tap/swipe, toggles, kill).
    Localhost check here because this page can drive the phone."""
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="Phone control is laptop-only")
    return FileResponse(STATIC_DIR / "desktop" / "phone.html")


@app.get("/dex", response_class=HTMLResponse)
async def serve_r_dex(request: Request) -> FileResponse:
    """R DeX desktop workspace (big screen). Localhost-only: it uses
    the desktop API, so it must never answer LAN callers."""
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="R DeX is laptop-only")
    return FileResponse(STATIC_DIR / "desktop" / "dex.html")


@app.get("/desktop-legacy", response_class=HTMLResponse)
async def serve_desktop_legacy_gui() -> FileResponse:
    """Previous full desktop GUI: PC Remote, pairing/QR/PIN, SSH card,
    settings, photos, AirPlay — every existing feature stays reachable."""
    return FileResponse(STATIC_DIR / "desktop" / "desktop.html")


@app.get("/flyout", response_class=HTMLResponse)
async def serve_flyout() -> FileResponse:
    return FileResponse(STATIC_DIR / "desktop" / "flyout.html")


def get_live_mobile_dir() -> Path:
    """Resolve editable live mobile UI folder so edits update iPhone without rebuilding .ipa or .exe."""
    bundled = STATIC_DIR / "mobile-live"
    exe_sibling = Path(sys.executable).resolve().parent / "mobile-live" if getattr(sys, "frozen", False) else None
    if exe_sibling and exe_sibling.exists() and (exe_sibling / "index.html").exists():
        return exe_sibling

    appdata = os.environ.get("APPDATA")
    if appdata:
        user_dir = Path(appdata) / "RControl" / "mobile-live"
    else:
        user_dir = Path.home() / ".rcontrol" / "mobile-live"

    try:
        if not (user_dir / "index.html").exists() and bundled.exists():
            user_dir.mkdir(parents=True, exist_ok=True)
            for item in bundled.iterdir():
                dst = user_dir / item.name
                if item.is_file() and not dst.exists():
                    shutil.copy2(item, dst)
        if (user_dir / "index.html").exists():
            return user_dir
    except Exception:
        pass
    return bundled


def compute_mobile_live_version() -> str:
    live_dir = get_live_mobile_dir()
    h = hashlib.sha1()
    if live_dir.exists():
        for p in sorted(live_dir.rglob("*")):
            if p.is_file():
                try:
                    st = p.stat()
                    h.update(f"{p.relative_to(live_dir)}:{st.st_mtime_ns}:{st.st_size};".encode("utf-8"))
                except OSError:
                    pass
    return h.hexdigest()[:12]


def _android_update_apk() -> Path | None:
    """Newest R-Control-Android-vX.Y.Z.apk staged for paired devices."""
    import re
    roots = [APP_DATA_DIR / "android-update",
             Path.home() / "Downloads" / "r-tv-serve",
             Path(__file__).resolve().parent / "android-update"]
    best = None
    for root in roots:
        if not root.exists():
            continue
        for f in root.glob("R-Control-Android-v*.apk"):
            m = re.match(r"R-Control-Android-v(\d+)\.(\d+)\.(\d+)\.apk$", f.name)
            if m:
                ver = tuple(int(x) for x in m.groups())
                if best is None or ver > best[0]:
                    best = (ver, f)
    return best[1] if best else None


@app.get("/api/android-update")
async def android_update_manifest() -> JSONResponse:
    apk = _android_update_apk()
    if apk is None:
        return JSONResponse({"available": False}, status_code=404)
    import re
    version = re.search(r"-v([0-9.]+)\.apk$", apk.name).group(1)
    digest = hashlib.sha256(apk.read_bytes()).hexdigest()
    return JSONResponse({"available": True, "version": version, "name": apk.name,
                         "size": apk.stat().st_size, "digest": f"sha256:{digest}"},
                        headers={"Cache-Control": "no-store"})


@app.get("/api/android-update/apk")
async def android_update_apk_file() -> FileResponse:
    apk = _android_update_apk()
    if apk is None:
        raise HTTPException(status_code=404, detail="No Android update staged")
    return FileResponse(apk, media_type="application/vnd.android.package-archive",
                        filename=apk.name)


@app.get("/api/mobile-version")
async def mobile_live_version() -> JSONResponse:
    return JSONResponse(
        {
            "version": compute_mobile_live_version(),
            "folder": str(get_live_mobile_dir()),
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.post("/api/desktop/open-live-ui-folder")
async def open_live_ui_folder() -> Dict[str, Any]:
    folder = get_live_mobile_dir()
    folder.mkdir(parents=True, exist_ok=True)
    open_folder(folder)
    return {"ok": True, "folder": str(folder)}

@app.get("/api/desktop/update/check")
async def api_check_update() -> Dict[str, Any]:
    return await asyncio.to_thread(check_for_update)


@app.post("/api/desktop/update/apply")
async def api_apply_update(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    # Never accept a client-supplied download URL: the installer that runs
    # silently must always be the latest release of our own repo, resolved
    # server-side (updater.py additionally allowlists the URL host/path).
    info = await asyncio.to_thread(check_for_update)
    if not info.get("update_available"):
        return {"ok": False, "error": "Already on the latest version.", **info}
    url = str(info.get("download_url") or "")
    return await asyncio.to_thread(download_and_apply_update, url)


@app.get("/mobile-live", response_class=HTMLResponse)
async def serve_mobile_live_index() -> FileResponse:
    live_dir = get_live_mobile_dir()
    return FileResponse(
        live_dir / "index.html",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/mobile-live/{file_path:path}")
async def serve_mobile_live_asset(file_path: str) -> FileResponse:
    live_dir = get_live_mobile_dir().resolve()
    target = (live_dir / file_path).resolve()
    if not str(target).startswith(str(live_dir)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Live UI asset not found")
    return FileResponse(
        target,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


# ---------- LOCAL DESKTOP API ----------

@app.get("/api/desktop/bootstrap")
async def desktop_bootstrap() -> Dict[str, Any]:
    ip = get_local_ip()
    port = CONFIG["port"]
    return {
        "app_name": CONFIG["app_name"],
        "version": get_current_version(),
        "url": f"http://{ip}:{port}",
        "pin": current_pin(),
        "hostname": socket.gethostname(),
        "monitor_count": screen.monitor_count(),
        "gamepad_available": inputs.gamepad_available,
        "r_input_token": _r_input_token(),
        "r_input": r_input.status(),
        "connected_clients": CONNECTED_CLIENTS,
        "first_run_completed": CONFIG.get("first_run_completed", False),
        "airplay_exe_path": CONFIG.get("airplay_exe_path", ""),
        "share_dir": str(share_dir()),
        "photos_dir": CONFIG.get("photos_dir", str(Path.home() / "Pictures")),
        "active_device_id": CONFIG.get("active_device_id", ""),
        "devices": email_auth.list_devices(),  # token hashes never leave the server
        "account": email_auth.account_status(),
        "pending_logins": email_auth.pending_list(),
        "state": CONFIG.get("state", {}),
        "settings": CONFIG.get("settings", {}),
        "notifications": NOTIFICATIONS,
        "messages": MESSAGES_LOG,
        "calls": CALLS_LOG,
    }


@app.post("/api/desktop/first-run")
async def finish_first_run(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    results = []
    if payload.get("create_desktop_shortcut"):
        ok, msg = create_desktop_shortcut(ICON_PATH)
        results.append(msg)
    if payload.get("show_in_start"):
        ok, msg = create_start_menu_shortcut(ICON_PATH)
        results.append(msg)
        CONFIG["settings"]["start_menu"]["enabled"] = True
    if payload.get("enable_startup", True):
        ok, msg = set_autostart(True)
        results.append(msg)
        CONFIG["settings"]["general"]["start_on_signin"] = True
    CONFIG["first_run_completed"] = True
    save_config(CONFIG)
    return {"ok": True, "results": results}


@app.post("/api/desktop/settings")
async def update_settings(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    if "settings" in payload and isinstance(payload["settings"], dict):
        CONFIG["settings"] = payload["settings"]
        start_on = CONFIG["settings"].get("general", {}).get("start_on_signin", True)
        set_autostart(bool(start_on))
    if "state" in payload and isinstance(payload["state"], dict):
        CONFIG["state"].update(payload["state"])
    if "airplay_exe_path" in payload:
        CONFIG["airplay_exe_path"] = str(payload["airplay_exe_path"])
    if "photos_dir" in payload:
        CONFIG["photos_dir"] = str(payload["photos_dir"])
    save_config(CONFIG)
    return {"ok": True, "settings": CONFIG["settings"], "state": CONFIG["state"]}


@app.post("/api/desktop/pin/regenerate")
async def api_regen_pin() -> Dict[str, Any]:
    new_pin = regenerate_pin(CONFIG)
    return {"ok": True, "pin": new_pin}


# ---------- SSH SERVER (desktop UI only, localhost-only) ----------
# Unlike other desktop endpoints, SSH controls expose a shell password, so
# they refuse any non-localhost caller even on the LAN.

def _require_localhost(request: Request) -> None:
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(status_code=403, detail="SSH settings are local-only")


@app.get("/api/desktop/ssh/status")
async def api_ssh_status(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    return ssh_manager.status(get_local_ip())


@app.post("/api/desktop/ssh/enable")
async def api_ssh_enable(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    result = await asyncio.to_thread(ssh_manager.start)
    return {**result, **ssh_manager.status(get_local_ip())}


@app.post("/api/desktop/ssh/disable")
async def api_ssh_disable(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    result = ssh_manager.stop()
    return {**result, **ssh_manager.status(get_local_ip())}


@app.post("/api/desktop/ssh/regenerate-password")
async def api_ssh_regen_password(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    ssh_manager.regenerate_password()
    return {"ok": True, **ssh_manager.status(get_local_ip())}


@app.post("/api/desktop/devices/add")
async def add_device(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    name = str(payload.get("name", "")).strip() or "New Mobile Device"
    plat = str(payload.get("platform", "iOS")).strip()
    dev_id = f"dev-{int(time.time() * 1000)}"
    dev = {"id": dev_id, "name": name, "platform": plat, "battery": 100, "connected": False}
    CONFIG.setdefault("devices", []).append(dev)
    CONFIG["active_device_id"] = dev_id
    save_config(CONFIG)
    return {"ok": True, "devices": CONFIG["devices"], "active_device_id": dev_id}


@app.post("/api/desktop/devices/select")
async def select_device(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    dev_id = str(payload.get("id", ""))
    CONFIG["active_device_id"] = dev_id
    save_config(CONFIG)
    return {"ok": True, "active_device_id": dev_id}


@app.post("/api/desktop/devices/remove")
async def remove_device(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    # Removing a device also revokes its email-login token immediately.
    try:
        result = email_auth.remove_device(str(payload.get("id", "")))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)
    return {**result, "active_device_id": CONFIG.get("active_device_id", "")}


# ---------- EMAIL LOGIN: laptop-only management ----------
# All of these live under /api/desktop/*, so the middleware refuses every
# non-localhost caller: approvals and device management can only happen
# from this laptop (the R bar), never from a phone or another PC.

@app.get("/api/desktop/account")
async def api_account_status() -> Dict[str, Any]:
    return email_auth.account_status()


@app.post("/api/desktop/account/setup")
async def api_account_setup(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return email_auth.setup_account(str(payload.get("email", "")),
                                        str(payload.get("password", "")))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.post("/api/desktop/account/smtp")
async def api_account_smtp(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    # Non-secret settings only; SMTP password comes from the
    # RCONTROL_SMTP_PASSWORD environment variable, never config/chat.
    return email_auth.configure_smtp(
        str(payload.get("host", "")), int(payload.get("port", 587) or 587),
        str(payload.get("username", "")), str(payload.get("from", "")),
        bool(payload.get("use_tls", True)),
    )


@app.get("/api/desktop/login/pending")
async def api_login_pending() -> Dict[str, Any]:
    return {"pending": email_auth.pending_list(),
            "local_codes": email_auth.local_codes()}


@app.post("/api/desktop/login/approve")
async def api_login_approve(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return email_auth.approve(str(payload.get("id", "")))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.post("/api/desktop/login/reject")
async def api_login_reject(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return email_auth.reject(str(payload.get("id", "")))
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.get("/api/desktop/devices")
async def api_list_devices() -> Dict[str, Any]:
    return {"devices": email_auth.list_devices(),
            "pending": email_auth.pending_list()}


@app.post("/api/desktop/notifications/clear")
async def clear_notifications() -> Dict[str, Any]:
    NOTIFICATIONS.clear()
    return {"ok": True}


@app.post("/api/desktop/notifications/mute-24h")
async def mute_notifications_24h() -> Dict[str, Any]:
    CONFIG["state"]["notifications_muted_until"] = int(time.time()) + 86400
    save_config(CONFIG)
    return {"ok": True, "muted_until": CONFIG["state"]["notifications_muted_until"]}


@app.post("/api/desktop/windows-settings/{section}")
async def api_open_win_settings(section: str) -> Dict[str, Any]:
    ok, msg = open_windows_settings(section)
    return {"ok": ok, "message": msg}


@app.post("/api/desktop/open-folder")
async def api_open_share_folder() -> Dict[str, Any]:
    open_folder(share_dir())
    return {"ok": True}


@app.get("/api/desktop/airplay/status")
async def api_airplay_status() -> Dict[str, Any]:
    found = auto_detect_airplay_exe(CONFIG.get("airplay_exe_path", ""))
    bonjour = check_bonjour_status()
    return {
        "airplay_ready": found is not None,
        "bonjour_installed": bool(bonjour.get("installed")),
        "bonjour_running": bool(bonjour.get("running")),
        "bonjour_status": bonjour.get("status", ""),
    }


@app.post("/api/desktop/airplay/bonjour")
async def api_install_bonjour() -> Dict[str, Any]:
    ok, msg = await asyncio.to_thread(install_bonjour_silent)
    return {"ok": ok, "message": msg}


@app.post("/api/desktop/airplay/launch")
async def api_launch_airplay(payload: Dict[str, Any] = Body(default={})) -> Dict[str, Any]:
    path = str(payload.get("exe_path") or CONFIG.get("airplay_exe_path") or "").strip()
    if path:
        CONFIG["airplay_exe_path"] = path
        save_config(CONFIG)
    ok, msg = launch_airplay_server(path)
    return {"ok": ok, "message": msg}


@app.get("/api/desktop/photos")
async def list_photos() -> Dict[str, Any]:
    exts = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
    roots = [share_dir(), Path(CONFIG.get("photos_dir", str(Path.home() / "Pictures")))]
    found: List[Dict[str, Any]] = []
    seen = set()
    for folder in roots:
        if not folder.exists():
            continue
        for entry in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if entry.is_file() and entry.suffix.lower() in exts and str(entry) not in seen:
                seen.add(str(entry))
                found.append(
                    {
                        "name": entry.name,
                        "path": str(entry),
                        "size": entry.stat().st_size,
                        "source": folder.name,
                    }
                )
            if len(found) >= 60:
                break
    return {"photos": found}


@app.get("/api/desktop/photo-file")
async def get_photo_file(path: str = Query(...)) -> FileResponse:
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(p)


@app.post("/api/desktop/photo-delete")
async def delete_photo_file(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    if not CONFIG["settings"]["features"]["photos"].get("allow_delete", False):
        raise HTTPException(status_code=403, detail="Enable 'Allow R Control to delete photos' in Features settings first.")
    p = Path(str(payload.get("path", "")))
    if p.exists() and p.is_file():
        p.unlink()
        return {"ok": True}
    raise HTTPException(status_code=404, detail="Photo not found")


@app.post("/api/desktop/messages/send")
async def send_message_record(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    msg = {
        "id": f"msg-{int(time.time() * 1000)}",
        "to": str(payload.get("to", "iPhone")),
        "text": str(payload.get("text", "")),
        "time": time.strftime("%H:%M"),
        "direction": "out",
    }
    MESSAGES_LOG.append(msg)
    return {"ok": True, "message": msg}


@app.post("/api/desktop/calls/dial")
async def dial_call_record(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    number = str(payload.get("number", "")).strip()
    entry = {
        "id": f"call-{int(time.time() * 1000)}",
        "number": number,
        "time": time.strftime("%H:%M"),
        "status": "Dialed (via Phone Link / Bluetooth HFP)",
    }
    CALLS_LOG.insert(0, entry)
    return {"ok": True, "call": entry}


# ---------- MOBILE / IPHONE API ----------

@app.get("/api/info")
async def server_info() -> Dict[str, Any]:
    return {
        "device_id": CONFIG.get("device_id", ""),
        "name": socket.gethostname(),
        "app": "R Control",
        "version": "3.0.0",
        "gamepad_available": inputs.gamepad_available,
        "r_input_token": _r_input_token(),
        "r_input": r_input.status(),
        "screen_available": screen.available,
        "monitor_count": screen.monitor_count(),
        # No email address here: /api/info is unauthenticated on the LAN.
        "email_login_configured": bool((CONFIG.get("account") or {}).get("email")),
        "login_path": "/login",
    }


# ---------- EMAIL LOGIN: device side (LAN) ----------
# A correct email+password/code only creates a PENDING request. Pairing
# happens solely when the owner approves it on the laptop (above).

def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


@app.post("/api/login/request")
async def api_login_request(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return email_auth.login_password(
            str(payload.get("email", "")), str(payload.get("password", "")),
            str(payload.get("device_name", "")), str(payload.get("platform", "")),
            _client_ip(request),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.post("/api/login/code/request")
async def api_login_code_request(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    return await asyncio.to_thread(
        email_auth.request_code, str(payload.get("email", "")), _client_ip(request)
    )


@app.post("/api/login/code/verify")
async def api_login_code_verify(request: Request, payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return email_auth.login_code(
            str(payload.get("email", "")), str(payload.get("code", "")),
            str(payload.get("device_name", "")), str(payload.get("platform", "")),
            _client_ip(request),
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.get("/api/login/status")
async def api_login_status(request: Request, request_id: str = Query(...)) -> Dict[str, Any]:
    # Claim secret travels in a header, not the URL/logs.
    claim = request.headers.get("x-claim-secret", "")
    try:
        return email_auth.login_status(request_id, claim)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message)


@app.get("/api/auth")
async def auth_check(pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    return {
        "ok": True,
        "auth_method": "device_token" if str(pin).startswith("rdev_") else "pin",
        "version": "3.0.0",
        "hostname": socket.gethostname(),
        "gamepad_available": inputs.gamepad_available,
        "r_input_token": _r_input_token(),
        "r_input": r_input.status(),
        "screen_available": screen.available,
        "monitor_count": screen.monitor_count(),
    }


@app.get("/api/system")
async def get_system_stats(pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    return sysctrl.get_stats()


@app.post("/api/airplay/start")
async def mobile_start_airplay(pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    ok, msg = launch_airplay_server(CONFIG.get("airplay_exe_path", ""))
    return {"ok": ok, "message": msg}


@app.post("/api/power/{action}")
async def run_power_action(action: str, pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    ok, message = sysctrl.power_action(action)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return {"ok": True, "message": message}


@app.get("/api/files")
async def list_files(pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    root = share_dir()
    items = []
    for entry in sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if entry.is_file():
            stat = entry.stat()
            items.append({"name": entry.name, "size": stat.st_size, "modified": int(stat.st_mtime)})
    return {"directory": str(root), "files": items}


MAX_UPLOAD_BYTES = 1024 * 1024 * 1024  # 1 GiB cap per file


@app.post("/api/files/upload")
async def upload_file(pin: str = Query(...), file: UploadFile = File(...)) -> JSONResponse:
    verify_pin(pin)
    safe_name = Path(file.filename or "upload.bin").name
    dest = share_dir() / safe_name
    size = 0
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="File too large (1 GiB max)")
                out.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    NOTIFICATIONS.insert(
        0,
        {
            "id": f"notif-{int(time.time() * 1000)}",
            "app": "Files",
            "title": "File Received from iPhone",
            "body": f"{safe_name} ({size // 1024} KB)",
            "time": time.strftime("%H:%M"),
            "unread": True,
        },
    )
    return JSONResponse({"ok": True, "name": safe_name, "size": size})


@app.get("/api/files/download/{filename}")
async def download_file(filename: str, pin: str = Query(...)) -> FileResponse:
    verify_pin(pin)
    safe_name = Path(filename).name
    target = share_dir() / safe_name
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(target, filename=safe_name)


# ---------- R DROP SHARE (AirDrop / HarmonyOS-style nearby sharing) ----------
# Sender must already be paired (PIN or approved device token, same as
# every mobile endpoint). Creating an offer moves NO bytes: the laptop
# user accepts/declines in the water drop (localhost desktop API), and
# only then may the sender upload. Laptop -> phone goes through an
# outgoing inbox the phone accepts before downloading.

def _sender_identity(pin: str, claimed_name: str, claimed_platform: str) -> Dict[str, str]:
    """Name shown on the accept prompt. For email-login devices this is
    the approved device record, not whatever the sender claims."""
    device = email_auth.verify_device_token(str(pin or ""))
    if device:
        return {"name": str(device.get("name") or "Paired device"),
                "platform": str(device.get("platform") or "")}
    return {"name": (str(claimed_name or "").strip()[:60] or "Paired device"),
            "platform": str(claimed_platform or "").strip()[:30]}


def _drop_share_http(exc: DropShareError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=exc.message)


@app.get("/api/drop-share/peers")
async def drop_share_peers(pin: str = Query(...)) -> Dict[str, Any]:
    """Nearby R devices for the sender's device list: this laptop plus
    other R laptops heard on the LAN. Announcements are hints only."""
    verify_pin(pin)
    return {
        "self": {"device_id": CONFIG.get("device_id", ""),
                 "name": socket.gethostname(), "platform": "Windows",
                 "ip": get_local_ip(), "port": int(CONFIG["port"]),
                 "drop_share_enabled": drop_share_enabled()},
        "peers": discovery_listener.peers(),
    }


@app.post("/api/drop-share/offers")
async def drop_share_create_offer(request: Request, pin: str = Query(...),
                                  payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    verify_pin(pin)
    ident = _sender_identity(pin, payload.get("sender_name", ""),
                             payload.get("sender_platform", ""))
    try:
        return drop_share.create_offer(
            ident["name"], ident["platform"], payload.get("files"),
            str(payload.get("text") or ""), _client_ip(request))
    except DropShareError as exc:
        raise _drop_share_http(exc)


@app.get("/api/drop-share/offers/{offer_id}")
async def drop_share_offer_status(offer_id: str, pin: str = Query(...)) -> Dict[str, Any]:
    verify_pin(pin)
    try:
        return drop_share.get_offer(offer_id)
    except DropShareError as exc:
        raise _drop_share_http(exc)


@app.post("/api/drop-share/offers/{offer_id}/files/{index}")
async def drop_share_upload(offer_id: str, index: int, pin: str = Query(...),
                            file: UploadFile = File(...)) -> Dict[str, Any]:
    verify_pin(pin)
    try:
        writer = drop_share.open_upload(offer_id, index)
    except DropShareError as exc:
        raise _drop_share_http(exc)
    try:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            writer.write(chunk)
        result = writer.finish()
    except DropShareError as exc:
        writer.abort()
        raise _drop_share_http(exc)
    except Exception:
        writer.abort()
        raise
    NOTIFICATIONS.insert(0, {
        "id": f"notif-{int(time.time() * 1000)}", "app": "R Drop Share",
        "title": "File received", "body": result["name"],
        "time": time.strftime("%H:%M"), "unread": True,
    })
    return result


@app.get("/api/drop-share/inbox")
async def drop_share_inbox(pin: str = Query(...)) -> Dict[str, Any]:
    """Laptop -> phone shares waiting for this phone's accept."""
    verify_pin(pin)
    return {"shares": drop_share.inbox()}


@app.post("/api/drop-share/inbox/{share_id}/decide")
async def drop_share_inbox_decide(share_id: str, pin: str = Query(...),
                                  payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    verify_pin(pin)
    try:
        return drop_share.decide_outgoing(share_id, bool(payload.get("accept")))
    except DropShareError as exc:
        raise _drop_share_http(exc)


@app.get("/api/drop-share/inbox/{share_id}/files/{index}")
async def drop_share_inbox_download(share_id: str, index: int,
                                    pin: str = Query(...)) -> FileResponse:
    verify_pin(pin)
    try:
        info = drop_share.outgoing_file(share_id, index)
    except DropShareError as exc:
        raise _drop_share_http(exc)
    return FileResponse(info["path"], filename=info["name"])


# Laptop-side controls: /api/desktop/* is localhost-only (middleware),
# so accept/decline and on/off can only happen on this laptop.

# ---------- R INPUT CONTROL (cursor/keyboard/touch for R) ----------
# Localhost-only (middleware) + X-R-Input-Token header. Default OFF;
# Rushi enables with "R control on" in the drop. Esc or his own
# physical input pauses R instantly. Audit log has no typed text.

def _require_r_input_token(request: Request) -> None:
    _require_localhost(request)
    given = request.headers.get("x-r-input-token", "")
    if not hmac.compare_digest(given, _r_input_token()):
        raise HTTPException(status_code=401, detail="R input token joie")


@app.get("/api/desktop/r-input/status")
async def desktop_r_input_status(request: Request) -> Dict[str, Any]:
    _require_localhost(request)
    return r_input.status()


@app.post("/api/desktop/r-input/action")
async def desktop_r_input_action(request: Request,
                                 payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    _require_r_input_token(request)
    try:
        return r_input.execute(payload, source="desktop-api")
    except RInputError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"invalid action: {exc}")


@app.post("/api/desktop/r-input/command")
async def desktop_r_input_command(request: Request,
                                  payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Text command route ("cursor 500 300", "type ...", "touch tap ...")."""
    _require_r_input_token(request)
    parsed = parse_r_command(str(payload.get("text", "")))
    if parsed is None:
        raise HTTPException(status_code=400, detail="command samjayu nahi")
    try:
        return r_input.execute(parsed, source="r-command")
    except RInputError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


@app.get("/api/desktop/drop-share/status")
async def desktop_drop_share_status() -> Dict[str, Any]:
    return {"enabled": drop_share_enabled(),
            "hostname": socket.gethostname(),
            "pending": drop_share.pending_offers(),
            "active": drop_share.active_offers(),
            "peers": discovery_listener.peers(),
            "paired_devices": email_auth.list_devices(),
            "outgoing": drop_share.inbox()}


@app.post("/api/desktop/drop-share/toggle")
async def desktop_drop_share_toggle(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    cfg = CONFIG.setdefault("drop_share", {})
    cfg["enabled"] = bool(payload.get("enabled"))
    save_config(CONFIG)
    return {"ok": True, "enabled": cfg["enabled"]}


@app.post("/api/desktop/drop-share/offers/{offer_id}/decide")
async def desktop_drop_share_decide(offer_id: str,
                                    payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    try:
        return drop_share.decide_offer(offer_id, bool(payload.get("accept")))
    except DropShareError as exc:
        raise _drop_share_http(exc)


@app.post("/api/desktop/drop-share/outgoing")
async def desktop_drop_share_outgoing(
        text: str = Query(""),
        files: List[UploadFile] = File(default=[])) -> Dict[str, Any]:
    """Stage laptop files for the paired phone(s). The phone still has
    to accept in its R UI before anything downloads."""
    staging = APP_DATA_DIR / "drop-share-outgoing" / f"tmp-{int(time.time() * 1000)}"
    staging.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        for i, upload in enumerate(files or []):
            name = sanitize_filename(upload.filename)
            dest = staging / f"{i}-{name}"
            size = 0
            with dest.open("wb") as out:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > 1024 * 1024 * 1024:
                        raise HTTPException(status_code=413,
                                            detail="File too large (1 GiB max)")
                    out.write(chunk)
            staged.append({"name": name, "path": str(dest), "size": size})
        return drop_share.create_outgoing(socket.gethostname(), staged, text)
    except DropShareError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise _drop_share_http(exc)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

def stage_local_paths(paths: List[str], text: str = "") -> Dict[str, Any]:
    """Stage files/folders already on this laptop for the paired phone
    (Explorer "Send with R" context menu / --share). Folders are zipped.
    Localhost-only at the API layer; the phone still accepts first."""
    staging = APP_DATA_DIR / "drop-share-outgoing" / f"tmp-{int(time.time() * 1000)}"
    staging.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        for i, raw in enumerate(paths[:20]):
            src = Path(str(raw))
            if not src.exists():
                continue
            if src.is_dir():
                name = sanitize_filename(src.name + ".zip")
                dest = staging / f"{i}-{name}"
                total = 0
                with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
                    for entry in sorted(src.rglob("*")):
                        if entry.is_file() and not entry.is_symlink():
                            total += entry.stat().st_size
                            if total > 1024 * 1024 * 1024:
                                raise HTTPException(
                                    status_code=413,
                                    detail="Folder too large (1 GiB max)")
                            zf.write(entry, entry.relative_to(src.parent))
                staged.append({"name": name, "path": str(dest),
                               "size": dest.stat().st_size})
            elif src.is_file():
                if src.stat().st_size > 1024 * 1024 * 1024:
                    raise HTTPException(status_code=413,
                                        detail="File too large (1 GiB max)")
                name = sanitize_filename(src.name)
                dest = staging / f"{i}-{name}"
                shutil.copy2(src, dest)
                staged.append({"name": name, "path": str(dest),
                               "size": dest.stat().st_size})
        if not staged and not str(text or "").strip():
            raise HTTPException(status_code=404, detail="No shareable files found")
        return drop_share.create_outgoing(socket.gethostname(), staged, text)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


@app.post("/api/desktop/drop-share/outgoing-from-paths")
async def desktop_drop_share_from_paths(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    paths = payload.get("paths") or []
    if not isinstance(paths, list):
        raise HTTPException(status_code=400, detail="paths must be a list")
    try:
        return await asyncio.to_thread(
            stage_local_paths, [str(x) for x in paths],
            str(payload.get("text") or ""))
    except DropShareError as exc:
        raise _drop_share_http(exc)

@app.websocket("/ws/control")
async def ws_control(websocket: WebSocket, pin: str = Query(...)) -> None:
    global CONNECTED_CLIENTS
    if not credential_ok(pin):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    CONNECTED_CLIENTS += 1
    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            msg_type = msg.get("type", "")

            if msg_type == "mouse_move":
                inputs.move_mouse(float(msg.get("dx", 0)), float(msg.get("dy", 0)))
            elif msg_type == "mouse_click":
                inputs.click_mouse(button=msg.get("button", "left"), double=bool(msg.get("double", False)))
            elif msg_type == "mouse_down":
                inputs.mouse_down(msg.get("button", "left"))
            elif msg_type == "mouse_up":
                inputs.mouse_up(msg.get("button", "left"))
            elif msg_type == "mouse_scroll":
                inputs.scroll(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
            elif msg_type == "screen_tap":
                inputs.click_normalized(
                    float(msg.get("nx", 0.5)),
                    float(msg.get("ny", 0.5)),
                    button=msg.get("button", "left"),
                    monitor_index=int(msg.get("monitor", 1)),
                )
            elif msg_type == "key_text":
                inputs.type_text(str(msg.get("text", "")))
            elif msg_type == "key_press":
                inputs.press_key(str(msg.get("key", "")))
            elif msg_type == "hotkey":
                keys = msg.get("keys", [])
                if isinstance(keys, list) and keys:
                    inputs.hotkey([str(k) for k in keys])
            elif msg_type == "media":
                inputs.media_action(str(msg.get("action", "")))
            elif msg_type == "gesture":
                inputs.precision_gesture(str(msg.get("name", "")))
            elif msg_type == "snipping_tool":
                inputs.trigger_snipping_tool()
            elif msg_type == "gyro":
                inputs.handle_gyro(
                    float(msg.get("beta", 0)),
                    float(msg.get("gamma", 0)),
                    mode=str(msg.get("mode", "mouse")),
                )
            elif msg_type == "gamepad_button":
                inputs.gamepad_button(str(msg.get("button", "")), bool(msg.get("pressed", False)))
            elif msg_type == "gamepad_stick":
                inputs.gamepad_stick(str(msg.get("stick", "left")), float(msg.get("x", 0)), float(msg.get("y", 0)))
            elif msg_type == "ping":
                await websocket.send_text(json.dumps({"type": "pong", "ts": msg.get("ts", 0)}))
    except WebSocketDisconnect:
        inputs.reset_gamepad()
    except Exception:
        inputs.reset_gamepad()
    finally:
        CONNECTED_CLIENTS = max(0, CONNECTED_CLIENTS - 1)


@app.websocket("/ws/screen")
async def ws_screen(
    websocket: WebSocket,
    pin: str = Query(...),
    fps: int = Query(60, ge=1, le=60),
    quality: int = Query(55, ge=20, le=90),
    scale: float = Query(0.55, ge=0.25, le=1.0),
    monitor: int = Query(1, ge=1, le=8),
) -> None:
    if not credential_ok(pin):
        await websocket.close(code=4401)
        return
    await websocket.accept()
    delay = 1.0 / max(1, fps)
    try:
        while True:
            frame_bytes = await asyncio.to_thread(
                screen.capture_jpeg, quality=quality, scale=scale, monitor_index=monitor
            )
            if frame_bytes:
                await websocket.send_bytes(frame_bytes)
            await asyncio.sleep(delay)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# Eagerly seed editable mobile-live folder on startup
try:
    get_live_mobile_dir()
except Exception:
    pass
