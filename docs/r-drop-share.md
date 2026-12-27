# R Drop Share — AirDrop / HarmonyOS-style nearby sharing

Original implementation for R Control. No third-party code, no cloud,
no charges. Works between paired R devices on the same Wi-Fi/LAN
(and over Tailscale where the laptop is already reachable).

## How it feels

- **Phone → laptop:** In the R app Share tab (iPhone/Android web UI),
  pick photos/videos/files or type text, tap send. The laptop water
  drop shows an accept/decline prompt with sender name and file list.
  Only after accept do bytes move, with progress. Photos/videos land
  in `Pictures\R Control`, everything else in `Downloads\R Control`,
  text in `Downloads\R Control\shared-text-*.txt`. Nothing auto-opens.
- **Laptop → phone:** Tell R `share` (or drag a file onto the drop),
  pick the file, tap "Mara phone par". The phone shows an accept
  prompt in its Share tab, then downloads.
- **Laptop → laptop:** Nearby R laptops appear in the share panel
  (UDP discovery). Tap one, enter its pairing PIN once, it gets the
  same accept prompt.
- **From anywhere (OS share sheets):**
  - *Windows:* right-click any file/folder in Explorer → **Send with
    R 💧** (per-user registry, no admin; removed on uninstall).
    Folders are zipped. Windows' own Share sheet only lists packaged
    (MSIX) apps, so an unpackaged exe cannot appear there — the
    context menu is the equivalent.
  - *Android:* Share from Gallery/Files/any app → **Send with R 💧**
    (`ACTION_SEND` / `ACTION_SEND_MULTIPLE`).
  - *iPhone:* Share → **Send with R** (native Share Extension).
    A PWA cannot appear in the iOS share sheet; the extension is the
    only route. Compile/signing/device test pending (Xcode +
    provisioning with App Group `group.com.rcontrol.app`).
- Turn it off/on by telling R: `airdrop off` / `airdrop on`
  (also `share`, `file mokal` opens the panel).

## Protocol (reuses existing server + pairing)

All on the existing receiver port (8765). Sender endpoints require the
existing credential (legacy PIN or approved email-login device token)
in the `pin` parameter, like every mobile endpoint.

| Endpoint | Who | What |
|---|---|---|
| `GET /api/drop-share/peers?pin=` | paired device | this laptop + nearby R laptops (UDP 48765 announcements) |
| `POST /api/drop-share/offers?pin=` | paired sender | create offer (names/sizes/text only, no bytes) |
| `GET /api/drop-share/offers/{id}?pin=` | sender | status/progress polling |
| `POST /api/drop-share/offers/{id}/files/{i}?pin=` | sender | upload one file, only after accept |
| `GET /api/drop-share/inbox?pin=` | paired phone | laptop→phone shares waiting |
| `POST /api/drop-share/inbox/{id}/decide?pin=` | phone | accept/decline |
| `GET /api/drop-share/inbox/{id}/files/{i}?pin=` | phone | download, only after accept |
| `GET /api/desktop/drop-share/status` | localhost | pending offers, peers, paired devices |
| `POST /api/desktop/drop-share/offers/{id}/decide` | localhost | laptop accept/decline |
| `POST /api/desktop/drop-share/toggle` | localhost | on/off |
| `POST /api/desktop/drop-share/outgoing` | localhost | stage files for phone |
| `POST /api/desktop/drop-share/outgoing-from-paths` | localhost | stage local paths (context menu) |

Discovery announcements (UDP 48765, existing broadcaster) now include
`platform` and `drop_share.enabled`; a listener collects peers. An
announcement is only a hint — it grants nothing.

## Security

- Paired/trusted devices only; every endpoint checks the credential.
- Receiver must accept before any byte is written to user folders.
- Caps: 20 files, 1 GiB/file, 2 GiB/offer, 10k text chars, offer rate
  limit 10/min/IP, offers expire (2 min to accept, 30 min to finish).
- Free-disk check with a 200 MiB reserve before an offer is accepted
  into the prompt (the laptop disk runs low).
- Filenames sanitised: no path traversal, no Windows reserved names,
  no control/illegal characters; collisions rename, never overwrite.
- Uploads stream to `.part` and commit only on exact size match (and
  SHA-256 match when the sender supplies it). No auto-open/execute.
- Desktop accept/toggle/stage endpoints are localhost-only (existing
  middleware). LAN exposure is the existing receiver port; the
  existing firewall script covers 8765 (Private profile).
- Legacy `/api/files/upload` (old iOS File Transfer screen) still
  exists for compatibility and is paired-only, but it has no accept
  prompt; prefer R Drop Share.

## Tests

`windows-receiver/tests/test_drop_share.py` (stdlib unittest):
offer→accept→upload→saved+hash, multi-file, text, outgoing inbox,
no-upload-before-accept, decline, traversal, oversize, disk-full,
hash mismatch, disabled/expired/rate-limit. Server flow also verified
end-to-end with FastAPI TestClient in the build VM (unpaired 401,
upload-before-accept 403, accept, progress, saved folders, decline,
inbox accept/download, toggle off 403).
Device verification on Rushi's laptop/phone is pending until the
laptop is on and updated.
