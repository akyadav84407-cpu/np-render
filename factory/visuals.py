"""Free licensed stock visuals: Pexels videos -> Pixabay videos -> Pexels photos -> generated background."""
import os
import time
from pathlib import Path
import random

from .common import env, http, log, run

W, H = (1920, 1080) if os.environ.get("NP_LANDSCAPE") == "1" else (1080, 1920)


def _download(url, path):
    r = http("GET", url, stream=True, timeout=180)
    if r.status_code >= 400:
        raise RuntimeError(f"download HTTP {r.status_code}")
    with open(path, "wb") as f:
        for chunk in r.iter_content(1 << 16):
            f.write(chunk)
    return path


def _pick_file(files):
    good = [f for f in files if f.get("link") and min(f.get("height") or 0, f.get("width") or 0) >= 1000]
    if not good:
        good = [f for f in files if f.get("link")]
    good.sort(key=lambda f: abs(max(f.get("height") or 0, f.get("width") or 0) - 1920))
    return good[0]["link"] if good else None


def pexels_video(query, used):
    key = env("PEXELS_API_KEY")
    if not key:
        return None
    vids = []
    for orient in (("landscape", "portrait") if W > H else ("portrait", "landscape")):           # landscape clips are cropped to 9:16 (cinematic wide shots)
        r = http("GET", "https://api.pexels.com/videos/search", headers={"Authorization": key},
                 params={"query": query, "orientation": orient, "per_page": 15, "size": "medium"})
        if r.status_code >= 400:
            log("pexels video", r.status_code)
            return None
        vids = [v for v in r.json().get("videos", []) if v["id"] not in used and 4 <= v.get("duration", 0) <= 60]
        if vids:
            break
    if not vids:
        return None
    v = random.choice(vids[:6])
    link = _pick_file(v.get("video_files", []))
    if not link:
        return None
    used.add(v["id"])
    return {"kind": "video", "url": link, "credit": f"Pexels / {v.get('user', {}).get('name', '')}"}


def pixabay_video(query, used):
    key = env("PIXABAY_API_KEY")
    if not key:
        return None
    r = http("GET", "https://pixabay.com/api/videos/", params={"key": key, "q": query[:90], "per_page": 15, "safesearch": "true"})
    if r.status_code >= 400:
        return None
    hits = [h for h in r.json().get("hits", []) if ("pb" + str(h["id"])) not in used]
    if not hits:
        return None
    words = {w for w in query.lower().split() if len(w) > 2}            # best tag match first, not a random clip

    def score(h):
        tags = {t.strip() for t in h.get("tags", "").lower().replace(",", " ").split()}
        return (len(words & tags), h.get("likes", 0) + h.get("downloads", 0) / 50)
    hits.sort(key=score, reverse=True)
    if score(hits[0])[0] == 0 and len(words) > 1:
        return None                                                    # nothing related: let the next search / source try
    h = hits[0]
    vs = h.get("videos", {})
    link = (vs.get("large") or {}).get("url") or (vs.get("medium") or {}).get("url")
    if not link:
        return None
    used.add("pb" + str(h["id"]))
    return {"kind": "video", "url": link, "credit": "Pixabay"}


def nasa_video(query, used):
    """NASA Image and Video Library: free, no key, public domain (used only for space / earth / sky footage)."""
    space = ("space", "rocket", "planet", "moon", "mars", "sun", "star", "galaxy", "earth", "orbit", "astronaut", "satellite",
             "launch", "nebula", "comet", "asteroid", "telescope", "isro", "nasa", "eclipse", "aurora", "cloud", "storm", "ocean")
    import re as _re
    if not any(_re.search(r"\b" + w + r"\b", query.lower()) for w in space):
        return None
    r = http("GET", "https://images-api.nasa.gov/search", params={"q": query, "media_type": "video", "page_size": 20}, timeout=40)
    if r.status_code >= 400:
        return None
    items = [i for i in r.json().get("collection", {}).get("items", [])
             if i.get("data") and ("nasa" + i["data"][0].get("nasa_id", "")) not in used]
    for it in items[:6]:
        nid = it["data"][0]["nasa_id"]
        try:
            files = http("GET", it["href"], timeout=40).json()
        except Exception:  # noqa: BLE001
            continue
        mp4 = [f for f in files if isinstance(f, str) and f.endswith(".mp4")]
        pick = next((f for f in mp4 if "~medium" in f), None) or next((f for f in mp4 if "~small" in f), None) or (mp4[0] if mp4 else None)
        if pick:
            used.add("nasa" + nid)
            return {"kind": "video", "url": pick.replace("http://", "https://"), "credit": "NASA", "skip": 5}
    return None


