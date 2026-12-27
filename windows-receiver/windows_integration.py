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
import shutil
import json
import tempfile
import urllib.request
import zipfile
import subprocess
import sys
from pathlib import Path
from typing import Tuple

APP_NAME = "R Control"
REG_VALUE_NAME = "RControl"
NO_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0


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



def get_persistent_icon_path(icon_path: Path | None = None) -> Path | None:
    """Copy r_control.ico out of PyInstaller's temporary _MEIPASS into permanent %APPDATA%\RControl."""
    if platform.system() != "Windows":
        return icon_path
    appdata_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "RControl"
    appdata_dir.mkdir(parents=True, exist_ok=True)
    persisted = appdata_dir / "r_control.ico"
    if icon_path and icon_path.exists():
        try:
            shutil.copy2(icon_path, persisted)
        except Exception:
            pass
    return persisted if persisted.exists() else icon_path


def set_windows_app_id(app_id: str = "com.rushiidariya.rcontrol") -> None:
    """Set explicit AppUserModelID so Windows 11 Taskbar pins & displays R Control's Gold R icon."""
    if platform.system() != "Windows":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def apply_window_taskbar_icon(window_title: str, icon_path: Path | None) -> bool:
    """Force Win32 WM_SETICON (small + big) on the pywebview window so Taskbar & titlebar show the Gold R icon."""
    if platform.system() != "Windows":
        return False
    ico = get_persistent_icon_path(icon_path)
    if not ico or not ico.exists():
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, window_title)
        if not hwnd:
            return False

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        LR_DEFAULTSIZE = 0x00000040
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1

        hicon_big = user32.LoadImageW(0, str(ico), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        hicon_small = user32.LoadImageW(0, str(ico), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if not hicon_big:
            hicon_big = user32.LoadImageW(0, str(ico), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not hicon_small:
            hicon_small = hicon_big

        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon_big)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon_small)
        return bool(hicon_big or hicon_small)
    except Exception:
        return False


def refresh_existing_shortcuts(icon_path: Path | None = None) -> None:
    """Repair any existing Desktop/Start Menu shortcuts that pointed to an old temporary _MEIPASS icon."""
    if platform.system() != "Windows":
        return
    desktop_lnk = Path.home() / "Desktop" / f"{APP_NAME}.lnk"
    start_lnk = (
        Path(os.environ.get("APPDATA", str(Path.home())))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / f"{APP_NAME}.lnk"
    )
    if desktop_lnk.exists():
        create_desktop_shortcut(icon_path)
    if start_lnk.exists():
        create_start_menu_shortcut(icon_path)

def _create_windows_lnk(lnk_path: Path, icon_path: Path | None = None) -> Tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Shortcuts can only be created on Windows"
    target = sys.executable if getattr(sys, "frozen", False) else sys.executable
    args = "" if getattr(sys, "frozen", False) else f'"{Path(__file__).resolve().parent / "r_control_app.py"}"'
    workdir = str(Path(target).parent)
    persisted_ico = get_persistent_icon_path(icon_path)
    if persisted_ico and persisted_ico.exists():
        icon_line = f'$s.IconLocation = "{persisted_ico},0"'
    elif getattr(sys, "frozen", False):
        icon_line = f'$s.IconLocation = "{target},0"'
    else:
        icon_line = ""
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
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            check=True,
            capture_output=True,
            creationflags=NO_WINDOW_FLAGS,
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


def check_bonjour_status() -> dict:
    """Silently check if Apple Bonjour Service is installed & running (zero command windows)."""
    if platform.system() != "Windows":
        return {"installed": False, "running": False, "status": "Not Windows"}
    try:
        res = subprocess.run(
            ["sc", "query", "Bonjour Service"],
            capture_output=True,
            text=True,
            creationflags=NO_WINDOW_FLAGS,
            timeout=5,
        )
        out = (res.stdout or "") + (res.stderr or "")
        if res.returncode != 0 or "1060" in out:
            return {"installed": False, "running": False, "status": "Not installed"}
        running = "RUNNING" in out.upper()
        if not running:
            subprocess.run(
                ["sc", "start", "Bonjour Service"],
                capture_output=True,
                creationflags=NO_WINDOW_FLAGS,
                timeout=5,
            )
            running = True
        return {"installed": True, "running": running, "status": "Running" if running else "Stopped"}
    except Exception as exc:
        return {"installed": False, "running": False, "status": str(exc)}


def install_bonjour_silent() -> Tuple[bool, str]:
    """Download & launch Apple Bonjour Print Services installer cleanly for AirPlay discovery."""
    if platform.system() != "Windows":
        return False, "Only supported on Windows"
    st = check_bonjour_status()
    if st.get("installed"):
        return True, "Bonjour Service is already installed and running."
    try:
        dl = Path(tempfile.gettempdir()) / "BonjourPSSetup.exe"
        url = "https://download.info.apple.com/Mac_OS_X/061-8098.20100603.gBADC/BonjourPSSetup.exe"
        req = urllib.request.Request(url, headers={"User-Agent": "R-Control/3.6"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            dl.write_bytes(resp.read())
        subprocess.Popen([str(dl)], creationflags=NO_WINDOW_FLAGS)
        return True, "Started Apple Bonjour setup — finish the quick wizard once for iPhone AirPlay discovery."
    except Exception as exc:
        return False, f"Could not auto-download Bonjour: {exc}"


def auto_detect_airplay_exe(saved_path: str = "") -> Path | None:
    """Automatically locate bundled or installed AirPlayServer.exe with zero user path entry."""
    candidates: list[Path] = []
    if saved_path:
        candidates.append(Path(saved_path))
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    appdata_ap = Path(os.environ.get("APPDATA", str(Path.home()))) / "RControl" / "airplay"
    local_prog = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Programs" / "R Control" / "airplay"

    for base in (exe_dir / "airplay", exe_dir, local_prog, appdata_ap):
        candidates.append(base / "AirPlayServer.exe")
        if base.exists():
            for match in base.rglob("AirPlayServer.exe"):
                candidates.append(match)
                break

    for c in candidates:
        try:
            if c.is_file():
                return c.resolve()
        except Exception:
            pass
    return None


def ensure_airplay_receiver(saved_path: str = "") -> Tuple[Path | None, str]:
    """Find built-in AirPlayServer.exe or silently download it once into %APPDATA%\RControl\airplay."""
    found = auto_detect_airplay_exe(saved_path)
    if found:
        return found, "Built-in AirPlay receiver ready"

    target_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "RControl" / "airplay"
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/xenos1337/AirPlayServer/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "R-Control/3.6"},
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
        asset = None
        for a in rel.get("assets") or []:
            n = str(a.get("name") or "").lower()
            if n.endswith(".zip") or n.endswith(".exe"):
                asset = a
                if "portable" in n or "x64" in n:
                    break
        if not asset:
            return None, "AirPlay receiver asset not found on release"
        dl = Path(tempfile.gettempdir()) / str(asset["name"])
        dreq = urllib.request.Request(str(asset["browser_download_url"]), headers={"User-Agent": "R-Control/3.6"})
        with urllib.request.urlopen(dreq, timeout=60) as resp:
            dl.write_bytes(resp.read())
        if dl.suffix.lower() == ".zip":
            with zipfile.ZipFile(dl, "r") as zf:
                zf.extractall(target_dir)
        else:
            shutil.copy2(dl, target_dir / "AirPlayServer.exe")
        found = auto_detect_airplay_exe()
        if found:
            return found, "Downloaded AirPlay receiver automatically"
        return None, "Downloaded package did not contain AirPlayServer.exe"
    except Exception as exc:
        return None, f"Auto-setup AirPlay failed: {exc}"


def launch_airplay_server(exe_path: str = "") -> Tuple[bool, str]:
    """Zero-setup AirPlay launcher: auto-detects/fetches AirPlayServer.exe, checks Bonjour, launches hidden."""
    p, msg = ensure_airplay_receiver(exe_path)
    if not p or not p.exists():
        return False, msg
    bonjour = check_bonjour_status()
    try:
        subprocess.Popen([str(p)], cwd=str(p.parent), creationflags=NO_WINDOW_FLAGS)
        if not bonjour.get("installed"):
            return True, "AirPlay started! Note: Install Bonjour once (click Fix Bonjour) if your iPhone doesn't see this PC."
        return True, "AirPlay Mirroring is live — open Control Center → Screen Mirroring on your iPhone."
    except Exception as exc:
        return False, str(exc)


UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\RControl"


def register_windows_uninstaller(version: str, icon_path: Path | None = None) -> Tuple[bool, str]:
    """Register R Control in Windows Control Panel (Programs and Features) & Settings -> Installed Apps."""
    if platform.system() != "Windows":
        return False, "Windows uninstall registration only applies on Windows"
    if not getattr(sys, "frozen", False):
        return False, "Skipped uninstall registration in non-frozen dev mode"
    if (Path(sys.executable).resolve().parent / "unins000.exe").exists():
        # Installed via R-Control-Setup.exe — Inno Setup already owns the Control Panel entry
        return True, "Managed by Inno Setup uninstaller"

    try:
        import winreg

        exe_path = Path(sys.executable).resolve()
        appdata_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "RControl"
        appdata_dir.mkdir(parents=True, exist_ok=True)

        # Copy icon to permanent AppData path so Control Panel always shows the Gold R icon
        display_icon = f"{exe_path},0"
        if icon_path and icon_path.exists():
            persisted_ico = appdata_dir / "r_control.ico"
            try:
                shutil.copy2(icon_path, persisted_ico)
                display_icon = f"{persisted_ico},0"
            except Exception:
                pass

        size_kb = max(1024, int(exe_path.stat().st_size // 1024)) if exe_path.exists() else 45000

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, str(version))
            winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, "Rushi Idariya")
            winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, display_icon)
            winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(exe_path.parent))
            winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, f'"{exe_path}" --uninstall')
            winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ, f'"{exe_path}" --uninstall --quiet')
            winreg.SetValueEx(key, "URLInfoAbout", 0, winreg.REG_SZ, "https://github.com/rushiidariya/pcremote-pro")
            winreg.SetValueEx(key, "EstimatedSize", 0, winreg.REG_DWORD, size_kb)
            winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)

        return True, "Registered in Windows Programs and Features"
    except Exception as exc:
        return False, str(exc)


