"""NP Editor autopilot (no reference): the AI itself decides the best parts, the title, the lines / subtitles written on the
video and where sound effects go.  Free: Gemini free key (audio + key frames) + ffmpeg.  Without a key it still trims the
silences and adds light effects.

    python autopilot.py --clips a.mp4 b.mp4 --out result.mp4 --preview prev.mp4 --report rep.json [--params p.json]
          [--own-music m.mp3] [--plan-only plan.json]

params (from the AI chat, all optional): autotext (default true), captions (default true for talking videos),
sfx ("auto" | "meme" | "light" | "off"), title (text), duration (seconds), music ("own" mixes the user's song under the voice).
"""
import argparse, base64, json, os, re, subprocess, sys, tempfile, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SFX = HERE / "sfx"
SFX_INFO = {
    "whoosh": "fast whoosh, for a cut / topic change / text pop",
    "boom": "deep cinematic boom, for a shocking fact or big reveal",
    "ding": "bell ding, for a tip, correct answer, important point",
    "pop": "small pop, for a word / emoji / list item appearing",
    "dramatic": "dramatic tone, for suspense / sad irony",
    "meme_laugh_mic_fall": "short meme laugh (1 s), after a light joke",
    "meme_oldman_loud_laugh": "loud meme laugh (1.5 s), after a big punchline",
    "meme_boy_juice_hysterical_laugh": "hysterical meme laugh (2.3 s), after the funniest line",
    "meme_radio_host_chair_fall_laugh": "falling-off-chair meme laugh (1.7 s), for the last joke",
}


def log(*a):
    print("[autopilot]", *a, flush=True)


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(" ".join(map(str, cmd[:6])) + " ... failed: " + r.stderr[-600:])
    return r


def probe(p):
    j = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height:stream_tags=rotate",
                                            "-of", "json", str(p)]))
    w = h = 0; audio = False
    for s in j.get("streams", []):
        if s.get("codec_type") == "video" and not w:
            w, h = int(s.get("width", 0)), int(s.get("height", 0))
            if str(s.get("tags", {}).get("rotate", "0")) in ("90", "270", "-90"):
                w, h = h, w
        if s.get("codec_type") == "audio":
            audio = True
    return {"dur": float(j.get("format", {}).get("duration", 0) or 0), "w": w, "h": h, "audio": audio}


