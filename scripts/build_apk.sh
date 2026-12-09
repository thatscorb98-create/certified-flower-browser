#!/usr/bin/env bash
# Build a signed, installable APK from the static site in dist/.
#
#   ./scripts/build_apk.sh            # build build/CertifiedFlower.apk
#   ANDROID_SDK_ROOT=... JAVA_HOME=... ./scripts/build_apk.sh
#
# Everything heavy (JDK, Android SDK) lives in /tmp/androidbuild by default, not
# in the repo. Missing tools are installed on first run. No Gradle, no AndroidX:
# aapt2 -> javac -> d8 -> zipalign -> apksigner, all from the SDK build-tools.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOOLS="${ANDROID_TOOLS_DIR:-/tmp/androidbuild}"
SDK="${ANDROID_SDK_ROOT:-$TOOLS/sdk}"
JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk}"
BT="$SDK/build-tools/34.0.0"
PLATFORM="$SDK/platforms/android-34/android.jar"
APP="$ROOT/android/app/src/main"
OUT="$ROOT/build"
KEYSTORE="$TOOLS/debug.keystore"
KS_PASS="android"

export JAVA_HOME PATH="$JAVA_HOME/bin:$PATH"

say() { printf '\n== %s\n' "$1"; }

if [ ! -x "$JAVA_HOME/bin/java" ] || [ ! -x "$BT/aapt2" ] || [ ! -f "$PLATFORM" ]; then
  say "Installing JDK 17 + Android SDK 34 into $TOOLS (first run only)"
  mkdir -p "$TOOLS" && cd "$TOOLS"
  if [ ! -x "$TOOLS/jdk/bin/java" ]; then
    curl -sSL -o jdk.tar.gz "https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse"
    tar xzf jdk.tar.gz && rm -f jdk.tar.gz
    mv jdk-17* jdk
  fi
  if [ ! -x "$TOOLS/cmdline-tools/latest/bin/sdkmanager" ]; then
    curl -sSL -o cmdline-tools.zip "https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip"
    unzip -q cmdline-tools.zip -d cmdline-tools
    mv cmdline-tools/cmdline-tools cmdline-tools/latest
    rm -f cmdline-tools.zip
  fi
  mkdir -p "$SDK"
  yes | "$TOOLS/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK" --licenses >/dev/null
  "$TOOLS/cmdline-tools/latest/bin/sdkmanager" --sdk_root="$SDK" \
      "platforms;android-34" "build-tools;34.0.0" >/dev/null
fi

say "Syncing dist/ into the app assets"
rm -rf "$APP/assets"
mkdir -p "$APP/assets"
cp -r "$ROOT/dist/." "$APP/assets/"
rm -f "$APP/assets/data/image-index.json" "$APP/assets/data/photo-cache.json" \
      "$APP/assets/_worker.js" "$APP/assets/manifest.json"
# never bundle a previously built APK into the new one
rm -f "$APP"/assets/*.apk
test -f "$APP/assets/index.html"
test -f "$APP/assets/app.js"
test -f "$APP/assets/data/strains.json"

rm -rf "$OUT/classes" "$OUT/gen"
mkdir -p "$OUT/classes" "$OUT/gen" "$OUT/dex"

say "Compiling resources (aapt2)"
"$BT/aapt2" compile --dir "$APP/res" -o "$OUT/res.zip"
"$BT/aapt2" link \
  -o "$OUT/base.apk" \
  -I "$PLATFORM" \
  --manifest "$APP/AndroidManifest.xml" \
  "$OUT/res.zip" \
  --java "$OUT/gen" \
  -A "$APP/assets" \
  --min-sdk-version 24 \
  --target-sdk-version 34 \
  --version-code 1 --version-name 1.0

say "Compiling Java + generating R.java"
javac -encoding UTF-8 -source 8 -target 8 -nowarn \
  -classpath "$PLATFORM" \
  -d "$OUT/classes" \
  $(find "$APP/java" "$OUT/gen" -name '*.java')

say "Dexing (d8)"
"$BT/d8" --lib "$PLATFORM" --min-api 24 --output "$OUT/dex" \
  $(find "$OUT/classes" -name '*.class')

say "Packaging, aligning, signing"
( cd "$OUT/dex" && zip -q "$OUT/base.apk" classes.dex )
"$BT/zipalign" -f -p 4 "$OUT/base.apk" "$OUT/aligned.apk"

if [ ! -f "$KEYSTORE" ]; then
  keytool -genkeypair -v -keystore "$KEYSTORE" -storepass "$KS_PASS" -keypass "$KS_PASS" \
    -alias certified -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Certified Flower, O=Corbin, C=US" >/dev/null 2>&1
fi

"$BT/apksigner" sign --ks "$KEYSTORE" --ks-pass "pass:$KS_PASS" --key-pass "pass:$KS_PASS" \
  --ks-key-alias certified --min-sdk-version 24 \
  --out "$OUT/CertifiedFlower.apk" "$OUT/aligned.apk"

rm -f "$OUT/base.apk" "$OUT/aligned.apk" "$OUT/res.zip"
rm -rf "$OUT/dex" "$OUT/classes"

say "Verifying"
"$BT/apksigner" verify --min-sdk-version 24 "$OUT/CertifiedFlower.apk" && echo "signature ok"
"$BT/aapt2" dump badging "$OUT/CertifiedFlower.apk" | grep -E "^package|^application-label|^sdkVersion|^targetSdkVersion"
echo "size: $(du -h "$OUT/CertifiedFlower.apk" | cut -f1)  ->  $OUT/CertifiedFlower.apk"
