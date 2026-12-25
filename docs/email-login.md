# Email-login pairing + Android APK

PIN/IP pairing is replaced as the main way in: **any device where you log in
with your email becomes your device — after you approve it on the laptop.**
Device management (add / approve / reject / remove) happens only through R
on the laptop. The legacy PIN still works as a fallback, so the
already-paired iPhone is not broken.

## One-time setup (laptop)
1. Click the water drop, type `set email`.
2. Type your email, Enter. Type a password (8+ chars, masked), Enter.
   Only a PBKDF2-HMAC-SHA256 hash is stored (`%APPDATA%\RControl\config.json`);
   the password itself is never stored, hardcoded, or sent anywhere.

## Pair a device (Samsung Flip 5 / any browser)
1. Install the APK (see `android/README.md`) or open `http://<laptop-ip>:8765/login`.
2. Enter laptop address, your email + password (or one-time code), tap Login.
3. On the laptop R bar: `pending` → `approve <id>` (or `reject <id>`).
4. The device receives its token once and opens R Control. Done.

R bar commands: `set email`, `account`, `devices`, `pending`,
`approve <id>`, `reject <id>`, `remove device <id>`, `login code`.

## One-time code: honest limits
- **With SMTP configured**, the 6-digit code is truly emailed. Configure
  non-secret settings via the localhost API
  (`POST /api/desktop/account/smtp` `{host, port, username, from, use_tls}`)
  and put the SMTP password ONLY in the `RCONTROL_SMTP_PASSWORD`
  environment variable — never in config.json, the repo, or chat.
  Any free SMTP you already have works (e.g. your mail provider's SMTP with
  an app password); no paid third-party service is required.
- **Without SMTP**, there is no way to email a code, so the code is shown
  only on the laptop (R bar: `login code`) and typed into the device.
  Laptop approval is still required either way.

## Security notes
- Approval, account setup, SMTP config, device list/removal:
  `/api/desktop/*`, localhost-only (server middleware). A phone or another
  PC on the Wi-Fi cannot approve itself or remove devices.
- Device tokens: random, shown to the device exactly once, stored only as
  SHA-256 hashes; removal revokes instantly. Android stores its token
  encrypted with the Android Keystore.
- Login requests/codes expire in 10 minutes; codes are one-time, max 5
  tries; failed logins are rate-limited per IP+email; code requests answer
  generically (no email enumeration); `/api/info` does not leak the email.
- Audit log: `%APPDATA%\RControl\audit.log` (setup, pending, approve,
  reject, remove — no passwords/codes/tokens).
- Transport is still plain HTTP on the LAN (same as PIN pairing today):
  use your own Wi-Fi or Tailscale, not public networks. HTTPS with a local
  certificate is a future step.

## API summary
Device side (LAN): `POST /api/login/request` (email+password),
`POST /api/login/code/request`, `POST /api/login/code/verify`,
`GET /api/login/status?request_id=…` (header `X-Claim-Secret`).
Laptop side (localhost only): `GET/POST /api/desktop/account[/setup|/smtp]`,
`GET /api/desktop/login/pending`, `POST /api/desktop/login/approve|reject`,
`GET /api/desktop/devices`, `POST /api/desktop/devices/remove`.
Approved tokens work everywhere the PIN worked (`?pin=<token>`).

Tests: `cd windows-receiver && python -m unittest discover -s tests -v`