def speech_parts(path, dur, gap=0.4):
    """voiced ranges of a clip (silences longer than `gap` removed)"""
    out = subprocess.run(["ffmpeg", "-i", str(path), "-af", f"silencedetect=n=-33dB:d={gap}", "-vn", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    sil, s0 = [], None
    for m in re.finditer(r"silence_(start|end): ([\d.]+)", out):
        if m.group(1) == "start":
            s0 = float(m.group(2))
        elif s0 is not None:
            sil.append((s0, float(m.group(2)))); s0 = None
    if s0 is not None:
        sil.append((s0, dur))
    parts, t = [], 0.0
    for a, b in sil:
        if a - t > 0.25:
            parts.append([max(0, t - 0.08), min(dur, a + 0.12)])
        t = b
    if dur - t > 0.25:
        parts.append([max(0, t - 0.08), dur])
    return parts


def is_talking(clips):
    voiced = total = 0.0
    for c in clips:
        total += c["dur"]
        if c["audio"]:
            voiced += sum(b - a for a, b in c["speech"])
    return total > 0 and voiced / total > 0.45


# ---------------------------------------------------------------- AI plan
def gemini_plan(clips, talking, params):
    keys = [k.strip() for k in (os.environ.get("GEMINI_API_KEY", ""), os.environ.get("GEMINI_API_KEY_2", "")) if k.strip()]
    if not keys:
        return None
    wd = Path(tempfile.mkdtemp())
    parts = []
    for c in clips:
        parts.append({"text": f"CLIP {c['idx']} — {c['dur']:.1f} s, {c['w']}x{c['h']}. Key frames (time in s) then its audio:"})
        n = max(2, min(8, int(c["dur"] // 4) + 2))
        for k in range(n):
            t = c["dur"] * (k + 0.5) / n
            jp = wd / f"c{c['idx']}_{k}.jpg"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", c["path"], "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "6", str(jp)])
            if jp.exists():
                parts.append({"text": f"t={t:.1f}"})
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(jp.read_bytes()).decode()}})
        if c["audio"]:
            ap = wd / f"c{c['idx']}.mp3"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", c["path"], "-t", "600", "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(ap)])
            if ap.exists() and ap.stat().st_size < 9_000_000:
                parts.append({"inline_data": {"mime_type": "audio/mpeg", "data": base64.b64encode(ap.read_bytes()).decode()}})
    want = params.get("duration")
    sfx_mode = params.get("sfx", "auto")
    ask = (
        "You are a top Indian short-video editor (Instagram Reels / YouTube Shorts). Look at the frames and listen to the audio of "
        "every clip, then plan the edit. Reply with JSON only:\n"
        '{"kind": "talk" or "visual", "language": "hindi|english|hinglish|other", "topic": "...",\n'
        ' "title": "short catchy top title in the speaker\'s language (max 6 words, can end with 1-2 emojis)",\n'
        ' "keep": [{"clip": 0, "start": 1.2, "end": 8.4}],   // best parts IN ORDER; drop mistakes, repeats, dead air, boring setup\n'
        ' "captions": [{"clip": 0, "start": 1.3, "end": 2.6, "text": "exact spoken words"}],  // 2-5 words each, exact timing in seconds of the ORIGINAL clip\n'
        ' "highlight": ["key", "words"],   // up to 12 important words to colour yellow\n'
        ' "texts": ["line for shot 1", "..."],  // only for visual videos (no speech): 3-8 short attractive lines\n'
        ' "sfx": [{"clip": 0, "t": 5.1, "sound": "whoosh"}],  // sound effect at a moment of the ORIGINAL clip\n'
        ' "zoom": [{"clip": 0, "t": 5.0}],  // punch-in zoom moments (punchline, key point)\n'
        ' "speed": [{"clip": 0, "start": 10, "end": 14, "x": 1.3}]  // optional, only for boring parts without important words\n}\n'
        f"Sounds available: {json.dumps(SFX_INFO, ensure_ascii=False)}.\n"
        + ("Use meme laughs only right after a real joke/punchline. " if sfx_mode in ("auto", "meme") else "")
        + ("Do NOT use meme sounds. " if sfx_mode == "light" else "")
        + ("Use no sound effects at all (sfx = []). " if sfx_mode == "off" else "")
        + "At most one sound every 4 seconds. Captions must cover all kept speech, written in the script people read it in "
        "(Hindi in Devanagari, Hinglish in Roman). "
        + (f"Total kept length about {want} seconds. " if want else "Keep it as short as it stays complete and engaging (ideally 20-60 s). ")
        + ("This video has speech: kind is talk, keep whole sentences, never cut in the middle of a word. " if talking else
           "This video has no important speech: kind is visual, keep the most beautiful / exciting moments, captions = []. ")
        + (f"Use exactly this title: {params['title']}. " if params.get("title") else ""))
    parts.append({"text": ask})
    body = json.dumps({"contents": [{"parts": parts}],
                       "generationConfig": {"temperature": 0.3, "responseMimeType": "application/json"}}).encode()
    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        for key in keys:
            try:
                req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}",
                                             body, {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=240) as r:
                    j = json.loads(r.read())
                txt = j["candidates"][0]["content"]["parts"][0]["text"]
                plan = json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
                log("AI plan:", model, plan.get("kind"), "|", plan.get("title"), "|", len(plan.get("keep", [])), "parts,",
                    len(plan.get("captions", [])), "captions,", len(plan.get("sfx", [])), "sounds")
                return plan
            except Exception as e:  # noqa: BLE001
                log("gemini failed:", model, str(e)[:150])
    return None


def fallback_plan(clips, talking, params):
    keep = []
    for c in clips:
        for a, b in (c["speech"] if talking and c["speech"] else [[0, c["dur"]]]):
            keep.append({"clip": c["idx"], "start": a, "end": b})
    sfx = [] if params.get("sfx") == "off" else [{"clip": keep[0]["clip"], "t": keep[0]["start"], "sound": "whoosh"}] if keep else []
    return {"kind": "talk" if talking else "visual", "title": params.get("title", ""), "keep": keep, "captions": [], "sfx": sfx, "zoom": []}


