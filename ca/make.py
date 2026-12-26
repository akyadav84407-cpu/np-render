"""Naukari Pakki Current Affairs: builds the daily / weekly / monthly sheet and publishes it on naukaripakki.in.

  python ca/make.py daily   [--date 2026-12-09]   # news of the last ~30 h, read from the articles themselves
  python ca/make.py weekly  [--date <sunday>]     # best 20-25 points of the week's dailies + 2-4 new
  python ca/make.py monthly [--date <any day of the month>]
  python ca/make.py publish --file ca/data/daily/2026-12-08.json   # render + upload an existing JSON

Facts of the news always come from the fetched articles (never from the model's memory);
Static GK lines are well-established background that explains how the news connects to it.
"""
import argparse
import datetime as dt
import html
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from factory import llm, notify  # noqa: E402
from factory.common import http, log  # noqa: E402

DATA = ROOT / "ca" / "data"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130 Safari/537.36"}
FEEDS = [
    ("PIB", "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"),
    ("The Hindu", "https://www.thehindu.com/news/national/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/news/international/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/sci-tech/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/business/Economy/feeder/default.rss"),
    ("The Hindu", "https://www.thehindu.com/sport/feeder/default.rss"),
    ("Mint", "https://www.livemint.com/rss/economy"),
    ("Mint", "https://www.livemint.com/rss/news"),
    ("BBC Hindi", "https://feeds.bbci.co.uk/hindi/rss.xml"),
    ("Amar Ujala", "https://www.amarujala.com/rss/breaking-news.xml"),
    ("NDTV", "https://feeds.feedburner.com/ndtvnews-india-news"),
]

STYLE = """LANGUAGE (very important): Hinglish exactly like this example —
"यह **Article 368(2) के proviso** में आता है, इसलिए Parliament के बाद कम से कम **आधे States (14)** का ratification ज़रूरी है।"
"Madhya Pradesh के Gwalior में Asia का पहला **Telecom Manufacturing Zone (TMZ)** बन रहा है; DoT और State Government की joint initiative।"
Rules: Hindi grammar and connecting words in Devanagari, but ALL names, organisations, ministries, schemes, laws, places, technical and
economic terms, designations stay in ENGLISH (Roman script): write 'Ministry of Jal Shakti', 'Telecom Manufacturing Zone', 'repo rate',
'Union Health Minister J.P. Nadda', never their pure-Hindi translations (जल शक्ति मंत्रालय, दूरसंचार विनिर्माण क्षेत्र). Roughly 35-45% of
the words should be English. Never write the same thing twice in two languages. Mark the key fact of each point with **double stars**.
No 'exam angle', no exam names, no filler, no repetition."""

LISTRULE = """LIST RULES (Overview lists): only entries that can really be asked in an exam (no filler, no repeats, skip weak items); one line each;
same Hinglish style as above (Hindi connecting words in Devanagari, names/places/terms in English); put the key word of every entry
(winner, rank, name, scheme, date) in **double stars** so it stands out; sports: event – place – **winner/medal**; important days: **date** – day – theme."""

LIST_KEYS = ["Sports Results", "Indices & Rankings", "Appointments & Resignations", "Awards & Honours", "Summits, Conferences & Events",
             "Books & Authors", "Schemes, Missions & Launches", "Agreements & MoUs", "Defence Exercises", "Important Days", "Obituaries"]
SCHEMA = """Return ONLY JSON:
{"topics":[{"title":"short English+Hindi heading (max 70 chars)","icon":"1 fitting emoji","image":"exact English name of the main place / monument / object / mission / spacecraft / animal / plant / event in this news, as titled on Wikipedia (e.g. Chilika Lake, INS Vikrant, Chandrayaan-3); NEVER a person; empty string if nothing visual fits","points":["..."],"static_gk":["**Name:** explanation that says how it connects to this news"]}],
 "one_liners":["one complete fact per line"],
 "list_items":{"Sports Results":["event – place – winner/medals, one line each"],"Indices & Rankings":["index – by whom – India's rank / top"],
   "Appointments & Resignations":["who – post"],"Awards & Honours":["award – to whom – for what"],"Summits, Conferences & Events":["name – place – dates"],
   "Books & Authors":["book – author"],"Schemes, Missions & Launches":["name – ministry – aim"],"Agreements & MoUs":["parties – about"],
   "Defence Exercises":["name – countries – place"],"Important Days":["date – day – theme"],"Obituaries":["who – known for"]},
 "seo_keywords":["5-8 search phrases people type, e.g. 'RBI repo rate December 2026'"]}
(list_items: put every such fact found, short; leave a category as [] if nothing)"""


