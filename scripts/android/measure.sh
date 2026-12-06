#!/usr/bin/env bash
# Install an APK on the emulator and run a scripted, model-free measurement.
# Env: APK_URL, APP_ID, MEASURE_PLAN (a JSON file), OUT
set -euo pipefail
mkdir -p "${OUT:-results/measure}/screens"
curl -fsSL -o app.apk "$APK_URL"
echo "installing: $(sha256sum app.apk)"
adb install -r -g app.apk
export APK=app.apk
python3 scripts/android/measure.py
