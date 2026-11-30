"""
Fast multi-monitor JPEG screen capture using mss + Pillow.
"""

from __future__ import annotations

import io
from typing import Optional

try:
    import mss
    from PIL import Image
except Exception:
    mss = None
    Image = None


class ScreenStreamer:
    def __init__(self) -> None:
        self.available = mss is not None and Image is not None

    def monitor_count(self) -> int:
        if not self.available:
            return 1
        try:
            with mss.mss() as sct:
                return max(1, len(sct.monitors) - 1)
        except Exception:
            return 1

    def capture_jpeg(
        self, quality: int = 55, scale: float = 0.55, monitor_index: int = 1
    ) -> Optional[bytes]:
        if not self.available:
            return None
        try:
            with mss.mss() as sct:
                idx = min(max(1, monitor_index), len(sct.monitors) - 1)
                monitor = sct.monitors[idx] if len(sct.monitors) > 1 else sct.monitors[0]
                raw = sct.grab(monitor)
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                if 0.2 <= scale < 0.99:
                    new_w = max(160, int(img.width * scale))
                    new_h = max(90, int(img.height * scale))
                    img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=quality, optimize=False)
                return buf.getvalue()
        except Exception:
            return None