_AI_OFF = False


def ai_image(prompt, path, seed=1):
    """Free AI image (Pollinations, FLUX): a photo-real cinematic still made exactly for this scene.
    Needs the free POLLINATIONS_TOKEN key (enter.pollinations.ai, new gen.pollinations.ai API); without it the anonymous tier may refuse (402) -> stock footage."""
    global _AI_OFF
    import urllib.parse
    if _AI_OFF:
        return None
    full = (prompt + ", photorealistic cinematic film still, dramatic volumetric lighting, shallow depth of field, ultra detailed, "
            "documentary style, no text, no watermark")[:900]
    tok = env("POLLINATIONS_TOKEN")
    q = urllib.parse.quote(full)
    urls = ([f"https://gen.pollinations.ai/image/{q}?width={W}&height={H}&model=flux&nologo=true&private=true&seed={seed}"] if tok else []) + \
           [f"https://image.pollinations.ai/prompt/{q}?width={W}&height={H}&model=flux&nologo=true&private=true&seed={seed}"]
    for attempt in range(2):
        url = urls[min(attempt, len(urls) - 1)]
        try:
            paid = url.startswith("https://gen.pollinations.ai")
            r = http("GET", url, timeout=150, headers={"Authorization": f"Bearer {tok}"} if paid else None)
            if r.status_code in (401, 402, 403):
                if paid:                                  # token balance used up -> the free endpoint
                    log("pollinations token refused", r.status_code, "-> free endpoint")
                    continue
                _AI_OFF = True; log("ai images off for this run:", r.status_code); return None
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image") and len(r.content) > 20000:
                Path(path).write_bytes(r.content)
                return {"kind": "image", "path": str(path), "credit": ""}
            log("ai image", r.status_code, r.headers.get("content-type"))
        except Exception as e:  # noqa: BLE001
            log("ai image failed:", e)
        time.sleep(5)
    return None


def freesound(query, path, seconds, dmin=None, dmax=60):
    """Real recorded ambience / foley for a scene from Freesound (CC0 only, free API key FREESOUND_API_KEY)."""
    key = env("FREESOUND_API_KEY")
    if not key or not query:
        return None
    try:
        r = http("GET", "https://freesound.org/apiv2/search/text/", params={
            "query": query, "filter": f'license:"Creative Commons 0" duration:[{dmin if dmin is not None else max(1, int(seconds * 0.5))} TO {dmax}]',
            "fields": "id,name,previews,duration,avg_rating", "sort": "rating_desc", "page_size": 8, "token": key}, timeout=30)
        res = r.json().get("results", []) if r.status_code == 200 else []
        for it in res:
            u = (it.get("previews") or {}).get("preview-hq-mp3")
            if not u:
                continue
            a = http("GET", u, timeout=60)
            if a.status_code == 200 and len(a.content) > 5000:
                Path(path).write_bytes(a.content)
                return str(path)
    except Exception as e:  # noqa: BLE001
        log("freesound failed:", e)
    return None


def pexels_photo(query, used):
    key = env("PEXELS_API_KEY")
    if not key:
        return None
    r = http("GET", "https://api.pexels.com/v1/search", headers={"Authorization": key},
             params={"query": query, "orientation": "portrait", "per_page": 15})
    if r.status_code >= 400:
        return None
    ph = [p for p in r.json().get("photos", []) if ("ph" + str(p["id"])) not in used]
    if not ph:
        return None
    p = random.choice(ph[:6])
    used.add("ph" + str(p["id"]))
    return {"kind": "image", "url": p["src"].get("large2x") or p["src"]["original"], "credit": f"Pexels / {p.get('photographer', '')}"}


