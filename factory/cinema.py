"""Cinematic editor for study Shorts (free, no paid API):
- every scene = 1-2 real stock shots (Pexels / Pixabay) with slow camera moves, film colour grade, grain and vignette
- scene changes with fast transitions (zoom / slide / whip / flash)
- kinetic captions: words pop in, keywords and numbers glow in colour, a big headline slams in on every scene
- sound design: generated cinematic music bed (ducked under the voice), whoosh on every cut, impact on headlines,
  riser on the hook, and the real ambient sound of the stock clip itself (when the clip has audio)
"""
import json
import os
import random
import re
import subprocess

import numpy as np

from .common import log, run

W, H = (1920, 1080) if os.environ.get("NP_LANDSCAPE") == "1" else (1080, 1920)
FPS, SR = 30, 44100
LANDSCAPE = W > H
T = 0.35                                    # transition length (s)
FONT = "Noto Sans Devanagari"
TRANSITIONS = ["zoomin", "slideup", "smoothleft", "fadewhite", "circleopen", "slideleft", "wipeup", "smoothup", "radial"]
HEAD_COLORS = ["&H002020E0&", "&H00C05A00&", "&H008A1FB0&", "&H00008CFF&", "&H00407000&"]   # ASS BGR: red, blue, purple, orange, green
GRADE = ("eq=contrast=1.15:saturation=1.12:brightness=-0.03,"
         "colorbalance=rs=-0.06:gs=-0.01:bs=0.08:rm=0.02:bm=-0.02:rh=0.08:gh=0.02:bh=-0.07,"   # teal shadows, warm highlights (film look)
         "curves=all='0/0.02 0.25/0.22 0.5/0.5 0.75/0.8 1/0.97',vignette=angle=0.7,noise=alls=4:allf=t+u")


# ---------------------------------------------------------------- video
def _probe_audio(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "json", path],
                             capture_output=True, text=True, timeout=30).stdout
        return bool(json.loads(out or "{}").get("streams"))
    except Exception:  # noqa: BLE001
        return False


def shot(src, dur, out, move, slowmo=False):
    """Render one shot (exact length) with a camera move and the film grade. Returns path of its ambient wav or None."""
    z = 0.11
    if move == "push":
        sc = f"scale=w='trunc({W}*(1+{z}*t/{dur:.3f})/2)*2':h=-2:eval=frame,crop={W}:{H}"
    elif move == "pull":
        sc = f"scale=w='trunc({W}*(1+{z}-{z}*t/{dur:.3f})/2)*2':h=-2:eval=frame,crop={W}:{H}"
    elif move == "left":
        sc = f"crop={W}:{H}:x='(iw-{W})*(1-t/{dur:.3f})':y='(ih-{H})/2'"
    else:
        sc = f"crop={W}:{H}:x='(iw-{W})*t/{dur:.3f}':y='(ih-{H})/2'"
    cover = f"scale={int(W * 1.14)}:{int(H * 1.14)}:force_original_aspect_ratio=increase,crop={int(W * 1.14)}:{int(H * 1.14)}"
    speed = "setpts=1.3*PTS," if slowmo else ""
    vf = f"{speed}{cover},{sc},setsar=1,fps={FPS},{GRADE},format=yuv420p"
    if src["kind"] == "image":
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", src["path"], "-t", f"{dur:.3f}", "-vf", vf.replace(speed, "")]
    else:
        skip = ["-ss", str(src.get("skip", 0))] if src.get("skip") else []
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1"] + skip + ["-i", src["path"], "-t", f"{dur:.3f}", "-vf", vf]
    run(cmd + ["-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", str(out)])
    from .common import ffprobe_duration
    got = ffprobe_duration(out)
    if got < dur - 0.15:                                   # broken / too short source (e.g. intro skip past the end): rebuild safely
        log(f"shot too short ({got:.1f}s of {dur:.1f}s), rebuilding")
        if src.get("skip"):
            src = dict(src, skip=0)
            return shot(src, dur, out, move, slowmo)
        from . import visuals
        return shot(visuals.generated_bg(str(out) + ".bg.mp4", dur, len(str(out))), dur, out, move, slowmo)
    amb = None
    if src["kind"] == "video" and _probe_audio(src["path"]):
        amb = str(out) + ".wav"
        try:
            run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", src["path"], "-t", f"{dur:.3f}", "-vn", "-ac", "2", "-ar", str(SR), amb])
        except Exception:  # noqa: BLE001
            amb = None
    return amb