def clean_plan(plan, clips, talking):
    byid = {c["idx"]: c for c in clips}
    keep = []
    for k in plan.get("keep") or []:
        try:
            c = byid[int(k["clip"])]; a = max(0.0, float(k["start"])); b = min(c["dur"], float(k["end"]))
        except Exception:  # noqa: BLE001
            continue
        if b - a > 0.3:
            keep.append({"clip": c["idx"], "start": a, "end": b})
    if talking and keep:   # snap ends to real speech so words are not chopped
        for k in keep:
            sp = byid[k["clip"]]["speech"]
            for a, b in sp:
                if a - 0.3 <= k["start"] <= a + 0.6: k["start"] = max(0, min(k["start"], a))
                if b - 0.6 <= k["end"] <= b + 0.3: k["end"] = max(k["end"], b)
    plan["keep"] = keep
    return plan


# ---------------------------------------------------------------- render
def norm_filter(W, H):
    return (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:2,eq=brightness=-0.08[bg];"
            f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,format=yuv420p")


def ass_head(W, H):
    fs = int(W * (0.075 if H > W else 0.05)); ts = int(W * (0.058 if H > W else 0.04))
    return ("[Script Info]\nScriptType: v4.00+\nPlayResX: %d\nPlayResY: %d\nWrapStyle: 0\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Cap,Noto Sans Devanagari,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,1,0,0,0,100,100,0,0,1,%d,3,2,%d,%d,%d,1\n"
            "Style: Title,Noto Sans Devanagari,%d,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,0,0,0,100,100,0,0,3,%d,0,8,%d,%d,%d,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            % (W, H, fs, max(3, fs // 11), int(W * .06), int(W * .06), int(H * .2), ts, max(6, ts // 4), int(W * .08), int(W * .08), int(H * .07)))


EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


def esc(t):
    return EMOJI.sub("", str(t)).replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def ts(t):
    t = max(0.0, t); return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def build(clips, plan, params, out, preview, own_music, wd):
    vertical = sum(1 for c in clips if c["h"] >= c["w"]) * 2 >= len(clips)
    W, H = (1080, 1920) if vertical else (1920, 1080)
    byid = {c["idx"]: c for c in clips}
    speed = plan.get("speed") or []
    # 1) pieces with speed, mapped to the output timeline
    pieces, t_out = [], 0.0
    for k in plan["keep"]:
        cuts = sorted({k["start"], k["end"], *[float(s["start"]) for s in speed if int(s.get("clip", -1)) == k["clip"] and k["start"] < float(s["start"]) < k["end"]],
                       *[float(s["end"]) for s in speed if int(s.get("clip", -1)) == k["clip"] and k["start"] < float(s["end"]) < k["end"]]})
        for a, b in zip(cuts, cuts[1:]):
            x = next((max(0.5, min(2.0, float(s.get("x", 1)))) for s in speed if int(s.get("clip", -1)) == k["clip"]
                      and float(s["start"]) <= a and b <= float(s["end"])), 1.0)
            if b - a > 0.05:
                pieces.append({"clip": k["clip"], "a": a, "b": b, "x": x, "o": t_out}); t_out += (b - a) / x
    total = t_out

    def to_out(clip, t):
        for p in pieces:
            if p["clip"] == clip and p["a"] - 0.05 <= t <= p["b"] + 0.05:
                return p["o"] + (min(max(t, p["a"]), p["b"]) - p["a"]) / p["x"]
        return None

    files = []
    for i, p in enumerate(pieces):
        c = byid[p["clip"]]; f = wd / f"p{i:03d}.mp4"
        vf = norm_filter(W, H) + (f",setpts=PTS/{p['x']}" if p["x"] != 1 else "")
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{p['a']:.3f}", "-t", f"{p['b'] - p['a']:.3f}", "-i", c["path"]]
        if not c["audio"]:
            cmd += ["-f", "lavfi", "-t", f"{p['b'] - p['a']:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        af = "aresample=44100" + (f",atempo={p['x']}" if p["x"] != 1 else "")
        cmd += ["-filter_complex", f"[0:v]{vf}[v];[{0 if c['audio'] else 1}:a]{af}[a]", "-map", "[v]", "-map", "[a]", "-ac", "2",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-c:a", "aac", "-b:a", "192k", str(f)]
        run(cmd); files.append(f)
    (wd / "list.txt").write_text("".join(f"file '{f}'\n" for f in files))
    base = wd / "base.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(wd / "list.txt"), "-c", "copy", str(base)])
    log(f"{len(pieces)} pieces, {total:.1f} s")
    # 2) texts: title + captions (talk) or lines (visual)
    ev = []
    autotext = params.get("autotext", True) is not False
    title = esc(params.get("title") or plan.get("title") or "")
    if autotext and title:
        ev.append(f"Dialogue: 1,{ts(0)},{ts(total)},Title,,0,0,0,,{{\\fad(250,0)}}{title}")
    hl = [w.lower() for w in (plan.get("highlight") or []) if isinstance(w, str)]
    ncap = 0
    if autotext and params.get("captions", True) is not False:
        for cp in plan.get("captions") or []:
            try:
                a = to_out(int(cp["clip"]), float(cp["start"])); b = to_out(int(cp["clip"]), float(cp["end"]))
            except Exception:  # noqa: BLE001
                continue
            if a is None or b is None or b - a < 0.15:
                continue
            words = []
            for w in esc(cp.get("text", "")).split():
                words.append(r"{\c&H00E5FF&}" + w + r"{\c&HFFFFFF&}" if w.lower().strip(".,!?।") in hl else w)
            ev.append(f"Dialogue: 0,{ts(a)},{ts(b)},Cap,,0,0,0,,{{\\fad(60,40)\\t(0,120,\\fscx108\\fscy108)\\t(120,220,\\fscx100\\fscy100)}}" + " ".join(words))
            ncap += 1
    lines = [esc(x) for x in (plan.get("texts") or []) if str(x).strip()] if autotext and not ncap else []
    for k, ln in enumerate(lines[:12]):
        a = total * k / len(lines); b = total * (k + 1) / len(lines)
        ev.append(f"Dialogue: 0,{ts(a + 0.1)},{ts(b - 0.1)},Cap,,0,0,0,,{{\\fad(200,150)}}{ln}")
    # 3) effects + sounds on the final timeline
    sfx_mode = params.get("sfx", "auto")
    sounds = []
    for s in ([] if sfx_mode == "off" else plan.get("sfx") or []):
        name = str(s.get("sound", "")).strip()
        if sfx_mode == "light" and name.startswith("meme"):
            continue
        f = SFX / f"{name}.mp3"
        try:
            t = to_out(int(s["clip"]), float(s["t"]))
        except Exception:  # noqa: BLE001
            t = None
        if f.exists() and t is not None and all(abs(t - u) > 2.5 for u, _ in sounds):
            sounds.append((t, f))
    zooms = []
    for z in plan.get("zoom") or []:
        try:
            t = to_out(int(z["clip"]), float(z["t"]))
        except Exception:  # noqa: BLE001
            t = None
        if t is not None:
            zooms.append(t)
    zooms += [t for t, f in sounds if "meme" in f.name or "boom" in f.name]
    if not zooms and total > 8:   # a gentle punch-in every ~7 s keeps a talking head alive
        zooms = [total * k / (int(total // 7) + 1) for k in range(1, int(total // 7) + 1)]
    Z = "+".join(f"between(t,{t:.2f},{t + 1.0:.2f})" for t in zooms) or "0"
    F = "+".join(f"between(t,{t:.2f},{t + 0.07:.2f})" for t, f in sounds if "meme" in f.name or "boom" in f.name) or "0"
    vf = (f"[0:v]scale=w='{W}*(1+0.12*({Z}))':h='{H}*(1+0.12*({Z}))':eval=frame:flags=bicubic,crop={W}:{H},"
          f"eq=brightness='0.55*({F})':eval=frame")
    if ev:
        ass = wd / "t.ass"; ass.write_text(ass_head(W, H) + "\n".join(ev) + "\n", encoding="utf-8")
        vf += f",subtitles=filename={ass}"
    vf += "[v]"
    inputs = ["-i", str(base)]
    duck = "+".join(f"between(t,{t:.2f},{t + 1.8:.2f})" for t, f in sounds if "meme" in f.name) or "0"
    af = [f"[0:a]volume='1-0.6*({duck})':eval=frame[m]"]
    labels = "[m]"
    for i, (t, f) in enumerate(sounds):
        inputs += ["-i", str(f)]
        vol = 0.9 if "meme" in f.name else 0.55
        af.append(f"[{i + 1}:a]adelay={int(t * 1000)}|{int(t * 1000)},volume={vol}[s{i}]"); labels += f"[s{i}]"
    n = 1 + len(sounds)
    if own_music:
        inputs += ["-stream_loop", "-1", "-i", str(own_music)]
        mv = 0.12 if plan.get("kind") == "talk" else 0.9
        af.append(f"[{n}:a]atrim=0:{total:.2f},afade=t=out:st={max(0, total - 1.5):.2f}:d=1.5,volume={mv}[bg]"); labels += "[bg]"; n += 1
    af.append(f"{labels}amix=inputs={n}:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join([vf] + af), "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
    if preview:
        run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", f"scale={540 if vertical else 960}:-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "28", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(preview)])
    return {"width": W, "height": H, "duration": round(total, 2), "shots": len(pieces), "style": "auto (AI)" if plan.get("ai") else "auto",
            "title": title, "captions": ncap, "text_lines": ncap or len(lines), "sounds": [f.stem for _, f in sounds], "zooms": len(zooms)}


def add_title(src, title, out, preview=""):
    """AI title on top of an already edited (visual) video"""
    info = probe(src); W, H = info["w"], info["h"]
    ass = Path(out).resolve().parent / "title.ass"
    ass.write_text(ass_head(W, H) + f"Dialogue: 1,{ts(0)},{ts(info['dur'])},Title,,0,0,0,,{{\\fad(250,0)}}{esc(title)}\n", encoding="utf-8")
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", f"subtitles=filename={ass}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
         "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(out)])
    if preview:
        run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-vf", f"scale={540 if H > W else 960}:-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "28", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(preview)])


def analyse(paths):
    clips = []
    for i, p in enumerate(paths):
        try:
            info = probe(p)
        except Exception as e:  # noqa: BLE001
            log("clip skipped", p, e); continue
        if info["dur"] < 0.3 or not info["w"]:
            continue
        info.update(idx=i, path=str(p), speech=speech_parts(p, info["dur"]) if info["audio"] else [])
        clips.append(info)
    return clips


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clips", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preview", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--params", default="")
    ap.add_argument("--own-music", default="")
    ap.add_argument("--plan", default="", help="use this plan JSON instead of asking the AI")
    ap.add_argument("--plan-out", default="", help="only make the AI plan, write it here and stop")
    ap.add_argument("--title-on", default="", help="only write --title-text on top of this finished video (-> --out)")
    ap.add_argument("--title-text", default="")
    a = ap.parse_args()
    if a.title_on:
        add_title(a.title_on, a.title_text, a.out, a.preview); return
    params = json.loads(Path(a.params).read_text(encoding="utf-8")) if a.params else {}
    clips = analyse(a.clips)
    if not clips:
        raise SystemExit("no readable clips")
    talking = is_talking(clips)
    log(f"{len(clips)} clips, talking={talking}")
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8")) if a.plan else gemini_plan(clips, talking, params)
    if plan:
        plan["ai"] = True
    plan = clean_plan(plan or {}, clips, talking)
    if not plan["keep"]:
        plan = {**fallback_plan(clips, talking, params), **{k: v for k, v in plan.items() if k not in ("keep",)}}
    if a.plan_out:
        plan["talking"] = talking
        Path(a.plan_out).write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8"); return
    wd = Path(a.out).resolve().parent / "auto_work"; wd.mkdir(parents=True, exist_ok=True)
    (wd / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    rep = build(clips, plan, params, a.out, a.preview, a.own_music or None, wd)
    rep.update(clips_given=len(a.clips), clips_used=len({k["clip"] for k in plan["keep"]}), kind=plan.get("kind"))
    if a.report:
        Path(a.report).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
