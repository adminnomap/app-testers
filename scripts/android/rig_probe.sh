#!/usr/bin/env bash
# Measures how fast this runner's emulator can actually record motion.
# Runs inside the emulator script step (adb is connected).
set -uo pipefail
mkdir -p clips
echo "=== runner ==="
echo "nproc=$(nproc)"
free -m | head -2
if [ -e /dev/kvm ]; then echo "KVM=present"; ls -l /dev/kvm; else echo "KVM=ABSENT"; fi
"$ANDROID_HOME/emulator/emulator" -accel-check 2>&1 | tail -3 || true
echo "=== guest ==="
adb shell getprop ro.kernel.qemu
adb shell getprop ro.hardware
adb shell getprop ro.build.version.sdk
adb shell wm size
adb shell wm density
echo "guest_cpus=$(adb shell 'cat /proc/cpuinfo | grep -c ^processor' | tr -d '\r')"
adb shell cat /proc/meminfo | head -2

# animations off, for both the probe and any later take
for k in window_animation_scale transition_animation_scale animator_duration_scale; do adb shell settings put global $k 0; done

# a scroll loop in the background so the recording has real motion to encode
motion() {
  for i in $(seq 1 12); do
    adb shell input swipe 540 1700 540 500 250 >/dev/null 2>&1
    adb shell input swipe 540 500 540 1700 250 >/dev/null 2>&1
  done
}

rec() {
  local size="$1" name="$2" bitrate="${3:-8000000}"
  local args=(shell screenrecord --bit-rate "$bitrate" --time-limit 15)
  [ "$size" != "native" ] && args+=(--size "$size")
  args+=("/data/local/tmp/$name.mp4")
  motion &
  local mpid=$!
  adb "${args[@]}" >/dev/null 2>&1
  wait $mpid 2>/dev/null
  adb pull "/data/local/tmp/$name.mp4" "clips/$name.mp4" >/dev/null 2>&1
  adb shell rm -f "/data/local/tmp/$name.mp4"
}

rec 720x1600 rec-720
rec 1080x2400 rec-1080
rec native rec-native
rec 720x1600 rec-720-4m 4000000

echo "=== host screencap rate (10 s) ==="
start=$(date +%s%N); n=0
while [ $(( ($(date +%s%N) - start) / 1000000 )) -lt 10000 ]; do
  adb exec-out screencap -p >/dev/null 2>&1; n=$((n+1))
done
ms=$(( ($(date +%s%N) - start) / 1000000 ))
echo "host_screencap_frames=$n in ${ms}ms fps=$(( n * 1000 / ms ))"

echo "=== fps per clip (frames / duration) ==="
for f in clips/*.mp4; do
  [ -e "$f" ] || continue
  fr=$(ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames -of default=nw=1:nk=1 "$f")
  du=$(ffprobe -v error -select_streams v:0 -show_entries format=duration -of default=nw=1:nk=1 "$f")
  wh=$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$f")
  awk -v n="$f" -v fr="$fr" -v du="$du" -v wh="$wh" 'BEGIN{printf "%s %s frames=%s duration=%s fps=%.2f\n", n, wh, fr, du, (du>0? fr/du : 0)}'
done
