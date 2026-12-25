#!/bin/bash
# Manual Wear OS APK build without Gradle/Android Studio (VM toolchain):
# JDK 17 + Kotlin compiler + Android build-tools 34 + platform 34 in
# ~/workspace/android-toolchain-tmp (see docs/phone-watch-control.md).
# With Android Studio / Gradle: cd wear && ./gradlew assembleDebug
set -euo pipefail
TC=$HOME/workspace/android-toolchain-tmp
export JAVA_HOME=$(ls -d $TC/tools/jdk-*/ | head -1)
export PATH=$JAVA_HOME/bin:$PATH
BT=$TC/sdk/build-tools-34
ANDROID_JAR=$TC/sdk/platforms/android-34/android.jar
APP=$(cd "$(dirname "$0")/.." && pwd)/app
WORK=$TC/build-wear
VERSION_NAME=${VERSION_NAME:-3.6.14}
VERSION_CODE=${VERSION_CODE:-30614}
rm -rf "$WORK"; mkdir -p "$WORK/res" "$WORK/gen"
$BT/aapt2 compile --dir "$APP/src/main/res" -o "$WORK/res.zip"
sed 's|<manifest |<manifest package="com.rcontrol.wear" |' \
  "$APP/src/main/AndroidManifest.xml" > "$WORK/AndroidManifest.xml"
$BT/aapt2 link -o "$WORK/unsigned.apk" -I "$ANDROID_JAR" \
  --manifest "$WORK/AndroidManifest.xml" --java "$WORK/gen" \
  --version-code $VERSION_CODE --version-name $VERSION_NAME \
  --min-sdk-version 30 --target-sdk-version 34 "$WORK/res.zip"
$TC/tools/kotlinc/bin/kotlinc \
  "$APP/src/main/java/com/rcontrol/wear/MainActivity.kt" \
  -classpath "$ANDROID_JAR" -include-runtime -d "$WORK/classes.jar"
mkdir -p "$WORK/dex"
$BT/d8 --lib "$ANDROID_JAR" --min-api 30 --output "$WORK/dex" "$WORK/classes.jar"
cd "$WORK" && zip -q unsigned.apk dex/classes.dex && mv dex/classes.dex classes.dex \
  && zip -q -d unsigned.apk dex/classes.dex && zip -q unsigned.apk classes.dex
$BT/zipalign -f 4 "$WORK/unsigned.apk" "$WORK/aligned.apk"
if [ ! -f "$TC/debug.keystore" ]; then
  keytool -genkeypair -keystore "$TC/debug.keystore" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Android,C=US" >/dev/null 2>&1
fi
OUT=$(cd "$(dirname "$0")/.." && pwd)/R-Control-Wear.apk
$BT/apksigner sign --ks "$TC/debug.keystore" --ks-pass pass:android --key-pass pass:android \
  --out "$OUT" "$WORK/aligned.apk"
$BT/apksigner verify --print-certs "$OUT" | head -3
$BT/aapt2 dump badging "$OUT" | head -n 5
ls -lh "$OUT"; sha256sum "$OUT"
