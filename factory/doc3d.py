"""Documentary-style compositor (free, CPU only): 3D extruded headings that swing in, floating keywords, glass info-cards
(stat count-up, definition, timeline, comparison bars, fact), recap + question end screen, depth-of-field background blur
behind cards, floating light particles and light leaks. Works on top of the cinematic footage made by cinema.py.

Frames are composited in Python (Pillow with raqm for correct Hindi shaping) and piped to ffmpeg.
"""
import glob
import math
import re
import os
import random
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .common import log

W, H = (1920, 1080) if os.environ.get("NP_LANDSCAPE") == "1" else (1080, 1920)
FPS = 30
GOLD = (255, 205, 60)
CYAN = (70, 220, 255)
WHITE = (255, 255, 255)
ACCENTS = [(255, 70, 70), (60, 150, 255), (180, 90, 255), (255, 150, 30), (40, 200, 120)]


def _font_path(bold=True):
    cands = (["/usr/share/fonts/truetype/noto/NotoSansDevanagari-Black.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-ExtraBold.ttf",
              "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"] if bold else
             ["/usr/share/fonts/truetype/noto/NotoSansDevanagari-SemiBold.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Medium.ttf",
              "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"])
    cands += glob.glob("/usr/share/fonts/truetype/noto/NotoSansDevanagari*Bold*.ttf") + glob.glob("/usr/share/fonts/**/NotoSansDevanagari*.ttf", recursive=True)
    cands += ["/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"]
    for c in cands:
        if os.path.exists(c):
            return c
    return None


FONT_B, FONT_R = _font_path(True), _font_path(False)


