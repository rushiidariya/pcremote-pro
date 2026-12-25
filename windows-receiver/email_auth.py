"""
Email-login pairing for R Control (replaces PIN/IP pairing as the main way in).

How it works
------------
1. The owner sets up ONE account on the laptop itself (R bar: ``set email``).
   Only a PBKDF2-HMAC-SHA256 hash of the password is stored in config.json —
   never the plaintext, and no email/password is hardcoded anywhere.
2. Any device (Android app, browser /login page, future iOS) logs in with
   that email + password, OR with a one-time 6-digit code:
   - if SMTP is configured (non-secret settings in config.json, the SMTP
     password only from the RCONTROL_SMTP_PASSWORD environment variable),
     the code is emailed — true email OTP, no paid third-party service;
   - if SMTP is not configured, the code is shown ONLY on the laptop
     (R bar: ``login code``) and typed into the device. Honest fallback:
     without a mail-sending service there is no way to email a code.
3. A correct login does NOT pair the device yet. It creates a pending
   request that only the laptop can approve (R bar: ``pending``,
   ``approve <id>``, ``reject <id>`` — localhost-only desktop API).
4. On approval the device receives a random device token exactly once.
   Only its SHA-256 hash is stored. The token works everywhere the old PIN
   worked (``?pin=<token>``), so existing clients keep working, and the
   legacy PIN pairing stays as a fallback — the already-paired iPhone is
   not broken. Removing a device (R bar: ``remove device <id>``) revokes
   its token immediately.
5. Every setup / login request / approval / rejection / removal is written
   to an append-only audit log (audit.log next to config.json), with no
   passwords, codes or tokens in it.

Rate limits: failed password/code attempts are throttled per source IP and
per email; pending requests and codes expire after 10 minutes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import time
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PENDING_TTL = 600          # seconds a login request stays approvable
CODE_TTL = 600             # seconds a one-time code stays valid
MAX_CODE_ATTEMPTS = 5
MAX_FAILED_LOGINS = 8      # per IP+email window
FAILED_WINDOW = 900        # 15 minutes
PBKDF2_ITERATIONS = 600_000  # OWASP recommendation for PBKDF2-HMAC-SHA256


class AuthError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> Dict[str, Any]:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return {
        "algo": "pbkdf2-sha256",
        "iterations": iterations,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_password(password: str, stored: Dict[str, Any]) -> bool:
    try:
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(str(stored["salt"])),
            int(stored["iterations"]),
        )
    except Exception:
        return False
    return hmac.compare_digest(digest.hex(), str(stored.get("hash", "")))


def normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


class EmailAuth:
    """Account + pending approvals + device tokens, persisted in config."""

    def __init__(
        self,
        config: Dict[str, Any],
        save_config: Callable[[Dict[str, Any]], None],
        audit_path: Optional[Path] = None,
        logger: Any = None,
        smtp_sender: Optional[Callable[[str, str], bool]] = None,
        iterations: int = PBKDF2_ITERATIONS,
        now: Callable[[], float] = time.time,
    ):
        self.config = config
        self.save_config = save_config
        self.audit_path = Path(audit_path) if audit_path else None
        self.logger = logger
        self._smtp_sender = smtp_sender
        self.iterations = iterations
        self.now = now
        # In-memory only, never persisted: plaintext codes awaiting entry
        # (so the laptop can display the fallback code) and approved tokens
        # waiting to be claimed exactly once by the device.
        self._codes: Dict[str, Dict[str, Any]] = {}
        self._unclaimed_tokens: Dict[str, str] = {}
        self._failures: Dict[str, List[float]] = {}
        self.config.setdefault("account", {})
        self.config.setdefault("smtp", {})
        self.config.setdefault("pending_logins", [])
        self.config.setdefault("devices", [])

    # ---------- audit ----------
    def audit(self, event: str, **fields: Any) -> None:
        entry = {"ts": int(self.now()), "event": event, **fields}
        if self.logger:
            self.logger.info("email-auth %s", json.dumps(entry))
        if self.audit_path:
            try:
                self.audit_path.parent.mkdir(parents=True, exist_ok=True)
                with self.audit_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry) + "\n")
            except Exception:
                pass

    # ---------- account setup (laptop / localhost only, enforced by server) ----------
    def setup_account(self, email: str, password: str) -> Dict[str, Any]:
        email = normalize_email(email)
        if not EMAIL_RE.match(email):
            raise AuthError(400, "That email does not look valid.")
        if len(password or "") < 8:
            raise AuthError(400, "Password must be at least 8 characters.")
        self.config["account"] = {
            "email": email,
            "password_hash": hash_password(password, self.iterations),
            "created_at": int(self.now()),
        }
        self.save_config(self.config)
        self.audit("account_setup", email=email)
        return self.account_status()

    def configure_smtp(self, host: str, port: int, username: str,
                       from_addr: str, use_tls: bool = True) -> Dict[str, Any]:
        """Store non-secret SMTP settings. The SMTP password is NEVER stored
        in config.json; it is read from RCONTROL_SMTP_PASSWORD at send time."""
        self.config["smtp"] = {
            "host": str(host or "").strip(),
            "port": int(port or 587),
            "username": str(username or "").strip(),
            "from": str(from_addr or "").strip(),
            "use_tls": bool(use_tls),
        }
        self.save_config(self.config)
        self.audit("smtp_configured", host=self.config["smtp"]["host"])
        return self.account_status()

    def smtp_configured(self) -> bool:
        smtp = self.config.get("smtp") or {}
        return bool(smtp.get("host") and smtp.get("from"))

    def account_status(self) -> Dict[str, Any]:
        account = self.config.get("account") or {}
        return {
            "configured": bool(account.get("email")),
            "email": account.get("email", ""),
            "smtp_configured": self.smtp_configured(),
            "smtp_password_env_set": bool(os.environ.get("RCONTROL_SMTP_PASSWORD")),
            "pending_count": len(self._live_pending()),
            "devices": self.list_devices(),
        }

    # ---------- rate limiting ----------
    def _check_rate(self, key: str) -> None:
        now = self.now()
        recent = [t for t in self._failures.get(key, []) if now - t < FAILED_WINDOW]
        self._failures[key] = recent
        if len(recent) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many failed attempts. Try again in a few minutes.")

    def _record_failure(self, key: str) -> None:
        self._failures.setdefault(key, []).append(self.now())

    # ---------- one-time code ----------
    def request_code(self, email: str, ip: str = "") -> Dict[str, Any]:
        """Always answers ok (no email enumeration). A code is only created
        when the email matches the account."""
        email = normalize_email(email)
        account = self.config.get("account") or {}
        delivery = "none"
        if account.get("email") and hmac.compare_digest(email, account["email"]):
            code = f"{secrets.randbelow(900000) + 100000}"
            entry = {
                "code_hash": _hash_secret(code),
                "expires_at": self.now() + CODE_TTL,
                "attempts": 0,
                "delivery": "laptop",
                "plain": code,  # memory only; shown on laptop if not emailed
            }
            if self.smtp_configured() and self._send_code_email(email, code):
                entry["delivery"] = "email"
                entry["plain"] = ""  # emailed code is not shown on the laptop
            self._codes[email] = entry
            delivery = entry["delivery"]
            self.audit("code_requested", email=email, delivery=delivery, ip=ip)
        return {"ok": True, "delivery": delivery, "expires_in": CODE_TTL}

    def _send_code_email(self, email: str, code: str) -> bool:
        if self._smtp_sender is not None:
            try:
                return bool(self._smtp_sender(email, code))
            except Exception:
                return False
        smtp = self.config.get("smtp") or {}
        msg = EmailMessage()
        msg["Subject"] = "R Control login code"
        msg["From"] = smtp.get("from", "")
        msg["To"] = email
        msg.set_content(
            f"Your R Control login code is {code}.\n"
            "It expires in 10 minutes. The device still needs approval "
            "on your laptop before it is paired.\n"
            "If you did not ask for this, ignore this email."
        )
        try:
            with smtplib.SMTP(str(smtp["host"]), int(smtp.get("port", 587)), timeout=15) as server:
                if smtp.get("use_tls", True):
                    server.starttls()
                password = os.environ.get("RCONTROL_SMTP_PASSWORD", "")
                if smtp.get("username") and password:
                    server.login(str(smtp["username"]), password)
                server.send_message(msg)
            return True
        except Exception as exc:
            if self.logger:
                self.logger.warning("email-auth SMTP send failed: %s", exc)
            return False

    def local_codes(self) -> List[Dict[str, Any]]:
        """Fallback codes to display on the laptop only (localhost API)."""
        now = self.now()
        out = []
        for email, entry in list(self._codes.items()):
            if entry["expires_at"] < now:
                del self._codes[email]
            elif entry.get("plain"):
                out.append({
                    "email": email,
                    "code": entry["plain"],
                    "expires_in": int(entry["expires_at"] - now),
                })
        return out

    # ---------- login -> pending approval ----------
    def login_password(self, email: str, password: str, device_name: str,
                       platform: str, ip: str = "") -> Dict[str, Any]:
        email = normalize_email(email)
        key = f"{ip}|{email}"
        self._check_rate(key)
        account = self.config.get("account") or {}
        ok = bool(
            account.get("email")
            and hmac.compare_digest(email, account["email"])
            and verify_password(password or "", account.get("password_hash") or {})
        )
        if not ok:
            self._record_failure(key)
            self.audit("login_failed", email=email, method="password", ip=ip)
            raise AuthError(401, "Email or password is wrong.")
        return self._create_pending(email, device_name, platform, "password", ip)

    def login_code(self, email: str, code: str, device_name: str,
                   platform: str, ip: str = "") -> Dict[str, Any]:
        email = normalize_email(email)
        key = f"{ip}|{email}"
        self._check_rate(key)
        entry = self._codes.get(email)
        ok = bool(
            entry
            and entry["expires_at"] >= self.now()
            and entry["attempts"] < MAX_CODE_ATTEMPTS
            and hmac.compare_digest(_hash_secret(str(code or "").strip()), entry["code_hash"])
        )
        if not ok:
            if entry:
                entry["attempts"] += 1
                if entry["attempts"] >= MAX_CODE_ATTEMPTS:
                    del self._codes[email]
            self._record_failure(key)
            self.audit("login_failed", email=email, method="code", ip=ip)
            raise AuthError(401, "Code is wrong or expired.")
        del self._codes[email]  # one-time: burn it
        return self._create_pending(email, device_name, platform, "code", ip)

    def _create_pending(self, email: str, device_name: str, platform: str,
                        method: str, ip: str) -> Dict[str, Any]:
        self._prune_pending()
        request_id = secrets.token_hex(4)  # short id the owner types in R bar
        while any(p["id"] == request_id for p in self.config["pending_logins"]):
            request_id = secrets.token_hex(4)
        claim_secret = secrets.token_urlsafe(32)
        entry = {
            "id": request_id,
            "email": email,
            "device_name": (str(device_name or "").strip() or "New device")[:60],
            "platform": (str(platform or "").strip() or "Unknown")[:30],
            "method": method,
            "ip": ip,
            "status": "pending",
            "claim_hash": _hash_secret(claim_secret),
            "created_at": int(self.now()),
            "expires_at": int(self.now() + PENDING_TTL),
            "device_id": "",
        }
        self.config["pending_logins"].append(entry)
        self.save_config(self.config)
        self.audit("login_pending", id=request_id, email=email,
                   device=entry["device_name"], platform=entry["platform"],
                   method=method, ip=ip)
        return {
            "ok": True,
            "status": "pending",
            "request_id": request_id,
            "claim_secret": claim_secret,
            "expires_in": PENDING_TTL,
            "message": "Approve this device on your laptop (R bar: pending, then approve "
                       + request_id + ").",
        }

    def _prune_pending(self) -> None:
        now = self.now()
        kept = []
        for p in self.config.get("pending_logins", []):
            if p.get("status") == "pending" and p.get("expires_at", 0) < now:
                self.audit("login_expired", id=p.get("id", ""))
                continue
            if p.get("status") in ("rejected", "claimed") and p.get("expires_at", 0) < now:
                continue
            kept.append(p)
        if len(kept) != len(self.config.get("pending_logins", [])):
            self.config["pending_logins"] = kept
            self.save_config(self.config)

    def _live_pending(self) -> List[Dict[str, Any]]:
        self._prune_pending()
        return [p for p in self.config.get("pending_logins", []) if p.get("status") == "pending"]

    def pending_list(self) -> List[Dict[str, Any]]:
        return [
            {k: p.get(k) for k in ("id", "email", "device_name", "platform",
                                    "method", "ip", "created_at", "expires_at")}
            for p in self._live_pending()
        ]

    def _find_pending(self, request_id: str) -> Dict[str, Any]:
        rid = str(request_id or "").strip().lower()
        self._prune_pending()
        matches = [p for p in self.config.get("pending_logins", [])
                   if p["id"] == rid or p["id"].startswith(rid)]
        live = [p for p in matches if p.get("status") == "pending"]
        if len(live) == 1:
            return live[0]
        if len(live) > 1:
            raise AuthError(400, "That id matches more than one request; type the full id.")
        raise AuthError(404, "No pending login with that id (it may have expired).")

    # ---------- approval (laptop / localhost only, enforced by server) ----------
    def approve(self, request_id: str) -> Dict[str, Any]:
        entry = self._find_pending(request_id)
        token = "rdev_" + secrets.token_urlsafe(32)
        device_id = "dev-" + secrets.token_hex(4)
        device = {
            "id": device_id,
            "name": entry["device_name"],
            "platform": entry["platform"],
            "email": entry["email"],
            "battery": 100,
            "connected": False,
            "auth": "email",
            "token_hash": _hash_secret(token),
            "approved_at": int(self.now()),
            "last_seen": 0,
        }
        self.config.setdefault("devices", []).append(device)
        entry["status"] = "approved"
        entry["device_id"] = device_id
        self._unclaimed_tokens[entry["id"]] = token  # memory only, claimed once
        self.save_config(self.config)
        self.audit("login_approved", id=entry["id"], device_id=device_id,
                   device=device["name"], email=entry["email"])
        return {"ok": True, "device": self._sanitize(device)}

    def reject(self, request_id: str) -> Dict[str, Any]:
        entry = self._find_pending(request_id)
        entry["status"] = "rejected"
        self.save_config(self.config)
        self.audit("login_rejected", id=entry["id"], device=entry["device_name"],
                   email=entry["email"])
        return {"ok": True, "id": entry["id"]}

    def login_status(self, request_id: str, claim_secret: str) -> Dict[str, Any]:
        rid = str(request_id or "").strip().lower()
        self._prune_pending()
        entry = next((p for p in self.config.get("pending_logins", []) if p["id"] == rid), None)
        if not entry or not hmac.compare_digest(
            _hash_secret(str(claim_secret or "")), entry.get("claim_hash", "")
        ):
            raise AuthError(404, "Unknown login request.")
        status = entry.get("status", "pending")
        if status == "pending" and entry.get("expires_at", 0) < self.now():
            status = "expired"
        result: Dict[str, Any] = {"ok": True, "status": status}
        if status == "approved":
            token = self._unclaimed_tokens.pop(entry["id"], "")
            if not token:
                # Server restarted between approval and claim: the token was
                # never stored in plaintext, so the device logs in again.
                result["status"] = "expired"
                result["message"] = "Approved, but the token was lost on restart. Log in again."
                entry["status"] = "claimed"
                self.save_config(self.config)
                return result
            entry["status"] = "claimed"
            self.save_config(self.config)
            result["token"] = token
            result["device_id"] = entry.get("device_id", "")
        return result

    # ---------- devices ----------
    @staticmethod
    def _sanitize(device: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in device.items() if k != "token_hash"}

    def list_devices(self) -> List[Dict[str, Any]]:
        return [self._sanitize(d) for d in self.config.get("devices", [])]

    def remove_device(self, device_ref: str) -> Dict[str, Any]:
        """Remove by id (or unique id prefix / exact name). Revokes its token."""
        ref = str(device_ref or "").strip()
        devices = self.config.get("devices", [])
        matches = [d for d in devices
                   if d.get("id") == ref or str(d.get("id", "")).startswith(ref)
                   or str(d.get("name", "")).lower() == ref.lower()]
        if not matches:
            raise AuthError(404, "No device with that id or name.")
        if len(matches) > 1 and not any(d.get("id") == ref for d in matches):
            raise AuthError(400, "That matches more than one device; use the full device id.")
        device = next((d for d in matches if d.get("id") == ref), matches[0])
        self.config["devices"] = [d for d in devices if d.get("id") != device.get("id")]
        if self.config.get("active_device_id") == device.get("id"):
            rest = self.config["devices"]
            self.config["active_device_id"] = rest[0]["id"] if rest else ""
        self.save_config(self.config)
        self.audit("device_removed", device_id=device.get("id", ""),
                   device=device.get("name", ""))
        return {"ok": True, "removed": self._sanitize(device),
                "devices": self.list_devices()}

    def verify_device_token(self, token: str) -> Optional[Dict[str, Any]]:
        token = str(token or "")
        if not token.startswith("rdev_"):
            return None
        digest = _hash_secret(token)
        for device in self.config.get("devices", []):
            stored = str(device.get("token_hash") or "")
            if stored and hmac.compare_digest(digest, stored):
                now = int(self.now())
                if now - int(device.get("last_seen") or 0) > 60:
                    device["last_seen"] = now
                    device["connected"] = True
                    self.save_config(self.config)
                return device
        return None
