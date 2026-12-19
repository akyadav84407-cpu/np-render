"""Couple Ring Challenge live: a cute cartoon couple solves colour-ring sort puzzles at a table while teasing each other.

One loop video (several levels, ~6-8 min) is rendered once; the live streamer plays it in a loop. Every level is a real,
solvable puzzle and is always completed on screen. Voices: edge-tts (boy hi-IN-MadhurNeural, girl hi-IN-SwaraNeural);
without TTS (offline preview) the lines are shown as speech bubbles only.
"""
import asyncio
import json
import math
import random
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1280, 720, 30
COLORS = [(235, 72, 92), (64, 150, 245), (255, 196, 46), (80, 200, 120), (170, 100, 230), (255, 140, 60)]
CAP = 4

LINES = {
    "start": [("girl", "Chalo, is baar main tumhe haraungi!"), ("boy", "Sapne dekhna achhi baat hai, madam."),
              ("girl", "Naya level! Dhyan se khelna, haan?"), ("boy", "Main ready hoon, tum ready ho?"),
              ("girl", "Aaj ki chai haarne wala banayega!"), ("boy", "Deal! Waise chai tum hi banaogi.")],
    "tease": [("girl", "Arre, ye neela ring maine dekha tha pehle!"), ("boy", "Dekha tumne, uthaya maine. Game hai ye!"),
              ("girl", "Itna smart kab se ho gaye tum?"), ("boy", "Tumhare saath reh reh ke."),
              ("girl", "Haath hatao, ye mera move hai!"), ("boy", "Achha achha, gussa mat ho, cute lagti ho."),
              ("girl", "Bas bas, baatein kam, khelo zyada!"), ("boy", "Tum bolti raho, main jeet ta rahunga."),
              ("girl", "Ye lal wala ring mujhe de do na."), ("boy", "Please bolo, tab milega."),
              ("girl", "Please... ab jaldi karo!"), ("boy", "Lo ji, aapki seva mein."),
              ("boy", "Tum cheating toh nahi kar rahi?"), ("girl", "Main? Kabhi nahi! Tum hi karte ho."),
              ("girl", "Wah! Ye move toh mast tha."), ("boy", "Thank you, thank you, autograph baad mein."),
              ("boy", "Ek ring bacha hai, sambhal ke."), ("girl", "Mujhe sikhao mat, main expert hoon!")],
    "win": [("girl", "Ho gaya! Dekha, humne milke kar diya!"), ("boy", "Team toh hum best hain."),
            ("boy", "Level complete! High five!"), ("girl", "High five! Agla level aur mushkil hoga."),
            ("girl", "Yay! Chai tum banaoge, yaad hai na?"), ("boy", "Haan haan, adrak wali, pakka.")],
}


# ---------------- puzzle ----------------

def _solve(pegs):
    """DFS solver for colour-ring sort. Returns a list of (src, dst) moves (each moves the whole same-colour top block)."""
    seen = set()
    path = []

    def key(p):
        return tuple(sorted(tuple(x) for x in p))

    def done(p):
        return all(len(x) == 0 or (len(x) == CAP and len(set(x)) == 1) for x in p)

    def moves(p):
        out = []
        for s, a in enumerate(p):
            if not a or (len(a) == CAP and len(set(a)) == 1):
                continue
            top = a[-1]; blk = 1
            while blk < len(a) and a[-1 - blk] == top:
                blk += 1
            for d, b in enumerate(p):
                if d == s or len(b) >= CAP or (b and b[-1] != top):
                    continue
                if not b and blk == len(a):
                    continue          # moving a whole pure peg to an empty peg is useless
                out.append((s, d, min(blk, CAP - len(b))))
        out.sort(key=lambda m: (0 if p[m[1]] else 1))
        return out

    def dfs(p, depth):
        if done(p):
            return True
        if depth > 120:
            return False
        k = key(p)
        if k in seen:
            return False
        seen.add(k)
        for s, d, n in moves(p):
            q = [list(x) for x in p]
            for _ in range(n):
                q[d].append(q[s].pop())
            path.append((s, d, n))
            if dfs(q, depth + 1):
                return True
            path.pop()
        return False

    return path if dfs([list(x) for x in pegs], 0) else None


