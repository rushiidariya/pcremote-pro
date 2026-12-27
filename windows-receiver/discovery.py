"""
UDP Auto-Discovery Broadcaster for R Control v3.3.
Broadcasts this Windows PC's persistent device_id, hostname, current local IP,
and port every 2 seconds on UDP port 48765 so iPhones automatically reconnect
even when the laptop's IP address changes after reboot.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from typing import Callable


DISCOVERY_PORT = 48765


class DiscoveryBroadcaster:
    def __init__(
        self,
        get_payload: Callable[[], dict],
        interval: float = 2.0,
    ) -> None:
        self.get_payload = get_payload
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(1.0)
        try:
            while not self._stop.is_set():
                try:
                    data = json.dumps(self.get_payload()).encode("utf-8")
                    sock.sendto(data, ("255.255.255.255", DISCOVERY_PORT))
                except Exception:
                    pass
                self._stop.wait(self.interval)
        finally:
            try:
                sock.close()
            except Exception:
                pass


class DiscoveryListener:
    """Listens for other R Control devices announcing themselves on the
    LAN (same UDP broadcast the broadcaster sends), so R Drop Share can
    show nearby laptops HarmonyOS-style: name, type, address.

    Announcements are unauthenticated hints only — they never grant
    access. Sending to a peer still needs that peer's pairing PIN/token
    and the peer's accept prompt.
    """

    def __init__(self, own_device_id: Callable[[], str], ttl: float = 12.0):
        self._own_device_id = own_device_id
        self.ttl = ttl
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._peers: dict = {}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def peers(self) -> list:
        now = time.time()
        with self._lock:
            alive = [p for p in self._peers.values()
                     if now - p["last_seen"] <= self.ttl]
            self._peers = {p["device_id"]: p for p in alive}
            return sorted(alive, key=lambda p: p["name"].lower())

    def _loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM,
                             socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", DISCOVERY_PORT))
        except OSError:
            sock.close()
            return  # discovery is a hint; never take the server down
        sock.settimeout(1.0)
        try:
            while not self._stop.is_set():
                try:
                    data, addr = sock.recvfrom(4096)
                except (socket.timeout, OSError):
                    continue
                try:
                    payload = json.loads(data.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(payload, dict):
                    continue
                if payload.get("service") != "r-control":
                    continue
                device_id = str(payload.get("device_id") or "")
                if not device_id or device_id == self._own_device_id():
                    continue
                try:
                    port = int(payload.get("port") or 8765)
                except (TypeError, ValueError):
                    continue
                if not (1 <= port <= 65535):
                    continue
                share = payload.get("drop_share") or {}
                peer = {
                    "device_id": device_id,
                    "name": str(payload.get("hostname") or "R device")[:60],
                    "platform": str(payload.get("platform") or "Windows")[:30],
                    # Trust the packet's source address over its claim.
                    "ip": addr[0],
                    "port": port,
                    "version": str(payload.get("version") or "")[:20],
                    "drop_share_enabled": bool(share.get("enabled", True)),
                    "last_seen": time.time(),
                }
                with self._lock:
                    self._peers[device_id] = peer
        finally:
            try:
                sock.close()
            except Exception:
                pass
