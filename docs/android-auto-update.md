# Android/TV auto-update

- App checks paired laptop first: GET /api/android-update (manifest) +
  /api/android-update/apk, staged in %APPDATA%/RControl/android-update/
  as R-Control-Android-vX.Y.Z.apk. SHA-256 + package/version + Android
  signature continuity verified before install.
- Fallback: GitHub latest release asset R-Control-Android-vX.Y.Z.apk.
- Check on launch + every 6h while app alive; download auto-starts,
  Android shows one Install confirmation (silent install not possible
  without device-owner; install-unknown-apps permission once).
- Release flow: every GitHub release must include the Android APK asset
  alongside R-Control-Setup.exe. CI workflow (.github/workflows/build-all.yml)
  currently publishes Windows exe only; Muse GitHub App lacks workflows
  permission, so workflow edit must be done by Rushi or after granting
  workflows permission. Until then upload APK asset to each release manually
  (gh release upload vX.Y.Z R-Control-Android-vX.Y.Z.apk) or stage it on the
  paired laptop for LAN update.
