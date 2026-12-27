"""
Persistent configuration, full R Control v3.0 settings schema, device registry,
and rotating logger stored in %APPDATA%/RControl.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import platform
import secrets
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict


def get_app_data_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("APPDATA", str(Path.home())))
    else:
        base = Path.home() / ".config"
    app_dir = base / "RControl"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


APP_DATA_DIR = get_app_data_dir()
CONFIG_FILE = APP_DATA_DIR / "config.json"
LOG_FILE = APP_DATA_DIR / "rcontrol.log"


def setup_logger() -> logging.Logger:
    logger = logging.getLogger("rcontrol")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(
        LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
    )
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger


def default_config() -> Dict[str, Any]:
    return {
        "app_name": "R Control",
        "version": "3.6.0",
        "device_id": str(uuid.uuid4()),
        "port": int(os.environ.get("RCONTROL_PORT", "8765")),
        "pin": os.environ.get("RCONTROL_PIN", f"{secrets.randbelow(900000) + 100000}"),
        "share_dir": str(Path.home() / "Downloads" / "RControl"),
        "photos_dir": str(Path.home() / "Pictures"),
        # R Drop Share (AirDrop/HarmonyOS-style nearby sharing).
        # Paired devices only + receiver accept prompt, so ON by
        # default is safe; "airdrop off" in the R bar turns it off.
        "drop_share": {
            "enabled": True,
            "photos_dir": str(Path.home() / "Pictures" / "R Control"),
            "downloads_dir": str(Path.home() / "Downloads" / "R Control"),
        },
        "airplay_exe_path": "",
        "ssh": {
            "enabled": False,  # off by default; toggle in desktop UI
            "port": 2222,
            "username": "",  # blank = Windows username
            "password": "",  # generated on first use, shown in desktop UI only
        },
        # Email-login pairing (email_auth.py). No plaintext secrets here:
        # password is a PBKDF2 hash, device tokens are SHA-256 hashes, and
        # the SMTP password is read from RCONTROL_SMTP_PASSWORD only.
        "account": {},  # {"email": ..., "password_hash": {...}} set on laptop
        "smtp": {},     # non-secret SMTP settings for emailed login codes
        "pending_logins": [],  # login requests waiting for laptop approval
        "first_run_completed": False,
        "active_device_id": "iphone-primary",
        "devices": [
            {
                "id": "iphone-primary",
                "name": "Rushi's iPhone",
                "platform": "iOS",
                "battery": 85,
                "connected": False,
            }
        ],
        "state": {
            "dnd": False,
            "audio_player": True,
            "volume_mode": "on",  # on | vibrate | off
            "volume_level": 75,
            "call_muted": False,
            "notifications_muted_until": 0,
        },
        "settings": {
            "general": {
                "banners_mode": "previews",  # hide | sender | previews
                "badges_on": True,
                "clear_badges_on": "unread",  # unread | open
                "start_on_signin": True,
                "open_on_signin": True,
                "theme": "Liquid Glass",  # Liquid Glass | Dark | Light
            },
            "features": {
                "notifications": {
                    "show_all": True,
                    "show_badge": True,
                    "launch_desktop_apps": True,
                    "low_battery_alerts": True,
                    "pause_frequent_banners": False,
                    "open_banners_in": "The mobile app",
                },
                "calls": {
                    "enabled": True,
                    "show_badge": True,
                    "active_call_notification": True,
                },
                "messages": {
                    "enabled": True,
                    "send_mms": True,
                    "receive_mms": True,
                    "auto_download_mms": True,
                    "show_banners": True,
                    "show_badge": True,
                },
                "photos": {
                    "show_photos": True,
                    "allow_delete": False,
                },
                "apps": {
                    "enabled": True,
                    "hide_mobile_screen": True,
                    "optimize_sizing": True,
                    "show_recent_in_tray": True,
                    "always_expanded": False,
                    "hear_audio_from": "Computer",
                },
            },
            "additional": {
                "sync_mobile_data": False,
                "match_wallpaper": True,
                "instant_hotspot": True,
                "audio_player": True,
                "cross_device_clipboard": True,
            },
            "start_menu": {
                "enabled": True,
                "badges": True,
                "notification_previews": True,
                "recent_content": True,
                "recent_photos": True,
                "recent_messages": True,
                "recent_notifications": True,
                "recent_calls": True,
            },
        },
    }


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config() -> Dict[str, Any]:
    cfg = default_config()
    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg = _deep_merge(cfg, saved)
        except Exception:
            pass
    save_config(cfg)
    Path(cfg["share_dir"]).mkdir(parents=True, exist_ok=True)
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def regenerate_pin(cfg: Dict[str, Any]) -> str:
    new_pin = f"{secrets.randbelow(900000) + 100000}"
    cfg["pin"] = new_pin
    save_config(cfg)
    return new_pin