def join_shots(paths, out):
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p}'\n" for p in paths))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out)])


def xfade_join(clips, durs, out):
    """clips[k] lasts durs[k]+T (except the last); transitions start exactly at the next scene's start."""
    if len(clips) == 1:
        run(["ffmpeg", "-y", "-i", str(clips[0]), "-c", "copy", str(out)]); return
    cmd = ["ffmpeg", "-y"]
    for c in clips:
        cmd += ["-i", str(c)]
    parts, prev, start = [], "[0:v]", 0.0
    for k in range(1, len(clips)):
        start += durs[k - 1]
        tr = TRANSITIONS[(k - 1) % len(TRANSITIONS)]
        lab = f"[x{k}]"
        parts.append(f"{prev}[{k}:v]xfade=transition={tr}:duration={T}:offset={start:.3f}{lab}")
        prev = lab
    cmd += ["-filter_complex", ";".join(parts), "-map", prev, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", str(out)]
    run(cmd)


# ---------------------------------------------------------------- captions
def _ass(s):
    return re.sub(r"[{}\\]", "", str(s)).replace("\n", " ").strip()


def _t(sec):
    sec = max(0.0, sec)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def _norm(w):
    return re.sub(r"[^\wऀ-ॿ]", "", w.lower())


def _chunks(words, max_words=3, max_chars=18):
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x["w"] for x in cur + [w])) > max_chars or cur[-1]["w"][-1:] in ".?!,।"):
            out.append(cur); cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def captions(scenes, path, watermark, hook, total, draw_head=True):
    """scenes: {start, dur, words(abs), headline, keywords}. Returns list of (time, kind) for sound effects."""
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},96,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,0,0,1,9,4,5,50,50,0,1
Style: Head,{FONT},78,&H00FFFFFF,&H00FFFFFF,&H002020E0,&H00000000,-1,0,0,0,100,100,0,0,3,24,0,5,60,60,0,1
Style: Hook,{FONT},104,&H0000E5FF,&H0000E5FF,&H00000000,&HC8000000,-1,0,0,0,100,100,0,0,1,10,6,5,60,60,0,1
Style: Mark,{FONT},34,&H50FFFFFF,&H50FFFFFF,&H64000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,9,40,50,60,1
Style: Tag,{FONT},44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,3,2,5,40,40,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev, fx = [], []
    if watermark:
        ev.append(f"Dialogue: 0,{_t(0)},{_t(total)},Mark,,0,0,0,,{_ass(watermark)}")
    hook_end = 0.0
    if hook:
        hook_end = min(2.4, total)
        ev.append(f"Dialogue: 5,{_t(0)},{_t(hook_end)},Hook,,0,0,0,,{{\\pos(540,900)\\fscx40\\fscy40\\blur6"
                  f"\\t(0,160,\\fscx112\\fscy112\\blur0)\\t(160,260,\\fscx100\\fscy100)\\t(1900,2300,\\alpha&HFF&)}}{_ass(hook)}")
        fx += [(0.0, "riser"), (0.12, "impact")]
    for i, sc in enumerate(scenes):
        s0, s1 = sc["start"], sc["start"] + sc["dur"]
        kws = {_norm(k) for k in sc.get("keywords", []) for k in str(k).split() if _norm(k)}
        head = sc.get("headline", "")
        if head and not (i == 0 and hook):
            col = HEAD_COLORS[i % len(HEAD_COLORS)]
            hs = s0 + 0.08
            if draw_head:
                ev.append(f"Dialogue: 4,{_t(hs)},{_t(s1 - 0.1)},Head,,0,0,0,,{{\\pos(540,360)\\3c{col}\\fscx190\\fscy190\\alpha&HFF&"
                          f"\\t(0,170,\\fscx100\\fscy100\\alpha&H00&)\\t(170,230,\\frz-3)\\t(230,300,\\frz2)\\t(300,360,\\frz0)\\fad(0,180)}}{_ass(head)}")
            fx.append((hs, "impact"))
        if i > 0:
            fx.append((s0 - 0.18, "whoosh"))
        # small chapter tag (e.g. 2/7) for retention
        ev.append(f"Dialogue: 3,{_t(s0 + 0.1)},{_t(s1 - 0.1)},Tag,,0,0,0,,{{\\pos(990,140)\\fad(150,150)}}{i + 1}/{len(scenes)}")
        for chunk in _chunks(sc["words"]):
            cs = max(chunk[0]["start"], hook_end if i == 0 else 0)
            ce_all = chunk[-1]["end"] + 0.12
            if ce_all <= cs:
                continue
            for j, w in enumerate(chunk):
                st = max(w["start"], cs)
                en = chunk[j + 1]["start"] if j + 1 < len(chunk) else ce_all
                if en <= st:
                    continue
                parts = []
                for k, x in enumerate(chunk):
                    n = _norm(x["w"])
                    special = n in kws or any(ch.isdigit() for ch in n)
                    base = "&H0000E5FF&" if special else "&H00FFFFFF&"
                    tx = _ass(x["w"])
                    if k == j:
                        col = "&H0000E5FF&" if not special else "&H004DFF4D&"
                        parts.append(f"{{\\c{col}\\fscx122\\fscy122\\t(0,110,\\fscx108\\fscy108)}}{tx}{{\\fscx100\\fscy100}}")
                    else:
                        parts.append(f"{{\\c{base}}}{tx}")
                    if k == j and special:
                        fx.append((st, "kpop"))
                pop = "\\fscx70\\fscy70\\t(0,120,\\fscx100\\fscy100)" if j == 0 else ""
                ev.append(f"Dialogue: 2,{_t(st)},{_t(en)},Cap,,0,0,0,,{{\\pos(540,1330){pop}}}{' '.join(parts)}")
    txt = hdr + "\n".join(ev) + "\n"
    if LANDSCAPE:
        txt = _to_landscape(txt)
    path.write_text(txt, encoding="utf-8")
    return fx