def _latin_path(bold=True):
    for c in (["/usr/share/fonts/truetype/noto/NotoSans-Black.ttf", "/usr/share/fonts/truetype/noto/NotoSans-ExtraBold.ttf",
               "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf", "/usr/share/fonts/truetype/google-fonts/Poppins-Bold.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"] if bold else
              ["/usr/share/fonts/truetype/noto/NotoSans-SemiBold.ttf", "/usr/share/fonts/truetype/noto/NotoSans-Medium.ttf",
               "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf", "/usr/share/fonts/truetype/google-fonts/Poppins-Medium.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]):
        if os.path.exists(c):
            return c
    return None


LAT_B, LAT_R = _latin_path(True), _latin_path(False)
log("doc3d fonts:", FONT_B, FONT_R)
_fc = {}


def font(size, bold=True):
    k = (size, bold)
    if k not in _fc:
        p = FONT_B if bold else (FONT_R or FONT_B)
        try:
            _fc[k] = ImageFont.truetype(p, size, layout_engine=ImageFont.Layout.RAQM)
        except Exception:  # noqa: BLE001
            _fc[k] = ImageFont.truetype(p, size)
    return _fc[k]


_lfc = {}


def lfont(size, bold=True):
    k = (size, bold)
    if k not in _lfc:
        p = (LAT_B if bold else LAT_R) or (FONT_B if bold else FONT_R)
        _lfc[k] = ImageFont.truetype(p, size)
    return _lfc[k]


_DEV = re.compile(r"[\u0900-\u097F\u200c\u200d\u0964\u0965]+(?:[ ]+[\u0900-\u097F\u200c\u200d\u0964\u0965]+)*")


def _runs(text):
    """Splits text into (chunk, is_devanagari) so Hindi uses the Devanagari font and English/digits a Latin font."""
    out, pos = [], 0
    for m in _DEV.finditer(text):
        if m.start() > pos:
            out.append((text[pos:m.start()], False))
        out.append((m.group(0), True)); pos = m.end()
    if pos < len(text):
        out.append((text[pos:], False))
    return out


def tlen(text, size, bold=True):
    return sum((font(size, bold) if dv else lfont(size, bold)).getlength(c) for c, dv in _runs(str(text)))


def tdraw(d, xy, text, size, bold=True, fill=WHITE):
    x, y = xy
    fd, fl = font(size, bold), lfont(size, bold)
    asc_d, asc_l = fd.getmetrics()[0], fl.getmetrics()[0]
    base = y + asc_d                                   # common baseline for both scripts
    for c, dv in _runs(str(text)):
        f = fd if dv else fl
        d.text((x, base - (asc_d if dv else asc_l)), c, font=f, fill=fill)
        x += f.getlength(c)
    return x


def ease_out(x):
    x = max(0.0, min(1.0, x)); return 1 - (1 - x) ** 3


def ease_back(x):
    x = max(0.0, min(1.0, x)); c = 1.7
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def _wrap(text, size, maxw, bold=True):
    words, lines, cur = str(text).split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if tlen(t, size, bold) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur); cur = w
    if cur:
        lines.append(cur)
    return lines


# ------------------------------------------------------------------ 3D heading
def heading_sprite(text, accent):
    """Extruded 3D text block with gradient face, bevel highlight, depth layers and glow. Returns RGBA."""
    lines = _wrap(text, 92, 900)[:2]
    lh = 112
    tw = int(max(tlen(l, 92) for l in lines)) + 80
    th = lh * len(lines) + 70
    depth = 16
    mask = Image.new("L", (tw, th), 0)
    d = ImageDraw.Draw(mask)
    for i, l in enumerate(lines):
        tdraw(d, ((tw - tlen(l, 92)) / 2, 18 + i * lh), l, 92, True, 255)
    out = Image.new("RGBA", (tw + depth, th + depth), (0, 0, 0, 0))
    glow = Image.new("RGBA", out.size, accent + (0,))
    gm = mask.filter(ImageFilter.GaussianBlur(18)).point(lambda v: min(255, int(v * 1.6)))
    glow.putalpha(Image.new("L", out.size, 0)); gl = Image.new("L", out.size, 0); gl.paste(gm, (depth // 2, depth // 2)); glow.putalpha(gl)
    out = Image.alpha_composite(out, glow)
    for k in range(depth, 0, -1):                       # extrusion: darker accent layers going back
        shade = tuple(int(c * (0.25 + 0.45 * (1 - k / depth))) for c in accent)
        lay = Image.new("RGBA", out.size, shade + (0,)); a = Image.new("L", out.size, 0); a.paste(mask, (k, k)); lay.putalpha(a)
        out = Image.alpha_composite(out, lay)
    grad = np.zeros((th, tw, 3), np.uint8)              # face: white -> gold vertical gradient
    t = np.linspace(0, 1, th)[:, None]
    for c, (a, b) in enumerate(zip(WHITE, GOLD)):
        grad[:, :, c] = (a * (1 - t) + b * t).astype(np.uint8)
    face = Image.fromarray(grad).convert("RGBA"); face.putalpha(mask)
    edge = mask.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 40 else 0)
    hl = Image.new("RGBA", (tw, th), (255, 255, 255, 0)); hl.putalpha(edge.point(lambda v: v // 2))
    out.alpha_composite(face, (0, 0)); out.alpha_composite(hl, (0, 0))
    return out


def _persp_coeffs(src, dst):
    m = []
    for (x, y), (u, v) in zip(dst, src):
        m.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); m.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    a = np.array(m, float); b = np.array([p for pt in src for p in pt], float)
    return np.linalg.solve(a, b).tolist()


def rotate_y(img, ang):
    """Perspective swing around the vertical axis (ang in degrees)."""
    if abs(ang) < 0.5:
        return img
    w, h = img.size
    r = math.radians(ang); cx = w / 2; f = 1400
    pts = []
    for x, y in [(0, 0), (w, 0), (w, h), (0, h)]:
        X = (x - cx) * math.cos(r); Z = (x - cx) * math.sin(r)
        s = f / (f + Z)
        pts.append((cx + X * s, h / 2 + (y - h / 2) * s))
    return img.transform((w, h), Image.PERSPECTIVE, _persp_coeffs([(0, 0), (w, 0), (w, h), (0, h)], pts), Image.BICUBIC)


# ------------------------------------------------------------------ cards
def _glass(w, h, accent):
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, w - 1, h - 1), 38, fill=(12, 16, 30, 200), outline=accent + (255,), width=5)
    return card


def card_frame(card, t, dur, accent):
    """One frame of an info card at local time t (s). Returns RGBA or None."""
    typ = card.get("type", "fact")
    k = ease_out(t / 0.45)
    W2 = 920
    if typ == "stat":
        img = _glass(W2, 470, accent); d = ImageDraw.Draw(img)
        val = str(card.get("value", ""))
        num = "".join(ch for ch in val if ch.isdigit() or ch == ".")
        try:
            target = float(num) if num else None
        except ValueError:
            target = None
        if target is not None and t < 1.4:
            cur = target * ease_out(t / 1.4)
            shown = val.replace(num, (f"{cur:,.0f}" if "." not in num else f"{cur:.1f}"), 1)
        else:
            shown = val
        vs = 150
        while vs > 60 and tlen(shown, vs) > W2 - 200:
            vs -= 8
        tdraw(d, ((W2 - tlen(shown, vs)) / 2, 70 + (150 - vs) // 2), shown, vs, True, GOLD)
        lab = _wrap(card.get("label", ""), 52, W2 - 100)[:2]
        for i, l in enumerate(lab):
            tdraw(d, ((W2 - tlen(l, 52, False)) / 2, 300 + i * 66), l, 52, False, WHITE)
        ang = 360 * ease_out(t / 1.4)                           # progress ring
        d.arc((W2 - 150, 22, W2 - 30, 142), -90, -90 + ang, fill=accent + (255,), width=10)
    elif typ == "definition":
        img = _glass(W2, 520, accent); d = ImageDraw.Draw(img)
        d.rounded_rectangle((40, 40, 330, 110), 30, fill=accent + (255,))
        tdraw(d, (62, 44), "परिभाषा", 46, True, WHITE)
        term = card.get("term", "")
        tdraw(d, (44, 140), term, 84, True, GOLD)
        lines = _wrap(card.get("text", ""), 50, W2 - 90)[:4]
        n_show = int(len(lines) * ease_out((t - 0.3) / 1.0) + 0.999)
        for i, l in enumerate(lines[:n_show]):
            tdraw(d, (44, 270 + i * 64), l, 50, False, WHITE)
    elif typ == "timeline":
        pts = card.get("points", [])[:4] or [{"label": "", "text": ""}]
        img = _glass(W2, 560, accent); d = ImageDraw.Draw(img)
        tdraw(d, (44, 30), card.get("title", "टाइमलाइन"), 56, True, GOLD)
        x0, x1, y = 90, W2 - 90, 250
        prog = ease_out(t / 1.6)
        d.line((x0, y, x0 + (x1 - x0) * prog, y), fill=accent + (255,), width=10)
        for i, p in enumerate(pts):
            px = x0 + (x1 - x0) * (i / max(1, len(pts) - 1))
            if (px - x0) / (x1 - x0 + 1e-9) <= prog + 0.01:
                d.ellipse((px - 24, y - 24, px + 24, y + 24), fill=GOLD, outline=WHITE, width=4)
                lb = str(p.get("label", ""))
                tdraw(d, (px - tlen(lb, 46) / 2, y - 100), lb, 46, True, WHITE)
                for j, l in enumerate(_wrap(p.get("text", ""), 34, 220)[:3]):
                    tdraw(d, (px - tlen(l, 34, False) / 2, y + 45 + j * 44), l, 34, False, (220, 230, 255))
    elif typ == "compare":
        items = card.get("items", [])[:3]
        img = _glass(W2, 150 + 150 * max(1, len(items)), accent); d = ImageDraw.Draw(img)
        tdraw(d, (44, 30), card.get("title", "तुलना"), 56, True, GOLD)
        vals = []
        for it in items:
            try:
                vals.append(float("".join(c for c in str(it.get("value", 0)) if c.isdigit() or c == ".") or 0))
            except ValueError:
                vals.append(0)
        mx = max(vals) if vals and max(vals) > 0 else 1
        numeric = all(re.match(r"^\s*[\d.,]+\s*[^\d\s]{0,10}\s*$", str(it.get("value", ""))) for it in items) and len(set(vals)) > 1
        if len(items) == 2 and not numeric:
            img = _glass(W2, 520, accent); d = ImageDraw.Draw(img)            # VS layout for non-numeric comparisons
            tdraw(d, ((W2 - tlen(card.get("title", ""), 52)) / 2, 26), card.get("title", ""), 52, True, GOLD)
            for i, it in enumerate(items):
                g = ease_out((t - 0.25 * i) / 0.6); cx = 230 + 460 * i
                col = ACCENTS[(i + 1) % len(ACCENTS)]
                d.rounded_rectangle((cx - 200, 120, cx + 200, 470), 30, fill=tuple(int(c * 0.35) for c in col) + (int(230 * g),), outline=col + (255,), width=4)
                tdraw(d, (cx - tlen(str(it.get("label", "")), 46) / 2, 150), str(it.get("label", "")), 46, True, WHITE)
                for j, l in enumerate(_wrap(str(it.get("value", "")), 40, 360, False)[:4]):
                    tdraw(d, (cx - tlen(l, 40, False) / 2, 240 + j * 54), l, 40, False, (230, 235, 255))
            vs = "VS"; d.ellipse((W2 / 2 - 50, 245, W2 / 2 + 50, 345), fill=(255, 60, 60)); tdraw(d, (W2 / 2 - tlen(vs, 44) / 2, 262), vs, 44, True, WHITE)
            items = []
        for i, it in enumerate(items):
            y = 140 + i * 150
            tdraw(d, (44, y), str(it.get("label", "")), 44, True, WHITE)
            g = ease_out((t - 0.2 * i) / 1.2)
            bw = int((W2 - 120) * (vals[i] / mx) * g)
            d.rounded_rectangle((44, y + 62, 44 + max(12, bw), y + 112), 20, fill=ACCENTS[(i + 1) % len(ACCENTS)] + (255,))
            vt = str(it.get("value", ""))
            tdraw(d, (min(W2 - 60 - tlen(vt, 42), 60 + bw), y + 64), vt, 42, True, WHITE)
    elif typ == "recap":
        pts = card.get("points", [])[:4]
        img = _glass(W2, 170 + 130 * max(1, len(pts)), accent); d = ImageDraw.Draw(img)
        tdraw(d, (44, 34), "याद रखें 📌".replace("📌", ""), 64, True, GOLD)
        for i, p in enumerate(pts):
            if t < 0.35 + i * 0.55:
                continue
            y = 150 + i * 130
            d.ellipse((44, y + 8, 104, y + 68), fill=(40, 200, 120))
            d.line((58, y + 38, 72, y + 52), fill=WHITE, width=8); d.line((72, y + 52, 92, y + 22), fill=WHITE, width=8)
            for j, l in enumerate(_wrap(p, 46, W2 - 180)[:2]):
                tdraw(d, (130, y + j * 56), l, 46, False, WHITE)
    elif typ == "question":
        img = _glass(W2, 560, accent); d = ImageDraw.Draw(img)
        s = 1 + 0.08 * math.sin(t * 6)
        qs = int(190 * s); tdraw(d, ((W2 - tlen("?", qs)) / 2, 10), "?", qs, True, GOLD)
        for i, l in enumerate(_wrap(card.get("text", ""), 54, W2 - 90)[:3]):
            tdraw(d, ((W2 - tlen(l, 54)) / 2, 250 + i * 70), l, 54, True, WHITE)
        cta = "👇 कमेंट में जवाब दें".replace("👇 ", "")
        d.rounded_rectangle(((W2 - 520) / 2, 470, (W2 + 520) / 2, 540), 34, fill=(255, 60, 60))
        tdraw(d, ((W2 - tlen(cta, 42)) / 2, 476), cta, 42, True, WHITE)
    else:                                                    # fact
        img = _glass(W2, 430, accent); d = ImageDraw.Draw(img)
        d.rounded_rectangle((40, 40, 300, 110), 30, fill=accent + (255,))
        tdraw(d, (66, 44), "FACT", 50, True, WHITE)
        for i, l in enumerate(_wrap(card.get("text", ""), 58, W2 - 90)[:4]):
            tdraw(d, (44, 150 + i * 72), l, 58, True, WHITE)
    # entrance: scale-up + slight swing, exit: fade
    sc = 0.6 + 0.4 * ease_back(t / 0.5)
    img = rotate_y(img, 35 * (1 - k))
    if sc != 1:
        img = img.resize((max(1, int(img.width * sc)), max(1, int(img.height * sc))), Image.BICUBIC)
    fade = min(1.0, (dur - t) / 0.3) if dur - t < 0.3 else 1.0
    if fade < 1 or k < 1:
        a = img.getchannel("A").point(lambda v: int(v * min(fade, 0.2 + 0.8 * k)))
        img.putalpha(a)
    return img


# ------------------------------------------------------------------ particles / light
class Particles:
    def __init__(self, seed, n=28):
        rng = random.Random(seed)
        self.p = [(rng.uniform(0, W), rng.uniform(0, H), rng.uniform(4, 15), rng.uniform(-14, 14), rng.uniform(-40, -12), rng.uniform(0.08, 0.32))
                  for _ in range(n)]
        dot = Image.new("L", (64, 64), 0); ImageDraw.Draw(dot).ellipse((8, 8, 56, 56), fill=255)
        self.dot = dot.filter(ImageFilter.GaussianBlur(7))

    def draw(self, layer, t, tint):
        for x, y, r, vx, vy, a in self.p:
            px = (x + vx * t) % W; py = (y + vy * t) % H
            s = int(r * 2)
            d = self.dot.resize((s, s))
            col = Image.new("RGBA", (s, s), tint + (0,)); col.putalpha(d.point(lambda v: int(v * a)))
            layer.alpha_composite(col, (int(px), int(py)))


def light_leak(t, total):
    """Warm moving light leak, strongest at the start and in short pulses."""
    a = 0.5 * max(0.0, 1 - t / 1.6) + 0.18 * max(0.0, math.sin(t * 0.9)) ** 8
    if a < 0.02:
        return None
    cx = int(W * (0.2 + 0.6 * (0.5 + 0.5 * math.sin(t * 0.5)))); cy = int(H * 0.25)
    g = Image.new("L", (W // 4, H // 4), 0)
    ImageDraw.Draw(g).ellipse((cx // 4 - 140, cy // 4 - 220, cx // 4 + 140, cy // 4 + 220), fill=int(255 * a))
    g = g.filter(ImageFilter.GaussianBlur(40)).resize((W, H))
    leak = Image.new("RGBA", (W, H), (255, 150, 60, 0)); leak.putalpha(g)
    return leak


# ------------------------------------------------------------------ main pass
def composite(video_in, scenes, total, out, seed=1):
    """scenes: list of {start, dur, headline, card, accent_index}. Writes out (video only)."""
    rng = random.Random(seed)
    parts = Particles(seed)
    heads = {}
    for i, sc in enumerate(scenes):
        if sc.get("headline"):
            try:
                heads[i] = heading_sprite(sc["headline"], ACCENTS[i % len(ACCENTS)])
            except Exception as e:  # noqa: BLE001
                log("heading failed:", e)
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video_in), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                            "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(out)],
                           stdin=subprocess.PIPE)
    n = int(round(total * FPS)); fsz = W * H * 3
    last = None
    for fi in range(n):
        raw = dec.stdout.read(fsz)
        if len(raw) < fsz:                                  # footage ended early: hold the last frame so picture never stops
            if last is None:
                raw = bytes(fsz)
            else:
                raw = last
        last = raw
        t = fi / FPS
        frame = Image.frombuffer("RGB", (W, H), raw, "raw", "RGB", 0, 1)
        si = next((i for i, s in enumerate(scenes) if s["start"] <= t < s["start"] + s["dur"]), len(scenes) - 1)
        sc = scenes[si]; lt = t - sc["start"]; acc = ACCENTS[si % len(ACCENTS)]
        card = sc.get("card")
        c0 = sc.get("card_delay", 0.55); c1 = min(sc["dur"] - 0.15, c0 + 3.2)      # card stays ~3 s, then the footage is back
        card_on = card and c0 <= lt < c1
        if card_on:                                         # depth of field: blur + darken the footage behind the card
            k = ease_out((lt - c0) / 0.4) * min(1.0, (c1 - lt) / 0.3)
            small = frame.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(1.5 + 2 * k)).resize((W, H))
            frame = Image.blend(frame, small, 0.6 * min(1.0, k))                    # light depth of field: the scene stays visible
            frame = Image.blend(frame, Image.new("RGB", (W, H), (0, 0, 0)), 0.15 * k)
        layer = frame.convert("RGBA")
        parts.draw(layer, t, (255, 230, 170) if si % 2 else (170, 220, 255))
        leak = light_leak(t, total)
        if leak is not None:
            layer = Image.alpha_composite(layer, leak)
        if si in heads and lt < sc["dur"] - 0.1:
            hs = heads[si]
            k = ease_back(lt / 0.6)
            ang = 75 * (1 - ease_out(lt / 0.6)) + 4 * math.sin(lt * 1.3)     # swing in, then gentle 3D float
            img = rotate_y(hs, ang)
            sc_ = 0.55 + 0.45 * min(1.2, k)
            img = img.resize((max(1, int(img.width * sc_)), max(1, int(img.height * sc_))), Image.BICUBIC)
            if lt > sc["dur"] - 0.35:
                img.putalpha(img.getchannel("A").point(lambda v, f=(sc["dur"] - 0.1 - lt) / 0.25: int(v * max(0, f))))
            y = int(H * 0.13) + int(8 * math.sin(lt * 2))
            layer.alpha_composite(img, (max(0, (W - img.width) // 2), y))
        if card_on:
            cimg = card_frame(card, lt - c0, c1 - c0, acc)
            if cimg is not None:
                if cimg.height > H * 0.62:                                  # landscape frame: keep the card inside the picture
                    k_ = H * 0.62 / cimg.height
                    cimg = cimg.resize((max(1, int(cimg.width * k_)), max(1, int(cimg.height * k_))), Image.BICUBIC)
                layer.alpha_composite(cimg, (max(0, (W - cimg.width) // 2), max(0, int(H * 0.45) - cimg.height // 2)))
        enc.stdin.write(layer.convert("RGB").tobytes())
    enc.stdin.close(); enc.wait(); dec.stdout.close(); dec.wait()
    if enc.returncode != 0:
        raise RuntimeError("doc3d encode failed")
    return out


def card_sfx(scenes):
    """Sound cues for cards: whoosh in, beeps for numbers, pops for list items, chime for the question."""
    fx = []
    for sc in scenes:
        c = sc.get("card")
        if not c:
            continue
        t0 = sc["start"] + sc.get("card_delay", 0.55)
        fx.append((t0 - 0.1, "whoosh"))
        typ = c.get("type")
        if typ == "stat":
            fx += [(t0 + 0.1 + i * 0.12, "beep") for i in range(10)]
            fx.append((t0 + 1.45, "impact"))
        elif typ in ("recap",):
            fx += [(t0 + 0.35 + i * 0.55, "pop") for i in range(len(c.get("points", [])[:4]))]
        elif typ == "timeline":
            fx += [(t0 + 1.6 * i / max(1, len(c.get("points", [])) - 1), "pop") for i in range(len(c.get("points", [])[:4]))]
        elif typ == "question":
            fx.append((t0 + 0.2, "chime"))
        else:
            fx.append((t0 + 0.3, "pop"))
    return fx
