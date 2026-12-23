"""
R Control v3.5 - Automatic GitHub Releases Self-Updater for R Control.exe
Checks https://api.github.com/repos/rushiidariya/pcremote-pro/releases/latest,
verifies PE header before replacing, swaps the running .exe via a detached
Windows batch helper, and relaunches automatically with all shortcuts intact.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

GITHUB_REPO = "rushiidariya/pcremote-pro"
FALLBACK_VERSION = "3.6.0"


def get_current_version() -> str:
    """Read exact CI build version (e.g. 3.5.14) if bundled, else fallback."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    ver_file = base / "build_version.txt"
    if ver_file.exists():
        try:
            txt = ver_file.read_text(encoding="utf-8").strip()
            if txt:
                return txt.lstrip("vV")
        except Exception:
            pass
    return FALLBACK_VERSION


def parse_version(raw: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", raw or "")]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    a = parse_version(latest)
    b = parse_version(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def check_for_update(timeout: float = 8.0) -> Dict[str, Any]:
    current = get_current_version()
    api_url = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"R-Control/{current}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        return {
            "ok": False,
            "current_version": current,
            "update_available": False,
            "error": str(exc),
            "is_frozen": bool(getattr(sys, "frozen", False)),
        }

    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV") or current
    assets = data.get("assets") or []

    download_url = ""
    asset_name = ""
    for asset in assets:
        name = str(asset.get("name") or "")
        low = name.lower()
        if low.endswith(".exe") and "setup" not in low and "installer" not in low:
            download_url = str(asset.get("browser_download_url") or "")
            asset_name = name
            if "r control" in low or "rcontrol" in low:
                break

    update_available = bool(download_url) and is_newer_version(latest, current)
    return {
        "ok": True,
        "current_version": current,
        "latest_version": latest,
        "tag": tag,
        "update_available": update_available,
        "download_url": download_url,
        "asset_name": asset_name,
        "release_notes": str(data.get("body") or "")[:400],
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def download_and_apply_update(
    download_url: str,
    on_before_exit: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    if not getattr(sys, "frozen", False):
        return {
            "ok": False,
            "error": "Auto-replace only runs inside compiled R Control.exe (not python script mode).",
        }
    if not download_url:
        return {"ok": False, "error": "No .exe download URL found in GitHub Release."}

    current_exe = Path(sys.executable).resolve()
    temp_dir = Path(tempfile.gettempdir())
    staged_exe = temp_dir / "RControl_update_new.exe"
    swap_bat = temp_dir / "rcontrol_apply_update.bat"

    try:
        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": f"R-Control/{get_current_version()}"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = resp.read()

        # Verify valid Windows PE executable ("MZ" magic bytes & > 1 MB)
        if len(payload) < 1_000_000 or payload[:2] != b"MZ":
            return {"ok": False, "error": "Downloaded file is not a valid Windows executable."}

        staged_exe.write_bytes(payload)
    except Exception as exc:
        return {"ok": False, "error": f"Download failed: {exc}"}

    exe_name = current_exe.name
    bat_script = f"""@echo off
setlocal
set "SRC={staged_exe}"
set "DST={current_exe}"
timeout /t 1 /nobreak >NUL
taskkill /F /IM "{exe_name}" >NUL 2>&1

set /a tries=0
:copyloop
copy /Y "%SRC%" "%DST%" >NUL 2>&1
if "%ERRORLEVEL%"=="0" goto launch
taskkill /F /IM "{exe_name}" >NUL 2>&1
set /a tries+=1
if %tries% GEQ 20 goto end
timeout /t 1 /nobreak >NUL
goto copyloop

:launch
del /F /Q "%SRC%" >NUL 2>&1
start "" "%DST%"

:end
del "%~f0" >NUL 2>&1
"""
    try:
        swap_bat.write_text(bat_script, encoding="utf-8")
        creation_flags = 0
        if sys.platform == "win32":
            creation_flags = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
        subprocess.Popen(
            ["cmd.exe", "/c", str(swap_bat)],
            creationflags=creation_flags,
            close_fds=True,
        )
    except Exception as exc:
        return {"ok": False, "error": f"Failed to start updater helper: {exc}"}

    if on_before_exit:
        try:
            on_before_exit()
        except Exception:
            pass
    os._exit(0)
