"""FFmpeg renderer: 1080x1920 master video with synced word-by-word captions, scene titles and watermark."""
import glob
import os
import re

from .common import ROOT, run

W, H = (1920, 1080) if os.environ.get("NP_LANDSCAPE") == "1" else (1080, 1920)
FPS = 30
FONT = os.environ.get("NP_FONT", "Noto Sans Devanagari")


def _ass_text(s):
    return re.sub(r"[{}\\]", "", str(s)).replace("\n", " ").strip()


def _t(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600); m = int(sec % 3600 // 60); s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _chunks(words, max_words=3, max_chars=20):
    out, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x["w"] for x in cur + [w])) > max_chars):
            out.append(cur); cur = []
        cur.append(w)
    if cur:
        out.append(cur)
    return out


def build_ass(scenes, path, watermark, hook):
    """scenes: list of {start, dur, words(abs times), on_screen}."""
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{FONT},82,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,2,2,60,60,560,1
Style: Top,{FONT},60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H9A1A1A1A,-1,0,0,0,100,100,0,0,3,18,0,8,70,70,250,1
Style: Hook,{FONT},76,&H0000E5FF,&H0000E5FF,&H00000000,&HAA000000,-1,0,0,0,100,100,0,0,3,22,0,5,70,70,0,1
Style: Mark,{FONT},34,&H40FFFFFF,&H40FFFFFF,&H64000000,&H00000000,-1,0,0,0,100,100,0,0,1,2,0,9,40,50,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    total = scenes[-1]["start"] + scenes[-1]["dur"] if scenes else 0
    if watermark:
        ev.append(f"Dialogue: 0,{_t(0)},{_t(total)},Mark,,0,0,0,,{_ass_text(watermark)}")
    if hook:
        ev.append(f"Dialogue: 2,{_t(0)},{_t(min(2.6, total))},Hook,,0,0,0,,{{\\fad(120,200)}}{_ass_text(hook)}")
    for i, sc in enumerate(scenes):
        if sc.get("on_screen") and not (i == 0 and hook):
            ev.append(f"Dialogue: 1,{_t(sc['start'] + 0.05)},{_t(sc['start'] + sc['dur'] - 0.05)},Top,,0,0,0,,{{\\fad(150,150)}}{_ass_text(sc['on_screen'])}")
        for chunk in _chunks(sc["words"]):
            for j, w in enumerate(chunk):
                st = w["start"]
                en = chunk[j + 1]["start"] if j + 1 < len(chunk) else max(w["end"], w["start"] + 0.25)
                parts = []
                for k, x in enumerate(chunk):
                    tx = _ass_text(x["w"])
                    parts.append("{\\c&H0000E5FF&\\fscx108\\fscy108}" + tx + "{\\c&H00FFFFFF&\\fscx100\\fscy100}" if k == j else tx)
                ev.append(f"Dialogue: 0,{_t(st)},{_t(en)},Cap,,0,0,0,,{' '.join(parts)}")
    path.write_text(hdr + "\n".join(ev) + "\n", encoding="utf-8")


def scene_clip(src, dur, out):
    vf_video = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS},"
                "eq=brightness=-0.06:saturation=1.08,format=yuv420p")
    if src["kind"] == "image":
        frames = int(dur * FPS) + 1
        vf = (f"scale={int(W*1.2)}:{int(H*1.2)}:force_original_aspect_ratio=increase,crop={int(W*1.2)}:{int(H*1.2)},"
              f"zoompan=z='min(zoom+0.0009,1.15)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},"
              "eq=brightness=-0.06,format=yuv420p")
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", src["path"], "-t", f"{dur:.3f}", "-vf", vf]
    else:
        cmd = ["ffmpeg", "-y", "-stream_loop", "-1", "-i", src["path"], "-t", f"{dur:.3f}", "-vf", vf_video]
    cmd += ["-an", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(out)]
    run(cmd)


def assemble(workdir, clips, audios, ass_path, out_path):
    vlist = workdir / "v.txt"; alist = workdir / "a.txt"
    vlist.write_text("".join(f"file '{c}'\n" for c in clips))
    alist.write_text("".join(f"file '{a}'\n" for a in audios))
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(vlist), "-c", "copy", str(workdir / "video.mp4")])
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alist), "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(workdir / "voice.wav")])
    music = sorted(glob.glob(str(ROOT / "assets" / "music" / "*.mp3")))
    ass = str(ass_path).replace("\\", "/").replace(":", "\\:")
    cmd = ["ffmpeg", "-y", "-i", str(workdir / "video.mp4"), "-i", str(workdir / "voice.wav")]
    if music:
        import random
        cmd += ["-stream_loop", "-1", "-i", random.choice(music)]
        af = "[1:a]loudnorm=I=-15:TP=-1.5:LRA=11[v];[2:a]volume=0.07[m];[v][m]amix=inputs=2:duration=first:dropout_transition=0[a]"
    else:
        af = "[1:a]loudnorm=I=-15:TP=-1.5:LRA=11[a]"
    cmd += ["-filter_complex", f"[0:v]ass='{ass}'[vo];{af}", "-map", "[vo]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", "-shortest", str(out_path)]
    run(cmd)
    return out_path
