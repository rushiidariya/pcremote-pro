# R Ecosystem — one R, every device

Goal (Rushi, 2026-12-27): R Control widgets/apps on Windows, Android,
iPhone, Linux, Wear OS and TV, all features everywhere, like the
Apple / Samsung / Google / Huawei ecosystems. This doc is the honest
architecture + feature matrix: what exists, what is built but not yet
device-verified, and what each platform physically cannot do (with
the closest equivalent).

## Architecture (reuse, don't rewrite)

- **One account/pairing:** email-login pairing with laptop approval
  (existing). Every device gets a revocable device token; legacy PIN
  remains only as fallback for the already-paired iPhone. Device
  registry lives on the laptop (`devices` in config, managed only
  from the laptop R bar: `devices`, `remove device <id>`).
- **Hub:** the Windows receiver (FastAPI, port 8765) is the ecosystem
  hub on the LAN; Tailscale reaches it away from home where already
  paired. Discovery: UDP 48765 announcements (name, platform, share
  capability). No cloud, no third-party dependence, free only.
- **Sync protocol:** existing REST/WebSocket API + R Drop Share offer
  protocol (`docs/r-drop-share.md`). Clipboard/text rides the same
  offer flow with accept prompts — no silent clipboard access.
- **Security model (standing requirement):** paired/trusted only,
  receiver accept before files/text land, localhost-only desktop API,
  hashed passwords/tokens, size/disk/rate limits, no auto-open, phone
  control default OFF + double-gated + kill switch, SSH off by
  default. Widgets show status only; actions that matter still need
  the paired device + accept/approval.

## Feature matrix

Legend: ✅ built+verified on device · 🟡 built, device test pending ·
🔜 planned · ⛔ platform cannot, closest equivalent noted.

| Feature | Windows | iPhone | Android (Flip 5) | Linux/Kali | Wear OS (Watch 4) | TV / Xstream / car tab |
|---|---|---|---|---|---|---|
| Floating drop / widget | ✅ liquid drop | 🟡 WidgetKit small/medium | 🟡 App Widget | 🟡 Tk floating widget | 🟡 Tile | 🔜 leanback home row declared |
| R search bar / chat answers | ✅ drop bar | ✅ mobile-live UI | ✅ WebView UI | 🟡 widget status; chat via web UI | 🟡 voice commands (allowlist) | 🟡 WebView UI, D-pad |
| R Drop Share send | 🟡 panel + drag + context menu | 🟡 Share tab + Share Extension | 🟡 Share tab + share-sheet target | 🟡 widget/CLI send | ⛔ tiny screen → share status/approve | 🟡 receive via Share tab |
| R Drop Share receive | 🟡 accept prompt in drop | 🟡 inbox accept in Share tab | 🟡 inbox accept | 🔜 | 🔜 approve prompt | 🟡 inbox accept |
| Clipboard/text share | 🟡 via offer, saved .txt | 🟡 via offer | 🟡 via offer | 🟡 via offer text | 🔜 | 🟡 |
| Notifications | ✅ legacy UI | 🔜 | 🟡 phone-control listener (gated) | 🔜 | 🟡 watch notifications | 🔜 |
| Media/volume control | ✅ | ✅ drawer | ✅ drawer | 🔜 | 🟡 watch app | 🟡 drawer, D-pad |
| PC remote / trackpad | — (is the PC) | ✅ | ✅ | 🔜 web UI | ⛔ → media/approve only | ⛔ no touch → D-pad remote |
| Phone control (laptop→phone) | ✅ viewer | ⛔ iOS limits → AirPlay mirror | 🟡 agent, default OFF | 🔜 | 🟡 approve (gated) | — |
| Buds Live control status | 🟡 R-bar buds on/off | 🔜 | 🔜 | 🔜 | 🔜 | — |
| Attendance / health reminders | ✅ reminders via Muse | ✅ | 🔜 | 🔜 | 🟡 attendance location in watch app | — |
| R Multi Control (edge-crossing input) | 🟡 DeX panel + edge focus + keyboard/clipboard forwarding | ⛔ iOS no other-app control → R workspace + continuity | 🟡 Accessibility-gated input (existing phone control) | 🔜 synergy-style session | ⛔ → approve/status | 🔜 D-pad/keyboard forwarding |
| R DeX desktop workspace | 🟡 `/dex` windowed panels | 🟡 via laptop/TV screen | 🟡 via laptop/TV; freeform where Android supports | 🔜 browser | ⛔ → tile/status | 🟡 leanback + `/dex` in browser |
| Device battery/status | ✅ bootstrap/devices | 🔜 | 🟡 phone-control device info | 🟡 widget status | 🟡 tile status | 🔜 |