def _norm(d):
    """The model sometimes wraps the object in a list or returns only the topic list."""
    if isinstance(d, list):
        if len(d) == 1 and isinstance(d[0], dict) and "topics" in d[0]:
            return d[0]
        if d and all(isinstance(x, dict) and "points" in x for x in d):
            return {"topics": d, "one_liners": []}
        merged = {}
        for x in d:
            if isinstance(x, dict):
                for k, v in x.items():
                    merged.setdefault(k, v)
        return merged
    return d if isinstance(d, dict) else {}


def today():
    return dt.datetime.now(IST).date()


def _page_text(link):
    page = http("GET", link, timeout=40, headers=UA, retries=1).text
    paras = re.findall(r"(?is)<p[^>]*>(.*?)</p>", page)
    text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", p)) for p in paras)
    return re.sub(r"\s+", " ", text).strip()


def collect(hours=30):
    items, seen = [], set()
    now = dt.datetime.now(dt.timezone.utc)
    for src, url in FEEDS:
        try:
            root = ET.fromstring(http("GET", url, timeout=30, retries=1, headers=UA).content)
        except Exception as e:  # noqa: BLE001
            log("feed", src, url[-40:], e)
            continue
        for it in list(root.iter("item"))[:40]:
            t, l = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
            pd = it.findtext("pubDate") or ""
            try:
                age = (now - dt.datetime.strptime(pd.strip()[:25], "%a, %d %b %Y %H:%M:%S").replace(tzinfo=dt.timezone.utc)).total_seconds() / 3600
            except Exception:  # noqa: BLE001
                age = 0
            if t and l.startswith("http") and t not in seen and age <= hours + 6:
                seen.add(t)
                items.append({"src": src, "title": t, "link": l})
    log("headlines:", len(items))
    return items


def daily(date):
    items = collect()
    if len(items) < 15:
        raise RuntimeError(f"only {len(items)} headlines reachable")
    listing = "\n".join(f"{i}. [{x['src']}] {x['title']}" for i, x in enumerate(items[:260]))
    pick = llm.ask_json(
        f"You edit a premium daily current-affairs sheet for Indian government-job aspirants for {date:%d %B %Y}. From these headlines "
        "choose the news that matters for competitive exams: government decisions, schemes, laws/bills, constitution, economy/RBI, "
        "international relations and summits, defence, science/space/health, environment, reports/indices, appointments, awards, "
        "sports wins, important days. Skip crime, party politics, gossip, opinion pieces, local incidents, duplicates. "
        'Return ONLY JSON {"major":[8 indices of the most important stories],"minor":[up to 16 indices for one-liners]}.\n' + listing)
    major = [int(i) for i in pick.get("major", []) if str(i).isdigit() and int(i) < len(items)][:9]
    minor = [int(i) for i in pick.get("minor", []) if str(i).isdigit() and int(i) < len(items) and int(i) not in major][:16]
    docs = []
    for i in major + minor:
        x = items[i]
        try:
            txt = _page_text(x["link"])
        except Exception as e:  # noqa: BLE001
            log("article", e)
            txt = ""
        if len(txt) < 300:
            continue
        docs.append(f"### [{'MAJOR' if i in major else 'MINOR'}] {x['title']} ({x['src']})\n{txt[: (3200 if i in major else 1200)]}")
    log("articles read:", len(docs))
    if len(docs) < 6:
        raise RuntimeError("too few articles readable")
    d = llm.ask_json(
        f"Write the Naukari Pakki DAILY CURRENT AFFAIRS sheet for {date:%d %B %Y} using ONLY the facts in these articles for the news "
        "(never add a number, name or date that is not in them). QUALITY FIRST:\n"
        "- 6 detailed topics from the most important MAJOR stories (up to 8 if they are truly important). Each topic: 4-7 dense points "
        "(what, who, when, where, key numbers, why it matters) and 2-3 Static GK lines.\n"
        "- STATIC GK: only well-established background facts (constitution articles, year an organisation was founded, HQ, earlier "
        "milestones, how a technology works). Each line must EXPLAIN how that static fact connects to today's news, not just list a date.\n"
        "- One-liners: the less important but useful items (every MINOR story that has a clear fact), 10-14 lines when the articles allow; never pad with weak items.\n"
        f"{STYLE}\n{SCHEMA}\n\nARTICLES:\n" + "\n\n".join(docs))
    return d


