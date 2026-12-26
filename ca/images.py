"""Free, licensed pictures for Current Affairs topics (Wikimedia Commons only: CC0 / CC BY / CC BY-SA / public domain).

Each topic may carry "image": an exact name of a place / object / mission / monument / animal / event (never a person).
We search Commons for it, keep the first freely licensed photo or map, shrink it to a small JPEG (~300 px wide) and store
it in ca/data/img/ so the same picture is reused by weekly / monthly sheets. The credit line is kept with the topic.
"""
import base64
import hashlib
import html
import io
import re
from pathlib import Path

import requests
from PIL import Image

IMG = Path(__file__).parent / "data" / "img"
API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "NaukariPakkiCA/1.0 (https://naukaripakki.in; educational current affairs sheets)"}
FREE = re.compile(r"^(cc0|cc[ -]by(-sa)?([ -][\d.]+)?|public domain|pd|pd-.*)$", re.I)
PERSON = re.compile(r"portrait|headshot|people of|politicians|\bpersons?\b|selfie|in \d{4} \(cropped\)|cropped", re.I)
MAX = {"daily": 6, "weekly": 12, "monthly": 20}


def _clean(t):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", t or ""))).strip()


def _find(query):
    r = requests.get(API, headers=UA, timeout=20, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
        "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo|categories", "cllimit": 30,
        "iiprop": "url|mime|size|extmetadata", "iiurlwidth": 420})
    pages = sorted((r.json().get("query", {}).get("pages", {}) or {}).values(), key=lambda p: p.get("index", 99))
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = _clean(meta.get("LicenseShortName", {}).get("value", ""))
        cats = " ".join(c.get("title", "") for c in p.get("categories", []))
        title = p.get("title", "")
        if ii.get("mime") not in ("image/jpeg", "image/png") or not FREE.match(lic):
            continue
        if PERSON.search(title + " " + cats):
            continue
        if words and not any(w in (title + " " + cats).lower() for w in words):      # must really be about the subject
            continue
        if ii.get("width", 0) < 300:
            continue
        artist = _clean(meta.get("Artist", {}).get("value", ""))[:40] or "Wikimedia Commons"
        return ii.get("thumburl") or ii.get("url"), f"{artist} · {lic} · Wikimedia Commons"
    return None, None


def attach(data, kind="daily"):
    """Adds t["img"] = {"b64": ..., "credit": ...} to up to MAX[kind] topics that name an image. Never raises."""
    IMG.mkdir(parents=True, exist_ok=True)
    n = 0
    for t in data.get("topics", []):
        if n >= MAX.get(kind, 6):
            break
        q = (t.get("image") or "").strip()
        if not q or len(q) < 3:
            continue
        key = hashlib.sha1(q.lower().encode()).hexdigest()[:16]
        f, c = IMG / f"{key}.jpg", IMG / f"{key}.txt"
        try:
            if not f.exists():
                url, credit = _find(q)
                if not url:
                    c.write_text("", encoding="utf-8"); f.write_bytes(b"")          # remember "nothing found"
                    continue
                im = Image.open(io.BytesIO(requests.get(url, headers=UA, timeout=30).content)).convert("RGB")
                im.thumbnail((300, 300))
                buf = io.BytesIO(); im.save(buf, "JPEG", quality=72, optimize=True); f.write_bytes(buf.getvalue())
                c.write_text(credit, encoding="utf-8")
            if f.stat().st_size == 0:
                continue
            t["img"] = {"b64": base64.b64encode(f.read_bytes()).decode(), "credit": c.read_text(encoding="utf-8")}
            n += 1
        except Exception as e:                                                  # a picture is optional, never block the sheet
            print("image skip:", q, e)
    print("images:", n)
    return data
