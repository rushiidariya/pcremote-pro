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

## Android auto-update (GitHub Releases, like Windows/iPhone)

The Android app updates itself from the same GitHub Releases as Windows:

1. **Check:** on every launch (quiet) and via the **Update check** button on
   the login screen / **Update** button in the remote bar (reports either
   way). It reads
   `https://api.github.com/repos/rushiidariya/pcremote-pro/releases/latest`.
2. **Version convention (one version everywhere):** release tag `vX.Y.Z` →
   Android `versionName X.Y.Z`, `versionCode X*10000+Y*100+Z`, APK asset
   named **`R-Control-Android-vX.Y.Z.apk`** attached to that release. The
   asset-name version is compared with the installed version; a release
   with no APK asset (Windows/iOS-only, like v3.6.14 today) is handled
   gracefully — no prompt, manual check explains it.
3. **Prompt:** if a newer APK exists, the app shows an R-style dialog
   (version, size, release notes) — *Update kar* / *Pachhi*. Nothing
   downloads without tapping Update.
4. **Download + verify:** only from
   `https://github.com/rushiidariya/pcremote-pro/releases/download/<tag>/R-Control-Android-vX.Y.Z.apk`
   (hardcoded allowlist; redirect hops must stay HTTPS on GitHub's own
   download hosts; 100 MB cap). Downloaded bytes must match the asset size
   and, when GitHub provides it, the asset's SHA-256 digest (a malformed
   digest fails closed). The APK's package name must be
   `com.rcontrol.android` and its versionCode newer than installed,
   whatever the file name claims.
5. **Install:** handed to Android's PackageInstaller. **No silent install**
   — Android always shows its own confirmation, and the user must allow
   "install unknown apps" for R Control once (the app deep-links to that
   Settings page if needed).

### Making releases carry the APK

Copy `docs/android-apk-workflow.yml` to `.github/workflows/android-apk.yml`
once (Muse's GitHub App has no workflows permission). After that, every
published release automatically gets `R-Control-Android-vX.Y.Z.apk`
attached, versioned from the tag. A manual workflow run with a
`release_tag` input attaches the APK to an existing release instead.

### Release keystore (required for seamless updates)

Android only updates an app in place if the new APK is signed with the
**same key** as the installed one. Today's APK is debug-signed, and CI
debug keys are generated fresh per run — so debug APKs install fresh but
can never auto-update over each other. One-time fix:

1. Generate a release keystore (on your own machine; pick strong passwords
   and **back the file + passwords up** — losing them means users must
   uninstall/reinstall to ever update again):
   ```
   keytool -genkeypair -v -keystore rcontrol-release.keystore -alias rcontrol -keyalg RSA -keysize 2048 -validity 10000
   ```
2. Base64-encode it: `base64 -w0 rcontrol-release.keystore` (macOS/Linux)
   or `[Convert]::ToBase64String([IO.File]::ReadAllBytes("rcontrol-release.keystore"))`
   (PowerShell).
3. In GitHub repo → Settings → Secrets and variables → Actions, add:
   `ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASSWORD`,
   `ANDROID_KEY_ALIAS` (`rcontrol`), `ANDROID_KEY_PASSWORD`.
   **Never commit the keystore or passwords to the repo.**
4. The workflow then builds a release-signed APK automatically (without
   the secrets it warns and falls back to debug-signed).
5. **One-time transition:** the first release-signed APK cannot update over
   the debug-signed install (different key) — uninstall the old app,
   install the release-signed one, and pair again (email login + laptop
   approval). Every update after that is seamless.