"All features everywhere" honestly means: every feature that the
platform allows, with the closest equivalent where it doesn't
(iOS cannot be remote-controlled like Android; a watch cannot be a
trackpad; a TV has no touch). Nothing above marked 🟡 is claimed
working on Rushi's devices until tested there.

## Widgets in this repo

- **Windows:** the floating liquid drop *is* the widget (always on
  top, no extra buttons; share/status by telling R). No separate
  widget window — that would break the 2026-12-25 UI rule.
- **Android:** `RWidgetProvider` home-screen widget (status + tap to
  open/share). Build/device test pending (Flip 5 in Surat).
- **iPhone:** `ios-app/RWidget` WidgetKit small/medium + App Group
  status. Compile/signing/device pending.
- **Linux/Kali:** `linux-widget/r_widget.py` floating Tk widget +
  `--status`/`--share` CLI + `install.sh`. Logic self-test passes in
  VM; Kali device test pending.
- **Wear OS:** `RTileService` tile (status + tap to open). Build/
  device pending (Galaxy Watch 4).
- **TV:** leanback launcher + touchscreen-optional declarations in
  the Android manifest so the same APK installs on Android TV /
  Airtel Xstream / Android 9 car tab; D-pad use of the existing UI.
  Dedicated leanback home screen is next phase.

## Next phases

1. Device-verify Drop Share + widgets per platform (laptop on first).
2. TV leanback home screen (status, share receiver, media) D-pad-first.
3. Clipboard sync prompt on desktop (copy accepted text on click).
4. Battery/status aggregation in drop (`devices` with battery).
5. iOS widget live status via App Group refresh after pairing changes.

## R DeX (Phase 3, Samsung DeX-style desktop mode)

V1 built: `/dex` web workspace on the laptop/TV big screen —
windowed, draggable, resizable R panels (R Drop Share with accept
prompts, Devices, Media control, Photos, Notifications), taskbar
launcher, R search bar (`share`, `airdrop on/off`, panel names),
drag-files-anywhere to share to the phone. Tell R `dex` in the drop
bar to open it. Localhost-only page + desktop API; session ends by
closing the window; phone side still accepts every share.

Honest limits: true Samsung DeX — every Android app windowed on an
external display — needs Samsung firmware / Android desktop-mode
APIs and cannot be replicated from our app alone, and iPhone cannot
do it at all. R DeX V1 is the R workspace + file/clipboard/
notification/media continuity layer. Where an Android device itself
supports desktop/freeform mode, R Control can run windowed there;
on TV the leanback R home is the equivalent. No full-DeX-parity
claim. Device verification pending (laptop off, Flip 5 in Surat).

## R Multi Control (Phase 4, Samsung Multi Control-style, ours)

Samsung's Multi Control needs Windows 11 + Bluetooth 5.0+ + Galaxy
One UI 5.1+ + Samsung account; Rushi's laptop is Windows 10 and main
phone is iPhone, so we build our own cross-platform version and do
not install Samsung's app.

V1 built in R DeX (`/dex`, tell R `multi control`): arrange the
phone left/right/top/bottom of the laptop screen, push the cursor
past that edge and input focus switches to the phone session with a
visible banner; Esc (or `multi control off` in the R bar, or the
panel kill button) disconnects instantly. Keyboard follows focus —
typing forwards to the Android phone through the existing
double-gated phone-control `input` capability (default OFF, phone
toggle + Android Accessibility consent required on the phone for
tap/scroll/type in other apps; within-R-app control otherwise).
Clipboard text sends via the gated `clipboard_set` command
(opt-in capability, 4000-char cap); files/images cross via R Drop
Share drag-drop. No typed content is stored; phone-control audit
logs session/toggle/command types only, never clipboard text.

Honest limits: iPhone cannot be cursor-controlled or typed into
other apps (iOS restriction) — V1 there is R workspace focus +
clipboard/file continuity. True synergy-style input sharing between
two computers and TV D-pad forwarding are next phase. Device
verification pending (laptop off, Flip 5 in Surat, Accessibility
must be enabled by hand on the phone).
