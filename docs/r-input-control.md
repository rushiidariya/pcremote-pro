# R Input Control — cursor, keyboard, touchscreen for R

Rushi asked (2026-12-27) for R to have full input control like Muse:
cursor, keyboard, and touchscreen (the laptop is a 2-in-1).

## How to use (tell R in the drop)
- `R control on` / `R control off` / `stop`
- `cursor 500 300`, `cursor click`, `cursor double click right`
- `type <text>`, `key enter`, `hotkey ctrl+s`
- `touch tap 500 300`, `swipe 500 800 500 300`, `scroll down`

While control is ON a banner shows at the top of the drop screen:
"💧 R control ON — Esc ke stop thi bandh".

## Safety
- **Default OFF** every start; nothing moves until Rushi enables it.
- **Instant stop:** Esc key, `stop` command, or Rushi's own physical
  mouse/keyboard/touch input pauses R immediately (watchdog).
- Localhost-only API (`/api/desktop/r-input/*`) + `X-R-Input-Token`
  header (token file in `%APPDATA%\RControl\r_input_token.txt`, also
  handed to the local drop UI via localhost bootstrap). LAN/phone
  callers are refused by the desktop-API middleware.
- Audit log records action type/coords/text **length only** — typed
  text is never stored. No keylogging.
- Rate limit 30 actions/sec, coordinates clamped to screen, text
  capped at 2000 chars, key/hotkey allowlist.
- No UAC/secure-desktop control: Windows blocks injection there and
  we do not bypass it.

## Touch
Real Windows Touch Injection (`InitializeTouchInjection` /
`InjectTouchInput`, ctypes) — apps receive genuine touch (tap, swipe,
pinch). If injection is unavailable the result says `"mode":
"emulated"` and a mouse click is used instead, clearly labelled.

## Muse route
Muse reaches the same localhost API over SSH (token read from the
token file on the laptop), so Muse can use touch tap/swipe when a
click is awkward. Same gates apply: control must be ON.