def generated_bg(path, seconds, seed):
    """3D 'plexus' background when no stock footage is found: a rotating 3D point network with depth, glow and links
    (looks like a science / tech documentary backdrop). Rendered at half size, upscaled by ffmpeg. No key needed."""
    import math
    import subprocess

    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    w, h, fps = 540, 960, 30
    rng = np.random.default_rng(seed)
    palettes = [((6, 12, 30), (20, 60, 120), (90, 200, 255)), ((18, 6, 28), (70, 20, 110), (220, 120, 255)),
                ((4, 20, 22), (10, 80, 80), (90, 255, 210)), ((24, 10, 6), (110, 40, 10), (255, 170, 80)),
                ((8, 8, 20), (40, 40, 90), (150, 170, 255))]
    top, bot, glow = palettes[seed % len(palettes)]
    grad = np.zeros((h, w, 3), np.float32)
    t = np.linspace(0, 1, h)[:, None]
    for c in range(3):
        grad[:, :, c] = top[c] * (1 - t) + bot[c] * t
    yy, xx = np.mgrid[0:h, 0:w]
    vign = 1 - 0.55 * (((xx - w / 2) / (w / 2)) ** 2 + ((yy - h / 2) / (h / 2)) ** 2)
    base = Image.fromarray(np.clip(grad * vign[:, :, None], 0, 255).astype(np.uint8))
    n = 70
    pts = rng.normal(size=(n, 3)); pts /= np.linalg.norm(pts, axis=1)[:, None]
    pts *= rng.uniform(0.55, 1.0, size=(n, 1))                      # points inside a sphere
    frames = int(seconds * fps) + 1
    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
                             "-vf", f"scale={W}:{H}:flags=bicubic", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                             str(path)], stdin=subprocess.PIPE)
    for f in range(frames):
        a = f / fps * 0.35 + seed; b = 0.35 * math.sin(f / fps * 0.25)
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        x = pts[:, 0] * ca + pts[:, 2] * sa; z = -pts[:, 0] * sa + pts[:, 2] * ca
        y = pts[:, 1] * cb - z * sb; z = pts[:, 1] * sb + z * cb
        zoom = 1.0 + 0.15 * f / max(1, frames)
        persp = 2.2 / (2.6 + z)
        sx = w / 2 + x * persp * w * 0.55 * zoom; sy = h / 2 + y * persp * w * 0.55 * zoom
        layer = Image.new("RGB", (w, h), (0, 0, 0)); d = ImageDraw.Draw(layer)
        for i in range(n):
            for j in range(i + 1, n):
                dd = (x[i] - x[j]) ** 2 + (y[i] - y[j]) ** 2 + (z[i] - z[j]) ** 2
                if dd < 0.16:
                    k = (1 - dd / 0.16) * 0.5 * (persp[i] + persp[j]) / 2
                    d.line((sx[i], sy[i], sx[j], sy[j]), fill=tuple(int(c * k) for c in glow), width=1)
        for i in np.argsort(z)[::-1]:
            r = 1.5 + 3.5 * persp[i]
            k = min(1.0, 0.35 + 0.6 * persp[i])
            d.ellipse((sx[i] - r, sy[i] - r, sx[i] + r, sy[i] + r), fill=tuple(int(c * k) for c in glow))
        bloom = layer.filter(ImageFilter.GaussianBlur(6))
        img = np.asarray(base, np.float32) + np.asarray(layer, np.float32) + 0.9 * np.asarray(bloom, np.float32)
        proc.stdin.write(np.clip(img, 0, 255).astype(np.uint8).tobytes())
    proc.stdin.close(); proc.wait()
    return {"kind": "video", "path": str(path), "credit": ""}


