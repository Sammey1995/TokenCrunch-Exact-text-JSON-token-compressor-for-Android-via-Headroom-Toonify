#!/bin/bash
# Manual APK build pipeline (no Gradle/AGP): aapt2 link -> kotlinc -> d8
# -> zip assembly -> zipalign -> apksigner. Used for the probe and the
# real app so the build is fully offline and reproducible on this VM.
# Usage: build-apk.sh <project-dir> <output-apk>
set -euo pipefail
PROJ="$1"; OUT="$2"
SDK=~/compressor-build/android-sdk
BT=$SDK/build-tools/34.0.0
AJAR=$SDK/platforms/android-34/android.jar
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Debug signing key: generated once, reused for every local build so
# reinstalls on Samuel's devices don't trip the signature-change block.
KS=~/compressor-build/debug.keystore
if [ ! -f "$KS" ]; then
  keytool -genkeypair -keystore "$KS" -storepass android -keypass android \
    -alias androiddebugkey -keyalg RSA -keysize 2048 -validity 10000 \
    -dname "CN=Android Debug,O=Samuel Falk,C=US" >/dev/null 2>&1
fi

# 1) Link the manifest (and resources, when the project has a res/ dir).
RESARG=""
[ -d "$PROJ/res" ] && RESARG="$WORK/res.zip"
if [ -n "$RESARG" ]; then
  $BT/aapt2 compile --dir "$PROJ/res" -o "$RESARG"
fi
$BT/aapt2 link -o "$WORK/base.apk" -I "$AJAR" --manifest "$PROJ/AndroidManifest.xml" $RESARG

# 2) Compile Kotlin sources (stdlib bundled into the jar for d8).
~/compressor-build/kotlinc/bin/kotlinc "$PROJ/src" -classpath "$AJAR" \
  -include-runtime -d "$WORK/classes.jar" 2>&1 | grep -v '^warning:' || true

# 3) Dex.
mkdir -p "$WORK/dex"
$BT/d8 --lib "$AJAR" --output "$WORK/dex" "$WORK/classes.jar"

# 4) Assemble: base APK + dex + native libs + assets.
cp "$WORK/base.apk" "$WORK/app.apk"
cd "$PROJ"
zip -q -j "$WORK/app.apk" "$WORK/dex/classes.dex"
[ -d lib ] && zip -q -r "$WORK/app.apk" lib
[ -d assets ] && zip -q -r "$WORK/app.apk" assets

# 5) Align + sign.
$BT/zipalign -f -p 4 "$WORK/app.apk" "$WORK/aligned.apk"
$BT/apksigner sign --ks "$KS" --ks-pass pass:android --key-pass pass:android \
  --out "$OUT" "$WORK/aligned.apk"
echo "BUILT: $OUT ($(du -h "$OUT" | cut -f1))"