# -- R Drop Share: Explorer right-click "Send with R" -------------------
# Per-user HKCU shell verbs (no admin needed). Explorer runs:
#   "R Control.exe" --share "<path>"
# once per selected file/folder; the app forwards each to the running
# instance (or starts and stages it) and the paired phone gets an
# accept prompt. Windows' own Share sheet (Win+H / Share charm) only
# lists packaged (MSIX/AppX) share targets, so an unpackaged exe cannot
# appear there; the context menu is the unpackaged equivalent.
CONTEXT_MENU_KEYS = (
    r"Software\Classes\*\shell\RDropShare",
    r"Software\Classes\Directory\shell\RDropShare",
)


def register_drop_share_context_menu(icon_path: Path | None = None) -> Tuple[bool, str]:
    if platform.system() != "Windows":
        return False, "Context menu only applies on Windows"
    try:
        import winreg

        exe_cmd = get_executable_command()
        for key_path in CONTEXT_MENU_KEYS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "Send with R 💧")
                winreg.SetValueEx(key, "MUIVerb", 0, winreg.REG_SZ, "Send with R 💧")
                if icon_path and Path(icon_path).exists():
                    winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ,
                                      f"{icon_path},0")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                  key_path + r"\command") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ,
                                  f'{exe_cmd} --share "%1"')
        return True, "R Drop Share context menu registered"
    except Exception as exc:
        return False, str(exc)


