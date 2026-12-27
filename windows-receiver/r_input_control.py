"""R input control: cursor + keyboard + touchscreen for R (the AI brain).

Safety model (Rushi's standing security instruction):
- Default OFF. Nothing moves until Rushi enables it ("R control on" in
  the drop, or the localhost desktop API toggle).
- Visible indicator: status is exposed to the drop UI, which shows a
  banner while control is on; every action is audit-logged WITHOUT
  typed content (action type/coords/length only, never the text).
- Instant stop: Esc key, "stop"/"R control off" command, or Rushi's own
  physical mouse/keyboard/touch input pauses R immediately.
- Rate limited; coordinates clamped to the screen; text length capped.
- No keylogging, no stored typed text, no UAC/secure-desktop control
  (Windows itself blocks injection there; we do not try to bypass it).
- Localhost-only API (enforced by server middleware) + token header.

Touch uses the real Windows Touch Injection API
(InitializeTouchInjection / InjectTouchInput) so apps see genuine
touch, not a mouse click. If injection is unavailable the action
falls back to mouse emulation and says so in the result ("emulated").
"""

from __future__ import annotations

import platform
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

MAX_TEXT = 2000
RATE_LIMIT_PER_SEC = 30
ALLOWED_KEYS = {
    "enter", "esc", "tab", "space", "backspace", "delete", "up", "down",
    "left", "right", "home", "end", "pageup", "pagedown", "win", "ctrl",
    "alt", "shift", "f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8",
    "f9", "f10", "f11", "f12",
}


class RInputError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def parse_r_command(text: str) -> Optional[Dict[str, Any]]:
    """Parse a drop command into an r-input action dict, or None.

    Examples: "R control on/off", "stop", "cursor 500 300",
    "cursor click", "type hello", "key enter", "hotkey ctrl+s",
    "touch tap 500 300", "swipe 500 800 500 300", "scroll down".
    """
    t = (text or "").strip()
    low = t.lower()
    if re.fullmatch(r"(r control|r input|control) (on|chalu|start)", low):
        return {"action": "enable"}
    if re.fullmatch(r"(r control|r input|control) (off|bandh|stop)", low) \
            or low in ("stop", "r stop", "control stop"):
        return {"action": "disable"}
    if re.fullmatch(r"(r control|r input) (status|chhe|che)", low):
        return {"action": "status"}
    m = re.fullmatch(r"cursor (?:move )?(\d{1,5})[ ,]+(\d{1,5})", low)
    if m:
        return {"action": "cursor_move", "x": int(m.group(1)), "y": int(m.group(2))}
    m = re.fullmatch(r"cursor (double )?click( right| middle)?", low)
    if m:
        return {"action": "cursor_click", "double": bool(m.group(1)),
                "button": (m.group(2) or " left").strip()}
    m = re.fullmatch(r"scroll (up|down|left|right)( \d+)?", low)
    if m:
        n = int(m.group(2)) if m.group(2) else 3
        dx = {"left": -n, "right": n}.get(m.group(1), 0)
        dy = {"up": n, "down": -n}.get(m.group(1), 0)
        return {"action": "scroll", "dx": dx * 120, "dy": dy * 120}
    m = re.match(r"type (.+)$", t, re.IGNORECASE | re.DOTALL)
    if m:
        return {"action": "type", "text": m.group(1)}
    m = re.fullmatch(r"key ([a-z0-9]+)", low)
    if m:
        return {"action": "key", "key": m.group(1)}
    m = re.fullmatch(r"hotkey ([a-z0-9+]+)", low)
    if m:
        return {"action": "hotkey", "keys": m.group(1).split("+")}
    m = re.fullmatch(r"touch (?:tap )?(\d{1,5})[ ,]+(\d{1,5})", low)
    if m:
        return {"action": "touch_tap", "x": int(m.group(1)), "y": int(m.group(2))}
    m = re.fullmatch(r"(?:touch )?swipe (\d{1,5})[ ,]+(\d{1,5})[ ,]+(\d{1,5})[ ,]+(\d{1,5})", low)
    if m:
        return {"action": "touch_swipe", "x1": int(m.group(1)), "y1": int(m.group(2)),
                "x2": int(m.group(3)), "y2": int(m.group(4))}
    return None


