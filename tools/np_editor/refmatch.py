"""NP Editor - "make my clips look like this reference video".

Reads a reference video and any number of raw clips (3 s ... several minutes each), then:
  1. measures the reference: shot boundaries (cut rhythm), per-shot camera motion (zoom in / out, pan, shake),
     flash transitions, colour look, aspect ratio and length; keeps its soundtrack;
  2. scores every second of every clip (sharpness, exposure, motion, faces) and picks the best part for each
     reference shot (same length, best/most active part as the opening hook, no part used twice);
  3. renders the result in Full HD with the reference's motion, flashes and colour on the cut timeline of the
     reference, so the music (reference song, own song or the clips' own sound) lands on the same beats.

Free tools only: FFmpeg + OpenCV + NumPy. Prints a JSON report of what was copied.

usage: python refmatch.py --ref ref.mp4 --clips a.mp4 b.mp4 ... --music ref|own|clips [--own-music song.mp3]
                          --out out.mp4 [--preview preview.mp4] [--seed 1] [--shorter 1.0]
"""
import argparse
import json
import math
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

FPS = 30


def log(*a):
    print("[refmatch]", *a, file=sys.stderr, flush=True)


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {p.stderr[-800:]}")
    return p


def probe(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:stream_tags=rotate:stream_side_data=rotation:format=duration",
               "-of", "json", str(path)]).stdout
    j = json.loads(out)
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), None)
    a = any(s.get("codec_type") == "audio" for s in j.get("streams", []))
    w, h = (v or {}).get("width", 0), (v or {}).get("height", 0)
    rot = str(((v or {}).get("tags") or {}).get("rotate", "0"))
    for sd in (v or {}).get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = str(int(float(sd["rotation"])))
    if rot in ("90", "270", "-90", "-270"):
        w, h = h, w
    return {"dur": float(j.get("format", {}).get("duration", 0) or 0), "w": w, "h": h, "audio": a}


def frames(path, fps, width=320, start=0.0, dur=None):
    """Small frames (BGR) sampled at `fps` through ffmpeg (handles any codec / rotation)."""
    info = probe(path)
    if not info["w"]:
        return [], 0, 0
    w = width
    h = int(round(info["h"] * w / info["w"] / 2) * 2) or 2
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}"] + (["-t", f"{dur:.3f}"] if dur else []) + \
          ["-i", str(path), "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    n = len(raw) // (w * h * 3)
    arr = np.frombuffer(raw[: n * w * h * 3], np.uint8).reshape(n, h, w, 3) if n else np.zeros((0, h, w, 3), np.uint8)
    return list(arr), w, h


