"""Automatic quality check before anything is published."""
import json
import os
import re

from .common import run


def check(path, min_sec=15, max_sec=180):
    info = json.loads(run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))
    v = [s for s in info["streams"] if s["codec_type"] == "video"]
    a = [s for s in info["streams"] if s["codec_type"] == "audio"]
    dur = float(info["format"].get("duration", 0))
    problems = []
    if not v:
        problems.append("no video stream")
    elif (int(v[0]["width"]), int(v[0]["height"])) != ((1920, 1080) if os.environ.get("NP_LANDSCAPE") == "1" else (1080, 1920)):
        problems.append(f"wrong size {v[0]['width']}x{v[0]['height']}")
    if not a:
        problems.append("no audio")
    if not (min_sec <= dur <= max_sec):
        problems.append(f"duration {dur:.1f}s outside {min_sec}-{max_sec}s")
    import subprocess
    if a:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"], capture_output=True, text=True)
        m = re.search(r"mean_volume: (-?[\d.]+) dB", p.stderr)
        if m and float(m.group(1)) < -35:
            problems.append(f"audio too quiet ({m.group(1)} dB)")
    size_mb = int(info["format"].get("size", 0)) / 1e6
    if size_mb > 250:
        problems.append(f"file too big {size_mb:.0f} MB")
    return {"ok": not problems, "problems": problems, "duration": round(dur, 1), "size_mb": round(size_mb, 1)}
