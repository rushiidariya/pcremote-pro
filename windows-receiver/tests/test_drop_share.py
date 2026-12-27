"""Tests for R Drop Share. Run: python -m unittest discover -s tests -v
(from windows-receiver/). Pure stdlib; no FastAPI/Windows needed.

Simulates sender + receiver: offer -> accept/decline -> upload ->
saved file, plus the security cases (no upload before accept, path
traversal, oversize, disk-full, hash mismatch, expiry, rate limit).
"""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from r_drop_share import (  # noqa: E402
    DropShareError, DropShareManager, sanitize_filename,
)


class DropShareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.photos = root / "Pictures" / "R Control"
        self.downloads = root / "Downloads" / "R Control"
        self.staging = root / "staging"
        self.clock = [1_000_000.0]
        self.enabled = [True]
        self.free = [10 * 1024 ** 3]
        self.mgr = DropShareManager(
            self.photos, self.downloads, self.staging,
            enabled=lambda: self.enabled[0],
            now=lambda: self.clock[0],
            disk_free=lambda p: self.free[0],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def offer(self, files, text="", ip="192.168.1.50"):
        return self.mgr.create_offer("Rushi's iPhone", "iOS", files, text, ip)

    def upload(self, offer_id, index, data):
        writer = self.mgr.open_upload(offer_id, index)
        writer.write(data[: len(data) // 2])
        writer.write(data[len(data) // 2:])
        return writer.finish()

    # -- happy paths -----------------------------------------------------
    def test_photo_offer_accept_upload_saved_to_pictures(self):
        data = b"\xff\xd8fake-jpeg" * 100
        offer = self.offer([{"name": "IMG_1.jpg", "size": len(data),
                             "sha256": hashlib.sha256(data).hexdigest()}])
        self.assertEqual(offer["status"], "pending")
        self.assertEqual(len(self.mgr.pending_offers()), 1)
        accepted = self.mgr.decide_offer(offer["id"], True)
        self.assertEqual(accepted["status"], "accepted")
        result = self.upload(offer["id"], 0, data)
        self.assertEqual(result["name"], "IMG_1.jpg")
        saved = self.photos / "IMG_1.jpg"
        self.assertTrue(saved.exists())
        self.assertEqual(hashlib.sha256(saved.read_bytes()).hexdigest(),
                         hashlib.sha256(data).hexdigest())
        status = self.mgr.get_offer(offer["id"])
        self.assertEqual(status["status"], "completed")
        self.assertEqual(status["progress"], 1.0)

    def test_multi_file_and_collision_renames(self):
        (self.downloads).mkdir(parents=True)
        (self.downloads / "notes.pdf").write_bytes(b"old")
        offer = self.offer([{"name": "notes.pdf", "size": 3},
                            {"name": "clip.mp4", "size": 4}])
        self.mgr.decide_offer(offer["id"], True)
        self.upload(offer["id"], 0, b"new")
        self.upload(offer["id"], 1, b"vid!")
        self.assertEqual((self.downloads / "notes.pdf").read_bytes(), b"old")
        self.assertEqual((self.downloads / "notes (1).pdf").read_bytes(), b"new")
        self.assertTrue((self.photos / "clip.mp4").exists())
        self.assertEqual(self.mgr.get_offer(offer["id"])["status"], "completed")

    def test_text_only_offer_saved_after_accept(self):
        offer = self.offer([], text="hello clipboard")
        self.assertTrue(offer["has_text"])
        # Text is visible on the laptop prompt, not to the sender poll.
        self.assertEqual(self.mgr.pending_offers()[0]["text"], "hello clipboard")
        self.assertNotIn("text", self.mgr.get_offer(offer["id"]))
        done = self.mgr.decide_offer(offer["id"], True)
        self.assertEqual(done["status"], "completed")
        saved = list(self.downloads.glob("shared-text-*.txt"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(), "hello clipboard")

    def test_outgoing_inbox_accept_then_download(self):
        src = Path(self.tmp.name) / "from-laptop.txt"
        src.write_bytes(b"laptop says hi")
        share = self.mgr.create_outgoing(
            "Rushi-S", [{"name": "from-laptop.txt", "path": str(src),
                         "size": src.stat().st_size}], "")
        self.assertEqual(len(self.mgr.inbox()), 1)
        with self.assertRaises(DropShareError) as ctx:
            self.mgr.outgoing_file(share["id"], 0)
        self.assertEqual(ctx.exception.status, 403)
        self.mgr.decide_outgoing(share["id"], True)
        info = self.mgr.outgoing_file(share["id"], 0)
        self.assertEqual(Path(info["path"]).read_bytes(), b"laptop says hi")

    # -- security / refusal paths ----------------------------------------
    def test_no_upload_before_accept_and_decline_blocks(self):
        offer = self.offer([{"name": "a.txt", "size": 1}])
        with self.assertRaises(DropShareError) as ctx:
            self.mgr.open_upload(offer["id"], 0)
        self.assertEqual(ctx.exception.status, 403)
        self.assertFalse((self.downloads / "a.txt").exists())
        self.mgr.decide_offer(offer["id"], False)
        with self.assertRaises(DropShareError):
            self.mgr.open_upload(offer["id"], 0)
        self.assertEqual(self.mgr.get_offer(offer["id"])["status"], "declined")

    def test_path_traversal_and_reserved_names_sanitised(self):
        self.assertEqual(sanitize_filename("../../evil.exe"), "evil.exe")
        self.assertEqual(sanitize_filename("..\\..\\win.ini"), "win.ini")
        self.assertEqual(sanitize_filename("CON.txt"), "CON-file.txt")
        self.assertEqual(sanitize_filename(""), "shared-file.bin")
        self.assertEqual(sanitize_filename("name...  "), "name")
        offer = self.offer([{"name": "../../../tmp/pwn.txt", "size": 1}])
        self.mgr.decide_offer(offer["id"], True)
        self.upload(offer["id"], 0, b"x")
        self.assertTrue((self.downloads / "pwn.txt").exists())
        self.assertFalse((Path(self.tmp.name) / "pwn.txt").exists())

    def test_oversize_too_many_and_disk_full_rejected(self):
        with self.assertRaises(DropShareError) as ctx:
            self.offer([{"name": "big.bin", "size": 2 * 1024 ** 3}])
        self.assertEqual(ctx.exception.status, 413)
        with self.assertRaises(DropShareError):
            self.offer([{"name": f"f{i}.txt", "size": 1} for i in range(21)])
        self.free[0] = 1024  # nearly full disk
        with self.assertRaises(DropShareError) as ctx:
            self.offer([{"name": "a.txt", "size": 5000}])
        self.assertEqual(ctx.exception.status, 507)

    def test_size_and_hash_mismatch_not_saved(self):
        offer = self.offer([{"name": "a.txt", "size": 10,
                             "sha256": "0" * 64}])
        self.mgr.decide_offer(offer["id"], True)
        writer = self.mgr.open_upload(offer["id"], 0)
        writer.write(b"0123456789")
        with self.assertRaises(DropShareError):
            writer.finish()
        self.assertFalse((self.downloads / "a.txt").exists())
        self.assertEqual(list(self.downloads.glob("*.part")), [])

    def test_disabled_expired_and_rate_limited(self):
        self.enabled[0] = False
        with self.assertRaises(DropShareError) as ctx:
            self.offer([{"name": "a.txt", "size": 1}])
        self.assertEqual(ctx.exception.status, 403)
        self.enabled[0] = True
        offer = self.offer([{"name": "a.txt", "size": 1}])
        self.clock[0] += 121  # past accept window
        with self.assertRaises(DropShareError) as ctx:
            self.mgr.decide_offer(offer["id"], True)
        self.assertEqual(ctx.exception.status, 404)
        for _ in range(10):
            self.offer([{"name": "a.txt", "size": 1}], ip="10.0.0.9")
        with self.assertRaises(DropShareError) as ctx:
            self.offer([{"name": "a.txt", "size": 1}], ip="10.0.0.9")
        self.assertEqual(ctx.exception.status, 429)


if __name__ == "__main__":
    unittest.main()
