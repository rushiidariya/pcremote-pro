#!/usr/bin/env python3
"""R local decision loop — see-decide-act on the laptop (2026-12-28).

Muse sends ONE intent; R decides locally, removing the relay round-trip
(~244ms floor via NYC DERP) from every step. Laptop-local loop measured
105ms in V2, so each decision cycle here targets <200ms.

Routes, in order, with different-route retry (never repeat a failed one):
  1. UI Automation exact-name FindFirst in the target window
     (~110-130ms even in Word; server-side search).
  2. UI Automation bounded name-contains walk (node/time budget).
  3. Learned coordinates from a previous success in the same window.
  4. Template image match (numpy) if a template is supplied.
Click only at confidence >= 0.75; otherwise report not-found so Muse
decides. No OCR (none installed/free offline here), no paid APIs, no
third-party dependence: UIA is Windows itself, comtypes already present.

Safety: this module never invents goals. It executes only intents sent
by Muse/Rushi, through the same gated R-input service (default OFF,
indicator, Esc, physical-input pause, rate limit, content-free audit).
Window actions are gated by the harness checking enabled first.
Close needs explicit confirm=true. Typed text is never logged/learned.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import time
from pathlib import Path

user32 = ctypes.windll.user32
LOGICAL_W, LOGICAL_H = 1280, 720
CLICK_THRESHOLD = 0.75


def _phys():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def _to_logical(x, y):
    pw, ph = _phys()
    return round(x * LOGICAL_W / pw), round(y * LOGICAL_H / ph)


def _to_physical(x, y):
    pw, ph = _phys()
    return round(x * pw / LOGICAL_W), round(y * ph / LOGICAL_H)


# ---------------- windows ----------------

def list_windows():
    out = []
    fg = user32.GetForegroundWindow()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n == 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if not title:
            return True
        rect = wt.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        lx, ly = _to_logical(rect.left, rect.top)
        rx, ry = _to_logical(rect.right, rect.bottom)
        out.append({"hwnd": int(hwnd), "title": title,
                    "rect": [lx, ly, rx - lx, ry - ly],
                    "fg": hwnd == fg,
                    "minimised": bool(user32.IsIconic(hwnd)),
                    "maximised": bool(user32.IsZoomed(hwnd))})
        return True

    user32.EnumWindows(cb, 0)
    return out


def find_window(app):
    app_l = (app or "").lower()
    wins = list_windows()
    exact = [w for w in wins if w["title"].lower() == app_l]
    if exact:
        return exact[0], wins
    part = [w for w in wins if app_l in w["title"].lower()]
    if part:
        # foreground first, then shortest title (closest match)
        part.sort(key=lambda w: (not w["fg"], len(w["title"])))
        return part[0], wins
    return None, wins


SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9
WM_CLOSE = 0x0010


def window_action(action, app, confirm=False):
    win, wins = find_window(app)
    if not win:
        return {"ok": False, "error": f"window not found: {app}",
                "windows": [w["title"] for w in wins][:12]}
    hwnd = win["hwnd"]
    if action == "minimise":
        user32.ShowWindow(hwnd, SW_MINIMIZE)
    elif action == "maximise":
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        user32.ShowWindow(hwnd, SW_MAXIMIZE)
    elif action == "restore":
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    elif action == "focus":
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    elif action == "close":
        if not confirm:
            return {"ok": False, "error": "close needs confirm=true",
                    "window": win["title"]}
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    else:
        return {"ok": False, "error": f"unknown window action {action}"}
    time.sleep(0.05)
    after, _ = find_window(app)
    return {"ok": True, "window": win["title"],
            "state": ({"minimised": after["minimised"],
                       "maximised": after["maximised"],
                       "fg": after["fg"]} if after else "gone")}


# ---------------- UI Automation ----------------

class UIAFinder:
    """Exact-name first (fast), bounded contains walk second."""

    def __init__(self):
        self._uia = None
        self._UIA = None

    def _ensure(self):
        if self._uia is not None:
            return True
        try:
            import comtypes
            comtypes.CoInitialize()
            import comtypes.client
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIA
            self._UIA = UIA
            self._uia = comtypes.client.CreateObject(
                UIA.CUIAutomation, interface=UIA.IUIAutomation)
            return True
        except Exception:
            return False

    def _elem_info(self, el, confidence, route):
        r = el.CurrentBoundingRectangle
        cx, cy = _to_logical((r.left + r.right) // 2,
                             (r.top + r.bottom) // 2)
        lx, ly = _to_logical(r.left, r.top)
        rx, ry = _to_logical(r.right, r.bottom)
        return {"found": True, "name": el.CurrentName,
                "control_type": int(el.CurrentControlType),
                "x": cx, "y": cy, "rect": [lx, ly, rx - lx, ry - ly],
                "enabled": bool(el.CurrentIsEnabled),
                "offscreen": bool(el.CurrentIsOffscreen),
                "confidence": confidence, "route": route}

    def find(self, name, hwnd=None, contains_budget_ms=150,
             exact_only=False, skip_exact=False):
        """Return info dict or {found: False, routes_tried: [...]}."""
        tried = []
        if not self._ensure():
            return {"found": False, "routes_tried": ["uia-unavailable"]}
        UIA, uia = self._UIA, self._uia
        try:
            root = (uia.ElementFromHandle(hwnd) if hwnd
                    else uia.ElementFromHandle(
                        user32.GetForegroundWindow()))
        except Exception:
            root = uia.GetRootElement()
        # Route 1: exact name (case variants), server-side FindFirst.
        variants = [name] if exact_only else list(dict.fromkeys(
            [name.title(), name.upper(), name.lower()]
            if skip_exact else
            [name, name.title(), name.upper(), name.lower()]))
        for variant in variants:
            t0 = time.perf_counter()
            cond = uia.CreatePropertyCondition(
                UIA.UIA_NamePropertyId, variant)
            el = root.FindFirst(UIA.TreeScope_Descendants, cond)
            tried.append(f"uia-exact:{variant}:"
                         f"{round((time.perf_counter()-t0)*1000)}ms")
            if el and not el.CurrentIsOffscreen:
                info = self._elem_info(el, 1.0, "uia-exact")
                info["routes_tried"] = tried
                return info
        if exact_only:
            return {"found": False, "routes_tried": tried}
        # Route 2: bounded contains walk (children BFS, budget-capped).
        t0 = time.perf_counter()
        name_l = name.lower()
        walker = uia.ControlViewWalker
        queue = [root]
        seen = 0
        best = None
        while queue and seen < 400:
            if (time.perf_counter() - t0) * 1000 > contains_budget_ms:
                break
            el = queue.pop(0)
            seen += 1
            try:
                en = (el.CurrentName or "")
                if en and name_l in en.lower() and el is not root:
                    conf = 0.9 if en.lower().startswith(name_l) else 0.8
                    if best is None or conf > best[0]:
                        best = (conf, el)
                child = walker.GetFirstChildElement(el)
                while child:
                    queue.append(child)
                    child = walker.GetNextSiblingElement(child)
            except Exception:
                continue
        tried.append(f"uia-contains:{seen}nodes:"
                     f"{round((time.perf_counter()-t0)*1000)}ms")
        if best and not best[1].CurrentIsOffscreen:
            info = self._elem_info(best[1], best[0], "uia-contains")
            info["routes_tried"] = tried
            return info
        return {"found": False, "routes_tried": tried}


# ---------------- template match (numpy) ----------------

def template_find(screen_img, template_b64):
    """Normalised cross-correlation, downsampled x2. Confidence = peak."""
    try:
        import base64
        import io
        import numpy as np
        from PIL import Image
        tpl = Image.open(io.BytesIO(
            base64.b64decode(template_b64))).convert("L")
        scr = screen_img.convert("L")
        # work at logical scale
        scr = scr.resize((LOGICAL_W, LOGICAL_H))
        a = np.asarray(scr, dtype=np.float32)[::2, ::2]
        t = np.asarray(tpl, dtype=np.float32)[::2, ::2]
        if t.shape[0] > a.shape[0] or t.shape[1] > a.shape[1] \
                or t.size < 16:
            return {"found": False, "routes_tried": ["template-size"]}
        t = t - t.mean()
        tn = np.sqrt((t * t).sum())
        if tn == 0:
            return {"found": False, "routes_tried": ["template-flat"]}
        # FFT correlation + local energy via integral image
        fh, fw = a.shape[0] + t.shape[0], a.shape[1] + t.shape[1]
        fa = np.fft.rfft2(a, (fh, fw))
        ft = np.fft.rfft2(t[::-1, ::-1], (fh, fw))
        corr = np.fft.irfft2(fa * ft, (fh, fw))
        corr = corr[t.shape[0] - 1:a.shape[0],
                    t.shape[1] - 1:a.shape[1]]
        ii = np.pad(a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        ii2 = np.pad(a * a, ((1, 0), (1, 0))).cumsum(0).cumsum(1)
        th, tw = t.shape
        s = (ii[th:, tw:] - ii[:-th, tw:] - ii[th:, :-tw] + ii[:-th, :-tw])
        s2 = (ii2[th:, tw:] - ii2[:-th, tw:]
              - ii2[th:, :-tw] + ii2[:-th, :-tw])
        var = np.maximum(s2 - s * s / (th * tw), 0)
        denom = np.sqrt(var) * tn
        ncc = np.where(denom > 0, corr / np.maximum(denom, 1e-6), 0)
        idx = int(np.argmax(ncc))
        y, x = divmod(idx, ncc.shape[1])
        conf = float(ncc[y, x])
        return {"found": conf >= CLICK_THRESHOLD,
                "x": int((x + tw / 2) * 2), "y": int((y + th / 2) * 2),
                "confidence": round(conf, 3), "route": "template",
                "routes_tried": [f"template:{conf:.2f}"]}
    except Exception as e:
        return {"found": False, "routes_tried": [f"template-err:{e}"]}


# ---------------- learned ----------------

class Learned:
    """Intent -> route/coords memory. Never stores typed text/secrets."""

    def __init__(self, rdir: Path):
        self.file = rdir / "r_intent_learned.jsonl"
        self.coords = {}
        try:
            for line in self.file.read_text(encoding="utf-8").splitlines():
                try:
                    e = json.loads(line)
                    if e.get("ok") and e.get("x") is not None:
                        self.coords[(e["intent"], e["target"].lower(),
                                     e.get("window", ""))] = e
                except Exception:
                    continue
        except Exception:
            pass

    def record(self, entry):
        entry = {k: v for k, v in entry.items()
                 if k not in ("text", "token")}
        entry["ts"] = time.time()
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.file, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception:
            pass
        if entry.get("ok") and entry.get("x") is not None:
            self.coords[(entry["intent"], entry["target"].lower(),
                         entry.get("window", ""))] = entry

    def lookup(self, intent, target, window):
        return self.coords.get((intent, target.lower(), window))


# ---------------- intent executor ----------------

class LocalBrain:
    def __init__(self, harness, rdir: Path):
        self.h = harness          # R Fast Harness (rin, screen, batch)
        self.finder = UIAFinder()
        self.learned = Learned(rdir)

    def _step(self, steps, name, t0, **kw):
        steps.append({"step": name,
                      "ms": round((time.perf_counter() - t0) * 1000, 1),
                      **kw})

    def find_element(self, name, app=None, template_b64=None):
        hwnd = None
        window_title = ""
        if app:
            win, _ = find_window(app)
            if win:
                hwnd, window_title = win["hwnd"], win["title"]
        # Fast path: exact name only (~110ms), then learned coords,
        # then the slower contains walk / template only if needed.
        info = self.finder.find(name, hwnd, exact_only=True)
        if info.get("found"):
            info["window"] = window_title
            return info
        tried = info.get("routes_tried", [])
        fg = window_title or self._fg_title()
        hit = self.learned.lookup("click", name, fg)
        if hit:
            return {"found": True, "name": name, "x": hit["x"],
                    "y": hit["y"], "confidence": 0.8,
                    "route": "learned-coords", "window": fg,
                    "routes_tried": tried + ["learned-coords"]}
        info = self.finder.find(name, hwnd, skip_exact=True)
        tried += info.get("routes_tried", [])
        if info.get("found"):
            info["window"] = window_title
            info["routes_tried"] = tried
            return info
        # Route 4: template.
        if template_b64:
            with self.h.screen.lock:
                img = self.h.screen._grab()
            tinfo = template_find(img, template_b64)
            tinfo["routes_tried"] = tried + tinfo.get("routes_tried", [])
            if tinfo.get("found"):
                tinfo["window"] = fg
                return tinfo
            tried = tinfo["routes_tried"]
        return {"found": False, "routes_tried": tried}

    def _fg_title(self):
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value

    def _click(self, x, y):
        px, py = _to_physical(x, y)
        return self.h.rin.call({"action": "cursor_click",
                                "x": px, "y": py})

    def intent(self, req):
        """Execute one intent locally. Caller (harness) checked the gate
        for action intents; find/wait_find are read-only."""
        kind = req.get("intent", "")
        target = str(req.get("target", ""))[:200]
        app = req.get("app")
        steps = []
        t_all = time.perf_counter()
        ok, detail = False, {}

        if kind in ("minimise", "maximise", "restore", "focus", "close"):
            t0 = time.perf_counter()
            detail = window_action(kind, target or app or "",
                                   bool(req.get("confirm")))
            ok = detail.get("ok", False)
            self._step(steps, kind, t0, ok=ok)
            if ok:
                tw = time.perf_counter()
                wc = self.h.screen.wait_change(1500, 3.0)
                self._step(steps, "wait_change", tw,
                           changed=wc.get("changed"),
                           elapsed_ms=wc.get("elapsed_ms"))
        elif kind in ("click", "find", "wait_click", "type_into"):
            timeout = min(int(req.get("timeout_ms", 5000)), 30000)
            deadline = time.perf_counter() + timeout / 1000
            info = {"found": False}
            while True:
                t0 = time.perf_counter()
                info = self.find_element(target, app,
                                         req.get("template_b64"))
                self._step(steps, "find", t0, found=info.get("found"),
                           route=info.get("route"),
                           confidence=info.get("confidence"))
                if info.get("found") or kind in ("click", "find",
                                                 "type_into"):
                    break
                if time.perf_counter() >= deadline:
                    break
                time.sleep(0.05)
            detail = {k: info.get(k) for k in
                      ("found", "name", "x", "y", "confidence", "route",
                       "window", "routes_tried") if k in info}
            if kind == "find":
                ok = bool(info.get("found"))
            elif not info.get("found"):
                detail["error"] = "element not found; Muse decide"
            elif info.get("confidence", 0) < CLICK_THRESHOLD:
                detail["error"] = "confidence below threshold; Muse decide"
            else:
                t0 = time.perf_counter()
                r = self._click(info["x"], info["y"])
                ok = bool(r.get("ok"))
                self._step(steps, "click", t0, ok=ok)
                if ok and kind == "type_into":
                    t0 = time.perf_counter()
                    text = str(req.get("text", ""))[:2000]
                    r = self.h.rin.call({"action": "type", "text": text})
                    ok = bool(r.get("ok"))
                    # length only, never content
                    self._step(steps, "type", t0, ok=ok, len=len(text))
                if ok:
                    tw = time.perf_counter()
                    wc = self.h.screen.wait_change(300, 1.5)
                    self._step(steps, "wait_change", tw,
                               changed=wc.get("changed"),
                               elapsed_ms=wc.get("elapsed_ms"))
                    self.learned.record({
                        "intent": "click", "target": target,
                        "window": info.get("window", ""),
                        "route": info.get("route"), "x": info["x"],
                        "y": info["y"], "ok": True})
        elif kind == "windows":
            detail = {"windows": list_windows()}
            ok = True
        else:
            detail = {"error": f"unknown intent {kind}"}

        total = round((time.perf_counter() - t_all) * 1000, 1)
        if kind not in ("find", "windows"):
            self.learned.record({"intent": kind, "target": target,
                                 "ok": ok, "total_ms": total,
                                 "route": detail.get("route")})
        return {"ok": ok, "intent": kind, "target": target,
                "steps": steps, "total_ms": total,
                "fg": self._fg_title(), **detail}