def new_puzzle(rng, ncol, lo=8, hi=40):
    while True:
        rings = [c for c in range(ncol) for _ in range(CAP)]
        rng.shuffle(rings)
        pegs = [rings[i * CAP:(i + 1) * CAP] for i in range(ncol)] + [[], []]
        if any(len(set(p)) == 1 for p in pegs[:ncol]):
            continue
        sol = _solve(pegs)
        if sol and lo <= len(sol) <= hi:
            return pegs, sol


# ---------------- timeline ----------------

def _est(text):
    return 0.6 + 0.075 * len(text)


def plan(levels=6, seed=7, durations=None):
    """Events with times. durations: {text: seconds} from real TTS (else estimated)."""
    rng = random.Random(seed)
    dur = (lambda t: durations.get(t, _est(t))) if durations else _est
    t = 0.0; ev = []; tease = LINES["tease"][:]
    rng.shuffle(tease); ti = 0
    for lv in range(levels):
        ncol = 4 if lv % 3 else 5
        pegs, sol = new_puzzle(rng, ncol)
        ev.append({"t": t, "type": "level", "level": lv + 1, "pegs": [list(p) for p in pegs]})
        a, b = rng.choice([(0, 1), (2, 3), (4, 5)])
        for who, text in (LINES["start"][a], LINES["start"][b]):
            ev.append({"t": t, "type": "say", "who": who, "text": text, "d": dur(text)}); t += dur(text) + 0.25
        for i, (s, d, n) in enumerate(sol):
            who = "boy" if i % 2 == 0 else "girl"
            md = 1.0 + 0.25 * n
            ev.append({"t": t, "type": "move", "who": who, "src": s, "dst": d, "n": n, "d": md}); t += md + 0.15
            if i % 4 == 2 and i < len(sol) - 2:
                for k in range(2):
                    who2, text = tease[ti % len(tease)]; ti += 1
                    ev.append({"t": t, "type": "say", "who": who2, "text": text, "d": dur(text)}); t += dur(text) + 0.2
        ev.append({"t": t, "type": "win", "d": 3.0})
        w = rng.choice([(0, 1), (2, 3), (4, 5)])
        tt = t + 0.3
        for who, text in (LINES["win"][w[0]], LINES["win"][w[1]]):
            ev.append({"t": tt, "type": "say", "who": who, "text": text, "d": dur(text)}); tt += dur(text) + 0.2
        t = max(t + 3.0, tt) + 0.5
    return ev, t


# ---------------- drawing ----------------