def _to_landscape(txt):
    """Captions are laid out for 1080x1920; map positions and sizes onto a 1920x1080 frame."""
    sx, sy, fs = W / 1080, H / 1920, 0.72
    txt = re.sub(r"\\pos\((\d+),(\d+)\)", lambda m: f"\\pos({int(int(m.group(1)) * sx)},{int(int(m.group(2)) * sy)})", txt)

    def style(m):
        f = m.group(0).split(",")
        f[2] = str(max(18, int(int(f[2]) * fs)))                                   # Fontsize
        f[16] = str(max(1, round(float(f[16]) * fs, 1))); f[17] = str(round(float(f[17]) * fs, 1))   # Outline, Shadow
        return ",".join(f)
    return re.sub(r"^Style: [^\n]+", style, txt, flags=re.M)


# ---------------------------------------------------------------- sound
def _bandnoise(n, lo, hi, rng):
    x = rng.standard_normal(n)
    f = np.fft.rfft(x)
    fr = np.fft.rfftfreq(n, 1 / SR)
    f[(fr < lo) | (fr > hi)] = 0
    y = np.fft.irfft(f, n)
    return y / (np.abs(y).max() + 1e-9)


def _sfx(kind, rng):
    if kind == "whoosh":
        n = int(0.55 * SR); t = np.linspace(0, 1, n)
        env = np.sin(np.pi * t ** 0.7) ** 2
        lo = _bandnoise(n, 200, 1800, rng); hi = _bandnoise(n, 1800, 7000, rng)
        mono = (lo * (1 - t) + hi * t) * env * 0.55
        pan = t
        return np.stack([mono * (1 - pan * 0.7), mono * (0.3 + pan * 0.7)], 1)
    if kind == "impact":
        n = int(1.3 * SR); t = np.arange(n) / SR
        f = 40 + 90 * np.exp(-t * 9)
        boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 3.2)
        crack = _bandnoise(n, 800, 9000, rng) * np.exp(-t * 45) * 0.5
        rumble = _bandnoise(n, 30, 160, rng) * np.exp(-t * 2.5) * 0.4
        mono = (boom + crack + rumble) * 0.6
        return np.stack([mono, mono], 1)
    if kind == "riser":
        n = int(1.0 * SR); t = np.arange(n) / SR
        f = 180 + 1400 * (t / t[-1]) ** 2
        tone = np.sin(2 * np.pi * np.cumsum(f) / SR) * 0.25
        mono = (tone + _bandnoise(n, 1500, 8000, rng) * 0.35) * (t / t[-1]) ** 2 * 0.5
        return np.stack([mono, mono], 1)
    if kind == "beep":                                             # digital counter beep
        n = int(0.06 * SR); t = np.arange(n) / SR
        mono = np.sign(np.sin(2 * np.pi * 1760 * t)) * 0.12 * np.exp(-t * 40)
        return np.stack([mono, mono], 1)
    if kind == "chime":                                            # notification chime (two soft bell tones)
        n = int(1.2 * SR); t = np.arange(n) / SR
        a = np.sin(2 * np.pi * 1318.5 * t) * np.exp(-t * 4)
        b = np.where(t > 0.14, np.sin(2 * np.pi * 1975.5 * (t - 0.14)) * np.exp(-(t - 0.14) * 4), 0)
        mono = (a + b) * 0.25 + 0.08 * np.sin(2 * np.pi * 2637 * t) * np.exp(-t * 6)
        return np.stack([mono * 0.9, mono], 1)
    n = int(0.07 * SR); t = np.arange(n) / SR                       # pop
    mono = np.sin(2 * np.pi * (1200 - 5000 * t) * t) * np.exp(-t * 60) * 0.35
    return np.stack([mono, mono], 1)