def _load(kind, start, end):
    out = []
    for p in sorted((DATA / kind).glob("*.json")):
        try:
            day = dt.date.fromisoformat(p.stem)
        except ValueError:
            continue
        if start <= day <= end:
            out.append((day, json.loads(p.read_text(encoding="utf-8"))))
    return out


def _digest(rows):
    parts = []
    for day, d in rows:
        lines = [f"== {day:%d %b}"]
        for t in d.get("topics", []):
            lines.append(f"# {t['title']}\n" + "\n".join("- " + p for p in t["points"]) + "\nStatic GK:\n" + "\n".join("- " + g for g in t.get("static_gk", [])))
        lines.append("One-liners:\n" + "\n".join("- " + o for o in d.get("one_liners", [])))
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def _lists_from(rows):
    """Collects list_items of the given daily sheets (in date order, de-duplicated) for the Overview pages."""
    out = {k: [] for k in LIST_KEYS}
    for _, d in rows:
        for k, v in (d.get("list_items") or {}).items():
            k2 = next((x for x in LIST_KEYS if x.lower().split()[0] in k.lower()), None)
            for it in v or []:
                if k2 and it and it not in out[k2]:
                    out[k2].append(it)
    return out


def weekly(date):
    start = date - dt.timedelta(days=6)
    rows = _load("daily", start, date)
    if len(rows) < 3:
        raise RuntimeError(f"only {len(rows)} daily sheets this week")
    lists = _lists_from(rows)
    d = llm.ask_json(
        f"Make the Naukari Pakki WEEKLY CURRENT AFFAIRS sheet for {start:%d %b}–{date:%d %b %Y} from these daily sheets. Select the most "
        "important items of the week — this is a REVISION sheet: 25-30 detailed topics (more if the week really had more important "
        "news). Shorten each daily topic to its essentials: exactly 3 dense current-affairs points (who/what/where/when + the key "
        "number) AND exactly 2 Static GK lines that give the background, i.e. 5 lines per topic, never more; plus "
        "every remaining useful fact as one-liners (12-20). Merge follow-ups of the same story into "
        "one topic with the latest status. Use only facts present below. Also return 'lists' = the week's OVERVIEW lists: clean, "
        "de-duplicated one-line entries for each category below that has items (sports events with place, winners and medal tally; "
        "indices/rankings with India's rank; appointments; awards; summits; books; schemes; MoUs; defence exercises; important days).\n"
        f"{STYLE}\n{LISTRULE}\n{SCHEMA}\nAlso include \"lists\":[{{\"title\":\"category\",\"items\":[\"...\"]}}].\n\n"
        "LIST ITEMS COLLECTED FROM THE DAILIES:\n" + json.dumps(lists, ensure_ascii=False) + "\n\nDAILY SHEETS:\n" + _digest(rows))
    d = _norm(d)
    if not d.get("lists"):
        d["lists"] = [{"title": k, "items": v} for k, v in lists.items() if v]
    return d