def _font(size, bold=False):
    for p in (["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if bold else []) + [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"]:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


F_BUB, F_HUD, F_BIG, F_SMALL = _font(26), _font(24, True), _font(64, True), _font(20)
PEG_X0, PEG_GAP, PEG_BASE, RING_H, RING_W = 360, 100, 560, 30, 80


def _bg():
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    for y in range(H):
        k = y / H
        d.line([(0, y), (W, y)], fill=(int(255 - 40 * k), int(228 - 60 * k), int(214 - 70 * k)))
    d.rectangle([980, 60, 1180, 230], fill=(255, 250, 235), outline=(200, 160, 120), width=6)      # window
    d.line([(1080, 60), (1080, 230)], fill=(200, 160, 120), width=4); d.line([(980, 145), (1180, 145)], fill=(200, 160, 120), width=4)
    for x, c in ((440, (120, 190, 140)), (480, (90, 170, 120))):                                     # plant
        d.ellipse([x - 40, 150, x + 40, 260], fill=c)
    d.rectangle([420, 250, 500, 330], fill=(190, 110, 70))
    d.rectangle([0, 600, W, H], fill=(150, 95, 60))                                                  # table
    d.rectangle([0, 590, W, 612], fill=(175, 115, 75))
    return im


def _person(d, cx, who, t, talking, reach, blink):
    skin = (241, 196, 160) if who == "girl" else (226, 180, 140)
    shirt = (240, 120, 160) if who == "girl" else (70, 130, 220)
    hy = 300 + 4 * math.sin(t * 2 + (0 if who == "boy" else 1.5))
    d.rounded_rectangle([cx - 110, hy + 110, cx + 110, 640], 60, fill=shirt)                        # body
    if who == "girl":
        d.ellipse([cx - 105, hy - 105, cx + 105, hy + 120], fill=(50, 30, 25))                       # long hair back
    d.ellipse([cx - 85, hy - 90, cx + 85, hy + 95], fill=skin)                                       # face
    if who == "girl":
        d.chord([cx - 92, hy - 100, cx + 92, hy + 40], 180, 360, fill=(50, 30, 25))
        d.ellipse([cx + 55, hy - 95, cx + 85, hy - 65], fill=(255, 90, 130))                         # flower
        d.ellipse([cx - 4, hy - 30, cx + 4, hy - 22], fill=(200, 30, 60))                            # bindi
    else:
        d.chord([cx - 90, hy - 105, cx + 90, hy + 10], 180, 360, fill=(30, 25, 25))
        d.polygon([(cx - 60, hy - 80), (cx - 20, hy - 112), (cx + 30, hy - 85)], fill=(30, 25, 25))
    look = 8 if who == "boy" else -8
    for ex in (-32, 32):
        if blink:
            d.line([(cx + ex - 14, hy + 5), (cx + ex + 14, hy + 5)], fill=(40, 30, 30), width=4)
        else:
            d.ellipse([cx + ex - 16, hy - 12, cx + ex + 16, hy + 20], fill="white")
            d.ellipse([cx + ex - 8 + look, hy - 4, cx + ex + 8 + look, hy + 14], fill=(40, 30, 30))
    for ex in (-52, 52):
        d.ellipse([cx + ex - 16, hy + 28, cx + ex + 16, hy + 44], fill=(250, 160, 160))              # blush
    if talking:
        o = 6 + 8 * abs(math.sin(t * 14))
        d.ellipse([cx - 16, hy + 45, cx + 16, hy + 45 + o + 6], fill=(150, 40, 50))
    else:
        d.arc([cx - 24, hy + 30, cx + 24, hy + 62], 20, 160, fill=(150, 40, 50), width=4)
    sx = cx + (90 if who == "boy" else -90); sy = hy + 170
    hx, hy2 = reach if reach else (cx + (70 if who == "boy" else -70), 600)
    d.line([(sx, sy), (hx, hy2)], fill=shirt, width=34)
    d.ellipse([hx - 20, hy2 - 20, hx + 20, hy2 + 20], fill=skin)


def _peg_x(i, n):
    total = (n - 1) * PEG_GAP
    return W / 2 - total / 2 + i * PEG_GAP


def _ring(d, x, y, c):
    d.rounded_rectangle([x - RING_W / 2, y - RING_H / 2, x + RING_W / 2, y + RING_H / 2], 14, fill=COLORS[c], outline=(60, 40, 30), width=2)
    d.rounded_rectangle([x - RING_W / 2 + 10, y - RING_H / 2 + 5, x + RING_W / 2 - 30, y - RING_H / 2 + 11], 3, fill=(255, 255, 255))


def _draw_pegs(d, pegs, hidden=None):
    n = len(pegs)
    for i, p in enumerate(pegs):
        x = _peg_x(i, n)
        d.rounded_rectangle([x - 60, PEG_BASE + 22, x + 60, PEG_BASE + 40], 8, fill=(110, 70, 45))
        d.rounded_rectangle([x - 7, PEG_BASE - CAP * RING_H - 30, x + 7, PEG_BASE + 24], 6, fill=(120, 80, 55))
        for j, c in enumerate(p):
            if hidden and hidden[0] == i and j >= len(p) - hidden[1]:
                continue
            _ring(d, x, PEG_BASE - j * RING_H, c)


def _bubble(d, who, text):
    x0 = 40 if who == "boy" else W - 560
    tw = min(520, int(d.textlength(text, font=F_BUB)) + 40)
    if who == "girl":
        x0 = W - 40 - tw
    d.rounded_rectangle([x0, 70, x0 + tw, 130], 24, fill=(255, 255, 255), outline=(80, 60, 60), width=3)
    tip = x0 + 80 if who == "boy" else x0 + tw - 80
    d.polygon([(tip - 14, 128), (tip + 14, 128), (tip + (25 if who == "boy" else -25), 170)], fill=(255, 255, 255))
    d.text((x0 + 20, 85), text, font=F_BUB, fill=(40, 30, 30))


def _hud(d, level, title):
    label = f"LIVE   {title}   |   Level {level}"
    lw = d.textlength(label, font=F_HUD)
    d.rounded_rectangle([W / 2 - lw / 2 - 40, 14, W / 2 + lw / 2 + 20, 56], 20, fill=(40, 30, 40))
    d.ellipse([W / 2 - lw / 2 - 26, 27, W / 2 - lw / 2 - 10, 43], fill=(235, 50, 60))
    d.text((W / 2 - lw / 2, 21), label, font=F_HUD, fill="white")
    msg = "Comment karo: aaj kaun jeetega? Boy ya Girl"
    tw = d.textlength(msg, font=F_SMALL)
    d.rounded_rectangle([W / 2 - tw / 2 - 16, 650, W / 2 + tw / 2 + 16, 690], 16, fill=(255, 245, 220))
    d.text((W / 2 - tw / 2, 659), msg, font=F_SMALL, fill=(90, 50, 30))


def render(events, total, out_mp4, title="Couple Ring Challenge"):
    bg = _bg()
    proc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                             "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-g", str(FPS * 2),
                             "-keyint_min", str(FPS * 2), "-sc_threshold", "0", "-b:v", "3000k", "-maxrate", "3000k", "-bufsize", "6000k",
                             str(out_mp4)], stdin=subprocess.PIPE)
    pegs, level = None, 1
    ev = sorted(events, key=lambda e: e["t"])
    idx = 0; active_moves = []
    rng = random.Random(3)
    blinks = {w: sorted(rng.uniform(0, total) for _ in range(int(total / 3))) for w in ("boy", "girl")}
    nframes = int(total * FPS) + 1
    for f in range(nframes):
        t = f / FPS
        while idx < len(ev) and ev[idx]["t"] <= t:
            e = ev[idx]; idx += 1
            if e["type"] == "level":
                pegs, level = [list(p) for p in e["pegs"]], e["level"]
            elif e["type"] == "move":
                active_moves.append(e)
        im = bg.copy(); d = ImageDraw.Draw(im)
        talking = {e["who"] for e in ev if e["type"] == "say" and e["t"] <= t < e["t"] + e["d"]}
        reach = {"boy": None, "girl": None}
        hidden = None; flying = None
        for m in list(active_moves):
            p = (t - m["t"]) / m["d"]
            n = len(pegs)
            if p >= 1:
                for _ in range(m["n"]):
                    pegs[m["dst"]].append(pegs[m["src"]].pop())
                active_moves.remove(m); continue
            sx, dx = _peg_x(m["src"], n), _peg_x(m["dst"], n)
            top_y = PEG_BASE - CAP * RING_H - 70
            sy = PEG_BASE - (len(pegs[m["src"]]) - 1) * RING_H
            dy = PEG_BASE - (len(pegs[m["dst"]]) + m["n"] - 1) * RING_H
            if p < 0.3:
                x, y = sx, sy + (top_y - sy) * (p / 0.3)
            elif p < 0.65:
                k = (p - 0.3) / 0.35; k = k * k * (3 - 2 * k)
                x, y = sx + (dx - sx) * k, top_y - 25 * math.sin(math.pi * k)
            else:
                k = (p - 0.65) / 0.35
                x, y = dx, top_y + (dy - top_y) * k
            hidden = (m["src"], m["n"]); flying = (x, y, pegs[m["src"]][-m["n"]:])
            reach[m["who"]] = (x, y + RING_H)
        _draw_pegs(d, pegs, hidden)
        if flying:
            x, y, cols = flying
            for j, c in enumerate(cols):
                _ring(d, x, y - j * RING_H, c)
        for who, cx in (("boy", 150), ("girl", 1130)):
            bl = any(b <= t < b + 0.12 for b in blinks[who][:]) if f % 2 == 0 else False
            _person(d, cx, who, t, who in talking, reach[who], bl)
        for e in ev:
            if e["type"] == "say" and e["t"] <= t < e["t"] + e["d"] + 0.4:
                _bubble(d, e["who"], e["text"])
        for e in ev:
            if e["type"] == "win" and e["t"] <= t < e["t"] + e["d"]:
                k = (t - e["t"]) / e["d"]
                r2 = random.Random(int(e["t"]))
                for _ in range(70):
                    cx2 = r2.uniform(0, W); cy2 = (r2.uniform(-300, 0) + k * 900) % H
                    d.rectangle([cx2, cy2, cx2 + 10, cy2 + 6], fill=COLORS[r2.randrange(len(COLORS))])
                msg = "LEVEL COMPLETE!"
                tw = d.textlength(msg, font=F_BIG)
                d.text((W / 2 - tw / 2 + 4, 214), msg, font=F_BIG, fill=(80, 40, 20))
                d.text((W / 2 - tw / 2, 210), msg, font=F_BIG, fill=(255, 210, 60))
        _hud(d, level, title)
        proc.stdin.write(im.tobytes())
    proc.stdin.close(); proc.wait()


