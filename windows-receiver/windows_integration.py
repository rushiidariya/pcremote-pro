"""
Windows OS integration helpers for R Control v3.0:
- Startup app registration (HKCU Run registry)
- Desktop shortcut & Start Menu shortcut creation (.lnk with R Control icon)
- Opening Windows Settings deep links (ms-settings:...)
- Launching AirPlayServer.exe when configured
- Cross-device clipboard read/write
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Tuple

APP_NAME = "R Control"
REG_VALUE_NAME = "RControl"


def get_executable_path() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    return str(Path(__file__).resolve().parent / "r_control_app.py")


def get_executable_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return f'"{sys.executable}" "{Path(__file__).resolve().parent / "r_control_app.py"}"'


def is_autostart_enabled() -> bool:
    if platform.system() != "Windows":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as key:
            winreg.QueryValueEx(key, REG_VALUE_NAME)
            return True
    except Exception:
        return False


def set_autostart(enabled: bool) -> Tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Auto-start is only supported on Windows"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, REG_VALUE_NAME, 0, winreg.REG_SZ, get_executable_command()
                )
            else:
                try:
                    winreg.DeleteValue(key, REG_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True, f"Startup {'enabled' if enabled else 'disabled'}"
    except Exception as exc:
        return False, str(exc)


def _create_windows_lnk(lnk_path: Path, icon_path: Path | None = None) -> Tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Shortcuts can only be created on Windows"
    target = sys.executable if getattr(sys, "frozen", False) else sys.executable
    args = "" if getattr(sys, "frozen", False) else f'"{Path(__file__).resolve().parent / "r_control_app.py"}"'
    workdir = str(Path(target).parent)
    icon_line = f'$s.IconLocation = "{icon_path}"' if icon_path and icon_path.exists() else ""
    ps_script = f'''
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut("{lnk_path}")
$s.TargetPath = "{target}"
$s.Arguments = '{args}'
$s.WorkingDirectory = "{workdir}"
{icon_line}
$s.Save()
'''
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            check=True,
            capture_output=True,
        )
        return True, f"Created shortcut: {lnk_path}"
    except Exception as exc:
        return False, str(exc)


def create_desktop_shortcut(icon_path: Path | None = None) -> Tuple[bool, str]:
    desktop = Path.home() / "Desktop"
    return _create_windows_lnk(desktop / f"{APP_NAME}.lnk", icon_path)


def create_start_menu_shortcut(icon_path: Path | None = None) -> Tuple[bool, str]:
    programs = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    programs.mkdir(parents=True, exist_ok=True)
    return _create_windows_lnk(programs / f"{APP_NAME}.lnk", icon_path)


def open_windows_settings(uri: str) -> Tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Windows Settings only available on Windows"
    allowed = {
        "notifications": "ms-settings:notifications",
        "privacy-notifications": "ms-settings:privacy-notifications",
        "calls": "ms-settings:mobile-devices",
        "messages": "ms-settings:mobile-devices",
        "apps": "ms-settings:mobile-devices",
        "mobile-devices": "ms-settings:mobile-devices",
        "transparency": "ms-settings:personalization-colors",
        "start": "ms-settings:personalization-start",
        "bluetooth": "ms-settings:bluetooth",
    }
    target = allowed.get(uri, "ms-settings:mobile-devices")
    try:
        os.startfile(target)  # type: ignore[attr-defined]
        return True, f"Opened {target}"
    except Exception as exc:
        return False, str(exc)


def open_folder(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if platform.system() == "Windows":
        os.startfile(str(path))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(path)])


def launch_airplay_server(exe_path: str) -> Tuple[bool, str]:
    if not exe_path:
        return False, "Set your AirPlayServer.exe path first (compiled from AirPlayServer-master)."
    p = Path(exe_path)
    if not p.exists():
        return False, f"AirPlayServer executable not found: {exe_path}"
    try:
        subprocess.Popen([str(p)], cwd=str(p.parent))
        return True, f"Launched {p.name}"
    except Exception as exc:
        return False, str(exc)
