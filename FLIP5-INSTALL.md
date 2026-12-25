# R Control — Flip 5 install + approvals (ready checklist)

APK: `R-Control-Android.apk` — version 3.6.14 (versionCode 30614),
package `com.rcontrol.android`, debug-signed.
SHA-256: `81e1e18a94edefc44849994e986738057a712992a0934baa947e4e967a0e56bd`
(verify after copying to the phone if you want — optional.)

Do this when the Flip 5 is with you. ~5 minutes. Laptop must be on,
R Control running, phone + laptop on same Wi-Fi (or Tailscale on both).

## 1. Install the APK (unknown-apps approval)
1. Copy `R-Control-Android.apk` to the Flip 5 (USB / WhatsApp to self /
   Drive — any way), open it from Files/Downloads.
2. Android will block it first time: tap **Settings** in the popup →
   turn ON **Allow from this source** (for Files/browser, whichever you
   opened it from) → back → **Install**.
3. If Play Protect warns: **More details → Install anyway** (it's our own
   app, debug-signed, not from Play Store — that's why it warns).

## 2. Email login + laptop approval (pairing)
1. On laptop first (once only): click the water drop → type `set email` →
   your email → password (8+ chars). Skip if already set.
2. Open **R Control** on Flip 5. It checks for updates quietly on launch —
   ignore that for now (no Android APK on GitHub Releases yet, so no popup).
3. Enter laptop address (shown in R Control, e.g. `192.168.1.73:8765`),
   device name, your email + password → **Login**.
   (Or one-time code: **Send / show code** → code shows on laptop via
   R bar `login code` unless SMTP is set → enter code → **Verify code**.)
4. On laptop R bar: type `pending` → `approve <id>` shown there.
5. Phone pairs automatically and opens R Control. Done — token is stored
   encrypted on the phone; removing the device on laptop
   (`remove device <id>`) revokes it instantly.

## 3. Auto-update approval (one time, when first update comes)
- When a newer release carries `R-Control-Android-vX.Y.Z.apk`, the app
  shows "Navu version … Update kar / Pachhi" on launch, or tap
  **Update check** (login screen) / **Update** (top bar) anytime.
- First update only: Android asks to allow R Control to install apps —
  app opens the right Settings page → turn ON **Allow from this source**
  for R Control → back → tap Update again.
- Download is verified (size + SHA-256 + package check), then Android's
  own installer asks **Update?** — tap it. Never silent.

## Known one-time thing later
This APK is debug-signed. When we add the release keystore (GitHub
secrets) + copy `docs/android-apk-workflow.yml` to
`.github/workflows/android-apk.yml`, the first release-signed APK will
need uninstall → install → pair once again. After that, updates are
seamless. Details: `docs/email-login.md`.