def _music(seconds, rng):
    """Cinematic bed: dark chord pads + heartbeat sub kick + soft ticking, 96 bpm."""
    n = int(seconds * SR) + SR
    out = np.zeros((n, 2))
    beat = 60 / 96
    prog = rng.choice([[110.0, 87.31, 130.81, 98.0], [98.0, 77.78, 116.54, 87.31], [123.47, 98.0, 146.83, 110.0]])
    minor = [1, 1.189, 1.498, 2.0]
    bar = beat * 4
    t_bar = np.arange(int(bar * 2 * SR)) / SR
    k = 0; pos = 0
    while pos < n:
        root = prog[k % 4]
        ratios = minor if k % 4 in (0, 3) else [1, 1.26, 1.498, 2.0]
        seg = np.zeros_like(t_bar)
        for r in ratios:
            fr = root * r
            seg += (np.sin(2 * np.pi * fr * t_bar) + 0.3 * np.sin(2 * np.pi * 2 * fr * t_bar + 0.3) + 0.12 * np.sin(2 * np.pi * 3 * fr * t_bar))
        env = np.minimum(1, t_bar / 0.8) * np.minimum(1, (t_bar[-1] - t_bar) / 0.6 + 0.05)
        seg = seg * env * 0.05
        m = min(len(seg), n - pos)
        out[pos:pos + m, 0] += seg[:m]; out[pos:pos + m, 1] += np.roll(seg, 300)[:m]
        pos += len(seg); k += 1
    kick_t = np.arange(int(0.45 * SR)) / SR
    kick = np.sin(2 * np.pi * np.cumsum(45 + 70 * np.exp(-kick_t * 25)) / SR) * np.exp(-kick_t * 7) * 0.5
    tick = _bandnoise(int(0.03 * SR), 6000, 12000, rng) * np.exp(-np.arange(int(0.03 * SR)) / SR * 150) * 0.05
    b = 0
    while b * beat * SR < n - SR:
        p = int(b * beat * SR)
        if b % 4 in (0, 1) and b >= 4:                  # "dhak-dhak" heartbeat after the intro bar
            q = p + (int(0.28 * SR) if b % 4 == 1 else 0)
            m = min(len(kick), n - q); out[q:q + m] += kick[:m, None] * (0.7 if b % 4 == 1 else 1)
        for h in (0, 0.5):
            q = int((b + h) * beat * SR)
            if b >= 8 and q + len(tick) < n:
                out[q:q + len(tick)] += tick[:, None]
        b += 1
    fade = np.minimum(1, np.arange(n) / (1.5 * SR))[:, None] * np.minimum(1, (n - np.arange(n)) / (2.5 * SR))[:, None]
    return out * fade


def _read_wav(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, dtype=np.float32).reshape(-1, 2).astype(np.float64)


