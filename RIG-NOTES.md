# Rig notes (what the harness does not spell out)

Operational knowledge for whoever runs the emulator rig next. No credentials here: secrets stay in the vault and in the runner's repository secrets.

## How a measurement run is dispatched

    gh workflow run agent-testers.yml \
      -f android_personas=measure-layla -f ios_personas=none -f web_personas=none \
      -f app_id=<package> -f map=none \
      -f android_build="curl -fsSL --retry 5 --retry-all-errors -o app.apk <url> && echo '<sha256>  app.apk' | sha256sum -c -" \
      -f apk_path=app.apk

The sha256 check makes a wrong or half-downloaded APK fail the build instead of being tested. The APK host has returned 504 under load, hence the retries.

A push to `main` also triggers `agent-testers.yml`, so commits that are not meant to start a run end with `[skip ci]`.

The measurement plan is `scripts/android/measure_com.<package>.json`; the persona `measure-layla` runs it through `scripts/android/measure.py` (no model, no key, no spend).

## Results are encrypted

`scripts/encrypt_results.sh` encrypts with `results_public.pem` (in the repo). Decrypt an artifact with the private key that is NOT in the repo:

    openssl pkeyutl -decrypt -inkey results_private.pem -pkeyopt rsa_padding_mode:oaep -in <name>.key.bin
    openssl enc -d -aes-256-cbc -pbkdf2 -in <name>.tgz.enc -pass "pass:$pass" | tar xz

Repository secrets the workflow expects: `ARTIFACT_PASSPHRASE` (required). Optional, only for the model-backed personas: `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `LLM_API_KEY`, `LLM_BASE_URL`, `REPLAY_PARAMS`, `SOURCE_REPO_TOKEN`.

## Emulator facts

- Runner: GitHub-hosted ubuntu, 4 vCPU / 16 GB. `/dev/kvm` is present and usable (`KVM version 12 ... installed and usable`), so acceleration is already on.
- Image: `system-images;android-33;google_apis;x86_64`, profile pixel_6, 1080x2400 @ 420 dpi. **x86_64 only**: an APK with arm64 native libraries and no x86_64 ones fails with `INSTALL_FAILED_NO_MATCHING_ABIS`. Check with `unzip -l app.apk | grep lib/` before blaming the app.
- `adb root` works on this image (`adbd is already running as root`), so `iptables`, `ps -A` and `/data/data/...` are readable. `measure.py` has an `adb_raw` step for that.
- Frame rate is the wall, not the core count. Guest `screenrecord`, measured with ffprobe, best sustained: **5.3 fps at 720x1600 / 4 Mbps** with 4 cores and 8 GB (baseline 2 cores / 4 GB: 3.8 fps). `-gpu host` does not fail, it hangs: the job sat in the emulator step for 50 minutes with no log blob and had to be cancelled. Do not use it.
- Screenshots are stored at 719x1598 while the device is 1080x2400: coordinates read off a screenshot are not device pixels. Use `tap_dx`/`tap_xy` steps, which work in device pixels.

## Android system quirks the plans have to work around

- The share chooser lists the target with a text label but ignores taps on the label. Tap about 60 px left of it (`tap_dx` with `dx: -60`), and use `tap_until` so a missed tap is retried.
- Chrome's first run needs two dismissals before it is usable: "القبول والمتابعة" on the welcome screen, then "لا، شكرًا" on the sync prompt.
- `input keyevent 4` (BACK) closes the app when no keyboard is open. Only send it after focusing a text field.
- A direct video URL and a streaming page can legitimately offer different quality rows; dump the sheet before tapping a label that may not exist.