def monthly(date):
    """140-160 items: the month is done week by week (each chunk ~35-40 items) from the daily sheets, then joined."""
    start = date.replace(day=1)
    end = (start + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)
    rows = _load("daily", start, end)
    if len(rows) < 8:
        raise RuntimeError(f"only {len(rows)} daily sheets this month")
    chunks, cur = [], []
    for r in rows:
        cur.append(r)
        if len(cur) == 7:
            chunks.append(cur); cur = []
    if cur:
        if chunks and len(cur) < 3:
            chunks[-1] += cur
        else:
            chunks.append(cur)
    tper = -(-105 // len(chunks))                     # at least ~100 detailed topics in the month
    oper = max(10, round(45 / len(chunks)))
    topics, ones, seen = [], [], set()
    for ch in chunks:
        a0, a1 = ch[0][0], ch[-1][0]
        part = _norm(llm.ask_json(
            f"Part of the Naukari Pakki MONTHLY CURRENT AFFAIRS for {start:%B %Y}: the period {a0:%d %b}–{a1:%d %b}. From these daily "
            f"sheets select the important items of this period: {tper} detailed topics (each exactly 3-4 current-affairs points + exactly 2 "
            f"Static GK lines, 6-7 lines at most; latest status of each story) and about {oper} one-liners for the remaining facts. Use only facts present below. Do not repeat "
            f"these already covered topics: {'; '.join(t['title'] for t in topics)[:3000]}.\n{STYLE}\n{SCHEMA}\n\nDAILY SHEETS:\n" + _digest(ch)))
        for t in part.get("topics", []):
            if t.get("title") and t["title"] not in seen:
                seen.add(t["title"]); topics.append(t)
        ones += [o for o in part.get("one_liners", []) if o not in ones]
    lists = _lists_from(rows)
    try:
        lp = _norm(llm.ask_json(
            f"Clean these {start:%B %Y} OVERVIEW lists for a monthly current-affairs PDF: merge duplicates, keep one clear line per entry "
            "(sports: event – place – winners / India's medal tally; rankings: index – publisher – India's rank; appointments: person – post; "
            "etc.), drop trivial items, keep the same categories. Use only these facts. Same Hinglish style. " +
            LISTRULE + "\n" + STYLE + '\nReturn ONLY JSON {"lists":[{"title":"category","items":["..."]}]}\n' + json.dumps(lists, ensure_ascii=False)))
        out_lists = lp.get("lists") or []
    except Exception as e:  # noqa: BLE001
        log("monthly lists clean-up failed:", e)
        out_lists = []
    if not out_lists:
        out_lists = [{"title": k, "items": v} for k, v in lists.items() if v]
    return {"topics": topics, "one_liners": ones, "lists": out_lists,
            "seo_keywords": [f"monthly current affairs {start:%B %Y}", f"{start:%B %Y} current affairs PDF in Hindi"]}


def label_for(kind, date):
    if kind == "daily":
        return f"{date.day:02d} {date:%B %Y}"
    if kind == "weekly":
        s = date - dt.timedelta(days=6)
        return f"{s.day:02d} {s:%b} – {date.day:02d} {date:%b %Y}"
    return f"{date:%B %Y}"


def seo(kind, date, d):
    K = kind.capitalize()
    if kind == "daily":
        title = f"Daily Current Affairs {date.day} {date:%B %Y} PDF – Hindi & English"
        slug = f"daily-current-affairs-{date.day}-{date:%B-%Y}".lower()
        when = f"{date.day} {date:%B %Y}"
    elif kind == "weekly":
        s = date - dt.timedelta(days=6)
        title = f"Weekly Current Affairs {s.day}–{date.day} {date:%B %Y} PDF – Hindi & English"
        slug = f"weekly-current-affairs-{s.day}-{s:%B}-to-{date.day}-{date:%B-%Y}".lower()
        when = f"{s.day}–{date.day} {date:%B %Y}"
    else:
        title = f"Monthly Current Affairs {date:%B %Y} PDF – Hindi & English"
        slug = f"monthly-current-affairs-{date:%B-%Y}".lower()
        when = f"{date:%B %Y}"
    heads = "; ".join(re.sub(r"\*\*", "", t["title"]) for t in d["topics"][:4])
    excerpt = (f"{K} Current Affairs {when}: {heads}. Static GK के साथ detailed points, one-liners और free PDF download "
               f"– UPSC, UPPSC, SSC, Railway, Bank, TET सभी परीक्षाओं के लिए।")[:300]
    return title, slug, excerpt


EN_RULE = ("Translate every string in this JSON into clear, simple, exam-oriented ENGLISH for Indian government-job aspirants - no Hindi "
           "or Devanagari words at all. Keep every name, number and date exactly; keep the **double stars** around the same key facts; "
           "keep emojis; keep every array with exactly the same number of items in the same order. Return ONLY the same JSON shape.")
DEVA = re.compile("[\u0900-\u097F]")


def _tr_list(rows):
    """Translates a list of strings in chunks; returns a list of the same length."""
    out = []
    for i in range(0, len(rows), 40):
        part = rows[i:i + 40]
        if not any(DEVA.search(x) for x in part):
            out += part
            continue
        r = llm.ask_json(EN_RULE + '\nShape: {"items":[...]}\n' + json.dumps({"items": part}, ensure_ascii=False))
        r = r.get("items") if isinstance(r, dict) else r
        if not isinstance(r, list) or len(r) != len(part):
            raise RuntimeError("english list mismatch")
        out += [str(x) for x in r]
    return out


def to_english(d):
    """Full-English copy of a sheet (same structure, pictures and lists), for readers who want English only."""
    e = json.loads(json.dumps(d, ensure_ascii=False))
    tops = e.get("topics", [])
    for i in range(0, len(tops), 4):
        part = [{"title": t.get("title", ""), "points": t.get("points", []), "static_gk": t.get("static_gk", [])} for t in tops[i:i + 4]]
        r = llm.ask_json(EN_RULE + '\nShape: {"topics":[{"title":"","points":[],"static_gk":[]}]}\n' + json.dumps({"topics": part}, ensure_ascii=False))
        r = r.get("topics") if isinstance(r, dict) else r
        if not isinstance(r, list) or len(r) != len(part):
            raise RuntimeError("english topics mismatch")
        for j, x in enumerate(r):
            t = tops[i + j]
            if isinstance(x.get("title"), str) and x["title"].strip():
                t["title"] = x["title"].strip()
            for k in ("points", "static_gk"):
                v = x.get(k)
                if isinstance(v, list) and len(v) == len(t.get(k) or []):
                    t[k] = [str(y) for y in v]
                elif t.get(k):
                    raise RuntimeError(f"english {k} mismatch")
    if e.get("one_liners"):
        e["one_liners"] = _tr_list(e["one_liners"])
    for lst in e.get("lists", []):
        if lst.get("items"):
            lst["items"] = _tr_list(lst["items"])
    text = json.dumps([e.get("topics"), e.get("one_liners"), e.get("lists")], ensure_ascii=False)
    if len(DEVA.findall(text)) > len(text) * 0.03:
        raise RuntimeError("english copy still has Hindi")
    e["lang"] = "en"
    return e


def to_html(kind, date, d):
    b = lambda t: re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html.escape(t))  # noqa: E731
    if d.get("lang") == "en":
        o = [f"<p>{html.escape(kind.capitalize())} Current Affairs – {html.escape(label_for(kind, date))} in English: all important topics, "
             "their Static GK links and one-liners. Open the full sheet with <strong>Read in English</strong> or the <strong>English PDF</strong>.</p>"]
    else:
        o = [f"<p>{html.escape(kind.capitalize())} Current Affairs – {html.escape(label_for(kind, date))}. नीचे सभी important topics, "
             "उनसे जुड़ा Static GK और one-liners दिए हैं; पूरा sheet <strong>Read</strong> या <strong>PDF Download</strong> से खोलें।</p>"]
    for i, t in enumerate(d["topics"], 1):
        o.append(f"<h2>{i}. {b(t['title'])}</h2><ul>" + "".join(f"<li>{b(p)}</li>" for p in t["points"]) + "</ul>")
        if t.get("static_gk"):
            o.append("<h3>Static GK</h3><ul>" + "".join(f"<li>{b(g)}</li>" for g in t["static_gk"]) + "</ul>")
    if d.get("one_liners"):
        o.append("<h2>One Liners</h2><ul>" + "".join(f"<li>{b(x)}</li>" for x in d["one_liners"]) + "</ul>")
    for lst in d.get("lists", []):
        if lst.get("items"):
            o.append(f"<h2>{html.escape(lst.get('title', ''))}</h2><ol>" + "".join(f"<li>{b(x)}</li>" for x in lst["items"]) + "</ol>")
    if d.get("seo_keywords"):
        o.append("<p><em>Related: " + html.escape(", ".join(d["seo_keywords"][:8])) + "</em></p>")
    return "\n".join(o)


