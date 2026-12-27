"""
Phone control (laptop -> Android) + Wear OS companion channel for R Control.

Direction flip: until now the phone controlled the laptop. This module lets
the LAPTOP control an approved Android phone (Samsung Flip 5) and talk to a
Wear OS watch (Galaxy Watch 4). Security model — no silent control, ever:

1. Only an email-login APPROVED device can be controlled or can send watch
   commands. The legacy PIN is NOT accepted here: a PIN holder must not gain
   control of the phone. Auth = device token (`rdev_...`, SHA-256 hashed at
   rest by email_auth), checked on every request.
2. Double gate per capability: the laptop toggle (this module, default OFF)
   AND the phone-side toggle + Android system consent (MediaProjection
   dialog, Accessibility settings, Notification access settings) must all
   allow it. Either side saying no means no.
3. Master kill switch on the laptop (`phone kill` in the R bar) turns every
   capability off and drops queued commands instantly. The phone has its
   own kill switch + a persistent visible notification while its agent runs.
4. Commands originate ONLY from localhost (`/api/desktop/phone/*`, blocked
   for LAN callers by the server middleware). The phone long-polls for them;
   nothing on the LAN can inject a command.
5. Every command, toggle, watch approval and result is audit-logged
   (no tokens/passwords/clipboard text/file contents in the log).
6. Watch login-approval is OFF by default and stays laptop-only unless the
   owner explicitly enables `watch_approve` on the laptop; even then the
   watch must be an approved device and every approval is audit-logged.

Transport: HTTP long-poll (phone -> laptop), same LAN/Tailscale reachability
as the rest of R Control. Screen frames are JPEG POSTs relayed to the laptop
viewer page. No third-party service, no cloud.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# Capability -> commands it gates. Anything not listed is refused.
CAPABILITY_COMMANDS: Dict[str, List[str]] = {
    "screen": ["screen_start", "screen_stop", "screenshot"],
    "input": ["tap", "swipe", "long_press", "text", "key", "global"],
    "notifications": ["notif_list", "notif_reply", "notif_dismiss"],
    "files": ["file_list", "file_get", "file_put", "file_delete_installers"],
    "clipboard": ["clipboard_get", "clipboard_set"],
    "device": ["device_info", "find_phone", "lock_phone", "ring_stop", "app_list", "app_launch", "volume"],
}
COMMAND_CAPABILITY = {c: cap for cap, cmds in CAPABILITY_COMMANDS.items() for c in cmds}
CAPABILITIES = list(CAPABILITY_COMMANDS.keys())

MAX_FRAME_BYTES = 2 * 1024 * 1024       # one JPEG screen frame
MAX_FILE_B64_CHARS = 28 * 1024 * 1024   # ~20 MiB file, base64
MAX_TEXT_CHARS = 4000
COMMAND_TTL = 120                       # queued command expires
RESULT_KEEP = 50
EVENT_KEEP = 100
# Watch voice commands: read-only allowlist only. Anything else is queued
# for the owner to see on the laptop, never executed blindly.
WATCH_VOICE_ALLOWLIST = ("ssh status", "devices", "pending", "phone status",
                         "account", "attendance")


class PhoneControlError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class PhoneControl:
    """State + rules. Transport (FastAPI) lives in build_router()."""

    def __init__(self, state_path: Optional[Path] = None,
                 audit: Optional[Callable[[str], None]] = None,
                 now: Callable[[], float] = time.time):
        self.state_path = state_path
        self.audit = audit or (lambda msg: None)
        self.now = now
        # Laptop-side toggles. Everything OFF until the owner turns it on.
        self.toggles: Dict[str, bool] = {c: False for c in CAPABILITIES}
        self.watch_approve = False
        self._load()
        self.queues: Dict[str, List[Dict[str, Any]]] = {}   # device_id -> cmds
        self.results: Dict[str, Dict[str, Any]] = {}        # cmd_id -> result
        self.events: List[Dict[str, Any]] = []              # phone/watch events
        self.agents: Dict[str, Dict[str, Any]] = {}         # device_id -> hello
        self.frame: Optional[bytes] = None
        self.frame_at = 0.0
        self.frame_device = ""
        self._waiters: Dict[str, asyncio.Event] = {}

    # ---- persistence (toggles only; queues/frames are runtime state) ----
    def _load(self) -> None:
        if not self.state_path or not self.state_path.exists():
            return
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            for cap in CAPABILITIES:
                self.toggles[cap] = bool(data.get("toggles", {}).get(cap, False))
            self.watch_approve = bool(data.get("watch_approve", False))
        except Exception:
            pass  # corrupt state must fail closed: everything stays OFF

    def _save(self) -> None:
        if not self.state_path:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(
                {"toggles": self.toggles, "watch_approve": self.watch_approve},
                indent=2), encoding="utf-8")
        except Exception:
            pass

    # ---- toggles / kill switch (laptop only, enforced by router) ----
    def set_toggle(self, capability: str, on: bool) -> Dict[str, Any]:
        if capability == "watch_approve":
            self.watch_approve = bool(on)
            self._save()
            self.audit(f"phone-control watch_approve={'on' if on else 'off'}")
            return self.status()
        if capability not in self.toggles:
            raise PhoneControlError(400, f"Unknown capability: {capability}")
        self.toggles[capability] = bool(on)
        if not on:
            # Turning a capability off drops its queued commands too.
            for dev in self.queues:
                self.queues[dev] = [c for c in self.queues[dev]
                                    if COMMAND_CAPABILITY.get(c["type"]) != capability]
            if capability == "screen":
                self.frame = None
        self._save()
        self.audit(f"phone-control toggle {capability}={'on' if on else 'off'}")
        return self.status()

    def kill_switch(self) -> Dict[str, Any]:
        for cap in self.toggles:
            self.toggles[cap] = False
        self.watch_approve = False
        self.queues.clear()
        self.frame = None
        self._save()
        self.audit("phone-control KILL SWITCH: all capabilities off, queues dropped")
        return self.status()

    def status(self) -> Dict[str, Any]:
        return {
            "toggles": dict(self.toggles),
            "watch_approve": self.watch_approve,
            "capabilities": {c: CAPABILITY_COMMANDS[c] for c in CAPABILITIES},
            "agents": [
                {"device_id": d, "name": a.get("name", ""), "platform": a.get("platform", ""),
                 "phone_toggles": a.get("phone_toggles", {}),
                 "permissions": a.get("permissions", {}),
                 "battery": a.get("battery"), "last_seen": a.get("last_seen", 0),
                 "queued": len(self.queues.get(d, []))}
                for d, a in self.agents.items()],
            "frame_age_s": round(self.now() - self.frame_at, 1) if self.frame else None,
            "events": self.events[-20:],
        }

    # ---- commands (laptop -> phone) ----
    def queue_command(self, device_id: str, cmd_type: str,
                      params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        cap = COMMAND_CAPABILITY.get(cmd_type)
        if cap is None:
            raise PhoneControlError(400, f"Unknown command: {cmd_type}")
        if not self.toggles[cap]:
            raise PhoneControlError(
                403, f"Capability '{cap}' is OFF on the laptop. "
                     f"R bar: phone {cap} on")
        params = dict(params or {})
        if cmd_type == "file_put" and len(str(params.get("data_b64", ""))) > MAX_FILE_B64_CHARS:
            raise PhoneControlError(413, "File too large (max ~20 MiB).")
        if cmd_type in ("text", "clipboard_set", "notif_reply"):
            params["text"] = str(params.get("text", ""))[:MAX_TEXT_CHARS]
        cmd = {"id": secrets.token_hex(6), "type": cmd_type, "params": params,
               "queued_at": self.now()}
        self.queues.setdefault(device_id, []).append(cmd)
        waiter = self._waiters.get(device_id)
        if waiter:
            waiter.set()
        self.audit(f"phone-control command {cmd_type} -> device {device_id} (id {cmd['id']})")
        return {"ok": True, "command_id": cmd["id"], "type": cmd_type}

    def poll_commands(self, device_id: str) -> List[Dict[str, Any]]:
        now = self.now()
        cmds = [c for c in self.queues.pop(device_id, [])
                if now - c["queued_at"] <= COMMAND_TTL
                and self.toggles[COMMAND_CAPABILITY[c["type"]]]]
        return cmds

    def record_result(self, device_id: str, result: Dict[str, Any]) -> None:
        cmd_id = str(result.get("command_id", ""))
        safe = {k: v for k, v in result.items()
                if k not in ("data_b64",)}  # file bytes: keep, but flag separately
        if "data_b64" in result:
            if len(str(result["data_b64"])) > MAX_FILE_B64_CHARS:
                safe = {"command_id": cmd_id, "ok": False,
                        "error": "File too large (max ~20 MiB)."}
            else:
                safe["data_b64"] = result["data_b64"]
        safe["device_id"] = device_id
        safe["at"] = self.now()
        self.results[cmd_id] = safe
        while len(self.results) > RESULT_KEEP:
            self.results.pop(next(iter(self.results)))
        self.audit(f"phone-control result {cmd_id} ok={bool(result.get('ok'))} "
                   f"from device {device_id}")

    def get_result(self, command_id: str) -> Optional[Dict[str, Any]]:
        return self.results.get(command_id)

    # ---- phone agent hello / events / frames ----
    def agent_hello(self, device: Dict[str, Any], info: Dict[str, Any]) -> Dict[str, Any]:
        device_id = str(device.get("id", ""))
        self.agents[device_id] = {
            "name": device.get("name", ""), "platform": device.get("platform", ""),
            "phone_toggles": info.get("phone_toggles", {}),
            "permissions": info.get("permissions", {}),
            "battery": info.get("battery"), "model": info.get("model", ""),
            "last_seen": self.now(),
        }
        return {"ok": True, "laptop_toggles": dict(self.toggles)}

    def record_event(self, device: Dict[str, Any], event: Dict[str, Any]) -> None:
        kind = str(event.get("kind", "event"))[:40]
        # Notification content only flows if the laptop toggle allows it.
        if kind == "notification" and not self.toggles["notifications"]:
            return
        entry = {"kind": kind, "device_id": str(device.get("id", "")),
                 "device_name": device.get("name", ""), "at": self.now(),
                 "data": {k: v for k, v in event.items() if k != "kind"}}
        self.events.append(entry)
        self.events = self.events[-EVENT_KEEP:]
        self.audit(f"phone-control event {kind} from device {entry['device_id']}")

    def set_frame(self, device_id: str, jpeg: bytes) -> None:
        if not self.toggles["screen"]:
            raise PhoneControlError(403, "Screen capability is OFF on the laptop.")
        if len(jpeg) > MAX_FRAME_BYTES or not jpeg.startswith(b"\xff\xd8"):
            raise PhoneControlError(400, "Frame must be a JPEG under 2 MiB.")
        self.frame, self.frame_at, self.frame_device = jpeg, self.now(), device_id

    # ---- watch ----
    def watch_voice(self, device: Dict[str, Any], text: str) -> Dict[str, Any]:
        said = " ".join(str(text or "").strip().lower().split())[:200]
        allowed = any(said == a or said.startswith(a + " ") for a in WATCH_VOICE_ALLOWLIST)
        self.record_event(device, {"kind": "watch_voice", "text": said,
                                   "allowlisted": allowed})
        return {"ok": True, "allowlisted": allowed,
                "message": ("Command laptop par mokli didho 👍🏻" if allowed else
                            "Aa command laptop par batavis bhai, sidho run nahi karu "
                            "(safety). R bar ma joi ne confirm karje.")}


def build_router(pc: PhoneControl, email_auth: Any, logger: Any = None):
    """FastAPI router. Device endpoints need an approved device token;
    /api/desktop/phone/* is localhost-only via server middleware."""
    from fastapi import APIRouter, Body, HTTPException, Query, Request
    from fastapi.responses import JSONResponse, Response

    router = APIRouter()

    def require_device(token: str) -> Dict[str, Any]:
        # Deliberately NOT credential_ok(): the legacy PIN must not control
        # the phone or speak for the watch. Approved device token only.
        device = email_auth.verify_device_token(str(token or ""))
        if device is None:
            raise HTTPException(status_code=401,
                                detail="Approved device token required "
                                       "(email login + laptop approval).")
        return device

    def fail(e: PhoneControlError):
        raise HTTPException(status_code=e.status, detail=e.message)

    # ---- phone agent side (LAN, device token) ----
    @router.post("/api/phone/hello")
    async def phone_hello(payload: Dict[str, Any] = Body(...),
                          pin: str = Query(...)):
        return pc.agent_hello(require_device(pin), payload)

    @router.get("/api/phone/poll")
    async def phone_poll(pin: str = Query(...), wait: int = Query(20)):
        device = require_device(pin)
        device_id = str(device.get("id", ""))
        cmds = pc.poll_commands(device_id)
        if not cmds and wait > 0:
            waiter = pc._waiters.setdefault(device_id, asyncio.Event())
            waiter.clear()
            try:
                await asyncio.wait_for(waiter.wait(), timeout=min(wait, 25))
            except asyncio.TimeoutError:
                pass
            cmds = pc.poll_commands(device_id)
        if device_id in pc.agents:
            pc.agents[device_id]["last_seen"] = pc.now()
        return {"commands": cmds, "laptop_toggles": dict(pc.toggles)}

    @router.post("/api/phone/result")
    async def phone_result(payload: Dict[str, Any] = Body(...),
                           pin: str = Query(...)):
        device = require_device(pin)
        pc.record_result(str(device.get("id", "")), payload)
        return {"ok": True}

    @router.post("/api/phone/event")
    async def phone_event(payload: Dict[str, Any] = Body(...),
                          pin: str = Query(...)):
        device = require_device(pin)
        pc.record_event(device, payload)
        return {"ok": True}

    @router.post("/api/phone/frame")
    async def phone_frame(request: Request, pin: str = Query(...)):
        device = require_device(pin)
        body = await request.body()
        try:
            pc.set_frame(str(device.get("id", "")), body)
        except PhoneControlError as e:
            fail(e)
        return {"ok": True}

    # ---- watch side (LAN, device token) ----
    @router.get("/api/phone/watch/notifications")
    async def watch_notifications(pin: str = Query(...), since: float = Query(0)):
        require_device(pin)
        items = [e for e in pc.events if e["at"] > since
                 and e["kind"] in ("r_message", "pending_login", "notification")]
        return {"items": items[-20:], "now": pc.now()}

    @router.post("/api/phone/watch/voice")
    async def watch_voice(payload: Dict[str, Any] = Body(...),
                          pin: str = Query(...)):
        device = require_device(pin)
        return pc.watch_voice(device, str(payload.get("text", "")))

    @router.post("/api/phone/watch/approve")
    async def watch_approve(payload: Dict[str, Any] = Body(...),
                            pin: str = Query(...)):
        device = require_device(pin)
        if not pc.watch_approve:
            raise HTTPException(
                status_code=403,
                detail="Watch approval is OFF. Approval laptop par j thase "
                       "(R bar: pending / approve <id>).")
        request_id = str(payload.get("request_id", ""))
        try:
            result = email_auth.approve(request_id)
        except Exception as e:  # AuthError carries status/message
            raise HTTPException(status_code=getattr(e, "status", 400),
                                detail=getattr(e, "message", str(e)))
        pc.audit(f"phone-control WATCH APPROVAL of login {request_id} "
                 f"by device {device.get('id')}")
        return {"ok": True, "approved": result}

    # ---- laptop side (localhost only via middleware) ----
    @router.get("/api/desktop/phone/status")
    async def desktop_phone_status():
        return pc.status()

    @router.post("/api/desktop/phone/toggle")
    async def desktop_phone_toggle(payload: Dict[str, Any] = Body(...)):
        try:
            return pc.set_toggle(str(payload.get("capability", "")),
                                 bool(payload.get("on")))
        except PhoneControlError as e:
            fail(e)

    @router.post("/api/desktop/phone/kill")
    async def desktop_phone_kill():
        return pc.kill_switch()

    @router.post("/api/desktop/phone/command")
    async def desktop_phone_command(payload: Dict[str, Any] = Body(...)):
        device_id = str(payload.get("device_id", ""))
        if not device_id:
            # Convenience: if exactly one agent is connected, use it.
            if len(pc.agents) == 1:
                device_id = next(iter(pc.agents))
            else:
                raise HTTPException(status_code=400,
                                    detail="device_id required (phone status joi le).")
        try:
            return pc.queue_command(device_id, str(payload.get("type", "")),
                                    payload.get("params") or {})
        except PhoneControlError as e:
            fail(e)

    @router.get("/api/desktop/phone/result/{command_id}")
    async def desktop_phone_result(command_id: str):
        result = pc.get_result(command_id)
        if result is None:
            return JSONResponse({"pending": True}, status_code=202)
        return result

    @router.get("/api/desktop/phone/frame.jpg")
    async def desktop_phone_frame():
        if not pc.frame:
            raise HTTPException(status_code=404, detail="No screen frame yet.")
        return Response(content=pc.frame, media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"})

    @router.post("/api/desktop/phone/message")
    async def desktop_phone_message(payload: Dict[str, Any] = Body(...)):
        """R -> watch/phone notification (shown on watch, vibrates)."""
        pc.events.append({"kind": "r_message", "device_id": "laptop",
                          "device_name": "R", "at": pc.now(),
                          "data": {"text": str(payload.get("text", ""))[:500]}})
        pc.events = pc.events[-EVENT_KEEP:]
        return {"ok": True}

    return router
