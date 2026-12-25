"""
R Control v3.6 - Silent Inno Setup Auto-Updater for R Control
Checks https://api.github.com/repos/rushiidariya/pcremote-pro/releases/latest,
downloads R-Control-Setup.exe, verifies PE header, and runs it silently
(/VERYSILENT /NORESTART /CLOSEAPPLICATIONS) to update in place & relaunch.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

GITHUB_REPO = "rushiidariya/pcremote-pro"
FALLBACK_VERSION = "3.6.0"


def get_current_version() -> str:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for candidate in (base / "build_version.txt", Path(sys.executable).resolve().parent / "build_version.txt"):
        if candidate.exists():
            try:
                txt = candidate.read_text(encoding="utf-8").strip()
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
    return (a + (0,) * (max_len - len(a))) > (b + (0,) * (max_len - len(b)))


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
    # Prefer R-Control-Setup.exe (works cleanly for --onedir silent updates)
    for asset in assets:
        name = str(asset.get("name") or "")
        low = name.lower()
        if low.endswith(".exe"):
            download_url = str(asset.get("browser_download_url") or "")
            asset_name = name
            if "setup" in low:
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


def is_trusted_update_url(url: str) -> bool:
    """Only our own GitHub release assets may be downloaded and run.

    check_for_update() resolves browser_download_url from the GitHub API
    for rushiidariya/pcremote-pro; anything else (other host, other repo,
    plain http) is refused here as a second line of defence, because the
    downloaded installer is executed silently.
    """
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    if parsed.hostname == "github.com":
        return parsed.path.startswith(f"/{GITHUB_REPO}/releases/download/")
    # GitHub redirects release downloads to this asset host; the API's
    # browser_download_url itself is on github.com, so this is only for
    # completeness if GitHub ever returns the CDN URL directly.
    return parsed.hostname in (
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    )


def download_and_apply_update(
    download_url: str,
    on_before_exit: Optional[Callable[[], None]] = None,
) -> Dict[str, Any]:
    if not getattr(sys, "frozen", False):
        return {"ok": False, "error": "Auto-update only runs in installed R Control."}
    if not download_url:
        return {"ok": False, "error": "No installer URL found in GitHub Release."}
    if not is_trusted_update_url(download_url):
        return {"ok": False, "error": "Refused untrusted update URL."}

    staged_setup = Path(tempfile.gettempdir()) / "R-Control-Setup-Update.exe"
    try:
        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": f"R-Control/{get_current_version()}"},
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = resp.read()
        if len(payload) < 1_000_000 or payload[:2] != b"MZ":
            return {"ok": False, "error": "Downloaded installer is invalid."}
        staged_setup.write_bytes(payload)
    except Exception as exc:
        return {"ok": False, "error": f"Download failed: {exc}"}

    try:
        flags = (subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS) if sys.platform == "win32" else 0
        subprocess.Popen(
            [str(staged_setup), "/VERYSILENT", "/NORESTART", "/CLOSEAPPLICATIONS"],
            creationflags=flags,
            close_fds=True,
        )
    except Exception as exc:
        return {"ok": False, "error": f"Failed to launch silent updater: {exc}"}

    if on_before_exit:
        try:
            on_before_exit()
        except Exception:
            pass
    os._exit(0)