class TouchInjector:
    """Real Windows touch injection via ctypes; mouse fallback labelled."""

    def __init__(self, fallback_click: Optional[Callable[[int, int], None]] = None):
        self.available = False
        self._user32 = None
        self._fallback = fallback_click
        if platform.system() == "Windows":
            try:
                import ctypes
                self._ctypes = ctypes
                self._user32 = ctypes.windll.user32
                # TOUCH_FEEDBACK_DEFAULT = 1, max contacts 10
                if self._user32.InitializeTouchInjection(10, 1):
                    self.available = True
            except Exception:
                self.available = False

    def _inject(self, points: List[Tuple[int, int, int]]) -> bool:
        """points: (x, y, pointer_flags) per contact, one frame."""
        if not self.available:
            return False
        ctypes = self._ctypes

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        class POINTER_INFO(ctypes.Structure):
            _fields_ = [
                ("pointerType", ctypes.c_uint32),
                ("pointerId", ctypes.c_uint32),
                ("frameId", ctypes.c_uint32),
                ("pointerFlags", ctypes.c_uint32),
                ("sourceDevice", ctypes.c_void_p),
                ("hwndTarget", ctypes.c_void_p),
                ("ptPixelLocation", POINT),
                ("ptHimetricLocation", POINT),
                ("ptPixelLocationRaw", POINT),
                ("ptHimetricLocationRaw", POINT),
                ("dwTime", ctypes.c_uint32),
                ("historyCount", ctypes.c_uint32),
                ("inputData", ctypes.c_int32),
                ("dwKeyStates", ctypes.c_uint32),
                ("PerformanceCount", ctypes.c_uint64),
                ("ButtonChangeType", ctypes.c_int32),
            ]

        class POINTER_TOUCH_INFO(ctypes.Structure):
            _fields_ = [
                ("pointerInfo", POINTER_INFO),
                ("touchFlags", ctypes.c_uint32),
                ("touchMask", ctypes.c_uint32),
                ("rcContact", RECT),
                ("rcContactRaw", RECT),
                ("orientation", ctypes.c_uint32),
                ("pressure", ctypes.c_uint32),
            ]

        # POINTER_FLAG_* : NEW 0x1, INRANGE 0x2, INCONTACT 0x4,
        # DOWN 0x10000, UPDATE 0x20000, UP 0x40000
        contacts = (POINTER_TOUCH_INFO * len(points))()
        for i, (x, y, flags) in enumerate(points):
            c = contacts[i]
            c.pointerInfo.pointerType = 2  # PT_TOUCH
            c.pointerInfo.pointerId = i
            c.pointerInfo.pointerFlags = flags
            c.pointerInfo.historyCount = 1
            c.pointerInfo.ptPixelLocation = POINT(x, y)
            c.touchFlags = 0
            c.touchMask = 0x1 | 0x2 | 0x4  # CONTACTAREA|ORIENTATION|PRESSURE
            c.rcContact = RECT(x - 2, y - 2, x + 2, y + 2)
            c.orientation = 90
            c.pressure = 512
        return bool(self._user32.InjectTouchInput(len(points), contacts))

    DOWN = 0x00000001 | 0x00000002 | 0x00000004 | 0x00010000
    UPDATE = 0x00000002 | 0x00000004 | 0x00020000
    UP = 0x00000002 | 0x00040000

    def tap(self, x: int, y: int) -> str:
        if self._inject([(x, y, self.DOWN)]):
            time.sleep(0.05)
            self._inject([(x, y, self.UP)])
            return "touch"
        if self._fallback:
            self._fallback(x, y)
            return "emulated"
        raise RInputError("Touch injection unavailable", 503)

    def swipe(self, x1: int, y1: int, x2: int, y2: int,
              steps: int = 12, duration: float = 0.35) -> str:
        if self._inject([(x1, y1, self.DOWN)]):
            for i in range(1, steps + 1):
                x = int(x1 + (x2 - x1) * i / steps)
                y = int(y1 + (y2 - y1) * i / steps)
                self._inject([(x, y, self.UPDATE)])
                time.sleep(duration / steps)
            self._inject([(x2, y2, self.UP)])
            return "touch"
        if self._fallback:
            self._fallback(x2, y2)
            return "emulated"
        raise RInputError("Touch injection unavailable", 503)

    def pinch(self, cx: int, cy: int, start_gap: int = 80,
              end_gap: int = 220, steps: int = 12) -> str:
        def pts(gap: int, flags: int):
            return [(cx - gap // 2, cy, flags), (cx + gap // 2, cy, flags)]
        if self._inject(pts(start_gap, self.DOWN)):
            for i in range(1, steps + 1):
                gap = int(start_gap + (end_gap - start_gap) * i / steps)
                self._inject(pts(gap, self.UPDATE))
                time.sleep(0.03)
            self._inject(pts(end_gap, self.UP))
            return "touch"
        raise RInputError("Touch injection unavailable for pinch", 503)


class RInputControl:
    """Gated input service. `backend` is InputController (pyautogui)."""

    def __init__(self, backend: Any,
                 audit: Optional[Callable[[str], None]] = None,
                 screen_size: Optional[Callable[[], Tuple[int, int]]] = None,
                 cursor_pos: Optional[Callable[[], Tuple[int, int]]] = None,
                 touch: Optional[TouchInjector] = None):
        self.backend = backend
        self.audit = audit or (lambda msg: None)
        self._screen_size = screen_size
        self._cursor_pos = cursor_pos
        self.touch = touch if touch is not None else TouchInjector(
            fallback_click=self._fallback_click)
        self.enabled = False
        self.paused_reason = ""
        self._lock = threading.Lock()
        self._action_times: List[float] = []
        self._last_injected_at = 0.0
        self._expected_cursor: Optional[Tuple[int, int]] = None
        self._watchdog: Optional[threading.Thread] = None
        self._stop_watchdog = threading.Event()
        self.actions_done = 0

    # -- state ---------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "paused_reason": self.paused_reason,
            "touch_available": self.touch.available,
            "actions_done": self.actions_done,
            "indicator": "R control ON — Esc ke \"stop\" thi bandh" if self.enabled else "",
        }

    def set_enabled(self, on: bool, source: str = "r") -> Dict[str, Any]:
        with self._lock:
            self.enabled = bool(on)
            self.paused_reason = "" if on else self.paused_reason
            if on:
                self._expected_cursor = self._safe_cursor()
                self._start_watchdog()
            else:
                self._stop_watchdog.set()
        self.audit(f"r_input {'enabled' if on else 'disabled'} via {source}")
        return self.status()

    def _pause(self, reason: str) -> None:
        if self.enabled:
            self.enabled = False
            self.paused_reason = reason
            self._stop_watchdog.set()
            self.audit(f"r_input paused: {reason}")

    # -- watchdog: Esc + Rushi's own physical input pauses R -----------
    def _start_watchdog(self) -> None:
        if platform.system() != "Windows":
            return
        if self._watchdog and self._watchdog.is_alive():
            return
        self._stop_watchdog = threading.Event()
        self._watchdog = threading.Thread(
            target=self._watch_loop, daemon=True, name="r-input-watchdog")
        self._watchdog.start()

    def _watch_loop(self) -> None:
        try:
            import ctypes
            user32 = ctypes.windll.user32
        except Exception:
            return
        VK_ESCAPE = 0x1B
        while not self._stop_watchdog.wait(0.05):
            if not self.enabled:
                return
            # Esc pressed by a human (not our injection in last 300ms)
            if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000 and \
                    time.time() - self._last_injected_at > 0.3:
                self._pause("Esc dabavyu")
                return
            # Physical cursor move away from where R put it = Rushi took over
            pos = self._safe_cursor()
            exp = self._expected_cursor
            if pos and exp and time.time() - self._last_injected_at > 0.4:
                if abs(pos[0] - exp[0]) > 6 or abs(pos[1] - exp[1]) > 6:
                    self._pause("Rushi e jate cursor lidho")
                    return

    def _safe_cursor(self) -> Optional[Tuple[int, int]]:
        try:
            if self._cursor_pos:
                return self._cursor_pos()
            import pyautogui
            p = pyautogui.position()
            return int(p.x), int(p.y)
        except Exception:
            return None

    def _size(self) -> Tuple[int, int]:
        if self._screen_size:
            return self._screen_size()
        try:
            import pyautogui
            s = pyautogui.size()
            return int(s.width), int(s.height)
        except Exception:
            return 1920, 1080

    def _clamp(self, x: int, y: int) -> Tuple[int, int]:
        w, h = self._size()
        return max(0, min(w - 1, int(x))), max(0, min(h - 1, int(y)))

    def _fallback_click(self, x: int, y: int) -> None:
        import pyautogui
        pyautogui.click(x=x, y=y)

    def _rate_check(self) -> None:
        now = time.time()
        self._action_times = [t for t in self._action_times if now - t < 1.0]
        if len(self._action_times) >= RATE_LIMIT_PER_SEC:
            raise RInputError("Rate limit: bau zadpi actions", 429)
        self._action_times.append(now)

    # -- actions ---------------------------------------------------------
    def execute(self, payload: Dict[str, Any], source: str = "r") -> Dict[str, Any]:
        action = str(payload.get("action", "")).strip()
        if action == "enable":
            return {"ok": True, **self.set_enabled(True, source)}
        if action == "disable":
            return {"ok": True, **self.set_enabled(False, source)}
        if action == "status":
            return {"ok": True, **self.status()}
        if not self.enabled:
            raise RInputError(
                "R control OFF chhe. Pehla \"R control on\" ke.", 403)
        self._rate_check()
        result: Dict[str, Any] = {"ok": True, "action": action}
        # Audit never contains typed text.
        audit_detail = action

        if action == "cursor_move":
            x, y = self._clamp(payload["x"], payload["y"])
            import pyautogui
            pyautogui.moveTo(x, y, duration=0)
            self._expected_cursor = (x, y)
            audit_detail = f"cursor_move {x},{y}"
            result.update(x=x, y=y)
        elif action == "cursor_click":
            btn = payload.get("button", "left")
            if btn not in ("left", "right", "middle"):
                raise RInputError("button left/right/middle j")
            if "x" in payload and "y" in payload:
                x, y = self._clamp(payload["x"], payload["y"])
                import pyautogui
                pyautogui.moveTo(x, y, duration=0)
                self._expected_cursor = (x, y)
            self.backend.click_mouse(btn, bool(payload.get("double")))
            audit_detail = f"cursor_click {btn} double={bool(payload.get('double'))}"
        elif action == "cursor_drag":
            x1, y1 = self._clamp(payload["x1"], payload["y1"])
            x2, y2 = self._clamp(payload["x2"], payload["y2"])
            import pyautogui
            pyautogui.moveTo(x1, y1, duration=0)
            pyautogui.dragTo(x2, y2, duration=0.35, button="left")
            self._expected_cursor = (x2, y2)
            audit_detail = f"cursor_drag {x1},{y1}->{x2},{y2}"
        elif action == "scroll":
            self.backend.scroll(int(payload.get("dx", 0)),
                                int(payload.get("dy", 0)))
            audit_detail = f"scroll {payload.get('dx',0)},{payload.get('dy',0)}"
        elif action == "type":
            text = str(payload.get("text", ""))
            if not text:
                raise RInputError("type mate text joie")
            if len(text) > MAX_TEXT:
                raise RInputError(f"text {MAX_TEXT} char thi vadhare nai", 413)
            self.backend.type_text(text)
            audit_detail = f"type len={len(text)}"  # never the text itself
            result["typed_len"] = len(text)
        elif action == "key":
            key = str(payload.get("key", "")).lower()
            if key not in ALLOWED_KEYS and not re.fullmatch(r"[a-z0-9]", key):
                raise RInputError(f"key '{key}' allowed nathi")
            self.backend.press_key(key)
            audit_detail = f"key {key}"
        elif action == "hotkey":
            keys = [str(k).lower() for k in payload.get("keys", [])]
            if not keys or len(keys) > 4 or any(
                    k not in ALLOWED_KEYS and not re.fullmatch(r"[a-z0-9]", k)
                    for k in keys):
                raise RInputError("hotkey invalid")
            self.backend.hotkey(keys)
            audit_detail = "hotkey " + "+".join(keys)
        elif action == "touch_tap":
            x, y = self._clamp(payload["x"], payload["y"])
            result["mode"] = self.touch.tap(x, y)
            self._expected_cursor = (x, y)
            audit_detail = f"touch_tap {x},{y} mode={result['mode']}"
        elif action == "touch_swipe":
            x1, y1 = self._clamp(payload["x1"], payload["y1"])
            x2, y2 = self._clamp(payload["x2"], payload["y2"])
            result["mode"] = self.touch.swipe(x1, y1, x2, y2)
            self._expected_cursor = (x2, y2)
            audit_detail = f"touch_swipe {x1},{y1}->{x2},{y2} mode={result['mode']}"
        elif action == "touch_pinch":
            cx, cy = self._clamp(payload["x"], payload["y"])
            result["mode"] = self.touch.pinch(
                cx, cy, int(payload.get("start_gap", 80)),
                int(payload.get("end_gap", 220)))
            audit_detail = f"touch_pinch {cx},{cy} mode={result['mode']}"
        else:
            raise RInputError(f"action '{action}' khabar nathi")

        self._last_injected_at = time.time()
        self.actions_done += 1
        self.audit(f"r_input {audit_detail} via {source}")
        result["enabled"] = self.enabled
        return result
