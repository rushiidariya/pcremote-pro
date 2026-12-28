#!/usr/bin/env python3
"""R Fast Harness — Skydive-like local loop for R (2026-12-28).

Why: Muse's old path round-tripped VM -> Tailscale -> SSH -> PowerShell
per action and took a full screenshot per decision. Skydive is fast because
the harness lives inside the computer and streams the screen continuously.
This service is that local harness for R:

- ONE persistent TCP connection, newline-JSON, token-authenticated.
- Batched action sequences executed locally (move/click/drag/type/key/
  hotkey/scroll/wait/wait_change) with no process spawn per action.
- Frame-on-demand (JPEG, logical 1280x720) + dirty-region report +
  wait-until-screen-changes primitive, so sequences never sleep blindly.
- ONE coordinate space end-to-end: logical 1280x720 (what frames show).
  Conversion to physical pixels happens here, once. This fixes the old
  DPI mismatch (screenshots 1280x720 vs R input 1920x1080).

Safety (standing rules): actions are executed THROUGH the existing gated
R-input service (localhost /api/desktop/r-input/*), so default-OFF
("R control on"), visible indicator, Esc stop, physical-input watchdog
pause, rate limit and content-free audit all keep applying. This harness
adds no new input path around that gate. It binds only localhost and the
Tailscale interface, requires a per-install token on every request, never
logs typed text, and cannot touch UAC/secure desktop (Windows blocks it).
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import http.client
import io
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path

PORT = 28766
LOGICAL_W, LOGICAL_H = 1280, 720
APPDATA = Path(os.environ.get("APPDATA", Path.home()))
RDIR = APPDATA / "RControl"
TOKEN_FILE = RDIR / "r_fast_token.txt"
R_INPUT_TOKEN_FILE = RDIR / "r_input_token.txt"
AUDIT_FILE = RDIR / "r_fast_audit.log"
MAX_BATCH = 200
MAX_TEXT = 2000

user32 = ctypes.windll.user32
try:
    user32.SetProcessDPIAware()
except Exception:
    pass


def physical_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def to_physical(x, y):
    pw, ph = physical_size()
    return (round(float(x) * pw / LOGICAL_W),
            round(float(y) * ph / LOGICAL_H))


def cursor_logical():
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    pw, ph = physical_size()
    return [round(p.x * LOGICAL_W / pw), round(p.y * LOGICAL_H / ph)]


def fg_title():
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def audit(msg):
    try:
        RDIR.mkdir(parents=True, exist_ok=True)
        with open(AUDIT_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


class RInputClient:
    """Persistent localhost HTTP to the gated R-input service."""

    def __init__(self):
        self.conn = None
        self.lock = threading.Lock()
        self._tok = None
        self._status_cache = (0.0, {"enabled": False})

    def _token(self):
        if self._tok is None:
            self._tok = R_INPUT_TOKEN_FILE.read_text(
                encoding="utf-8").strip()
        return self._tok

    def call(self, payload):
        with self.lock:
            for attempt in (1, 2):
                try:
                    if self.conn is None:
                        self.conn = http.client.HTTPConnection(
                            "127.0.0.1", 8765, timeout=10)
                    body = json.dumps(payload).encode()
                    self.conn.request(
                        "POST", "/api/desktop/r-input/action", body,
                        {"Content-Type": "application/json",
                         "x-r-input-token": self._token()})
                    resp = self.conn.getresponse()
                    data = resp.read()
                    out = json.loads(data or b"{}")
                    out["_http"] = resp.status
                    return out
                except Exception as e:
                    self.conn = None
                    if attempt == 2:
                        return {"ok": False, "error": f"r-input unreachable: {e}"}
        return {"ok": False, "error": "unreachable"}

    def status(self, max_age=1.0):
        now = time.time()
        ts, cached = self._status_cache
        if now - ts < max_age:
            return cached
        with self.lock:
            try:
                c = http.client.HTTPConnection("127.0.0.1", 8765, timeout=5)
                c.request("GET", "/api/desktop/r-input/status")
                r = c.getresponse()
                out = json.loads(r.read() or b"{}")
            except Exception as e:
                out = {"enabled": False, "error": str(e)}
        self._status_cache = (now, out)
        return out

    def invalidate_status(self):
        self._status_cache = (0.0, {"enabled": False})


class Screen:
    """mss capture + dirty regions + wait-for-change."""

    def __init__(self):
        import mss
        from PIL import Image
        self.mss_mod = mss
        self.Image = Image
        self._sct = None
        self._prev_small = None
        self.seq = 0
        self.lock = threading.Lock()
        self._dx = None
        self._dx_failed = False
        self._last_img = None
        self.capture_backend = "mss"

    def _grab_dxgi(self):
        """DXGI desktop duplication via dxcam: ~12ms vs mss ~73ms."""
        if self._dx is None:
            import dxcam
            self._dx = dxcam.create(output_color="BGRA",
                                    processor_backend="numpy")
            self.capture_backend = "dxgi"
        arr = self._dx.grab()
        if arr is None:  # no new frame since last acquire
            return self._last_img
        img = self.Image.frombytes(
            "RGB", (arr.shape[1], arr.shape[0]),
            arr.tobytes(), "raw", "BGRX")
        self._last_img = img
        return img

    def _grab(self):
        if not self._dx_failed:
            try:
                img = self._grab_dxgi()
                if img is not None:
                    return img
            except Exception:
                self._dx_failed = True
                self._dx = None
                self.capture_backend = "mss"
                audit("dxgi capture failed, mss fallback")
        last = None
        for attempt in range(3):
            try:
                if self._sct is None:
                    self._sct = self.mss_mod.mss()
                mon = self._sct.monitors[1] if len(self._sct.monitors) > 1 \
                    else self._sct.monitors[0]
                raw = self._sct.grab(mon)
                return self.Image.frombytes(
                    "RGB", raw.size, raw.bgra, "raw", "BGRX")
            except Exception as e:  # BitBlt flake: fresh context, retry
                last = e
                try:
                    self._sct.close()
                except Exception:
                    pass
                self._sct = None
                time.sleep(0.05)
        raise last

    def _small_gray(self, img):
        # reduce() is a fast box filter; full resize of 1920px was costly.
        return img.reduce(6).convert("L").resize((160, 90))

    def _dirty_rects(self, small):
        """Changed blocks vs previous frame, in logical coords."""
        if self._prev_small is None:
            self._prev_small = small
            return [[0, 0, LOGICAL_W, LOGICAL_H]]
        a = list(self._prev_small.getdata())
        b = list(small.getdata())
        self._prev_small = small
        rects = []
        bw, bh = LOGICAL_W // 16, LOGICAL_H // 9
        for by in range(9):
            run = None
            for bx in range(17):
                changed = False
                if bx < 16:
                    for yy in range(by * 10, by * 10 + 10, 2):
                        row = yy * 160
                        for xx in range(bx * 10, bx * 10 + 10, 2):
                            if abs(a[row + xx] - b[row + xx]) > 18:
                                changed = True
                                break
                        if changed:
                            break
                if changed and run is None:
                    run = bx
                if not changed and run is not None:
                    rects.append([run * bw, by * bh, (bx - run) * bw, bh])
                    run = None
        return rects

    def frame(self, quality=40, width=640, binary=False, tiles=False):
        with self.lock:
            t0 = time.perf_counter()
            img = self._grab()
            small = self._small_gray(img)
            rects = self._dirty_rects(small)
            width = max(320, min(int(width), 1280))
            height = round(width * LOGICAL_H / LOGICAL_W)
            # reduce(2) first (1920->960 fast), then exact resize.
            logical = img.reduce(2).resize(
                (width, height), self.Image.Resampling.BILINEAR)
            self.seq += 1
            out = {
                "ok": True, "seq": self.seq, "ts": time.time(),
                "w": width, "h": height,
                "logical_w": LOGICAL_W, "logical_h": LOGICAL_H,
                "cursor": cursor_logical(), "fg": fg_title(),
                "dirty": rects, "backend": self.capture_backend,
            }
            dirty_area = sum(r[2] * r[3] for r in rects)
            if tiles and rects and dirty_area < 0.55 * LOGICAL_W * LOGICAL_H:
                # Send only changed tiles (logical coords), JPEG each.
                sx, sy = width / LOGICAL_W, height / LOGICAL_H
                payload = b""
                tile_meta = []
                for (x, y, w, h) in rects:
                    crop = logical.crop((int(x * sx), int(y * sy),
                                         int((x + w) * sx),
                                         int((y + h) * sy)))
                    buf = io.BytesIO()
                    crop.save(buf, format="JPEG", quality=quality)
                    data = buf.getvalue()
                    tile_meta.append({"x": x, "y": y, "w": w, "h": h,
                                      "len": len(data)})
                    payload += data
                out["tiles"] = tile_meta
                out["jpeg_bytes"] = len(payload)
                out["capture_ms"] = round(
                    (time.perf_counter() - t0) * 1000, 1)
                if binary:
                    out["_payload"] = payload
                else:
                    out["tiles_b64"] = base64.b64encode(payload).decode()
                return out
            buf = io.BytesIO()
            logical.save(buf, format="JPEG", quality=quality)
            data = buf.getvalue()
            out["jpeg_bytes"] = len(data)
            out["capture_ms"] = round((time.perf_counter() - t0) * 1000, 1)
            if binary:
                out["_payload"] = data
            else:
                out["jpeg_b64"] = base64.b64encode(data).decode()
            return out

    def wait_change(self, timeout_ms=5000, threshold=6.0):
        """Block until screen visibly changes; return elapsed + dirty."""
        deadline = time.perf_counter() + min(timeout_ms, 30000) / 1000
        with self.lock:
            base = list(self._small_gray(self._grab()).getdata())
        t0 = time.perf_counter()
        while time.perf_counter() < deadline:
            time.sleep(0.008)
            with self.lock:
                small = self._small_gray(self._grab())
            cur = list(small.getdata())
            diff = sum(abs(x - y) for x, y in zip(base, cur)) / len(base)
            if diff > threshold:
                with self.lock:
                    rects = self._dirty_rects(small)
                return {"ok": True, "changed": True,
                        "elapsed_ms": round((time.perf_counter() - t0) * 1000),
                        "dirty": rects}
        return {"ok": True, "changed": False,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000)}


class Harness:
    def __init__(self):
        self.rin = RInputClient()
        self.screen = Screen()
        self.actions_done = 0
        self._brain = None
        # Pre-warm UIA COM in background: first intent otherwise pays
        # ~2.5s cold-start; warm find is ~110ms.
        threading.Thread(target=self._warm_brain, daemon=True).start()

    def _warm_brain(self):
        try:
            self.brain.finder._ensure()
            audit("local brain UIA warmed")
        except Exception:
            pass

    @property
    def brain(self):
        if self._brain is None:
            from r_local_brain import LocalBrain
            self._brain = LocalBrain(self, RDIR)
        return self._brain

    def _action_payload(self, a):
        kind = a.get("do")
        if kind == "move":
            x, y = to_physical(a["x"], a["y"])
            return {"action": "cursor_move", "x": x, "y": y}
        if kind == "click":
            p = {"action": "cursor_click",
                 "button": a.get("button", "left"),
                 "double": bool(a.get("double"))}
            if "x" in a:
                p["x"], p["y"] = to_physical(a["x"], a["y"])
            return p
        if kind == "drag":
            x1, y1 = to_physical(a["x1"], a["y1"])
            x2, y2 = to_physical(a["x2"], a["y2"])
            return {"action": "cursor_drag", "x1": x1, "y1": y1,
                    "x2": x2, "y2": y2}
        if kind == "scroll":
            return {"action": "scroll", "dx": int(a.get("dx", 0)),
                    "dy": int(a.get("dy", 0))}
        if kind == "type":
            text = str(a.get("text", ""))[:MAX_TEXT]
            return {"action": "type", "text": text}
        if kind == "key":
            return {"action": "key", "key": str(a["key"]).lower()}
        if kind == "hotkey":
            return {"action": "hotkey",
                    "keys": [str(k).lower() for k in a["keys"]]}
        raise ValueError(f"unknown action {kind}")

    def batch(self, actions, return_frame=False, quality=40,
              width=640, binary=False, tiles=False):
        if len(actions) > MAX_BATCH:
            return {"ok": False, "error": f"batch > {MAX_BATCH}"}
        st = self.rin.status()
        if not st.get("enabled"):
            return {"ok": False, "error": "R control OFF chhe. "
                    "Pehla \"R control on\" ke.", "status": st}
        results = []
        t0 = time.perf_counter()
        for a in actions:
            kind = a.get("do")
            ta = time.perf_counter()
            if kind == "wait":
                time.sleep(min(int(a.get("ms", 0)), 10000) / 1000)
                r = {"ok": True}
            elif kind == "wait_change":
                r = self.screen.wait_change(
                    int(a.get("timeout_ms", 5000)),
                    float(a.get("threshold", 6.0)))
            else:
                payload = self._action_payload(a)
                r = self.rin.call(payload)
                audit(f"batch {kind} ok={r.get('ok')}"
                      + (f" len={len(str(a.get('text','')))}"
                         if kind == "type" else ""))
                if not r.get("ok"):
                    results.append({"do": kind, "ok": False,
                                    "error": r.get("error") or r.get("detail")})
                    break
            self.actions_done += 1
            results.append({"do": kind, "ok": True,
                            "ms": round((time.perf_counter() - ta) * 1000, 1),
                            **({k: r[k] for k in ("changed", "elapsed_ms")
                                if k in r})})
        out = {"ok": all(r["ok"] for r in results), "results": results,
               "batch_ms": round((time.perf_counter() - t0) * 1000, 1),
               "cursor": cursor_logical(), "fg": fg_title()}
        if return_frame:
            fr = self.screen.frame(quality, width, binary, tiles)
            if "_payload" in fr:
                out["_payload"] = fr.pop("_payload")
            out["frame"] = fr
        return out

    def handle(self, req):
        op = req.get("op")
        if op == "pong":
            # Minimal: measures true network floor, no status HTTP.
            return {"ok": True, "pong": True, "ts": time.time()}
        if op == "ping":
            out = {"ok": True, "pong": True, "ts": time.time(),
                   "cursor": cursor_logical(), "fg": fg_title(),
                   "physical": list(physical_size()),
                   "logical": [LOGICAL_W, LOGICAL_H],
                   "actions_done": self.actions_done}
            if req.get("status"):
                out["r_input"] = self.rin.status()
            return out
        if op == "status":
            return {"ok": True, "r_input": self.rin.status(max_age=0),
                    "cursor": cursor_logical(), "fg": fg_title()}
        if op == "enable":
            r = self.rin.call({"action": "enable"})
            self.rin.invalidate_status()
            audit("enable via fast harness")
            return r
        if op == "disable":
            r = self.rin.call({"action": "disable"})
            self.rin.invalidate_status()
            audit("disable via fast harness")
            return r
        if op == "frame":
            return self.screen.frame(int(req.get("quality", 40)),
                                     int(req.get("width", 640)),
                                     bool(req.get("binary")),
                                     bool(req.get("tiles")))
        if op == "wait_change":
            return self.screen.wait_change(
                int(req.get("timeout_ms", 5000)),
                float(req.get("threshold", 6.0)))
        if op == "batch":
            return self.batch(req.get("actions", []),
                              bool(req.get("return_frame")),
                              int(req.get("quality", 40)),
                              int(req.get("width", 640)),
                              bool(req.get("binary")),
                              bool(req.get("tiles")))
        if op == "intent":
            # R local decision loop: one intent in, local see-decide-act.
            # Read-only intents (find/windows) need no gate, like frame.
            # Action intents go through the same default-OFF gate.
            kind = req.get("intent", "")
            if kind not in ("find", "windows"):
                st = self.rin.status()
                if not st.get("enabled"):
                    return {"ok": False,
                            "error": "R control OFF chhe. "
                                     "Pehla \"R control on\" ke.",
                            "status": st}
            audit(f"intent {kind} target={str(req.get('target',''))[:60]}")
            return self.brain.intent(req)
        return {"ok": False, "error": f"unknown op {op}"}


def get_token():
    RDIR.mkdir(parents=True, exist_ok=True)
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text(encoding="utf-8").strip()
    token = secrets.token_hex(24)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    return token


def send_resp(conn, resp):
    payload = resp.pop("_payload", None)
    if payload is not None:
        resp["payload_len"] = len(payload)
        conn.sendall((json.dumps(resp) + "\n").encode() + payload)
    else:
        conn.sendall((json.dumps(resp) + "\n").encode())


def serve_one(conn, harness, token):
    try:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        f = conn.makefile("rb")
        for line in f:
            if not line.strip():
                continue
            try:
                req = json.loads(line)
                if not hmac.compare_digest(str(req.get("token", "")), token):
                    send_resp(conn, {"ok": False, "error": "bad token"})
                    continue
                if req.get("op") == "batch" and req.get("ack_first") \
                        and req.get("return_frame"):
                    # Ack the actions immediately; frame follows as a
                    # second message so click latency is not frame-bound.
                    ack = harness.batch(req.get("actions", []), False)
                    ack["ack"] = True
                    send_resp(conn, ack)
                    fr = harness.screen.frame(
                        int(req.get("quality", 40)),
                        int(req.get("width", 640)),
                        bool(req.get("binary")), bool(req.get("tiles")))
                    fr["frame_msg"] = True
                    send_resp(conn, fr)
                    continue
                send_resp(conn, harness.handle(req))
            except Exception as e:
                try:
                    send_resp(conn, {"ok": False, "error": str(e)})
                except Exception:
                    break
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass


def bind_addrs():
    addrs = ["127.0.0.1"]
    # Tailscale interface only (100.64.0.0/10), never LAN/WAN.
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None,
                                       socket.AF_INET):
            ip = info[4][0]
            if ip.startswith("100."):
                addrs.append(ip)
    except Exception:
        pass
    return sorted(set(addrs))


def main():
    token = get_token()
    harness = Harness()
    servers = []
    for addr in bind_addrs():
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((addr, PORT))
        srv.listen(8)
        servers.append(srv)
        audit(f"listening {addr}:{PORT}")
        print(f"R Fast Harness listening {addr}:{PORT}", flush=True)

    def accept_loop(srv):
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=serve_one, args=(conn, harness, token),
                             daemon=True).start()

    threads = [threading.Thread(target=accept_loop, args=(s,), daemon=True)
               for s in servers]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


if __name__ == "__main__":
    main()
