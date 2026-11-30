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
