"""Phone-control safety tests: default-off, kill switch, gating, watch rules.
Run: cd windows-receiver && python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from phone_control import PhoneControl, PhoneControlError  # noqa: E402


class PhoneControlTests(unittest.TestCase):
    def setUp(self):
        self.audit = []
        self.pc = PhoneControl(audit=self.audit.append)

    def test_everything_off_by_default(self):
        self.assertTrue(all(not v for v in self.pc.toggles.values()))
        self.assertFalse(self.pc.watch_approve)
        with self.assertRaises(PhoneControlError):
            self.pc.queue_command("dev-1", "tap", {"x": 0.5, "y": 0.5})
        with self.assertRaises(PhoneControlError):
            self.pc.set_frame("dev-1", b"\xff\xd8jpeg")

    def test_toggle_then_command_flows(self):
        self.pc.set_toggle("input", True)
        out = self.pc.queue_command("dev-1", "tap", {"x": 0.5, "y": 0.5})
        cmds = self.pc.poll_commands("dev-1")
        self.assertEqual([c["id"] for c in cmds], [out["command_id"]])
        self.pc.record_result("dev-1", {"command_id": out["command_id"], "ok": True})
        self.assertTrue(self.pc.get_result(out["command_id"])["ok"])

    def test_unknown_command_and_capability_refused(self):
        with self.assertRaises(PhoneControlError):
            self.pc.queue_command("dev-1", "wipe_phone", {})
        with self.assertRaises(PhoneControlError):
            self.pc.set_toggle("camera", True)

    def test_turning_off_drops_queued_and_kill_switch(self):
        self.pc.set_toggle("screen", True)
        self.pc.queue_command("dev-1", "screenshot", {})
        self.pc.set_toggle("screen", False)
        self.assertEqual(self.pc.poll_commands("dev-1"), [])
        self.pc.set_toggle("device", True)
        self.pc.set_toggle("watch_approve", True)
        self.pc.kill_switch()
        self.assertTrue(all(not v for v in self.pc.toggles.values()))
        self.assertFalse(self.pc.watch_approve)

    def test_notification_events_gated_by_toggle(self):
        dev = {"id": "dev-1", "name": "Flip 5"}
        self.pc.record_event(dev, {"kind": "notification", "title": "hi"})
        self.assertEqual(self.pc.events, [])
        self.pc.set_toggle("notifications", True)
        self.pc.record_event(dev, {"kind": "notification", "title": "hi"})
        self.assertEqual(len(self.pc.events), 1)

    def test_watch_voice_allowlist(self):
        dev = {"id": "dev-2", "name": "Watch 4"}
        self.assertTrue(self.pc.watch_voice(dev, "ssh status")["allowlisted"])
        self.assertFalse(self.pc.watch_voice(dev, "delete everything")["allowlisted"])

    def test_oversize_file_refused(self):
        self.pc.set_toggle("files", True)
        with self.assertRaises(PhoneControlError):
            self.pc.queue_command("dev-1", "file_put",
                                  {"name": "x.bin", "data_b64": "A" * (29 * 1024 * 1024)})

    def test_audit_written_without_secrets(self):
        self.pc.set_toggle("clipboard", True)
        self.pc.queue_command("dev-1", "clipboard_set", {"text": "secret-text"})
        joined = " ".join(self.audit)
        self.assertIn("clipboard_set", joined)
        self.assertNotIn("secret-text", joined)


if __name__ == "__main__":
    unittest.main()
