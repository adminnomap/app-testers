#!/usr/bin/env bash
# Repack a prebuilt APK so Android 11+ will install it, and sign it with a
# throwaway key. For test builds zipped by hand: Android rejects an APK that
# targets 30+ when resources.arsc is deflated or not 4-byte aligned, and Play
# rejects one without a v2 signature. Same contents, different packaging.
# Usage: repack_for_test.sh <url-or-path> <out.apk>
set -euo pipefail
SRC=$1
OUT=$(realpath -m "$2")
WORK=$(mktemp -d)
cd "$WORK"
case "$SRC" in
  http://*|https://*) curl -fsSL -o in.apk "$SRC" ;;
  *) cp "$SRC" in.apk ;;
esac
python3 - <<'PY'
import zipfile
src, dst = zipfile.ZipFile('in.apk'), zipfile.ZipFile('raw.apk', 'w')
for i in src.infolist():
    if i.filename.startswith('META-INF/'):   # a stale v1 signature: apksigner writes its own
        continue
    stored = i.filename == 'resources.arsc' or i.filename.endswith('.so')
    dst.writestr(i, src.read(i.filename), zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED)
dst.close()
PY
find_tool() {
  command -v "$1" 2>/dev/null && return 0
  ls -d "${ANDROID_HOME:-/usr/local/lib/android/sdk}"/build-tools/*/"$1" 2>/dev/null | tail -1
}
Z=$(find_tool zipalign) || { echo "no zipalign"; exit 1; }
A=$(find_tool apksigner) || { echo "no apksigner"; exit 1; }
echo "zipalign: $Z"; echo "apksigner: $A"
"$Z" -f -p 4 raw.apk aligned.apk
keytool -genkeypair -keystore ks.jks -storepass android -keypass android -alias test \
  -keyalg RSA -keysize 2048 -validity 3650 -dname CN=test >/dev/null 2>&1
"$A" sign --ks ks.jks --ks-pass pass:android --key-pass pass:android --out "$OUT" aligned.apk
"$A" verify --print-certs "$OUT" | head -4
echo "repacked: $(sha256sum "$OUT")"
