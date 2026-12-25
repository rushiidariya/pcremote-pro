# Phone control (laptop → Flip 5) + Wear OS watch app

Laptop thi Android phone control, ane Galaxy Watch 4 mate R app.
Phone/watch pairing pachhi thase (Flip 5 Surat chhe) — badhu taiyaar chhe,
aa file ma exact steps chhe.

## Design / security (no silent control, ever)

- **Only approved devices**: phone/watch must be email-login paired and
  approved on the laptop (PR #3 flow). The legacy PIN is *refused* for
  phone control — a PIN holder cannot control the phone.
- **Double gate per capability**: laptop toggle (R bar, default OFF) AND
  phone toggle (default OFF) AND Android's own consent must all allow it:
  - screen → MediaProjection "Start recording / cast" dialog, fresh consent
    every session (Android rule, cannot be bypassed)
  - tap/swipe/text → Accessibility service, enabled by hand in Settings
  - notifications read/reply → Notification access, enabled by hand
- **Visible**: phone agent runs only after tapping Start in the app, as a
  foreground service with a persistent notification. No boot auto-start.
- **Kill switches**: laptop R bar `phone kill` (all off + queues dropped)
  and phone app 🛑 button (agent stop + all toggles off).
- **Commands only from laptop**: `/api/desktop/phone/*` is localhost-only;
  the phone long-polls (`/api/phone/poll`). LAN devices cannot inject.
- **Audit log**: every toggle/command/result/watch-approval in
  `%APPDATA%\RControl\audit.log` (no tokens, clipboard text or file bytes).
- **Watch approval default OFF**: login approval stays laptop-only. Only if
  you run `phone watch approve on` can the approved watch approve logins.
- Transport: plain HTTP on home Wi-Fi / Tailscale, same as the rest of
  R Control today. Use trusted networks only. HTTPS is a future step.
- Honest Android limits: clipboard *read* works only while R Control is in
  the foreground (Android 10+ rule); screen consent re-asks each session;
  Samsung may kill background apps — set battery to Unrestricted (button
  in the app); file list/get uses MediaStore (no broad storage permission),
  max ~20 MiB per file.

## Capabilities

| Capability | Commands |
|---|---|
| screen | live view (~3 fps JPEG, 720p), screenshot |
| input | tap, swipe, long-press, type text, back/home/recents |
| notifications | list, live forward, reply (RemoteInput), dismiss |
| files | list recent, download to laptop, upload to Downloads/RControl |
| clipboard | get (foreground only), set |
| device | info/battery, find (loud ring + flashlight, auto-stop 2 min), lock |

Laptop use: R bar `phone status`, `phone screen on` (etc. per capability),
`phone open` (viewer page: screen + click=Tap, drag=swipe, buttons,
toggles, kill switch), `phone kill`, `watch message <text>`.

## Flip 5 steps (jyare phone male tyare)

1. Laptop par R Control update kar (`update check` → `update kar`) jethi
   phone-control server aavi jay. Email login set hoy (`set email`).
2. Flip 5 par `R-Control-Android.apk` install kar (unknown apps allow karvu
   padse ek vaar). Laptop ane phone ek j Wi-Fi par, athva Tailscale IP vapro.
3. App kholi email + password thi login kar → laptop R bar: `pending` →
   `approve <id>`.
4. App ma upar **Phone** button → Phone control screen:
   - je capability joie e ON kar (badhu default OFF)
   - button 1: Accessibility → R Control ON (tap/swipe mate)
   - button 2: Notification access → R Control ON
   - button 3: Screen permission → Allow (darek screen session mate)
   - Battery button: Unrestricted kar
   - **▶ Agent START** dabav (upar notification dekhase = agent ON)
5. Laptop R bar: `phone status` (phone dekhase), `phone screen on`,
   `phone input on`, pachhi `phone open` — screen par click = tap,
   drag = swipe.
6. Bandh karvu hoy to: laptop `phone kill` athva phone par 🛑 button.

## Galaxy Watch 4 steps (Wear OS)

Watch iPhone sathe barabar pair nathi thati, etle R watch app laptop sathe
sidhu Wi-Fi par vaat kare chhe. Install ADB thi (ek vaar):

1. Watch: Settings → About watch → Software → Software version par 7 vaar
   tap (Developer mode). Pachhi Settings → Developer options →
   **ADB debugging ON** + **Debug over Wi-Fi ON**. Watch nu IP note kar.
2. Laptop/PC par (adb joie — Android platform-tools, free):
   ```
   adb connect <watch-ip>:5555
   adb install -r R-Control-Wear.apk
   ```
   Watch par "Allow debugging" aave to Allow kar.
   (Alternative: Wear OS companion app thi sideload nathi thatu; Play Store
   par mukvu hoy to pachhi — atyare ADB j rasto chhe, honest vaat.)
3. Watch par R Control khol: laptop IP:8765 + email nakh → **Code mokal**
   → code email/laptop (`login code`) mathi joi ne nakh → **Verify + pair**
   → laptop R bar `pending` → `approve <id>`.
4. Watch features: 🎤 voice command R ne (fakt safe commands sidha chalshe:
   ssh status / devices / pending / phone status / account / attendance;
   biju badhu laptop par confirm mate dekhase), 📍 attendance location
   laptop par, 📱 status/battery, R na notifications (vibrate sathe;
   laptop thi `watch message <text>`), ✅ login approve — fakt laptop par
   `phone watch approve on` karyu hoy to j (default OFF, laptop-only safe).
5. Watch ane laptop ek j Wi-Fi par joie (athva Tailscale IP — watch par
   Tailscale app nathi, etle ghar nu Wi-Fi j practical chhe).

## Build

- Phone APK: `android/tools/build-apk-manual.sh` (VM toolchain: JDK 17 +
  kotlinc + build-tools 34) or Gradle/Android Studio in `android/`.
- Wear APK: `wear/tools/build-apk-manual.sh` or Gradle in `wear/`.
- Server tests: `cd windows-receiver && python -m unittest discover -s tests -v`
- Debug-signed APKs: signature continuity mate release keystore joie
  (docs/email-login.md ma chhe). Auto-update phone app ma chhe j.