# ---------------------------------------------------------------- reference analysis
def analyse_reference(path, sample_fps=10):
    info = probe(path)
    fr, w, h = frames(path, sample_fps, 320)
    if len(fr) < 4:
        raise RuntimeError("reference video could not be read")
    grays = [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in fr]
    hists = [cv2.calcHist([f], [0, 1, 2], None, [8, 8, 8], [0, 256] * 3) for f in fr]
    hists = [cv2.normalize(x, x).flatten() for x in hists]
    bright = np.array([g.mean() for g in grays])
    diffs = [0.0] + [cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_BHATTACHARYYA) for i in range(1, len(fr))]
    d = np.array(diffs)
    thr = max(0.28, float(np.percentile(d, 92)) * 0.9)
    cuts = [0.0]
    for i in range(1, len(d)):
        t = i / sample_fps
        if d[i] > thr and t - cuts[-1] >= 0.35:
            cuts.append(t)
    total = min(info["dur"], len(fr) / sample_fps)
    if total - cuts[-1] < 0.35 and len(cuts) > 1:
        cuts.pop()
    bounds = cuts + [total]
    shots = []
    for k in range(len(bounds) - 1):
        a, b = bounds[k], bounds[k + 1]
        i0, i1 = int(a * sample_fps), max(int(a * sample_fps) + 1, int(b * sample_fps))
        shots.append({"start": round(a, 3), "dur": round(b - a, 3), **_motion(grays[i0:i1], sample_fps),
                      "flash": _flash(bright, i0), "fade": _dip(bright, i0), "speed": 1.0})
    # colour look of the whole reference
    allpx = np.concatenate([f.reshape(-1, 3) for f in fr[:: max(1, len(fr) // 40)]]).astype(np.float32)
    hsv = cv2.cvtColor(allpx.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    look = {"sat": float(hsv[:, 1].mean()), "val": float(hsv[:, 2].mean()), "contrast": float(np.std(hsv[:, 2])),
            "warm": float(allpx[:, 2].mean() - allpx[:, 0].mean())}
    vertical = info["h"] >= info["w"]
    return {"duration": round(total, 2), "vertical": vertical, "shots": shots, "look": look, "has_audio": info["audio"]}


def _flash(bright, i0):
    if i0 < 2:
        return False
    before = bright[max(0, i0 - 3): i0]
    after = bright[i0: i0 + 2]
    return bool(len(before) and len(after) and after.max() > before.mean() + 45)


def _dip(bright, i0):
    """cut that goes through black (fade out / fade in) in the reference"""
    if i0 < 1:
        return bool(len(bright) and bright[0] < 20)
    win = bright[max(0, i0 - 2): i0 + 2]
    return bool(len(win) and win.min() < 18 and bright[max(0, i0 - 4): i0 + 4].max() > 50)


def _motion(grays, fps):
    """Camera motion inside one shot from optical flow: zoom rate (divergence), pan (mean flow), shake (jitter)."""
    if len(grays) < 3:
        return {"zoom": 0.0, "pan_x": 0.0, "pan_y": 0.0, "shake": 0.0}
    zs, pxs, pys = [], [], []
    h, w = grays[0].shape
    yy, xx = np.mgrid[0:h, 0:w]
    rx, ry = xx - w / 2, yy - h / 2
    rr = rx * rx + ry * ry + 1e-6
    for a, b in zip(grays[:-1], grays[1:]):
        f = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
        fx, fy = f[..., 0], f[..., 1]
        zs.append(float(((fx * rx + fy * ry) / rr).mean()))       # radial expansion per frame (zoom in > 0)
        pxs.append(float(fx.mean()) / w)
        pys.append(float(fy.mean()) / h)
    z = float(np.median(zs)) * fps                                   # relative scale change per second
    px, py = float(np.median(pxs)) * fps, float(np.median(pys)) * fps
    shake = float(np.std(np.diff(pxs)) + np.std(np.diff(pys))) * fps if len(pxs) > 2 else 0.0
    return {"zoom": round(max(-0.6, min(0.6, z)), 3), "pan_x": round(max(-0.5, min(0.5, px)), 3),
            "pan_y": round(max(-0.5, min(0.5, py)), 3), "shake": round(min(0.2, shake), 3)}



# ---------------------------------------------------------------- no reference: styles + music beats
STYLES = {
    # name: (shot seconds min,max, zoom per sec, pan, shake, flash every n shots, look, slow-mo share, fade in/out)
    "cinematic": dict(L=(2.4, 3.6), zoom=0.06, pan=0.03, shake=0.0, flash=0, look="teal", slow=0.4, fade=True),
    "beat":      dict(L=(0.5, 1.0), zoom=0.18, pan=0.0, shake=0.02, flash=4, look="vivid", slow=0.0, fade=False),
    "travel":    dict(L=(1.6, 2.4), zoom=0.05, pan=0.06, shake=0.0, flash=0, look="vivid", slow=0.2, fade=True),
    "emotional": dict(L=(3.0, 4.2), zoom=-0.05, pan=0.0, shake=0.0, flash=0, look="soft", slow=0.6, fade=True),
    "action":    dict(L=(0.6, 1.2), zoom=0.15, pan=0.04, shake=0.08, flash=3, look="punchy", slow=0.15, fade=False),
    "vlog":      dict(L=(1.4, 2.4), zoom=0.04, pan=0.02, shake=0.01, flash=0, look="natural", slow=0.0, fade=False),
    "dreamy":    dict(L=(2.8, 3.8), zoom=0.05, pan=0.0, shake=0.0, flash=0, look="dreamy", slow=0.7, fade=True),
    "dark":      dict(L=(2.0, 3.0), zoom=0.08, pan=0.02, shake=0.0, flash=0, look="dark", slow=0.3, fade=True),
    "retro":     dict(L=(1.6, 2.6), zoom=0.04, pan=0.03, shake=0.02, flash=0, look="retro", slow=0.0, fade=False),
    "hype":      dict(L=(0.4, 0.8), zoom=0.25, pan=0.0, shake=0.05, flash=2, look="punchy", slow=0.0, fade=False),
}
LOOKS = {  # same keys as a measured reference look
    "teal": dict(sat=100, val=112, contrast=66, warm=18), "vivid": dict(sat=130, val=125, contrast=62, warm=8),
    "soft": dict(sat=80, val=128, contrast=50, warm=22), "punchy": dict(sat=118, val=115, contrast=74, warm=4),
    "natural": dict(sat=95, val=122, contrast=58, warm=4), "dreamy": dict(sat=85, val=140, contrast=46, warm=14),
    "dark": dict(sat=85, val=100, contrast=72, warm=-14), "retro": dict(sat=78, val=120, contrast=52, warm=30),
    "bw": dict(sat=0, val=120, contrast=66, warm=0), "warm": dict(sat=105, val=124, contrast=58, warm=32),
    "cool": dict(sat=95, val=120, contrast=60, warm=-28),
}


def music_beats(path, max_sec=180):
    """beat times (seconds) of a song: onset envelope + autocorrelation tempo, then the strongest phase"""
    try:
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", str(max_sec), "-ac", "1", "-ar", "11025",
                              "-f", "s16le", "-"], capture_output=True, check=True).stdout
    except Exception:  # noqa: BLE001
        return []
    x = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
    if len(x) < 11025 * 4:
        return []
    hop = 256
    n = len(x) // hop
    e = np.sqrt(np.add.reduceat(x[: n * hop] ** 2, np.arange(0, n * hop, hop)) / hop + 1e-9)
    on = np.maximum(0, np.diff(np.log(e + 1e-4)))
    on = on - np.convolve(on, np.ones(16) / 16, "same")
    on = np.maximum(on, 0)
    fps = 11025 / hop
    lo, hi = int(fps * 60 / 170), int(fps * 60 / 70)                      # 70..170 bpm
    ac = np.correlate(on, on, "full")[len(on) - 1:]
    if hi >= len(ac):
        return []
    lag = lo + int(np.argmax(ac[lo:hi]))
    phase = max(range(lag), key=lambda p: on[p::lag].sum())
    return [round(float(i / fps), 3) for i in range(phase, len(on), lag)]


def style_reference(style, clips, total=None, beats=None, rnd=None):
    """build a 'reference' (shots + effects + look) from a style, cut on the music beats when there is music"""
    st = STYLES.get(style, STYLES["cinematic"])
    rnd = rnd or random.Random(1)
    vertical = sum(1 for c in clips if c["h"] >= c["w"]) >= len(clips) / 2
    usable = sum(c["dur"] for c in clips)
    total = total or max(10.0, min(30.0, usable * 0.5))
    lo, hi = st["L"]
    shots, t, k = [], 0.0, 0
    bi = 0
    while t < total - 0.3:
        L = rnd.uniform(lo, hi)
        if beats:                                                          # snap the cut to the nearest beat
            target = t + L
            cand = [b for b in beats if b > t + lo * 0.7]
            if cand:
                L = min(cand, key=lambda b: abs(b - target)) - t
        L = min(L, total - t)
        z = st["zoom"] * (1 if k % 2 == 0 or st["zoom"] < 0 else -0.6)      # alternate in / out like editors do
        ang = rnd.uniform(-1, 1)
        shots.append({"start": round(t, 3), "dur": round(L, 3), "zoom": z, "pan_x": st["pan"] * ang,
                      "pan_y": st["pan"] * 0.3 * rnd.uniform(-1, 1), "shake": st["shake"],
                      "flash": bool(st["flash"] and k > 0 and k % st["flash"] == 0),
                      "fade": bool(st["fade"] and k == 0), "speed": 0.75 if rnd.random() < st["slow"] else 1.0})
        t += L; k += 1
    if st["fade"] and shots:
        shots[-1]["fade_out"] = True
    return {"duration": round(t, 2), "vertical": vertical, "shots": shots, "look": dict(LOOKS[st["look"]]),
            "has_audio": False, "style": style}


def auto_style(clips):
    """pick a style from the clips themselves (lots of motion -> action, faces + calm -> emotional/vlog ...)"""
    m = np.mean([x["m"] for c in clips for x in c["secs"]] or [0])
    faces = np.mean([1 if x["face"] else 0 for c in clips for x in c["secs"]] or [0])
    avg = np.mean([c["dur"] for c in clips] or [0])
    if m > 14:
        return "action"
    if m > 8:
        return "beat"
    if faces > 0.45:
        return "vlog" if avg < 8 else "emotional"
    return "cinematic" if avg > 5 else "travel"


def apply_params(ref, p):
    """changes asked in the AI chat: pace, zoom, shake, flash, colour, length, slow motion"""
    if not p:
        return ref
    shots = ref["shots"]
    pace = float(p.get("pace") or 1)
    if abs(pace - 1) > 0.05:
        for sh in shots:
            sh["dur"] = round(max(0.35, sh["dur"] / pace), 3)
    for key, fld in (("zoom", "zoom"), ("shake", "shake")):
        if p.get(key) is not None:
            f = float(p[key])
            for sh in shots:
                sh[fld] = sh[fld] * f if abs(sh[fld]) > 0.01 or f <= 1 else (0.08 if key == "zoom" else 0.05) * (f - 1)
    if p.get("flash") is False:
        for sh in shots:
            sh["flash"] = False
    elif p.get("flash") is True:
        for i, sh in enumerate(shots):
            sh["flash"] = sh["flash"] or (i > 0 and i % 3 == 0)
    if p.get("slowmo"):
        for i, sh in enumerate(shots):
            sh["speed"] = 0.6 if (p["slowmo"] == "all" or i % 2 == 0) else sh.get("speed", 1)
    if p.get("color") in LOOKS:
        ref["look"] = dict(LOOKS[p["color"]])
    want = float(p.get("duration") or 0)
    if want > 2:
        acc, keep = 0.0, []
        base = [dict(x) for x in shots]
        while acc < want - 0.3 and base:
            for sh in base:
                if acc >= want - 0.3:
                    break
                sh = dict(sh); sh["dur"] = round(min(sh["dur"], want - acc), 3); keep.append(sh); acc += sh["dur"]
            if acc and len(keep) > 400:
                break
        shots[:] = keep
    t = 0.0
    for sh in shots:
        sh["start"] = round(t, 3); t += sh["dur"]
    ref["duration"] = round(t, 2)
    return ref


# ---------------------------------------------------------------- clip scoring
_FACE = None


def _faces(gray):
    global _FACE
    if _FACE is None:
        try:
            _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        except Exception:  # noqa: BLE001
            _FACE = False
        if _FACE is not False and _FACE.empty():
            _FACE = False
    if _FACE is False:
        return []
    return _FACE.detectMultiScale(gray, 1.2, 5, minSize=(18, 18))


def score_clip(path, idx, sample_fps=2):
    info = probe(path)
    fr, w, h = frames(path, sample_fps, 256)
    secs = []
    prev = None
    for i, f in enumerate(fr):
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        sharp = cv2.Laplacian(g, cv2.CV_64F).var()
        v = g.mean()
        motion = 0.0 if prev is None else float(cv2.absdiff(g, prev).mean())
        prev = g
        faces = _faces(g)
        expo = 1.0 - min(1.0, abs(v - 125) / 110)
        s = (min(sharp, 600) / 600) * 0.4 + expo * 0.25 + min(motion, 25) / 25 * 0.25 + (0.15 if len(faces) else 0)
        if v < 25 or v > 240 or sharp < 15:
            s *= 0.2                                                  # black, blown-out or blurry: almost never used
        fc = None
        if len(faces):
            x, y, fw, fh = max(faces, key=lambda r: r[2] * r[3])
            fc = ((x + fw / 2) / w, (y + fh / 2) / h)
        secs.append({"t": i / sample_fps, "s": s, "m": motion, "face": fc})
    return {"idx": idx, "path": str(path), "dur": info["dur"], "w": info["w"], "h": info["h"], "audio": info["audio"],
            "secs": secs, "fps": sample_fps}


def best_window(clip, length, used, avoid_start=0.15):
    """Best start time for a `length`-second window not overlapping used ranges of this clip."""
    secs, sf = clip["secs"], clip["fps"]
    dur = clip["dur"]
    if dur < length + 0.1 or not secs:
        return None
    best, bt = -1, None
    n = max(1, int(round(length * sf)))
    step = 0.5
    t = min(avoid_start, max(0.0, dur - length - 0.05))
    while t + length <= dur - 0.05:
        if not any(t < b and t + length > a for a, b in used.get(clip["idx"], [])):
            i0 = int(t * sf)
            win = secs[i0: i0 + n] or secs[-1:]
            sc = sum(x["s"] for x in win) / len(win)
            if sc > best:
                best, bt = sc, t
        t += step
    return None if bt is None else (bt, best)


def plan(ref, clips, seed=1, shorter=1.0, order="smart"):
    rnd = random.Random(seed)
    shots = [dict(s) for s in ref["shots"]]
    if shorter < 0.99:                                                # "shorter": keep the first shots that fit
        keep, acc = [], 0.0
        for s in shots:
            if acc + s["dur"] > ref["duration"] * shorter and keep:
                break
            keep.append(s); acc += s["dur"]
        shots = keep
    used, out = {}, []
    use_count = {c["idx"]: 0 for c in clips}
    for k, s in enumerate(shots):
        L = max(0.4, s["dur"])
        src = L * float(s.get("speed", 1.0))                          # slow motion uses less source time
        cands = []
        pool = clips
        if order == "mine":                                           # keep the user's clip order, round robin
            pool = [clips[k % len(clips)]] + [c for c in clips if c is not clips[k % len(clips)]]
        for ci, c in enumerate(pool):
            if order == "mine" and ci > 0 and cands:
                break
            r = best_window(c, src, used)
            if r:
                t, sc = r
                sc -= 0.12 * use_count[c["idx"]]                      # spread over all clips
                if k == 0:                                            # hook: favour motion
                    i0 = int(t * c["fps"])
                    sc += 0.15 * min(1.0, np.mean([x["m"] for x in c["secs"][i0: i0 + max(1, int(L * c["fps"]))]] or [0]) / 15)
                cands.append((sc + rnd.random() * 0.04 * (seed > 1), c, t))
        if not cands:                                                 # every clip too short / used: loosen
            c = max(clips, key=lambda c: c["dur"])
            t = max(0.0, min(c["dur"] - src, rnd.random() * max(0.0, c["dur"] - src)))
            cands = [(0, c, t)]
            if c["dur"] < src:
                src = c["dur"]; L = src / float(s.get("speed", 1.0))
        if order != "mine":
            cands.sort(key=lambda x: -x[0])
        _, c, t = cands[0]
        used.setdefault(c["idx"], []).append((t, t + src))
        use_count[c["idx"]] += 1
        i0 = int(t * c["fps"])
        fcs = [x["face"] for x in c["secs"][i0: i0 + max(1, int(src * c["fps"]))] if x["face"]]
        focus = (float(np.mean([f[0] for f in fcs])), float(np.mean([f[1] for f in fcs]))) if fcs else (0.5, 0.45)
        out.append({"shot": k, "clip": c["idx"], "path": c["path"], "start": round(t, 3), "dur": round(L, 3),
                    "zoom": s["zoom"], "pan_x": s["pan_x"], "pan_y": s["pan_y"], "shake": s["shake"], "flash": s["flash"],
                    "focus": focus, "clip_w": c["w"], "clip_h": c["h"], "speed": float(s.get("speed", 1.0)),
                    "src": round(src, 3), "fade": bool(s.get("fade")), "fade_out": bool(s.get("fade_out"))})
    return out


# ---------------------------------------------------------------- render
def grade_filter(look):
    """Colour look of the reference as eq/colorbalance (relative to a neutral average picture)."""
    sat = 0.0 if look["sat"] < 5 else max(0.7, min(1.6, look["sat"] / 95))
    con = max(0.85, min(1.35, look["contrast"] / 58))
    bri = max(-0.08, min(0.08, (look["val"] - 120) / 900))
    warm = max(-0.12, min(0.12, look["warm"] / 250))
    return (f"eq=saturation={sat:.2f}:contrast={con:.2f}:brightness={bri:.3f},"
            f"colorbalance=rm={warm:.3f}:bm={-warm:.3f}:rh={warm / 2:.3f}:bh={-warm / 2:.3f}")


def _ease(n):
    """smooth start/stop (smoothstep) like a real camera move, t = on/n"""
    t = f"(on/{n})"
    return f"({t}*{t}*(3-2*{t}))"


def segment_filter(seg, W, H, look):
    """One shot. The clip's own shape is never stretched:
    - same shape as the output (both vertical / both wide): cropped to fill the frame, around the face / subject;
    - different shape (e.g. a 16:9 clip in a 9:16 video): the whole clip is shown as it is, centred,
      on a soft blurred copy of itself (no black bars, nothing cut off, nothing squeezed)."""
    L = seg["dur"]
    n = max(1, int(round(L * FPS)))
    cw, ch = seg["clip_w"] or W, seg["clip_h"] or H
    fx, fy = seg["focus"]
    k = 1.5                                                              # work at 1.5x for smooth sub-pixel motion
    CW, CH = int(W * k / 2) * 2, int(H * k / 2) * 2
    mismatch = abs(math.log((cw / ch) / (W / H))) > 0.18
    zmax = 0.12 if mismatch else 0.30
    z0 = z1 = 1.0
    zr = seg["zoom"] * L
    if zr > 0.02:
        z1 = 1.0 + min(zmax, zr)
    elif zr < -0.02:
        z0 = 1.0 + min(zmax, -zr)
    px, py = seg["pan_x"] * L, seg["pan_y"] * L
    if abs(px) + abs(py) > 0.01 and max(z0, z1) < 1.06:                 # a pan needs a little room to move in
        z0, z1 = max(z0, 1.06), max(z1, 1.06)
    e = _ease(n)
    zexp = f"{z0:.4f}+({z1 - z0:.4f})*{e}"
    if mismatch:
        fx, fy = 0.5, 0.5
        px, py = px * 0.5, py * 0.5
    cx = f"(iw*{fx:.3f})-(iw/zoom/2)-({px:.4f}*iw*{e})"
    cy = f"(ih*{fy:.3f})-(ih/zoom/2)-({py:.4f}*ih*{e})"
    if seg["shake"] > 0.02:                                              # hand-held feel: mixed slow sines
        a = min(0.010, seg["shake"] / 9)
        cx += f"+iw*{a:.4f}*(0.6*sin(on*0.9)+0.4*sin(on*2.3+1))"
        cy += f"+ih*{a:.4f}*(0.6*cos(on*1.1)+0.4*sin(on*1.9+2))"
    x = f"max(0,min(iw-iw/zoom,{cx}))"
    y = f"max(0,min(ih-ih/zoom,{cy}))"
    zp = f"zoompan=z='{zexp}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS}"
    sp = float(seg.get("speed", 1.0))
    slow = f"setpts=PTS/{sp:.3f}," if sp < 0.99 else ""
    tail = f"{grade_filter(look)},format=yuv420p"
    if seg["flash"]:
        tail += ",fade=t=in:st=0:d=0.10:color=white"
    elif seg.get("fade"):
        tail += f",fade=t=in:st=0:d={min(0.6, L / 3):.2f}"
    if seg.get("fade_out"):
        tail += f",fade=t=out:st={max(0, L - min(0.7, L / 3)):.2f}:d={min(0.7, L / 3):.2f}"
    if not mismatch:
        # fill the frame: scale up to cover, then crop to EXACTLY the output shape around the subject (no squeeze)
        cxp = f"max(0,min(iw-{CW},iw*{fx:.3f}-{CW}/2))"
        cyp = f"max(0,min(ih-{CH},ih*{fy:.3f}-{CH}/2))"
        return (f"{slow}fps={FPS},scale={CW}:{CH}:force_original_aspect_ratio=increase:flags=lanczos,setsar=1,"
                f"crop={CW}:{CH}:'{cxp}':'{cyp}',{zp},{tail}")
    bw, bh = int(W / 4 / 2) * 2, int(H / 4 / 2) * 2
    return (f"{slow}fps={FPS},setsar=1,split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=12:2,"
            f"eq=brightness=-0.08:saturation=0.85,scale={CW}:{CH}:flags=bicubic[bg];"
            f"[fgsrc]scale={CW}:{CH}:force_original_aspect_ratio=decrease:flags=lanczos,setsar=1[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{zp},{tail}")


def _ass_time(t):
    t = max(0.0, t); h = int(t // 3600); m = int(t % 3600 // 60); sec = t % 60
    return f"{h}:{m:02d}:{sec:05.2f}"


def text_ass(texts, segs, W, H, path):
    """user lines -> one line per shot (spread evenly when there are fewer lines than shots), big bold captions"""
    texts = [t.strip() for t in texts if t and t.strip()][:30]
    if not texts or not segs:
        return None
    starts, acc = [], 0.0
    for s in segs:
        starts.append(acc); acc += s["dur"]
    n, m = len(texts), len(segs)
    idx = [min(m - 1, int(round(i * m / n))) for i in range(n)] if n <= m else list(range(m)) + [m - 1] * (n - m)
    fs = int(W * (0.075 if H > W else 0.055))
    head = ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: T,Noto Sans Devanagari,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,%d,2,2,%d,%d,%d,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            % (W, H, fs, max(3, fs // 12), int(W * 0.07), int(W * 0.07), int(H * 0.22)))
    ev = []
    for k, (t, si) in enumerate(zip(texts, idx)):
        if n > m and k >= m:
            break
        a = starts[si]
        b = starts[idx[k + 1]] if k + 1 < len(idx) and k + 1 < m and idx[k + 1] > si else a + segs[si]["dur"]
        b = max(b, a + 1.2)
        t = t.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")
        ev.append(f"Dialogue: 0,{_ass_time(a)},{_ass_time(b - 0.05)},T,,0,0,0,,{{\\fad(150,120)}}{t}")
    Path(path).write_text(head + "\n".join(ev) + "\n", encoding="utf-8")
    return path


def render(ref, segs, music, own_music, ref_path, out, preview=None, workdir=None, texts=None):
    W, H = (1080, 1920) if ref["vertical"] else (1920, 1080)
    wd = Path(workdir or tempfile.mkdtemp()).resolve(); wd.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, s in enumerate(segs):
        p = wd / f"seg_{i:03d}.mp4"
        vf = segment_filter(s, W, H, ref["look"])
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{s['start']:.3f}", "-t", f"{s.get('src', s['dur']) + 0.05:.3f}", "-i", s["path"],
               "-vf", vf, "-t", f"{s['dur']:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", str(p)]
        run(cmd)
        parts.append(p)
        log(f"segment {i + 1}/{len(segs)} ok")
    lst = wd / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    silent = wd / "video.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)])
    ass = text_ass(texts or [], segs, W, H, wd / "text.ass")
    if ass:                                                            # user's lines written on the video
        titled = wd / "video_text.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-vf", f"subtitles=filename={ass}", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(titled)])
        silent = titled
        log(f"text lines added: {len(texts)}")
    total = sum(s["dur"] for s in segs)
    # soundtrack
    start_ref = segs and 0.0
    if music == "own" and own_music:
        audio_in = ["-stream_loop", "-1", "-i", str(own_music)]
    elif music == "clips":
        aud = wd / "clipaudio.m4a"
        alist = wd / "alist.txt"
        apa = []
        for i, s in enumerate(segs):
            ap = wd / f"a_{i:03d}.wav"
            sp = float(s.get("speed", 1.0))
            r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{s['start']:.3f}", "-t", f"{s.get('src', s['dur']):.3f}", "-i", s["path"],
                                "-vn", "-ac", "2", "-ar", "44100"] + (["-af", f"atempo={max(0.5, sp):.3f}"] if sp < 0.99 else []) +
                               ["-t", f"{s['dur']:.3f}", str(ap)], capture_output=True)
            if r.returncode != 0 or not ap.exists():
                run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", f"{s['dur']:.3f}", str(ap)])
            apa.append(ap)
        alist.write_text("".join(f"file '{p}'\n" for p in apa))
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(alist), "-c:a", "aac", "-b:a", "192k", str(aud)])
        audio_in = ["-i", str(aud)]
    elif ref["has_audio"] and ref_path:
        audio_in = ["-ss", f"{start_ref:.3f}", "-i", str(ref_path)]           # reference soundtrack, same timeline
    else:
        audio_in = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    run(["ffmpeg", "-y", "-v", "error", "-i", str(silent)] + audio_in +
        ["-map", "0:v:0", "-map", "1:a:0", "-t", f"{total:.3f}", "-c:v", "copy",
         "-af", f"loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=out:st={max(0, total - 0.6):.2f}:d=0.6",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
    if preview:
        pw = 540 if ref["vertical"] else 960
        run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", f"scale={pw}:-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "28", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(preview)])
    return {"width": W, "height": H, "duration": round(total, 2)}


