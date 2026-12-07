#!/usr/bin/env python3
"""Measure an app on the emulator with no model: cold start, each step of a
scripted plan, and memory. The plan is data (MEASURE_PLAN, a JSON file), so the
labels of a given app are not baked into this code. Every step records how long
it took, what it found on screen, and a screenshot.

Numbers from an emulator are not a phone's numbers: the CPU is the runner's,
the GPU is swiftshader, there is no real network delay, and the app runs on
x86_64. Say so wherever the numbers are shown.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

APP = os.environ["APP_ID"]
PLAN = json.loads(Path(os.environ.get("MEASURE_PLAN", "scripts/android/measure_plan.json")).read_text(encoding="utf-8"))
OUT = Path(os.environ.get("OUT", "results/measure"))
SHOTS = OUT / "screens"
SHOTS.mkdir(parents=True, exist_ok=True)

NODE = re.compile(r'<node [^>]*?(?:text="([^"]*)"|content-desc="([^"]*)")[^>]*?bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"')


def adb(*args, binary=False):
    r = subprocess.run(["adb", *args], capture_output=True)
    if r.returncode != 0 and not binary:
        print("adb failed:", args, r.stderr.decode()[:200], file=sys.stderr)
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


def screen_text():
    """Every text and content-desc on screen, with the centre of its box."""
    adb("shell", "uiautomator", "dump", "/sdcard/w.xml")
    xml = adb("exec-out", "cat", "/sdcard/w.xml")
    found = []
    for m in re.finditer(r"<node\b[^>]*>", xml):
        tag = m.group(0)
        text = re.search(r'\btext="([^"]*)"', tag)
        desc = re.search(r'content-desc="([^"]*)"', tag)
        box = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', tag)
        label = (text.group(1) if text else "") or (desc.group(1) if desc else "")
        if label and box:
            x1, y1, x2, y2 = (int(v) for v in box.groups())
            found.append({"text": label, "x": (x1 + x2) // 2, "y": (y1 + y2) // 2})
    return found


def find(labels, wanted):
    for w in wanted:
        for n in labels:
            if w == n["text"] or (len(w) > 2 and w in n["text"]):
                return n
    return None


def wait_for(wanted, timeout=120, poll=0.4):
    """Wait until one of the labels is on screen. Returns (label, ms) or (None, ms)."""
    start = time.time()
    while time.time() - start < timeout:
        hit = find(screen_text(), wanted)
        if hit:
            return hit["text"], int((time.time() - start) * 1000)
        time.sleep(poll)
    return None, int((time.time() - start) * 1000)


def wait_absent(wanted, timeout=300, poll=1.0):
    """Wait until a label leaves the screen (an install finished, a state changed)."""
    start = time.time()
    while time.time() - start < timeout:
        if not find(screen_text(), [wanted]):
            return True, int((time.time() - start) * 1000)
        time.sleep(poll)
    return False, int((time.time() - start) * 1000)


def shot(name):
    (SHOTS / f"{name}.png").write_bytes(adb("exec-out", "screencap", "-p", binary=True))


REC = {"proc": None, "name": None}


def record_start(name, seconds=180, size="1080x2400"):
    """Start a vertical, high-quality screen recording, and make sure it is running."""
    adb("shell", "rm", "-f", f"/data/local/tmp/{name}.mp4")
    REC["name"] = name
    log = open(OUT / "screenrecord.log", "a", encoding="utf-8")
    size_args = [] if not size or size == "native" else ["--size", size]
    REC["proc"] = subprocess.Popen(["adb", "shell", "screenrecord", "--time-limit", str(seconds),
                                    "--bit-rate", "12000000", *size_args,
                                    f"/data/local/tmp/{name}.mp4"],
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    time.sleep(4)
    if name not in adb("shell", "ls", "/data/local/tmp"):
        log.write(f"{name}: no file after 4s, retrying without --size\n")
        log.flush()
        adb("shell", "rm", "-f", f"/data/local/tmp/{name}.mp4")
        REC["proc"] = subprocess.Popen(["adb", "shell", "screenrecord", "--time-limit", str(seconds),
                                        "--bit-rate", "12000000", f"/data/local/tmp/{name}.mp4"],
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        time.sleep(4)


def record_stop():
    """Stop it the way run_agent.sh does, then pull the file into results."""
    name = REC["name"]
    adb("shell", "pkill", "-INT", "screenrecord")
    time.sleep(4)
    if REC["proc"]:
        try:
            REC["proc"].wait(timeout=30)
        except subprocess.TimeoutExpired:
            REC["proc"].kill()
    (OUT / "video").mkdir(parents=True, exist_ok=True)
    adb("pull", f"/data/local/tmp/{name}.mp4", str(OUT / "video" / f"{name}.mp4"))
    adb("shell", "rm", "-f", f"/data/local/tmp/{name}.mp4")
    REC["proc"], REC["name"] = None, None
    return str(OUT / "video" / f"{name}.mp4")


def meminfo():
    out = adb("shell", "dumpsys", "meminfo", APP)
    total = re.search(r"TOTAL PSS:\s*(\d+)", out) or re.search(r"\n\s*TOTAL\s+(\d+)", out)
    return int(total.group(1)) if total else None


def launch_component():
    out = adb("shell", "cmd", "package", "resolve-activity", "--brief", APP)
    for line in reversed(out.strip().splitlines()):
        if "/" in line:
            return line.strip()
    return None


def main():
    report = {"app_id": APP, "plan": PLAN.get("name", ""), "steps": [], "memory": {}, "notes": []}
    adb("install", "-r", "-g", os.environ.get("APK", "app.apk"))

    comp = launch_component()
    report["launcher_component"] = comp
    if PLAN.get("cold_start", True) and comp:
        adb("shell", "am", "force-stop", APP)
        time.sleep(2)
        out = adb("shell", "am", "start", "-W", "-n", comp)
        m = re.search(r"TotalTime:\s*(\d+)", out)
        report["cold_start_ms"] = int(m.group(1)) if m else None
        shot("01-cold-start")
        report["memory"]["after_start_kb"] = meminfo()

    for i, step in enumerate(PLAN.get("steps", []), start=2):
        entry = {"name": step.get("name", f"step-{i}"), "action": step}
        start = time.time()
        if step.get("wait_for"):
            label, ms = wait_for(step["wait_for"], step.get("timeout", 120))
            entry["found"], entry["wait_ms"] = label, ms
        if step.get("tap"):
            hit = find(screen_text(), [step["tap"]])
            if hit:
                adb("shell", "input", "tap", str(hit["x"]), str(hit["y"]))
                entry["tapped"] = hit["text"]
                tapped_at = time.time()
            else:
                entry["tapped"] = None
            if step.get("then_wait_absent"):
                gone, _ = wait_absent(step["then_wait_absent"], step.get("timeout", 300))
                entry["then_absent"], entry["then_absent_ms"] = gone, int((time.time() - tapped_at) * 1000)
        if step.get("tap_dx"):
            hit = find(screen_text(), [step["tap_dx"]["label"]])
            if hit:
                x = hit["x"] + int(step["tap_dx"].get("dx", 0))
                y = hit["y"] + int(step["tap_dx"].get("dy", 0))
                adb("shell", "input", "tap", str(x), str(y))
                entry["tapped_xy"] = [x, y]
            else:
                entry["tapped_xy"] = None
        if step.get("tap_xy"):
            x, y = step["tap_xy"]
            adb("shell", "input", "tap", str(x), str(y))
            entry["tapped_xy"] = [x, y]
        if step.get("tap_until"):
            spec = step["tap_until"]
            ok = False
            tries = int(spec.get("tries", 4))
            for _ in range(tries):
                if find(screen_text(), spec["until"]):
                    ok = True
                    break
                hit = find(screen_text(), [spec["label"]])
                if hit:
                    x = hit["x"] + int(spec.get("dx", 0))
                    y = hit["y"] + int(spec.get("dy", 0))
                    adb("shell", "input", "tap", str(x), str(y))
                    entry.setdefault("tap_until_xy", []).append([x, y])
                time.sleep(float(spec.get("settle", 2)))
            entry["tap_until_ok"] = ok
        if step.get("adb_raw"):
            entry["adb_raw"] = step["adb_raw"]
            entry["adb_out"] = adb(*step["adb_raw"].split()).strip()[:600]
        if step.get("logcat"):
            (OUT / f"logcat-{step['name']}.txt").write_text(adb("logcat", "-d"), encoding="utf-8")
            entry["logcat"] = f"logcat-{step['name']}.txt"
        if step.get("wait_until_absent"):
            gone, ms = wait_absent(step["wait_until_absent"], step.get("timeout", 300))
            entry["absent"], entry["absent_after_ms"] = gone, ms
        if step.get("record_start"):
            record_start(step["record_start"], step.get("seconds", 180), step.get("record_size", "1080x2400"))
            entry["recording"] = step["record_start"]
        if step.get("record_stop"):
            entry["video"] = record_stop()
        if step.get("shell"):
            entry["shell"] = step["shell"]
            entry["shell_output"] = adb("shell", *step["shell"].split(" ")).strip()[:2000]
        if step.get("type"):
            adb("shell", "input", "text", step["type"])
            entry["typed"] = step["type"]
        if step.get("swipe"):
            adb("shell", "input", "swipe", *[str(v) for v in step["swipe"]])
            time.sleep(1)
        if step.get("wait_after"):
            label, ms = wait_for(step["wait_after"], step.get("timeout", 120))
            entry["after"], entry["after_ms"] = label, ms
        if step.get("settle"):
            time.sleep(step["settle"])
        entry["screen"] = [n["text"] for n in screen_text()][:40]
        entry["meminfo_kb"] = meminfo() if step.get("memory") else None
        entry["total_ms"] = int((time.time() - start) * 1000)
        shot(f"{i:02d}-{entry['name']}")
        report["steps"].append(entry)
        (OUT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    report["memory"]["at_end_kb"] = meminfo()
    (OUT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False)[:2000])


if __name__ == "__main__":
    main()
