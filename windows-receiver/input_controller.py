"""
Input controller for mouse, keyboard, media keys, gyroscope air-mouse,
multi-monitor tap-to-click, and optional Xbox 360 virtual gamepad.
"""

from __future__ import annotations

from typing import List, Optional

try:
    import mss
except Exception:
    mss = None

try:
    import pyautogui

    pyautogui.FAILSAFE = False
    pyautogui.PAUSE = 0
except Exception:
    pyautogui = None

try:
    import vgamepad as vg
except Exception:
    vg = None


class InputController:
    def __init__(self) -> None:
        self.gamepad: Optional[object] = None
        self.gamepad_available = False
        if vg is not None:
            try:
                self.gamepad = vg.VX360Gamepad()
                self.gamepad_available = True
            except Exception:
                self.gamepad = None
                self.gamepad_available = False

    def move_mouse(self, dx: float, dy: float) -> None:
        if pyautogui is None:
            return
        pyautogui.moveRel(dx, dy, duration=0)

    def click_mouse(self, button: str = "left", double: bool = False) -> None:
        if pyautogui is None:
            return
        btn = button if button in ("left", "right", "middle") else "left"
        if double:
            pyautogui.doubleClick(button=btn)
        else:
            pyautogui.click(button=btn)

    def mouse_down(self, button: str = "left") -> None:
        if pyautogui is None:
            return
        btn = button if button in ("left", "right", "middle") else "left"
        pyautogui.mouseDown(button=btn)

    def mouse_up(self, button: str = "left") -> None:
        if pyautogui is None:
            return
        btn = button if button in ("left", "right", "middle") else "left"
        pyautogui.mouseUp(button=btn)

    def scroll(self, dx: int, dy: int) -> None:
        import platform
        if platform.system() == "Windows":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                MOUSEEVENTF_WHEEL = 0x0800
                MOUSEEVENTF_HWHEEL = 0x01000
                if dy:
                    user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, int(dy), 0)
                if dx:
                    user32.mouse_event(MOUSEEVENTF_HWHEEL, 0, 0, int(dx), 0)
                return
            except Exception:
                pass
        if pyautogui is None:
            return
        if dy:
            pyautogui.scroll(dy)
        if dx and hasattr(pyautogui, "hscroll"):
            pyautogui.hscroll(dx)

    def trigger_snipping_tool(self) -> None:
        """Open Windows Snipping Tool capture overlay directly using the user's configured shortcut or ms-screenclip:."""
        import os, platform
        if platform.system() == "Windows":
            # Check if user enabled PrintScreen for Snipping Tool in Windows Accessibility settings
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Keyboard") as key:
                    val, _ = winreg.QueryValueEx(key, "PrintScreenKeyForSnippingEnabled")
                    if int(val) == 1 and pyautogui is not None:
                        pyautogui.press("printscreen")
                        return
            except Exception:
                pass
            # Direct Windows capture overlay URI (never opens the full editor window)
            try:
                os.startfile("ms-screenclip:")
                return
            except Exception:
                pass
        if pyautogui is not None:
            pyautogui.hotkey("win", "shift", "s")

    def click_normalized(
        self, nx: float, ny: float, button: str = "left", monitor_index: int = 1
    ) -> None:
        if pyautogui is None:
            return
        left, top = 0, 0
        width, height = pyautogui.size()
        if mss is not None:
            try:
                with mss.mss() as sct:
                    idx = min(max(1, monitor_index), len(sct.monitors) - 1)
                    mon = sct.monitors[idx]
                    left, top = mon["left"], mon["top"]
                    width, height = mon["width"], mon["height"]
            except Exception:
                pass
        x = left + max(0, min(width - 1, int(nx * width)))
        y = top + max(0, min(height - 1, int(ny * height)))
        btn = button if button in ("left", "right", "middle") else "left"
        pyautogui.click(x=x, y=y, button=btn)

    def type_text(self, text: str) -> None:
        if pyautogui is None or not text:
            return
        pyautogui.write(text, interval=0.01)

    def press_key(self, key: str) -> None:
        if pyautogui is None or not key:
            return
        key_map = {
            "enter": "enter",
            "backspace": "backspace",
            "tab": "tab",
            "esc": "esc",
            "space": "space",
            "up": "up",
            "down": "down",
            "left": "left",
            "right": "right",
            "win": "win",
            "delete": "delete",
        }
        mapped = key_map.get(key.lower(), key.lower())
        pyautogui.press(mapped)

    def hotkey(self, keys: List[str]) -> None:
        if pyautogui is None or not keys:
            return
        pyautogui.hotkey(*[k.lower() for k in keys])

    def media_action(self, action: str) -> None:
        if pyautogui is None:
            return
        media_map = {
            "play_pause": "playpause",
            "next": "nexttrack",
            "prev": "prevtrack",
            "vol_up": "volumeup",
            "vol_down": "volumedown",
            "mute": "volumemute",
        }
        key = media_map.get(action)
        if key:
            pyautogui.press(key)

    def handle_gyro(self, beta: float, gamma: float, mode: str = "mouse") -> None:
        if mode == "steering" and self.gamepad_available and self.gamepad is not None:
            steer = max(-1.0, min(1.0, gamma / 45.0))
            self.gamepad.left_joystick_float(x_value_float=steer, y_value_float=0.0)
            self.gamepad.update()
        elif mode == "mouse" and pyautogui is not None:
            dx = gamma * 0.65
            dy = beta * 0.65
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                pyautogui.moveRel(dx, dy, duration=0)

    def gamepad_button(self, button: str, pressed: bool) -> None:
        if self.gamepad_available and self.gamepad is not None and vg is not None:
            btn_map = {
                "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
                "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
                "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
                "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
                "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
                "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
                "UP": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
                "DOWN": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
                "LEFT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
                "RIGHT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
                "START": vg.XUSB_BUTTON.XUSB_GAMEPAD_START,
                "BACK": vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
            }
            code = btn_map.get(button.upper())
            if code is not None:
                if pressed:
                    self.gamepad.press_button(button=code)
                else:
                    self.gamepad.release_button(button=code)
                self.gamepad.update()
            return

        if pyautogui is None:
            return
        fallback = {
            "UP": "w",
            "DOWN": "s",
            "LEFT": "a",
            "RIGHT": "d",
            "A": "space",
            "B": "shift",
            "X": "e",
            "Y": "r",
            "LB": "q",
            "RB": "f",
            "START": "enter",
            "BACK": "esc",
        }
        key = fallback.get(button.upper())
        if key:
            if pressed:
                pyautogui.keyDown(key)
            else:
                pyautogui.keyUp(key)

    def gamepad_stick(self, stick: str, x: float, y: float) -> None:
        if not (self.gamepad_available and self.gamepad is not None):
            return
        x = max(-1.0, min(1.0, x))
        y = max(-1.0, min(1.0, y))
        if stick == "right":
            self.gamepad.right_joystick_float(x_value_float=x, y_value_float=y)
        else:
            self.gamepad.left_joystick_float(x_value_float=x, y_value_float=y)
        self.gamepad.update()

    def reset_gamepad(self) -> None:
        if self.gamepad_available and self.gamepad is not None:
            try:
                self.gamepad.reset()
                self.gamepad.update()
            except Exception:
                pass

    def precision_gesture(self, gesture: str) -> None:
        if pyautogui is None:
            return
        g = gesture.lower()
        mapping = {
            "task_view": ["win", "tab"],
            "show_desktop": ["win", "d"],
            "search": ["win", "s"],
            "notification_center": ["win", "n"],
            "start_menu": ["win"],
            "app_switch_next": ["alt", "tab"],
            "app_switch_prev": ["alt", "shift", "tab"],
            "desktop_left": ["ctrl", "win", "left"],
            "desktop_right": ["ctrl", "win", "right"],
            "browser_back": ["alt", "left"],
            "browser_forward": ["alt", "right"],
            "zoom_in": ["ctrl", "+"],
            "zoom_out": ["ctrl", "-"],
            "zoom_reset": ["ctrl", "0"],
            "rotate_cw": ["ctrl", "r"],
            "rotate_ccw": ["ctrl", "shift", "r"],
            "force_lookup": ["win", "s"],
        }
        keys = mapping.get(g)
        if keys:
            if len(keys) == 1:
                pyautogui.press(keys[0])
            else:
                pyautogui.hotkey(*keys)
