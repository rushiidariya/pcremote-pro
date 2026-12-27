#!/usr/bin/env python3
"""
R widget for Linux / Kali — small always-on-top floating drop.

Talks to the paired R Control laptop server (same pairing PIN/token as
every other R device). Shows connection status + nearby R devices and
can send a file with R Drop Share (laptop accept prompt first).

Config: ~/.config/rcontrol-widget.json  {"host": "192.168.1.73:8765",
"pin": "<pairing PIN or device token>"}  — or env RCONTROL_HOST /
RCONTROL_PIN. The PIN is never printed.

Usage:
  python3 r_widget.py              # floating widget (Tk)
  python3 r_widget.py --status     # print status JSON and exit
  python3 r_widget.py --share FILE # send one file via R Drop Share
  python3 r_widget.py --self-test  # offline logic check
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path

CONFIG_PATH = Path.home() / ".config" / "rcontrol-widget.json"
MAX_FILE_BYTES = 1024 * 1024 * 1024


def load_config() -> dict:
    cfg = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    host = os.environ.get("RCONTROL_HOST") or cfg.get("host", "")
    pin = os.environ.get("RCONTROL_PIN") or cfg.get("pin", "")
    host = str(host).replace("http://", "").replace("https://", "").strip("/")
    if host and ":" not in host:
        host += ":8765"
    return {"host": host, "pin": str(pin)}


def api_json(host: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        f"http://{host}{path}", data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode() or "{}")


def status(cfg: dict) -> dict:
    if not cfg["host"] or not cfg["pin"]:
        return {"paired": False, "hint": "config ma host + pin nakho"}
    peers = api_json(cfg["host"], f"/api/drop-share/peers?pin={cfg['pin']}")
    return {"paired": True, "self": peers.get("self"),
            "peers": peers.get("peers", [])}


def share_file(cfg: dict, path: Path, say=print) -> dict:
    if not path.is_file():
        raise SystemExit(f"File nathi: {path}")
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise SystemExit("File bau moti chhe (1 GiB max)")
    offer = api_json(cfg["host"], f"/api/drop-share/offers?pin={cfg['pin']}", {
        "sender_name": "Linux widget", "sender_platform": "Linux",
        "files": [{"name": path.name, "size": size}], "text": ""})
    offer_id = offer["id"]
    say("Laptop par accept karje bhai 👍🏻")
    state = offer.get("status", "pending")
    for _ in range(60):
        if state != "pending":
            break
        time.sleep(2)
        state = api_json(cfg["host"],
                         f"/api/drop-share/offers/{offer_id}?pin={cfg['pin']}"
                         ).get("status", state)
    if state == "declined":
        raise SystemExit("Laptop par decline thai gayu 😅")
    if state not in ("accepted", "completed"):
        raise SystemExit("Accept no jawab na malyo ⏳")
    boundary = "RDropShare" + uuid.uuid4().hex
    head = (f"--{boundary}\r\nContent-Disposition: form-data; "
            f"name=\"file\"; filename=\"{path.name}\"\r\n"
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    body = head + path.read_bytes() + tail
    req = urllib.request.Request(
        f"http://{cfg['host']}/api/drop-share/offers/{offer_id}/files/0"
        f"?pin={cfg['pin']}", data=body, method="POST",
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        result = json.loads(resp.read().decode() or "{}")
    say(f"Thai gayu bhai 🎉 {result.get('name', path.name)} laptop par pahonchyu.")
    return result


def run_widget(cfg: dict) -> None:
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.title("R")
    root.attributes("-topmost", True)
    root.overrideredirect(True)
    root.geometry("220x150+40+40")
    root.configure(bg="#33261a")
    title = tk.Label(root, text="💧 R", font=("Sans", 26, "bold"),
                     fg="#fff8ec", bg="#33261a")
    title.pack(pady=(10, 0))
    label = tk.Label(root, text="…", fg="#ffe9c9", bg="#33261a",
                     wraplength=200, justify="center")
    label.pack()

    def refresh():
        try:
            st = status(cfg)
            if st.get("paired"):
                name = (st.get("self") or {}).get("name", "laptop")
                label.config(text=f"{name} sathe pair chhe 💧")
            else:
                label.config(text="Pair karva config nakho")
        except Exception:
            label.config(text="Laptop malyu nahi 😅")
        root.after(15000, refresh)

    def pick_and_share():
        chosen = filedialog.askopenfilename(title="R Drop Share — file pasand kar")
        if chosen:
            label.config(text="Moklu chhu…")
            root.update()
            try:
                share_file(cfg, Path(chosen), say=lambda m: label.config(text=m))
            except SystemExit as exc:
                label.config(text=str(exc))

    tk.Button(root, text="Share file moklo", command=pick_and_share,
              bg="#fff8ec", fg="#3d2c14", relief="flat").pack(pady=8)
    # Drag the widget by its title.
    drag = {}
    title.bind("<Button-1>", lambda e: drag.update(x=e.x, y=e.y))
    title.bind("<B1-Motion>", lambda e: root.geometry(
        f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}"))
    refresh()
    root.mainloop()


def self_test() -> int:
    cfg = load_config()
    assert "host" in cfg and "pin" in cfg
    assert status({"host": "", "pin": ""})["paired"] is False
    print("self-test ok")
    return 0


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--self-test" in args:
        raise SystemExit(self_test())
    config = load_config()
    if "--status" in args:
        print(json.dumps(status(config), indent=2))
    elif "--share" in args:
        idx = args.index("--share")
        share_file(config, Path(args[idx + 1]))
    else:
        run_widget(config)