def publish(kind, date, d):
    d["date_label"] = label_for(kind, date)
    d["kind_label"] = {"daily": "CURRENT AFFAIRS", "weekly": "WEEKLY CURRENT AFFAIRS", "monthly": "MONTHLY CURRENT AFFAIRS"}[kind]
    path = DATA / kind / f"{date.isoformat()}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    out = ROOT / "out" / kind
    subprocess.run([sys.executable, str(ROOT / "ca" / "render.py"), str(path), str(out)], check=True)
    title, slug, excerpt = seo(kind, date, d)
    meta = {"type": kind, "date": date.isoformat(), "title": title, "slug": slug, "excerpt": excerpt, "html": to_html(kind, date, d)}
    # full-English copy (optional: if it fails, the Hinglish sheet is still published)
    en_ok = False
    try:
        epath = DATA / kind / "en" / f"{date.isoformat()}.json"
        if epath.exists():
            e = json.loads(epath.read_text(encoding="utf-8"))
        else:
            e = to_english(d)
            epath.parent.mkdir(parents=True, exist_ok=True)
            epath.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "ca" / "render.py"), str(epath), str(out / "en")], check=True)
        meta["html_en"] = to_html(kind, date, e)
        en_ok = True
    except Exception as ex:  # noqa: BLE001
        log("english copy failed:", str(ex)[:300])
    files = {"pdf": (f"{slug}.pdf", open(out / f"{date.isoformat()}.pdf", "rb"), "application/pdf"),
             "png": (f"{slug}.png", open(out / f"{date.isoformat()}.png", "rb"), "image/png")}
    if en_ok:
        files["pdf_en"] = (f"{slug}-english.pdf", open(out / "en" / f"{date.isoformat()}.pdf", "rb"), "application/pdf")
        files["png_en"] = (f"{slug}-english.png", open(out / "en" / f"{date.isoformat()}.png", "rb"), "image/png")
    try:
        r = http("POST", "https://naukaripakki.in/quizbot/ca_upload.php", headers={"X-VF-Sig": notify._sig()},
                 data={"meta": json.dumps(meta, ensure_ascii=False)}, files=files, timeout=240, retries=1)
    finally:
        for f in files.values():
            f[1].close()
    res = r.json()
    log("published:", res)
    if not res.get("ok"):
        raise RuntimeError(f"upload failed: {res}")
    try:
        notify.text(f"📰 <b>{kind.capitalize()} Current Affairs</b> {html.escape(d['date_label'])} website par upload ho gaya:\n{res.get('url')}", owner_only=True)
    except Exception:  # noqa: BLE001
        pass
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("kind", choices=["auto", "daily", "weekly", "monthly", "publish"])
    ap.add_argument("--date", default="")
    ap.add_argument("--file", default="")
    a = ap.parse_args()
    if a.kind == "publish":
        p = Path(a.file)
        kind = p.parent.name if p.parent.name in ("daily", "weekly", "monthly") else "daily"
        return publish(kind, dt.date.fromisoformat(p.stem), json.loads(p.read_text(encoding="utf-8")))
    if a.kind == "auto":                 # scheduled: whatever is due and not made yet
        t = today()
        now = dt.datetime.now(IST)
        jobs = [("daily", t)]
        if t.weekday() == 6:
            jobs.append(("weekly", t))
        if (t + dt.timedelta(days=1)).day == 1 and now.hour >= 20:          # last day of the month, evening: monthly PDF
            jobs.append(("monthly", t))
        if t.day == 1 and not (DATA / "monthly" / f"{(t - dt.timedelta(days=1)).isoformat()}.json").exists():
            jobs.append(("monthly", t - dt.timedelta(days=1)))             # missed yesterday evening: make it now
        failed = False
        for kind, d0 in jobs:
            if (DATA / kind / f"{d0.isoformat()}.json").exists():
                log(kind, d0, "already made"); continue
            try:
                d = _norm({"daily": daily, "weekly": weekly, "monthly": monthly}[kind](d0))
                if not d.get("topics"):
                    raise RuntimeError("empty sheet")
                publish(kind, d0, d)
            except Exception as e:  # noqa: BLE001
                import traceback
                failed = True
                log(traceback.format_exc()[-2000:])
                notify.text(f"❌ {kind} current affairs nahi ban paya (agla try apne aap hoga): <code>{html.escape(str(e)[:300])}</code>", owner_only=True)
        if failed:
            sys.exit(1)
        return
    date = dt.date.fromisoformat(a.date) if a.date else today()
    if a.kind == "monthly" and not a.date:
        date = today().replace(day=1) - dt.timedelta(days=1)          # run on the 1st: the month that just ended
    try:
        d = _norm({"daily": daily, "weekly": weekly, "monthly": monthly}[a.kind](date))
        log("sheet:", len(d.get("topics", [])), "topics,", len(d.get("one_liners", [])), "one-liners")
        if not d.get("topics"):
            raise RuntimeError("empty sheet")
        publish(a.kind, date, d)
    except Exception as e:  # noqa: BLE001
        import traceback
        log(traceback.format_exc()[-2000:])
        notify.text(f"❌ {a.kind} current affairs nahi ban paya: <code>{html.escape(str(e)[:300])}</code>", owner_only=True)
        raise


if __name__ == "__main__":
    main()
