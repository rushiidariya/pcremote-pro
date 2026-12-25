# R Control — Android app

Minimal native wrapper for Samsung Flip 5 (and any Android 8+ phone):
email login -> laptop approval -> full R Control mobile UI in a WebView.

## Build the APK
No Android Studio needed. Either:
- **GitHub Actions (easiest):** copy `docs/android-apk-workflow.yml` from the
  repo root to `.github/workflows/android-apk.yml` (one-time; Muse's GitHub
  App has no workflows permission), then Actions tab -> "Build R Control
  Android APK" -> Run workflow -> download the `R-Control-Android-APK`
  artifact (`app-debug.apk`, debug-signed, installable).
- **Locally:** JDK 17 + Android SDK 34 + Gradle 8.7:
  `gradle -p android assembleDebug`
  APK lands in `android/app/build/outputs/apk/debug/app-debug.apk`.

## Install + pair (Flip 5)
1. Copy the APK to the phone, open it, allow "install unknown apps" for
   your file manager/browser when Android asks.
2. On the laptop, R bar: `set email` (once) — set your email + password.
3. Same Wi-Fi as the laptop (or Tailscale on both). Open the app, enter the
   laptop address shown by R Control (e.g. `192.168.1.73:8765`), your email
   and password, tap **Login**.
4. On the laptop R bar type `pending`, then `approve <id>`. The phone pairs
   automatically and opens R Control. The device token is stored encrypted
   with the Android Keystore; removing the device on the laptop
   (`remove device <id>`) revokes it instantly.

## Auto-update
The app checks GitHub Releases on launch (quiet) and via **Update check**
(login screen) / **Update** (remote bar). It only offers an update when the
latest release carries a newer `R-Control-Android-vX.Y.Z.apk` asset —
versionName matches the release tag (e.g. v3.6.15 → 3.6.15, versionCode
30615). Downloads are allowlisted to this repo's release URLs, verified by
size + SHA-256 digest + package/version check, and installed through
Android's own installer confirmation (never silent; allow "install unknown
apps" for R Control once). Releases get the APK attached automatically once
`docs/android-apk-workflow.yml` is copied to `.github/workflows/`, and
seamless updates need the release keystore secrets — full details in
`docs/email-login.md` ("Android auto-update" / "Release keystore").
Pure-logic checks: `kotlinc app/src/main/java/com/rcontrol/android/UpdateLogic.kt tools/UpdateLogicCheck.kt -include-runtime -d /tmp/check.jar && java -jar /tmp/check.jar`