def sound_bed(total, fx, ambients, out_wav, seed, kit=None, music=None):
    """Music + effects + real ambient sound, one stereo wav (the voice is mixed on top with ducking)."""
    rng = np.random.default_rng(seed)
    n = int((total + 0.5) * SR)
    bed = None
    if music:                                                    # real cinematic music (Freesound CC0), looped to length
        try:
            m = _read_wav(music)
            if len(m) > SR * 5:
                m = m / (np.abs(m).max() + 1e-9) * 0.42
                m = np.tile(m, (n // len(m) + 1, 1))[:n]
                fade = np.minimum(1, np.arange(n) / (1.2 * SR))[:, None] * np.minimum(1, (n - np.arange(n)) / (2.0 * SR))[:, None]
                bed = m * fade
        except Exception as e:  # noqa: BLE001
            log("music load failed:", e)
    if bed is None:
        bed = _music(total + 0.5, rng)[:n] * 0.9
    bank = {k: _sfx(k, rng) for k in ("whoosh", "impact", "riser", "pop", "beep", "chime")}
    for k, path in (kit or {}).items():                          # real recorded effects replace the generated ones
        try:
            a = _read_wav(path)[: int(SR * (4 if k == "riser" else 2.5))]
            if len(a) > SR * 0.03:
                a = a / (np.abs(a).max() + 1e-9) * 0.9
                fl = min(len(a), int(0.05 * SR)); a[-fl:] *= np.linspace(1, 0, fl)[:, None]
                bank[k] = a
        except Exception as e:  # noqa: BLE001
            log("sfx load failed:", k, e)
    bank["kpop"] = bank["pop"]
    gain = {"whoosh": 0.55, "impact": 0.5, "riser": 0.45, "pop": 0.3, "kpop": 0.16, "beep": 0.35, "chime": 0.5}
    last_pop = -9
    for t0, kind in fx:
        if kind == "kpop":
            if t0 - last_pop < 1.2:
                continue
            last_pop = t0
        s = bank[kind]; p = max(0, int(t0 * SR)); m = min(len(s), n - p)
        if m > 0:
            bed[p:p + m] += s[:m] * gain[kind]
    for t0, path in ambients:
        try:
            a = _read_wav(path)
            if "fs_" in str(path):                                     # Freesound scene sound: fit the scene length
                nxt = min([t for t, _ in ambients if t > t0] + [total])
                a = np.tile(a, (int((nxt - t0) * SR // max(1, len(a))) + 1, 1))[:int((nxt - t0 + 0.4) * SR)]
        except Exception:  # noqa: BLE001
            continue
        if not len(a):
            continue
        a = a / (np.abs(a).max() + 1e-9) * (0.38 if "fs_" in str(path) else 0.22)
        p = int(t0 * SR); m = min(len(a), n - p)
        if m > 0:
            fade = np.minimum(1, np.arange(m) / (0.25 * SR)) * np.minimum(1, (m - np.arange(m)) / (0.25 * SR))
            bed[p:p + m] += a[:m] * fade[:, None]
    bed = np.clip(bed, -0.98, 0.98)
    pcm = (bed * 32767).astype("<i2").tobytes()
    run(["ffmpeg", "-y", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0", str(out_wav)], input_bytes=pcm)


def finish(video, voice_wav, bed_wav, ass_path, total, out):
    ass = str(ass_path).replace("\\", "/").replace(":", "\\:")
    vf = (f"[0:v]drawbox=x=0:y=0:w='iw*t/{total:.2f}':h=12:color=0xFFD400@0.95:t=fill,ass='{ass}'[vo]")
    af = ("[1:a]highpass=f=70,acompressor=threshold=-20dB:ratio=3:attack=5:release=90,"
          "equalizer=f=3200:t=q:w=1.2:g=3,loudnorm=I=-14:TP=-1.5:LRA=9,asplit=2[v1][v2];"
          "[2:a]volume=0.9[b];[b][v2]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=350[bd];"
          "[v1][bd]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[a]")
    run(["ffmpeg", "-y", "-i", str(video), "-i", str(voice_wav), "-i", str(bed_wav),
         "-filter_complex", vf + ";" + af, "-map", "[vo]", "-map", "[a]",
         "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", str(SR), "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)])


MOVES = ["push", "left", "pull", "right"]


def plan_shots(sc_dur):
    """Split a scene into 1-3 shots of ~2-3 s so the picture keeps changing."""
    k = 1 if sc_dur < 3.6 else (2 if sc_dur < 7.5 else 3)
    return [sc_dur / k] * k


def pick_move(i, j):
    return MOVES[(i * 2 + j) % len(MOVES)], random.random() < 0.3
