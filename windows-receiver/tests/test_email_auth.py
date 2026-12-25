"""Tests for email-login pairing. Run: python -m unittest discover -s tests -v
(from windows-receiver/). Pure stdlib; no FastAPI/Windows needed."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from email_auth import AuthError, EmailAuth  # noqa: E402


class EmailAuthTest(unittest.TestCase):
    def setUp(self):
        self.config = {"devices": [{"id": "iphone-primary", "name": "Rushi's iPhone",
                                     "platform": "iOS", "battery": 85, "connected": False}],
                       "active_device_id": "iphone-primary"}
        self.saved = []
        self.tmp = tempfile.TemporaryDirectory()
        self.audit = Path(self.tmp.name) / "audit.log"
        self.clock = [1_000_000.0]
        self.auth = EmailAuth(self.config, lambda c: self.saved.append(json.dumps(c)),
                              self.audit, iterations=1000, now=lambda: self.clock[0])
        self.auth.setup_account("Owner@Example.com", "correct horse battery")

    def tearDown(self):
        self.tmp.cleanup()

    def test_password_stored_hashed_only(self):
        blob = json.dumps(self.config)
        self.assertNotIn("correct horse", blob)
        self.assertEqual(self.config["account"]["email"], "owner@example.com")
        self.assertEqual(self.config["account"]["password_hash"]["algo"], "pbkdf2-sha256")

    def test_setup_validation(self):
        with self.assertRaises(AuthError):
            self.auth.setup_account("not-an-email", "longenough")
        with self.assertRaises(AuthError):
            self.auth.setup_account("a@b.com", "short")

    def test_wrong_password_and_unknown_email_rejected(self):
        for email, pw in [("owner@example.com", "wrong password"),
                          ("other@example.com", "correct horse battery")]:
            with self.assertRaises(AuthError) as cm:
                self.auth.login_password(email, pw, "Flip 5", "Android", "192.168.1.9")
            self.assertEqual(cm.exception.status, 401)
        self.assertEqual(self.auth.pending_list(), [])

    def test_full_pairing_flow_and_token(self):
        pending = self.auth.login_password("owner@example.com", "correct horse battery",
                                           "Samsung Flip 5", "Android", "192.168.1.9")
        self.assertEqual(pending["status"], "pending")
        # Not paired until laptop approves: no token yet.
        status = self.auth.login_status(pending["request_id"], pending["claim_secret"])
        self.assertEqual(status["status"], "pending")
        self.assertNotIn("token", status)
        # Wrong claim secret cannot read/steal the request.
        with self.assertRaises(AuthError):
            self.auth.login_status(pending["request_id"], "bogus")
        # Laptop approves (by short id); device claims token exactly once.
        approved = self.auth.approve(pending["request_id"])
        self.assertNotIn("token_hash", approved["device"])
        status = self.auth.login_status(pending["request_id"], pending["claim_secret"])
        token = status["token"]
        self.assertTrue(token.startswith("rdev_"))
        again = self.auth.login_status(pending["request_id"], pending["claim_secret"])
        self.assertNotIn("token", again)
        # Token verifies; only its hash is at rest; legacy iPhone untouched.
        self.assertEqual(self.auth.verify_device_token(token)["name"], "Samsung Flip 5")
        self.assertNotIn(token, json.dumps(self.config))
        self.assertIn("iphone-primary", [d["id"] for d in self.auth.list_devices()])
        # Removal revokes immediately.
        self.auth.remove_device(approved["device"]["id"])
        self.assertIsNone(self.auth.verify_device_token(token))

    def test_reject_and_expiry(self):
        p1 = self.auth.login_password("owner@example.com", "correct horse battery",
                                      "Flip 5", "Android")
        self.auth.reject(p1["request_id"])
        self.assertEqual(self.auth.login_status(p1["request_id"], p1["claim_secret"])["status"],
                         "rejected")
        p2 = self.auth.login_password("owner@example.com", "correct horse battery",
                                      "Flip 5", "Android")
        self.clock[0] += 601
        self.assertEqual(self.auth.pending_list(), [])
        with self.assertRaises(AuthError):
            self.auth.approve(p2["request_id"])

    def test_code_flow_laptop_fallback(self):
        # No SMTP: code is shown on the laptop only, generic response.
        result = self.auth.request_code("owner@example.com")
        self.assertEqual(result["delivery"], "laptop")
        self.assertEqual(self.auth.request_code("stranger@example.com")["delivery"], "none")
        code = self.auth.local_codes()[0]["code"]
        with self.assertRaises(AuthError):
            self.auth.login_code("owner@example.com", "000000", "Flip 5", "Android")
        pending = self.auth.login_code("owner@example.com", code, "Flip 5", "Android")
        self.assertEqual(pending["status"], "pending")
        # Code is one-time.
        with self.assertRaises(AuthError):
            self.auth.login_code("owner@example.com", code, "Flip 5", "Android")

    def test_code_flow_emailed_when_smtp_configured(self):
        sent = {}
        auth = EmailAuth(self.config, lambda c: None, self.audit, iterations=1000,
                         smtp_sender=lambda email, code: sent.update(email=email, code=code) or True,
                         now=lambda: self.clock[0])
        auth.configure_smtp("smtp.example.com", 587, "user", "r@example.com")
        self.assertNotIn("password", json.dumps(self.config["smtp"]))
        result = auth.request_code("owner@example.com")
        self.assertEqual(result["delivery"], "email")
        self.assertEqual(auth.local_codes(), [])  # emailed code not shown on laptop
        pending = auth.login_code("owner@example.com", sent["code"], "Flip 5", "Android")
        self.assertEqual(pending["status"], "pending")

    def test_rate_limit(self):
        for _ in range(8):
            with self.assertRaises(AuthError):
                self.auth.login_password("owner@example.com", "nope nope", "X", "Android", "1.2.3.4")
        with self.assertRaises(AuthError) as cm:
            self.auth.login_password("owner@example.com", "correct horse battery",
                                     "X", "Android", "1.2.3.4")
        self.assertEqual(cm.exception.status, 429)

    def test_audit_log_has_no_secrets(self):
        pending = self.auth.login_password("owner@example.com", "correct horse battery",
                                           "Flip 5", "Android")
        self.auth.approve(pending["request_id"])
        token = self.auth.login_status(pending["request_id"], pending["claim_secret"])["token"]
        log = self.audit.read_text()
        self.assertIn("login_approved", log)
        self.assertNotIn("correct horse", log)
        self.assertNotIn(token, log)
        self.assertNotIn(pending["claim_secret"], log)


if __name__ == "__main__":
    unittest.main()