def _too_dark(path):
    """Very dark / almost black stock clips look empty behind captions: skip them."""
    import re as _re
    import subprocess as _sp
    try:
        out = _sp.run(["ffmpeg", "-v", "info", "-t", "6", "-i", str(path), "-vf", "fps=1,scale=160:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                       "-f", "null", "-"], capture_output=True, text=True, timeout=60).stderr
        vals = [float(v) for v in _re.findall(r"YAVG=([\d.]+)", out)]
        return bool(vals) and sum(vals) / len(vals) < 38
    except Exception:  # noqa: BLE001
        return False


def wikimedia_video(query, used):
    """Wikimedia Commons: free licensed real footage (no key). Only clips with a free licence; the author is credited."""
    import re as _re
    r = http("GET", "https://commons.wikimedia.org/w/api.php", timeout=40,
             headers={"User-Agent": "NaukariPakkiVideoFactory/1.0 (https://naukaripakki.in)"},
             params={"action": "query", "format": "json", "generator": "search", "gsrsearch": f"{query} filetype:video",
                     "gsrnamespace": 6, "gsrlimit": 15, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata"})
    if r.status_code >= 400:
        return None
    pages = sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
    words = {w for w in query.lower().split() if len(w) > 2}
    for pg in pages:
        ii = (pg.get("imageinfo") or [{}])[0]
        key = "wm" + str(pg.get("pageid"))
        if key in used or ii.get("width", 0) < 640 or not str(ii.get("mime", "")).startswith("video"):
            continue
        title = pg.get("title", "").lower()
        if words and not any(w in title for w in words):
            continue                                               # title must mention the subject
        meta = ii.get("extmetadata", {})
        lic = _re.sub(r"<[^>]+>", "", (meta.get("LicenseShortName") or {}).get("value", ""))
        if not any(x in lic for x in ("CC0", "Public domain", "CC BY", "CC-BY")) or "NC" in lic or "ND" in lic:
            continue
        artist = _re.sub(r"<[^>]+>", "", (meta.get("Artist") or {}).get("value", ""))[:40].strip()
        used.add(key)
        return {"kind": "video", "url": ii["url"], "credit": f"Wikimedia Commons / {artist} ({lic})".strip()}
    return None


def fetch(query, idx, workdir, used, seconds):
    """Returns dict with kind ('video'|'image') and local path."""
    queries = [query, " ".join(query.split()[:2]), query.split()[0] if query.split() else "india"]
    for q in queries:
        for finder in (pexels_video, pixabay_video, nasa_video, wikimedia_video, pexels_photo):
            try:
                item = finder(q, used)
            except Exception as e:  # noqa: BLE001
                log("visual search error:", e)
                item = None
            if item:
                ext = "mp4" if item["kind"] == "video" else "jpg"
                path = workdir / f"src_{idx}.{ext}"
                try:
                    _download(item["url"], path)
                    if _too_dark(path):
                        log(f"scene {idx}: '{q}' clip too dark, trying another")
                        continue
                    item["path"] = str(path)
                    return item
                except Exception as e:  # noqa: BLE001
                    log("visual download failed:", e)
    log(f"scene {idx}: no stock visual for '{query}', using generated background")
    return generated_bg(workdir / f"src_{idx}.mp4", seconds, sum(map(ord, str(idx))))


SFX_QUERIES = {"whoosh": "cinematic whoosh transition", "impact": "cinematic impact boom hit", "riser": "cinematic riser build up",
               "pop": "ui pop click soft", "beep": "digital beep interface", "chime": "notification chime bell"}
MUSIC_QUERIES = ["cinematic documentary background music", "epic cinematic ambient music loop", "inspiring cinematic underscore"]


def sound_kit(work, total):
    """Real cinematic sound effects + background music from Freesound (CC0). Missing pieces fall back to generated sound."""
    kit = {}
    if not env("FREESOUND_API_KEY"):
        return kit, None
    for k, q in SFX_QUERIES.items():
        p = freesound(q, Path(work) / f"kit_{k}.mp3", 1, dmin=0, dmax=(5 if k == "riser" else 3))
        if p:
            kit[k] = p
    music = None
    for q in MUSIC_QUERIES:
        music = freesound(q, Path(work) / "music_fs.mp3", total, dmin=30, dmax=300)
        if music:
            break
    log("sound kit:", sorted(kit), "music:", bool(music))
    return kit, music
