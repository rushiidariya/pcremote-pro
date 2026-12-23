"""
System stats (CPU, RAM, disk, battery) and Windows power controls.
"""

from __future__ import annotations

import platform
import subprocess
NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, 'CREATE_NO_WINDOW') else 0
from typing import Any, Dict, Tuple

try:
    import psutil
except Exception:
    psutil = None


class SystemController:
    def get_stats(self) -> Dict[str, Any]:
        if psutil is None:
            return {
                "cpu_percent": 0,
                "ram_percent": 0,
                "ram_used_gb": 0,
                "ram_total_gb": 0,
                "disk_percent": 0,
                "battery_percent": None,
                "battery_plugged": None,
            }
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\" if platform.system() == "Windows" else "/")
        batt = psutil.sensors_battery()
        return {
            "cpu_percent": round(psutil.cpu_percent(interval=0.1), 1),
            "ram_percent": round(mem.percent, 1),
            "ram_used_gb": round(mem.used / (1024**3), 1),
            "ram_total_gb": round(mem.total / (1024**3), 1),
            "disk_percent": round(disk.percent, 1),
            "battery_percent": round(batt.percent, 0) if batt else None,
            "battery_plugged": bool(batt.power_plugged) if batt else None,
        }

    def power_action(self, action: str) -> Tuple[bool, str]:
        if platform.system() != "Windows":
            return False, "Power actions are only supported on Windows"
        commands = {
            "lock": ["rundll32.exe", "user32.dll,LockWorkStation"],
            "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            "restart": ["shutdown", "/r", "/t", "5"],
            "shutdown": ["shutdown", "/s", "/t", "5"],
            "abort": ["shutdown", "/a"],
        }
        cmd = commands.get(action.lower())
        if not cmd:
            return False, f"Unknown power action: {action}"
        try:
            subprocess.Popen(cmd, creationflags=NO_WINDOW)
            return True, f"Executed {action}"
        except Exception as exc:
            return False, str(exc)