def unregister_drop_share_context_menu() -> None:
    if platform.system() != "Windows":
        return
    try:
        import winreg

        for key_path in CONTEXT_MENU_KEYS:
            for sub in (key_path + r"\command", key_path):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
                except Exception:
                    pass
    except Exception:
        pass

def run_windows_uninstall(quiet: bool = False) -> None:
    """Cleanly uninstall R Control when triggered from Control Panel or Settings -> Installed Apps."""
    if platform.system() != "Windows":
        sys.exit(0)

    import ctypes
    import winreg

    if not quiet:
        MB_YESNO = 0x04
        MB_ICONQUESTION = 0x20
        IDYES = 6
        resp = ctypes.windll.user32.MessageBoxW(
            0,
            "Uninstall R Control?\n\nThis will close R Control, remove shortcuts, startup entry, saved data, and delete R Control.exe.",
            "Uninstall R Control",
            MB_YESNO | MB_ICONQUESTION,
        )
        if resp != IDYES:
            sys.exit(0)

    # 1. Remove Startup registry entries
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            for val_name in (REG_VALUE_NAME, APP_NAME):
                try:
                    winreg.DeleteValue(key, val_name)
                except FileNotFoundError:
                    pass
    except Exception:
        pass

    # 1b. Remove R Drop Share Explorer context menu
    unregister_drop_share_context_menu()

    # 2. Remove Programs and Features / Installed Apps registry key
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_PATH)
    except Exception:
        pass

    # 3. Remove Desktop & Start Menu shortcuts
    for lnk in (
        Path.home() / "Desktop" / f"{APP_NAME}.lnk",
        Path(os.environ.get("APPDATA", str(Path.home())))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / f"{APP_NAME}.lnk",
    ):
        try:
            if lnk.exists():
                lnk.unlink()
        except Exception:
            pass

    # 4. Spawn detached cleanup helper to stop running instances, remove AppData, and delete R Control.exe
    exe_path = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None
    appdata_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "RControl"
    temp_bat = Path(tempfile.gettempdir()) / "rcontrol_uninstall.bat"

    delete_exe_block = ""
    if exe_path is not None:
        delete_exe_block = f"""
set "EXE={exe_path}"
taskkill /F /IM "{exe_path.name}" >NUL 2>&1
set /a tries=0
:del_exe_loop
del /F /Q "%EXE%" >NUL 2>&1
if not exist "%EXE%" goto after_exe
set /a tries+=1
if %tries% GEQ 15 goto after_exe
timeout /t 1 /nobreak >NUL
goto del_exe_loop
:after_exe
"""

    done_msg_line = (
        ""
        if quiet
        else "powershell -NoProfile -WindowStyle Hidden -Command \"Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('R Control has been uninstalled.', 'R Control')\" >NUL 2>&1"
    )

    bat_content = f"""@echo off
setlocal
timeout /t 1 /nobreak >NUL
{delete_exe_block}
rmdir /S /Q "{appdata_dir}" >NUL 2>&1
{done_msg_line}
del "%~f0" >NUL 2>&1
"""
    try:
        temp_bat.write_text(bat_content, encoding="utf-8")
        subprocess.Popen(
            ["cmd.exe", "/c", str(temp_bat)],
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
            close_fds=True,
        )
    except Exception:
        pass
    os._exit(0)
