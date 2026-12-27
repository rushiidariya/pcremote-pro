#!/bin/bash
set -euo pipefail
TC=$HOME/workspace/android-toolchain-tmp
export JAVA_HOME=$(ls -d $TC/tools/jdk-*/ | head -1)
export PATH=$JAVA_HOME/bin:$PATH
BT=$TC/sdk/build-tools-34
ANDROID_JAR=$TC/sdk/platforms/android-34/android.jar
ANDROID_DIR=$(cd "$(dirname "$0")/.." && pwd)
APP=$ANDROID_DIR/app
WORK=$TC/build
VERSION_NAME=${VERSION_NAME:-3.6.21}
VERSION_CODE=${VERSION_CODE:-30621}
rm -rf "$WORK"; mkdir -p "$WORK/res" "$WORK/gen"
# resources + manifest link
$BT/aapt2 compile --dir "$APP/src/main/res" -o "$WORK/res.zip"
# Gradle injects the package from namespace; aapt2 wants it in the manifest,
# so link against a build-dir copy with the attribute added (repo file stays
# Gradle-style).
sed 's|<manifest |<manifest package="com.rcontrol.android" |' \
  "$APP/src/main/AndroidManifest.xml" > "$WORK/AndroidManifest.xml"
$BT/aapt2 link -o "$WORK/unsigned.apk" -I "$ANDROID_JAR" \
  --manifest "$WORK/AndroidManifest.xml" \
  --java "$WORK/gen" \
  --version-code $VERSION_CODE --version-name $VERSION_NAME \
  --min-sdk-version 26 --target-sdk-version 34 \
  "$WORK/res.zip"
# kotlin -> jar (with stdlib), then dex
$TC/tools/kotlinc/bin/kotlinc \
  "$WORK/gen/com/rcontrol/android/R.java" \
  "$APP/src/main/java/com/rcontrol/android/MainActivity.kt" \
  "$APP/src/main/java/com/rcontrol/android/ShareActivity.kt" \
  "$APP/src/main/java/com/rcontrol/android/RWidgetProvider.kt" \
  "$APP/src/main/java/com/rcontrol/android/UpdateLogic.kt" \
  "$APP/src/main/java/com/rcontrol/android/Updater.kt" \
  "$APP/src/main/java/com/rcontrol/android/FileCleaner.kt" \
  "$APP/src/main/java/com/rcontrol/android/remote/RemoteCommon.kt" \
  "$APP/src/main/java/com/rcontrol/android/remote/RemoteActivity.kt" \
  "$APP/src/main/java/com/rcontrol/android/remote/AgentService.kt" \
  "$APP/src/main/java/com/rcontrol/android/remote/RControlAccessibilityService.kt" \
  "$APP/src/main/java/com/rcontrol/android/remote/RControlNotificationListener.kt" \
  -classpath "$ANDROID_JAR" -include-runtime -d "$WORK/classes.jar"
mkdir -p "$WORK/dex"
$BT/d8 --lib "$ANDROID_JAR" --min-api 26 --output "$WORK/dex" "$WORK/classes.jar"
cd "$WORK" && zip -q unsigned.apk dex/classes.dex && mv dex/classes.dex classes.dex && zip -q -d unsigned.apk dex/classes.dex && zip -q unsigned.apk classes.dex
$BT/zipalign -f 4 "$WORK/unsigned.apk" "$WORK/aligned.apk"
# debug keystore (fresh; signature continuity needs release keystore - documented)
if [ ! -f "$TC/debug.keystore" ]; then
  keytool -genkeypair -keystore "$TC/debug.keystore" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
OUT=$ANDROID_DIR/R-Control-Android.apk
$BT/apksigner sign --ks "$TC/debug.keystore" --ks-pass pass:android --key-pass pass:android \
  --out "$OUT" "$WORK/aligned.apk"
$BT/apksigner verify --print-certs "$OUT"
$BT/aapt2 dump badging "$OUT" | head -n 5
ls -lh "$OUT"; sha256sum "$OUT"
