"""Tests for R input control. Run: python -m unittest discover -s tests -v
(from windows-receiver/). Pure stdlib; fake backend, no Windows needed.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r_input_control import (  # noqa: E402
    RInputControl, RInputError, TouchInjector, parse_r_command,
)


class FakeBackend:
    def __init__(self):
        self.calls = []

    def click_mouse(self, button="left", double=False):
        self.calls.append(("click", button, double))

    def scroll(self, dx, dy):
        self.calls.append(("scroll", dx, dy))

    def type_text(self, text):
        self.calls.append(("type", text))

    def press_key(self, key):
        self.calls.append(("key", key))

    def hotkey(self, keys):
        self.calls.append(("hotkey", tuple(keys)))


class FakeTouch(TouchInjector):
    def __init__(self):
        self.available = True
        self.calls = []

    def tap(self, x, y):
        self.calls.append(("tap", x, y))
        return "touch"

    def swipe(self, x1, y1, x2, y2, steps=12, duration=0.35):
        self.calls.append(("swipe", x1, y1, x2, y2))
        return "touch"

    def pinch(self, cx, cy, start_gap=80, end_gap=220, steps=12):
        self.calls.append(("pinch", cx, cy))
        return "touch"


class ParseTest(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(parse_r_command("R control on"), {"action": "enable"})
        self.assertEqual(parse_r_command("stop"), {"action": "disable"})
        self.assertEqual(parse_r_command("cursor 500 300"),
                         {"action": "cursor_move", "x": 500, "y": 300})
        self.assertEqual(parse_r_command("type Hello Bhai"),
                         {"action": "type", "text": "Hello Bhai"})
        self.assertEqual(parse_r_command("touch tap 10 20"),
                         {"action": "touch_tap", "x": 10, "y": 20})
        self.assertEqual(parse_r_command("swipe 1 2 3 4")["action"], "touch_swipe")
        self.assertEqual(parse_r_command("hotkey ctrl+s"),
                         {"action": "hotkey", "keys": ["ctrl", "s"]})
        self.assertIsNone(parse_r_command("kem cho"))


class GateTest(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.audit = []
        self.touch = FakeTouch()
        self.ctl = RInputControl(
            self.backend, audit=self.audit.append,
            screen_size=lambda: (1920, 1080),
            cursor_pos=lambda: (100, 100), touch=self.touch)

    def test_default_off_blocks_actions(self):
        with self.assertRaises(RInputError) as cm:
            self.ctl.execute({"action": "type", "text": "hi"})
        self.assertEqual(cm.exception.status, 403)
        self.assertEqual(self.backend.calls, [])

    def test_enable_type_audit_has_no_text(self):
        self.ctl.execute({"action": "enable"})
        r = self.ctl.execute({"action": "type", "text": "secret words"})
        self.assertEqual(r["typed_len"], 12)
        self.assertTrue(all("secret" not in a for a in self.audit))
        self.assertTrue(any("len=12" in a for a in self.audit))

    def test_disable_and_stop(self):
        self.ctl.execute({"action": "enable"})
        self.ctl.execute({"action": "disable"})
        with self.assertRaises(RInputError):
            self.ctl.execute({"action": "key", "key": "enter"})

    def test_key_allowlist_and_text_cap(self):
        self.ctl.execute({"action": "enable"})
        with self.assertRaises(RInputError):
            self.ctl.execute({"action": "key", "key": "launch_missiles"})
        with self.assertRaises(RInputError):
            self.ctl.execute({"action": "type", "text": "x" * 2001})
        self.ctl.execute({"action": "hotkey", "keys": ["ctrl", "s"]})
        self.assertIn(("hotkey", ("ctrl", "s")), self.backend.calls)

    def test_touch_and_clamp(self):
        self.ctl.execute({"action": "enable"})
        r = self.ctl.execute({"action": "touch_tap", "x": 99999, "y": -5})
        self.assertEqual(r["mode"], "touch")
        self.assertEqual(self.touch.calls[-1], ("tap", 1919, 0))

    def test_rate_limit(self):
        self.ctl.execute({"action": "enable"})
        for _ in range(30):
            self.ctl.execute({"action": "key", "key": "a"})
        with self.assertRaises(RInputError) as cm:
            self.ctl.execute({"action": "key", "key": "a"})
        self.assertEqual(cm.exception.status, 429)

    def test_pause_reason(self):
        self.ctl.execute({"action": "enable"})
        self.ctl._pause("Esc dabavyu")
        st = self.ctl.status()
        self.assertFalse(st["enabled"])
        self.assertEqual(st["paused_reason"], "Esc dabavyu")


if __name__ == "__main__":
    unittest.main()