def report(ref, segs, clips, music):
    zi = sum(1 for s in segs if s["zoom"] * s["dur"] > 0.02)
    zo = sum(1 for s in segs if s["zoom"] * s["dur"] < -0.02)
    pans = sum(1 for s in segs if abs(s["pan_x"]) + abs(s["pan_y"]) > 0.03)
    return {
        "reference_seconds": ref["duration"], "shots": len(segs), "clips_given": len(clips),
        "clips_used": len({s["clip"] for s in segs}),
        "copied": {"cut rhythm (shot lengths)": True, "zoom in": zi, "zoom out": zo, "pan": pans,
                   "shake": sum(1 for s in segs if s["shake"] > 0.02), "flash transitions": sum(1 for s in segs if s["flash"]),
                   "colour look": True, "aspect": "9:16" if ref["vertical"] else "16:9", "music": music},
        "not_copied": ["text / stickers of the reference", "special AI / VFX effects (face swap, object changes)"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="", help="reference video (empty = no reference, use --style)")
    ap.add_argument("--style", default="auto", help="no-reference style: auto, " + ", ".join(STYLES))
    ap.add_argument("--clips", nargs="+", required=True)
    ap.add_argument("--music", default="ref", choices=["ref", "own", "clips"])
    ap.add_argument("--own-music", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--preview", default="")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--shorter", type=float, default=1.0)
    ap.add_argument("--order", default="smart", choices=["smart", "mine"])
    ap.add_argument("--params", default="", help="JSON file with AI-chat changes (pace, zoom, shake, flash, color, duration, slowmo)")
    ap.add_argument("--report", default="")
    ap.add_argument("--texts", default="", help="JSON file with a list of lines to write on the video")
    a = ap.parse_args()
    params = json.loads(Path(a.params).read_text(encoding="utf-8")) if a.params else {}
    clips = []
    for i, c in enumerate(a.clips):
        try:
            sc = score_clip(c, i)
            if sc["dur"] > 0.3 and sc["secs"]:
                clips.append(sc)
        except Exception as e:  # noqa: BLE001
            log("clip skipped:", c, e)
    if not clips:
        raise SystemExit("no readable clips")
    log(f"{len(clips)} clips scored")
    music = a.music if not (a.music == "own" and not a.own_music) else "ref"
    if a.ref:
        log("analysing reference")
        ref = analyse_reference(a.ref)
    else:
        style = params.get("style") or a.style
        if style not in STYLES:
            style = auto_style(clips)
        beats = music_beats(a.own_music) if (music == "own" and a.own_music) else None
        ref = style_reference(style, clips, float(params.get("duration") or 0) or None, beats, random.Random(a.seed))
        if music == "ref":
            music = "clips"
        log(f"no reference: style {style}, {len(ref['shots'])} shots, beats={len(beats or [])}")
    ref = apply_params(ref, {k: v for k, v in params.items() if k != "style"} if a.ref or params else params)
    log(f"plan: {ref['duration']} s, {len(ref['shots'])} shots, vertical={ref['vertical']}")
    segs = plan(ref, clips, a.seed, a.shorter, params.get("order") or a.order)
    texts = json.loads(Path(a.texts).read_text(encoding="utf-8")) if a.texts else None
    info = render(ref, segs, music, a.own_music, a.ref or None, a.out, a.preview or None, workdir=Path(a.out).parent / "work",
                  texts=texts)
    rep = {**report(ref, segs, clips, music), **info, "style": ref.get("style", "reference"), "ai_changes": params}
    if texts:
        rep["text_lines"] = len(texts)
    if a.report:
        Path(a.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
