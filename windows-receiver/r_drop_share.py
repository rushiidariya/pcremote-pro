"""
R Drop Share — AirDrop / HarmonyOS-style nearby file sharing for R Control.

Original implementation (no third-party code). Flow:

  sender (paired phone / another R laptop)
    -> POST an *offer* (file names + sizes + optional text, no bytes yet)
    -> receiver sees an accept / decline prompt on the laptop drop
    -> only after accept may the sender upload the bytes, with progress
    -> files land in Pictures\\R Control (photos/videos) or
       Downloads\\R Control (everything else), never auto-opened

Reverse direction (laptop -> phone) stages files in an "outgoing inbox":
the phone sees the offer, accepts/declines there, then downloads.

Security rules enforced here (standing requirement, 2026-12-25):
- Offers are only created for already-paired devices (auth is checked by
  the server layer before calling in; this module never trusts a sender
  name for authorisation).
- Nothing is written to the user's folders before the receiver accepts.
- Per-file / total size caps, file-count cap, free-disk check with a
  safety reserve (Rushi's laptop disk runs low), offer rate limiting.
- Filenames are sanitised (no path traversal, no Windows reserved names,
  no trailing dots/spaces, control characters stripped) and collisions
  get "name (1).ext" instead of overwriting.
- Uploads stream to a ".part" temp file and are renamed only when the
  received size matches the offer (and SHA-256 matches, when supplied).
- Received files are never executed or auto-opened.
- Offers expire; staged outgoing files are cleaned up on expiry.

Pure stdlib so it is unit-testable on any OS without FastAPI/Windows.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PHOTO_EXTS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif",
    ".tif", ".tiff", ".avif",
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".3gp",
}
WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
MAX_FILES = 20
MAX_FILE_BYTES = 1024 * 1024 * 1024          # 1 GiB per file
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024     # 2 GiB per offer
MAX_TEXT_CHARS = 10_000
OFFER_TTL_SECONDS = 120                      # accept/decline window
TRANSFER_TTL_SECONDS = 30 * 60               # after accept, to finish
OUTGOING_TTL_SECONDS = 60 * 60               # laptop -> phone inbox
DISK_RESERVE_BYTES = 200 * 1024 * 1024       # never fill the disk to 0
RATE_LIMIT_OFFERS = 10                       # per client IP ...
RATE_LIMIT_WINDOW = 60                       # ... per minute


class DropShareError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def sanitize_filename(name: Any) -> str:
    """Turn an untrusted filename into a safe bare filename.

    Strips any directory part (both / and \\), control characters and
    Windows-illegal characters, trailing dots/spaces, and reserved
    device names. Never returns an empty or dot-only name.
    """
    raw = str(name or "").replace("\\", "/").split("/")[-1]
    raw = "".join(ch for ch in raw if ord(ch) >= 32 and ch not in '<>:"|?*')
    raw = raw.strip().rstrip(". ").strip()
    if not raw or raw in (".", ".."):
        return "shared-file.bin"
    stem, dot, ext = raw.rpartition(".")
    if dot and stem:
        if stem.lower() in WINDOWS_RESERVED:
            stem = stem + "-file"
        name_out = f"{stem}.{ext}"
    else:
        if raw.lower() in WINDOWS_RESERVED:
            raw = raw + "-file"
        name_out = raw
    # Keep names comfortably inside Windows path limits.
    if len(name_out) > 180:
        stem, dot, ext = name_out.rpartition(".")
        if dot and len(ext) <= 12:
            name_out = stem[: 180 - len(ext) - 1] + "." + ext
        else:
            name_out = name_out[:180]
    return name_out


def is_photo_or_video(name: str) -> bool:
    return Path(name).suffix.lower() in PHOTO_EXTS


def _unique_dest(folder: Path, name: str) -> Path:
    dest = folder / name
    if not dest.exists():
        return dest
    stem, dot, ext = name.rpartition(".")
    for i in range(1, 1000):
        candidate = folder / (f"{stem} ({i}).{ext}" if dot and stem else f"{name} ({i})")
        if not candidate.exists():
            return candidate
    return folder / f"{secrets.token_hex(4)}-{name}"


class _UploadWriter:
    """Streams one accepted file to a .part temp, then commits it."""

    def __init__(self, manager: "DropShareManager", offer: Dict[str, Any],
                 index: int, entry: Dict[str, Any]):
        self._manager = manager
        self._offer = offer
        self._index = index
        self._entry = entry
        folder = manager._folder_for(entry["name"])
        folder.mkdir(parents=True, exist_ok=True)
        self._folder = folder
        self._part = folder / f".r-drop-{offer['id']}-{index}.part"
        self._fh = self._part.open("wb")
        self._hash = hashlib.sha256()
        self.received = 0

    def write(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.received += len(chunk)
        if self.received > self._entry["size"]:
            raise DropShareError(413, "Received more bytes than offered")
        self._hash.update(chunk)
        self._fh.write(chunk)
        with self._manager._lock:
            self._entry["bytes_received"] = self.received

    def finish(self) -> Dict[str, Any]:
        self._fh.close()
        try:
            if self.received != self._entry["size"]:
                raise DropShareError(
                    400,
                    f"Size mismatch for {self._entry['name']}: "
                    f"offered {self._entry['size']}, got {self.received}",
                )
            expected = self._entry.get("sha256") or ""
            if expected and not secrets.compare_digest(
                    expected.lower(), self._hash.hexdigest()):
                raise DropShareError(400, f"SHA-256 mismatch for {self._entry['name']}")
            dest = _unique_dest(self._folder, self._entry["name"])
            self._part.replace(dest)
        except BaseException:
            self._part.unlink(missing_ok=True)
            with self._manager._lock:
                self._entry["bytes_received"] = 0
                self._entry["status"] = "failed"
            raise
        with self._manager._lock:
            self._entry["status"] = "done"
            self._entry["saved_as"] = dest.name
            self._entry["saved_dir"] = str(self._folder)
            self._manager._refresh_offer_status(self._offer)
        return {"ok": True, "name": dest.name, "size": self.received,
                "folder": str(self._folder)}

    def abort(self) -> None:
        try:
            self._fh.close()
        except Exception:
            pass
        self._part.unlink(missing_ok=True)
        with self._manager._lock:
            if self._entry["status"] == "receiving":
                self._entry["status"] = "failed"
                self._entry["bytes_received"] = 0


class DropShareManager:
    def __init__(
        self,
        photos_dir: Path,
        downloads_dir: Path,
        staging_dir: Path,
        enabled: Callable[[], bool] = lambda: True,
        now: Callable[[], float] = time.time,
        disk_free: Optional[Callable[[Path], int]] = None,
        audit: Optional[Callable[[str], None]] = None,
    ):
        self.photos_dir = Path(photos_dir)
        self.downloads_dir = Path(downloads_dir)
        self.staging_dir = Path(staging_dir)
        self._enabled = enabled
        self._now = now
        self._disk_free = disk_free or self._default_disk_free
        self._audit = audit or (lambda msg: None)
        self._lock = threading.Lock()
        self._offers: Dict[str, Dict[str, Any]] = {}
        self._outgoing: Dict[str, Dict[str, Any]] = {}
        self._rate: Dict[str, List[float]] = {}

    # -- helpers ---------------------------------------------------------
    @staticmethod
    def _default_disk_free(path: Path) -> int:
        p = Path(path)
        while not p.exists() and p.parent != p:
            p = p.parent
        return shutil.disk_usage(p).free

    def _folder_for(self, name: str) -> Path:
        return self.photos_dir if is_photo_or_video(name) else self.downloads_dir

    def _check_enabled(self) -> None:
        if not self._enabled():
            raise DropShareError(403, "R Drop Share is OFF on this device")

    def _rate_check(self, client_ip: str) -> None:
        now = self._now()
        hits = [t for t in self._rate.get(client_ip, [])
                if now - t < RATE_LIMIT_WINDOW]
        if len(hits) >= RATE_LIMIT_OFFERS:
            raise DropShareError(429, "Too many share offers, wait a minute")
        hits.append(now)
        self._rate[client_ip] = hits

    def _cleanup_locked(self) -> None:
        now = self._now()
        for oid in [k for k, o in self._offers.items() if o["expires_at"] < now]:
            del self._offers[oid]
        for oid in [k for k, o in self._outgoing.items() if o["expires_at"] < now]:
            shutil.rmtree(self._outgoing[oid]["staging"], ignore_errors=True)
            del self._outgoing[oid]

    @staticmethod
    def _public_offer(offer: Dict[str, Any], include_text: bool = False) -> Dict[str, Any]:
        total = sum(f["size"] for f in offer["files"])
        received = sum(f["bytes_received"] for f in offer["files"])
        out = {
            "id": offer["id"],
            "sender_name": offer["sender_name"],
            "sender_platform": offer["sender_platform"],
            "status": offer["status"],  # pending|accepted|declined|receiving|completed|failed|expired
            "files": [
                {"name": f["name"], "size": f["size"],
                 "bytes_received": f["bytes_received"],
                 "status": f["status"],
                 "saved_as": f.get("saved_as", "")}
                for f in offer["files"]
            ],
            "has_text": bool(offer.get("text")),
            "total_bytes": total,
            "bytes_received": received,
            "progress": round(received / total, 4) if total else
                        (1.0 if offer["status"] == "completed" else 0.0),
            "created_at": offer["created_at"],
            "expires_at": offer["expires_at"],
        }
        if include_text:
            out["text"] = offer.get("text", "")
        return out

    def _refresh_offer_status(self, offer: Dict[str, Any]) -> None:
        if offer["status"] in ("declined", "expired"):
            return
        statuses = [f["status"] for f in offer["files"]]
        if statuses and all(s == "done" for s in statuses):
            offer["status"] = "completed"
        elif any(s == "receiving" for s in statuses):
            offer["status"] = "receiving"
        elif statuses and all(s in ("done", "failed") for s in statuses):
            offer["status"] = "failed"

    # -- incoming offers (phone / peer laptop -> this laptop) ------------
    def create_offer(self, sender_name: str, sender_platform: str,
                     files: Any, text: str, client_ip: str) -> Dict[str, Any]:
        self._check_enabled()
        text = str(text or "")[:MAX_TEXT_CHARS]
        if not isinstance(files, list):
            files = []
        if len(files) > MAX_FILES:
            raise DropShareError(413, f"Too many files (max {MAX_FILES})")
        entries = []
        total = 0
        for item in files:
            if not isinstance(item, dict):
                raise DropShareError(400, "Bad file entry")
            try:
                size = int(item.get("size", -1))
            except (TypeError, ValueError):
                raise DropShareError(400, "Bad file size")
            if size < 0 or size > MAX_FILE_BYTES:
                raise DropShareError(413, "File too large (1 GiB max per file)")
            total += size
            sha = str(item.get("sha256") or "").strip().lower()
            if sha and not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise DropShareError(400, "Bad sha256")
            entries.append({
                "name": sanitize_filename(item.get("name")),
                "size": size, "sha256": sha,
                "bytes_received": 0, "status": "waiting", "saved_as": "",
            })
        if total > MAX_TOTAL_BYTES:
            raise DropShareError(413, "Offer too large (2 GiB max)")
        if not entries and not text.strip():
            raise DropShareError(400, "Nothing to share")
        if total:
            # Check the tighter of the two destination disks.
            free = min(self._disk_free(self.photos_dir),
                       self._disk_free(self.downloads_dir))
            if total + DISK_RESERVE_BYTES > free:
                raise DropShareError(
                    507, "Not enough free space on the laptop for this share")
        with self._lock:
            self._cleanup_locked()
            self._rate_check(client_ip or "unknown")
            offer = {
                "id": secrets.token_hex(8),
                "sender_name": (str(sender_name or "Paired device").strip()[:60]
                                or "Paired device"),
                "sender_platform": str(sender_platform or "").strip()[:30],
                "files": entries, "text": text,
                "status": "pending",
                "created_at": self._now(),
                "expires_at": self._now() + OFFER_TTL_SECONDS,
                "client_ip": client_ip,
            }
            self._offers[offer["id"]] = offer
        self._audit(f"drop-share offer {offer['id']} from "
                    f"{offer['sender_name']} ({len(entries)} files, {total} bytes)")
        return self._public_offer(offer)

    def get_offer(self, offer_id: str) -> Dict[str, Any]:
        with self._lock:
            self._cleanup_locked()
            offer = self._offers.get(str(offer_id))
            if not offer:
                raise DropShareError(404, "Offer not found or expired")
            return self._public_offer(offer)

    def pending_offers(self) -> List[Dict[str, Any]]:
        """For the laptop drop prompt (localhost only at the API layer).
        Text preview is included so Rushi sees what he is accepting."""
        with self._lock:
            self._cleanup_locked()
            return [self._public_offer(o, include_text=True)
                    for o in self._offers.values() if o["status"] == "pending"]

    def active_offers(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._cleanup_locked()
            return [self._public_offer(o) for o in self._offers.values()]

    def decide_offer(self, offer_id: str, accept: bool) -> Dict[str, Any]:
        with self._lock:
            self._cleanup_locked()
            offer = self._offers.get(str(offer_id))
            if not offer:
                raise DropShareError(404, "Offer not found or expired")
            if offer["status"] != "pending":
                raise DropShareError(409, f"Offer already {offer['status']}")
            if not accept:
                offer["status"] = "declined"
                offer["expires_at"] = self._now() + 60
                self._audit(f"drop-share offer {offer['id']} declined")
                return self._public_offer(offer)
            offer["status"] = "accepted"
            offer["expires_at"] = self._now() + TRANSFER_TTL_SECONDS
            text = offer.get("text", "")
        self._audit(f"drop-share offer {offer['id']} accepted")
        if text.strip():
            # Accepted text/clipboard: saved as a .txt, never auto-pasted.
            folder = self.downloads_dir
            folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self._now()))
            dest = _unique_dest(folder, f"shared-text-{stamp}.txt")
            dest.write_text(text, encoding="utf-8")
            with self._lock:
                if not offer["files"]:
                    offer["status"] = "completed"
        return self.get_offer(offer_id)

    def open_upload(self, offer_id: str, index: int) -> _UploadWriter:
        self._check_enabled()
        with self._lock:
            self._cleanup_locked()
            offer = self._offers.get(str(offer_id))
            if not offer:
                raise DropShareError(404, "Offer not found or expired")
            if offer["status"] not in ("accepted", "receiving"):
                raise DropShareError(
                    403, "Receiver has not accepted this share yet")
            if not (0 <= int(index) < len(offer["files"])):
                raise DropShareError(404, "No such file in this offer")
            entry = offer["files"][int(index)]
            if entry["status"] == "done":
                raise DropShareError(409, "File already received")
            if entry["status"] == "receiving":
                raise DropShareError(409, "File is already being received")
            entry["status"] = "receiving"
            entry["bytes_received"] = 0
            offer["status"] = "receiving"
            offer["expires_at"] = self._now() + TRANSFER_TTL_SECONDS
        return _UploadWriter(self, offer, int(index), entry)

    # -- outgoing inbox (this laptop -> phone) ---------------------------
    def create_outgoing(self, sender_name: str,
                        staged: List[Dict[str, Any]], text: str) -> Dict[str, Any]:
        """staged: [{name, path, size}] already written under staging_dir
        by the server layer. The phone must accept before downloading."""
        self._check_enabled()
        text = str(text or "")[:MAX_TEXT_CHARS]
        if len(staged) > MAX_FILES:
            raise DropShareError(413, f"Too many files (max {MAX_FILES})")
        if not staged and not text.strip():
            raise DropShareError(400, "Nothing to share")
        oid = secrets.token_hex(8)
        folder = self.staging_dir / oid
        folder.mkdir(parents=True, exist_ok=True)
        entries = []
        for i, item in enumerate(staged):
            name = sanitize_filename(item["name"])
            src = Path(item["path"])
            dest = folder / f"{i}-{name}"
            shutil.move(str(src), str(dest))
            entries.append({"name": name, "size": int(item["size"]),
                            "path": str(dest), "downloaded": False})
        with self._lock:
            self._cleanup_locked()
            self._outgoing[oid] = {
                "id": oid,
                "sender_name": (str(sender_name or "Laptop").strip()[:60] or "Laptop"),
                "files": entries, "text": text, "status": "pending",
                "staging": str(folder),
                "created_at": self._now(),
                "expires_at": self._now() + OUTGOING_TTL_SECONDS,
            }
            out = self._public_outgoing(self._outgoing[oid], include_text=True)
        self._audit(f"drop-share outgoing {oid} ({len(entries)} files)")
        return out

    @staticmethod
    def _public_outgoing(item: Dict[str, Any], include_text: bool = False) -> Dict[str, Any]:
        out = {
            "id": item["id"], "sender_name": item["sender_name"],
            "status": item["status"],
            "files": [{"name": f["name"], "size": f["size"],
                       "downloaded": f["downloaded"]} for f in item["files"]],
            "has_text": bool(item.get("text")),
            "total_bytes": sum(f["size"] for f in item["files"]),
            "created_at": item["created_at"], "expires_at": item["expires_at"],
        }
        if include_text:
            out["text"] = item.get("text", "")
        return out

    def inbox(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._cleanup_locked()
            return [self._public_outgoing(o, include_text=True)
                    for o in self._outgoing.values()
                    if o["status"] in ("pending", "accepted")]

    def decide_outgoing(self, outgoing_id: str, accept: bool) -> Dict[str, Any]:
        with self._lock:
            self._cleanup_locked()
            item = self._outgoing.get(str(outgoing_id))
            if not item:
                raise DropShareError(404, "Share not found or expired")
            if item["status"] != "pending":
                raise DropShareError(409, f"Share already {item['status']}")
            item["status"] = "accepted" if accept else "declined"
            if not accept:
                item["expires_at"] = self._now() + 60
            return self._public_outgoing(item, include_text=True)

    def outgoing_file(self, outgoing_id: str, index: int) -> Dict[str, Any]:
        with self._lock:
            self._cleanup_locked()
            item = self._outgoing.get(str(outgoing_id))
            if not item:
                raise DropShareError(404, "Share not found or expired")
            if item["status"] != "accepted":
                raise DropShareError(403, "Accept the share before downloading")
            if not (0 <= int(index) < len(item["files"])):
                raise DropShareError(404, "No such file in this share")
            entry = item["files"][int(index)]
            entry["downloaded"] = True
            if all(f["downloaded"] for f in item["files"]):
                item["status"] = "completed"
            return {"path": entry["path"], "name": entry["name"],
                    "size": entry["size"]}