# ---------------- audio ----------------

def _tts_all(lines):
    """Returns {text: (path, seconds)} or {} when edge-tts is not available (offline preview)."""
    try:
        import edge_tts
    except ImportError:
        return {}
    tmp = Path(tempfile.mkdtemp()); out = {}

    async def one(i, who, text):
        p = tmp / f"l{i}.mp3"
        voice = "hi-IN-SwaraNeural" if who == "girl" else "hi-IN-MadhurNeural"
        for attempt in range(4):                       # the free voice service sometimes drops a request: retry, then skip the line
            try:
                await edge_tts.Communicate(text, voice, rate="+6%").save(str(p))
                break
            except Exception:  # noqa: BLE001
                await asyncio.sleep(2 + 3 * attempt)
        else:
            return
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                   capture_output=True, text=True).stdout or 0)
        out[text] = (p, dur)

    async def main():
        for i, (who, text) in enumerate(lines):
            if text not in out:
                await one(i, who, text)
    asyncio.run(main())
    return out


def build_loop(out_mp4, levels=6, seed=7, music=None):
    """Renders the loop video with voices (if edge-tts is installed) and soft background music (if given)."""
    out_mp4 = Path(out_mp4); out_mp4.parent.mkdir(parents=True, exist_ok=True)
    all_lines = sorted({(w, t) for k in LINES.values() for w, t in k})
    tts = _tts_all(all_lines)
    durs = {t: v[1] + 0.15 for t, v in tts.items()} if tts else None
    events, total = plan(levels, seed, durs)
    silent = out_mp4.with_suffix(".video.mp4")
    render(events, total, silent)
    says = [e for e in events if e["type"] == "say" and e["text"] in tts]
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(silent), "-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
    filt, mix = [], ["[1:a]"]
    if music and Path(music).exists():
        cmd += ["-stream_loop", "-1", "-i", str(music)]
        filt.append(f"[2:a]volume=0.12,atrim=0:{total:.2f}[m]"); mix.append("[m]")
    base = len(cmd) // 2  # not used; inputs counted below
    n_in = 3 if (music and Path(music).exists()) else 2
    for i, e in enumerate(says):
        cmd += ["-i", str(tts[e["text"]][0])]
        ms = int(e["t"] * 1000)
        filt.append(f"[{n_in + i}:a]aresample=44100,adelay={ms}|{ms}[v{i}]"); mix.append(f"[v{i}]")
    filt.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0,atrim=0:{total:.2f}[a]")
    cmd += ["-filter_complex", ";".join(filt), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
            "-shortest", str(out_mp4)]
    subprocess.run(cmd, check=True)
    silent.unlink(missing_ok=True)
    (out_mp4.with_suffix(".json")).write_text(json.dumps({"seconds": round(total, 1), "levels": levels, "voices": bool(tts)}), encoding="utf-8")
    return out_mp4, total
