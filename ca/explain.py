"""Daily Current Affairs class video (16:9, 1080p) + daily CA quiz on the website.

1. AI writes a teacher-style script for the day's sheet (ca/data/daily/DATE.json): intro, every topic (with static GK),
   the one-liners, a 13-question quiz, a website tour and a Telegram tour; plus one picture idea per topic.
2. The quiz is saved on the website (quizbot/ca_quiz.php -> "CA Quiz" tab, ?quiz=1 on the issue).
3. Voices: teacher = Gemini RJ voice (free) or Edge Madhur; quiz master = Edge Swara.
4. A real (headed) Chromium on a virtual screen is filmed in 1080p: search -> naukaripakki.in -> Current Affairs -> issue
   -> PDF Download -> the PDF (the same HTML the PDF is printed from): zoom into each topic, red pen + keyword chips with
   a pop sound, a related picture at the side -> one-liners -> website quiz (10 s big countdown) -> website tour ->
   Telegram channel -> end card.
5. Audio is placed at the recorded times. HQ copy -> YouTube (unlisted) ; small copy + link -> approval bot.
   "Approve" in the bot -> --publish-approved makes it public.

usage: python ca/explain.py [--date D] [--quiz-only] | --publish-approved | --upload-file F --date D [--privacy public]
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from factory import llm, notify, tts  # noqa: E402
from factory.common import env, ffprobe_duration, http, log, run  # noqa: E402

SITE = "https://naukaripakki.in"
TG = "https://t.me/s/Naukaripakki"
W, H, QSEC = 1280, 720, 10
VDIR = ROOT / "ca" / "data" / "video"
MON = ["", "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
EMON = [m.capitalize() for m in MON]
HMON = ["", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]


def clean(s):
    return re.sub(r"\*\*(.+?)\*\*", r"\1", str(s)).replace("**", "").strip()


# ---------------------------------------------------------------- script + quiz
def make_script(d, date):
    label = f"{date.day} {HMON[date.month]} {date.year}"
    topics = [{"title": clean(t["title"]), "points": [clean(p) for p in t.get("points", [])],
               "static_gk": [clean(g) for g in t.get("static_gk", [])]} for t in d["topics"]]
    ols = [clean(x) for x in d.get("one_liners", [])]
    n, nol = len(topics), (len(ols) + 2) // 3
    data = json.dumps({"topics": topics, "one_liners": ols}, ensure_ascii=False)
    prompt = f"""You are a popular Hindi current-affairs teacher on the YouTube channel "Naukari Pakki". Today: {label}.
Below is today's current-affairs PDF as JSON. Write the spoken script of a class video: explain the PDF topic by topic like a real teacher, then the one-liners, then a quick quiz, then a short website and Telegram tour.
Rules:
- Natural spoken Hindi in Devanagari, warm teacher tone; English terms/names as commonly spoken. No markdown, emojis, brackets or stage directions. Never mention RJ, radio, voice, AI or script.
- VERY IMPORTANT for sync with the screen: inside "say", write names, places, dates, numbers, Acts, organisations and every key phrase EXACTLY as they are written in the PDF (same spelling, same script - if the PDF writes it in English letters, write it in English letters).
- "topics": exactly {n} items, same order. Each "say" 200-250 words: teach it properly - what happened, who, where, when, why it matters; then explain the Static GK of that topic in detail (background, founding year, HQ, head, related facts); end with what can be asked in the exam and a short transition. Never read the lines word by word.
  In topic 3 and topic 6 add one natural sentence: on YouTube almost nothing comes fully free, but here PDF, quiz, mock test - everything is free, and you can study yourself on naukaripakki.in too.
- "keys": 4-6 short phrases (2-5 words) per topic, copied EXACTLY character for character from that topic's points or static_gk, in the order you speak them; prefer names, places, dates, numbers. Speak every key word-for-word in "say".
- "img": one English picture idea per topic for an illustration shown beside the text: a symbolic scene (place, building, object, sport, flags allowed). NO real person, no faces, no text, no logos.
- "video": 2-4 English words for a generic stock video that fits the topic (e.g. "chess board", "parliament building", "navy ship sea"), or "".
- "map": if the topic is about a specific foreign country or a specific place, {{"place":"the place/country name EXACTLY as you speak it in say","label":"short Hindi label e.g. Prague, Czech Republic","lat":0.0,"lon":0.0}} (lat/lon of that city or of the country's capital); else null.
- "oneliners": exactly {nol} items covering ALL one_liners in order, about 3 one-liners per item. Each "say" 70-100 words: quickly explain each one-liner in 1-2 sentences (not word by word); "keys": 3-4 exact phrases copied from those one-liners.
- "quiz_intro" (30-45 words): now quiz time; 10 seconds per question; write answers in the comments.
- "quiz": 13 exam-style questions from today's topics and one_liners (at least 3 from one_liners, at least 3 short one-liner style). Exactly 4 short options, "a" = index of the correct option (0-3, vary it), "why" = 2 short sentences (25-40 words) explaining the answer and revising the related fact.
- "site_tour" (55-75 words): "if you search naukaripakki.in on web search you get this website: here are free mock tests, here daily current affairs and PDF, here the daily quiz - all these facilities free."
- "tg_tour" (50-70 words): "click the Telegram link and our channel opens: here daily current affairs and job related news come in detail - see, today's news is here; you don't need to search here and there. For more updates join Telegram, we will try to solve every problem of yours."
- "outro" (30-45 words): one-line recap, like, subscribe, see you tomorrow with new current affairs.
Return JSON only: {{"topics":[{{"say":"","keys":[""],"img":"","video":"","map":null}}],"oneliners":[{{"say":"","keys":[""]}}],"quiz_intro":"","quiz":[{{"q":"","o":["","","",""],"a":0,"why":""}}],"site_tour":"","tg_tour":"","outro":""}}
DATA: {data}"""
    sc = llm.ask_json(prompt)
    tps = [t for t in sc.get("topics", []) if isinstance(t, dict) and t.get("say")][:n]
    while len(tps) < n:
        t = topics[len(tps)]
        tps.append({"say": f"अब अगला topic: {t['title']}. " + " ".join(t["points"][:3]), "keys": [], "img": t["title"]})
    for i, t in enumerate(tps):
        t["title"] = topics[i]["title"]
    sc["topics"] = tps
    sc["oneliners"] = [o for o in sc.get("oneliners", []) if isinstance(o, dict) and o.get("say")][:6]
    good = []
    for q in sc.get("quiz", []):
        try:
            o = [clean(x) for x in q["o"]][:4]
            a = int(q["a"])
            if clean(q["q"]) and len(o) == 4 and 0 <= a < 4:
                good.append({"q": clean(q["q"]), "o": o, "a": a, "why": clean(q.get("why", ""))})
        except Exception:  # noqa: BLE001
            continue
    sc["quiz"] = good[:15]
    for k, dflt in (("site_tour", "अगर आप web search में naukaripakki.in खोजेंगे तो ये website खुलेगी. यहाँ free mock test, रोज़ का current affairs, PDF और quiz - सब कुछ free है."),
                    ("tg_tour", "Telegram link पर click करते ही हमारा channel खुलता है. यहाँ रोज़ current affairs और नौकरी से जुड़ी हर खबर detail में आती है. और updates के लिए Telegram से जुड़ें, आपकी हर problem solve करने की कोशिश की जाएगी."),
                    ("outro", "तो आज की class यहीं तक. video अच्छी लगी हो तो like और subscribe करें. कल फिर मिलते हैं नए current affairs के साथ.")):
        sc[k] = sc.get(k) or dflt
    sc["quiz_intro"] = sc.get("quiz_intro") or "अब बारी है quiz की. हर प्रश्न के लिए दस सेकंड. अपना उत्तर comment में ज़रूर लिखें."
    sc["label"] = label
    sc["nav"] = [f"नमस्कार साथियों! आज {label} का current affairs. सीधे चलते हैं अपनी website naukaripakki dot in पर.",
                 "ये रहा आज का current affairs, PDF बिल्कुल free. खोलते हैं.",
                 "तो चलिए, हर topic को detail में समझते हैं."]
    sc["class_outro"] = ("तो ये थी आज की पूरी class. अगर आपको आज के current affairs की live quiz practice करनी है, तो हमारी website naukaripakki dot in पर जाइए, "
                         "वहाँ Current Affairs में CA Quiz section में रोज़ का quiz बिल्कुल free है. रोज़ का PDF भी वहीं free मिलता है, "
                         "और हर update के लिए Telegram पर Naukari Pakki से जुड़ें. video अच्छी लगी हो तो like और subscribe करें.")
    sc["quiz_nav"] = [f"नमस्कार साथियों! आज {label} के current affairs का quick quiz. चलते हैं naukaripakki dot in पर.",
                      "ये रहा हमारा live quiz. हर प्रश्न के लिए पाँच सेकंड. अपना score comment में ज़रूर लिखें. शुरू करते हैं!"]
    sc["short_outro"] = ("ये थे आज के कुछ important one liners. हर topic का पूरा detail explanation और quiz देखने के लिए "
                         "Naukari Pakki YouTube channel पर आज की पूरी class देखें, और Telegram पर Naukari Pakki से जुड़ें.")
    return sc


def upload_quiz(date, quiz):
    r = http("POST", f"{SITE}/quizbot/ca_quiz.php", headers={"X-VF-Sig": notify._sig(), "Content-Type": "application/json"},
             data=json.dumps({"date": date.isoformat(), "quiz": quiz}, ensure_ascii=False).encode(), timeout=60, retries=2)
    log("quiz upload:", r.status_code, r.text[:300])
    return r.json() if r.status_code == 200 else {}


def images(sc, work):
    os.environ["NP_LANDSCAPE"] = "1"
    from factory import visuals
    out = []
    for i, t in enumerate(sc["topics"]):
        p = work / f"img{i}.jpg"
        if not p.exists():
            try:
                visuals.ai_image((t.get("img") or t.get("title") or "") + ", Indian context, bright educational illustration", p, seed=i * 11 + 3)
            except Exception as e:  # noqa: BLE001
                log("picture error:", e)
        out.append(p.resolve().as_uri() if p.exists() else "")
    log("pictures:", sum(1 for x in out if x), "/", len(out))
    vids, used = [], set()
    for i, t in enumerate(sc["topics"]):
        v, q = "", (t.get("video") or "").strip()
        if q and env("PEXELS_API_KEY"):
            try:
                r = visuals.pexels_video(q, used)
                if r and r.get("url"):
                    f = work / f"vid{i}.mp4"
                    visuals._download(r["url"], f)
                    if f.exists() and f.stat().st_size > 50000:
                        v = f.resolve().as_uri()
            except Exception as e:  # noqa: BLE001
                log("side video error:", e)
        vids.append(v)
    for name, url in (("d3.js", "https://cdn.jsdelivr.net/npm/d3@7/dist/d3.min.js"),
                      ("topojson.js", "https://cdn.jsdelivr.net/npm/topojson-client@3/dist/topojson-client.min.js"),
                      ("world.json", "https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json")):
        f = work / name
        if not f.exists():
            try:
                r = http("GET", url, timeout=60, retries=2)
                if r.status_code == 200:
                    f.write_bytes(r.content)
            except Exception as e:  # noqa: BLE001
                log("map lib error:", e)
    return out, vids


# ---------------------------------------------------------------- voices
def _speak_batch(texts, work, tag, rj=True):
    d = work / tag
    d.mkdir(exist_ok=True)
    files = tts.rj_batch(texts, d, voice="Puck") if rj else None
    if not files:                                     # one voice per video: the normal male voice for all of it
        files = []
        for k, t in enumerate(texts):
            p = d / f"e{k}.mp3"
            tts.speak(t, "hi-IN-MadhurNeural", "+6%", p)
            files.append(p)
    out = []
    for f in files:                                   # 3 dB headroom: the mix never clips (no crackle)
        g = Path(str(f).replace(".mp3", "_g.mp3"))
        dd = ffprobe_duration(f)
        cut = max(0.5, dd - (0.15 if rj else 0.02))
        run(["ffmpeg", "-y", "-i", str(f), "-af", f"atrim=0:{cut:.3f},lowpass=f=10500,volume=-3dB,afade=t=in:d=0.03,afade=t=out:st={max(0, cut - 0.12):.3f}:d=0.12",
             "-q:a", "2", str(g)])
        out.append(g)
    return out


def voices(sc, work):
    cls = [f"nav{k}" for k in range(len(sc["nav"]))] + [f"t{i}" for i in range(len(sc["topics"]))] + \
          [f"o{k}" for k in range(len(sc["oneliners"]))] + ["class_outro", "short_outro"]
    text = {f"nav{k}": v for k, v in enumerate(sc["nav"])}
    text.update({f"t{i}": t["say"] for i, t in enumerate(sc["topics"])})
    text.update({f"o{k}": o["say"] for k, o in enumerate(sc["oneliners"])})
    text.update({k: sc[k] for k in ("class_outro", "short_outro", "site_tour", "tg_tour", "outro")})
    text.update({f"qn{k}": v for k, v in enumerate(sc["quiz_nav"])})
    qz = [f"qn{k}" for k in range(len(sc["quiz_nav"]))]
    for n, q in enumerate(sc["quiz"], 1):
        opts = " ".join(f"ऑप्शन {L_SAY[k]}, {o}." for k, o in enumerate(q["o"]))
        text[f"q{n}"] = f"प्रश्न नंबर {n}. {q['q']} {opts}"
        text[f"a{n}"] = f"सही उत्तर है, ऑप्शन {L_SAY[q['a']]}, {q['o'][q['a']]}. {q['why']}"
        qz += [f"q{n}", f"a{n}"]
    qz += ["site_tour", "tg_tour", "outro"]
    V = {}
    for names, tag, rj in ((cls, "vc", True),) + (((qz, "vq", False),) if os.environ.get("CA_QUIZ_VIDEO") == "1" else ()):
        for n, f in zip(names, _speak_batch([text[x] for x in names], work, tag, rj)):
            V[n] = (f, ffprobe_duration(f))
    return V


# ---------------------------------------------------------------- sync: when is each word spoken?
def _silences(mp3):
    r = subprocess.run(["ffmpeg", "-i", str(mp3), "-af", "silencedetect=noise=-33dB:d=0.15", "-f", "null", "-"], capture_output=True, text=True).stderr
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r)]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r)]
    return [(a + b) / 2 for a, b in zip(st, en)]


def sentence_times(say, mp3, dur):
    """Splits the text into sentences and finds each sentence's start/end in the audio from the pauses the voice makes."""
    parts, offs, pos = [], [], 0
    for m in re.finditer(r"[^।.!?]+[।.!?]*", say):
        if m.group().strip():
            parts.append(m.group()); offs.append(m.start())
    if not parts:
        return [say], [0], [0.0], [dur]
    sil, bounds, last = _silences(mp3), [], 0.0
    L = [len(x) for x in parts]
    for k in range(len(parts) - 1):
        e = last + (dur - last) * L[k] / max(1, sum(L[k:]))
        cand = [x for x in sil if x > last + 0.4 and abs(x - e) < max(1.2, 0.45 * (e - last))]
        b = min(cand, key=lambda x: abs(x - e)) if cand else e
        bounds.append(b); last = b
    return parts, offs, [0.0] + bounds, bounds + [dur]


def key_times(say, mp3, dur, cands):
    """Time at which each key phrase is spoken (only phrases really present in the spoken text)."""
    parts, offs, st, en = sentence_times(say, mp3, dur)
    found = []
    for k in cands:
        k = clean(k)
        if len(k) < 2:
            continue
        p = say.find(k)
        if p < 0:
            continue
        found.append((p, k))
    found.sort()
    out, used_end, last_t = [], -1, -9
    for p, k in found:
        if p < used_end:
            continue
        si = max(i for i, o in enumerate(offs) if o <= p)
        frac = (p - offs[si]) / max(1, len(parts[si]))
        t = st[si] + (en[si] - st[si]) * frac - 0.15
        if t - last_t < 3.0:
            continue
        out.append((max(0.3, t), k)); used_end = p + len(k); last_t = t
    return out[:6]


def auto_phrases(say, texts, nmax=4):
    """2-4 word groups (names, numbers, terms) present both in the PDF lines and in what is spoken."""
    out = []
    for t in texts:
        w = clean(t).replace("।", " ").split()
        for n in range(nmax, 1, -1):
            for i in range(len(w) - n + 1):
                ph = " ".join(w[i:i + n]).strip(",.;:()'\"")
                if len(ph) >= 6 and ph in say and not any(ph in o for o in out):
                    out.append(ph)
    return out


def bold_terms(items):
    return [m.group(1) for x in items for m in re.finditer(r"\*\*(.+?)\*\*", str(x))]


L_SAY = ["ए", "बी", "सी", "डी"]


# ---------------------------------------------------------------- injected into every page
INIT = r"""(()=>{if(window.__npx)return;window.__npx=1;
const add=()=>{if(!document.body||document.getElementById('npx-rib'))return;
const st=document.createElement('style');st.textContent=`
#npx-rib{position:fixed;left:0;right:0;bottom:0;height:40px;box-sizing:border-box;z-index:2147483646;background:linear-gradient(90deg,#0d3b8c,#1565c0);color:#fff;font:700 18px/1.2 'Noto Sans Devanagari','Noto Sans',sans-serif;padding:10px 18px;display:flex;justify-content:space-between;box-shadow:0 -2px 10px #0005}
#npx-rib b{color:#ffd54f}
#npx-cur{position:fixed;z-index:2147483647;left:640px;top:380px;width:28px;height:28px;pointer-events:none;transition:left .8s ease,top .8s ease}
.npx-rip{position:fixed;z-index:2147483647;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;background:rgba(255,152,0,.6);pointer-events:none;animation:npxr .7s ease-out forwards}
@keyframes npxr{to{transform:scale(5);opacity:0}}@keyframes npxf{from{opacity:0}}
#npx-end{position:fixed;inset:0;z-index:2147483645;background:linear-gradient(135deg,#0b3d91,#1565c0 60%,#ff9800);color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:'Noto Sans Devanagari',sans-serif;text-align:center;animation:npxf 1s}
#npx-end h1{font-size:64px;margin:0 0 10px}#npx-end p{font-size:32px;margin:8px}#npx-end .b{background:#fff;color:#0b3d91;border-radius:16px;padding:12px 28px;margin-top:18px;font-weight:800}
.npq-video #npq-tw{position:fixed;right:34px;top:150px;width:150px;height:150px;border-width:10px;font-size:76px;background:#fff;box-shadow:0 8px 30px #0003;z-index:9999}
.npq-video #npq-box{margin-right:210px}`;
document.head.appendChild(st);
const r=document.createElement('div');r.id='npx-rib';r.innerHTML='<span>🌐 <b>naukaripakki.in</b> — Current Affairs, Quiz, Mock Test सब <b>FREE</b></span><span>📲 Telegram: <b>t.me/Naukaripakki</b></span>';document.body.appendChild(r);
const c=document.createElement('div');c.id='npx-cur';c.innerHTML='<svg width="28" height="28" viewBox="0 0 24 24"><path d="M3 2l7 19 2.5-7.5L20 11z" fill="#111" stroke="#fff" stroke-width="1.5"/></svg>';document.body.appendChild(c);};
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',add);else add();
window.npxMove=(x,y)=>{add();const c=document.getElementById('npx-cur');c.style.display='block';c.style.left=x+'px';c.style.top=y+'px';};
window.npxClick=(x,y)=>{const d=document.createElement('div');d.className='npx-rip';d.style.left=x+'px';d.style.top=y+'px';document.body.appendChild(d);setTimeout(()=>d.remove(),800);};
})();"""

# PDF view: pages are moved with one transform (screen = natural*s + t), overlays live inside the pages.
VIEWER = r"""(label)=>{
const W=1280,H=720,TOP=56,BOT=H-40-50;
const st=document.createElement('style');st.textContent=`html,body{background:#525659!important;overflow:hidden!important}
.pg{background:#fff!important;margin:64px auto 30px!important;box-shadow:0 6px 24px #000a;position:relative;transition:transform 1.3s cubic-bezier(.45,.05,.25,1)}
#npx-cur{display:none!important}
#npx-bar{position:fixed;top:0;left:0;right:0;height:46px;z-index:2147483640;background:#323639;color:#eee;display:flex;align-items:center;gap:22px;padding:0 18px;font:500 17px sans-serif;box-shadow:0 2px 6px #0007}
#npx-bar .f{flex:1}
.npx-pen{position:absolute;z-index:99999;pointer-events:none;overflow:visible}
.npx-pen path{fill:none;stroke:#e53935;stroke-width:4;stroke-linecap:round;animation:npxd .7s ease-out forwards}
.npx-mark{position:absolute;z-index:99998;pointer-events:none;background:rgba(255,235,59,.42);border-radius:3px;animation:npxf .4s ease-out}
@keyframes npxd{to{stroke-dashoffset:0}}
#npx-side{position:fixed;top:70px;width:390px;z-index:2147483630;opacity:0;transition:opacity .8s,transform .8s;transform:translateY(20px)}
#npx-side.on{opacity:1;transform:none}
#npx-side .im{width:390px;height:260px;border-radius:16px;overflow:hidden;border:4px solid #fff;box-shadow:0 10px 30px #000a;background:#222}
#npx-side img,#npx-side video{width:100%;height:100%;object-fit:cover}#npx-side img{animation:npxkb 22s linear forwards}
#npx-side .map{background:#cfe8ff}.npx-arc{animation:npxdash 1.6s linear infinite}@keyframes npxdash{to{stroke-dashoffset:-26}}
@keyframes npxkb{from{transform:scale(1.0) translate(0,0)}to{transform:scale(1.18) translate(-3%,-2%)}}
#npx-side .cap{margin-top:10px;background:rgba(13,59,140,.92);color:#fff;border-radius:12px;padding:10px 14px;font:700 19px/1.35 'Noto Sans Devanagari',sans-serif}
#npx-chips{position:fixed;left:0;right:0;bottom:40px;height:50px;z-index:2147483631;background:rgba(255,255,255,.95);display:flex;align-items:center;gap:10px;padding:0 14px;overflow:hidden;box-shadow:0 -2px 8px #0002;font:700 18px 'Noto Sans Devanagari',sans-serif;color:#0d3b8c}
.npx-chip{background:#ff9800;color:#fff;border-radius:999px;padding:6px 14px;white-space:nowrap;animation:npxpop .45s cubic-bezier(.2,1.6,.4,1)}
.npx-chip.old{background:#0d3b8c}
@keyframes npxpop{from{transform:scale(.2);opacity:0}}`;document.head.appendChild(st);
const b=document.createElement('div');b.id='npx-bar';b.innerHTML='<span>☰</span><span class="f">📄 '+label+'</span><span>1 / '+(window.__pages||1)+'</span><span>−&nbsp; 100% &nbsp;+</span><span>⬇</span><span>🖨</span>';document.body.appendChild(b);
const side=document.createElement('div');side.id='npx-side';document.body.appendChild(side);
const chips=document.createElement('div');chips.id='npx-chips';chips.innerHTML='<span>🔑</span>';document.body.appendChild(chips);
window.scrollTo(0,0);
const pages=[...document.querySelectorAll('.pg')];
const dim=(i)=>document.querySelectorAll('.blk').forEach(e=>{e.style.transition='opacity .9s';e.style.opacity=(i==null||+e.dataset.npt===i)?'1':'.28';});
const nat=pages.map(p=>{const r=p.getBoundingClientRect();return {x:r.left,y:r.top};});
pages.forEach((p,k)=>{p.style.transformOrigin=(-nat[k].x)+'px '+(-nat[k].y)+'px';});
let S=1,TX=0,TY=0;
const apply=(s,tx,ty)=>{S=s;TX=tx;TY=ty;pages.forEach(p=>p.style.transform='translate('+tx+'px,'+ty+'px) scale('+s+')');};
const N=(r)=>({x:(r.left-TX)/S,y:(r.top-TY)/S,w:r.width/S,h:r.height/S});
let t=0;document.querySelectorAll('.blk').forEach(e=>{const n=e.querySelector('h2 .n');
 if(e.classList.contains('th')&&n)t=+n.textContent;else if(e.classList.contains('ol')||/one\s*liner/i.test(e.textContent.slice(0,40)))t=99;else if(!e.classList.contains('tl'))t=0;e.dataset.npt=t;});
const box=(els)=>{let x1=1e9,y1=1e9,x2=-1e9,y2=-1e9;els.forEach(e=>{const r=N(e.getBoundingClientRect());x1=Math.min(x1,r.x);y1=Math.min(y1,r.y);x2=Math.max(x2,r.x+r.w);y2=Math.max(y2,r.y+r.h);});return {x:x1,y:y1,w:x2-x1,h:y2-y1};};
const colOf=(e,i)=>{const r=N(e.getBoundingClientRect());return [...document.querySelectorAll('.blk')].filter(b=>+b.dataset.npt===i&&Math.abs(N(b.getBoundingClientRect()).x-r.x)<40);};
let SIDE='none';
const view=(bx,s,side,focusY)=>{
 const room=W-(side==='none'?60:470);s=Math.max(.6,Math.min(s,room/bx.w));
 let tx=side==='right'?26-bx.x*s:side==='left'?W-26-(bx.x+bx.w)*s:(W-bx.w*s)/2-bx.x*s;
 let ty;const avail=BOT-TOP;
 if(focusY!=null)ty=TOP+avail*0.42-focusY*s;else if(bx.h*s<=avail)ty=TOP+(avail-bx.h*s)/2-bx.y*s;else ty=TOP+8-bx.y*s;
 apply(s,tx,ty);};
window.npxOverview=(i)=>{const h=[...document.querySelectorAll('.blk')].filter(e=>+e.dataset.npt===i);if(!h.length)return false;const bx=box(colOf(h[0],i));
 dim(null);side.classList.remove('on');view({x:bx.x-80,y:bx.y-60,w:bx.w+160,h:bx.h+120},0.78,'none');return true;};
window.npxTopic=(i,img,cap)=>{const h=[...document.querySelectorAll('.blk')].filter(e=>+e.dataset.npt===i);if(!h.length)return false;
 const col=colOf(h[0],i),bx=box(col);const pr=N(pages[0].getBoundingClientRect());
 SIDE=img?((bx.x+bx.w/2)<(pr.x+pr.w/2)?'right':'left'):'none';
 view({x:bx.x-12,y:bx.y-8,w:bx.w+24,h:bx.h+16},1.4,SIDE);
 chips.innerHTML='<span>🔑</span>';dim(i);
 side.style.left=SIDE==='right'?'':'24px';side.style.right=SIDE==='right'?'24px':'';
 if(img){side.innerHTML=(img.endsWith('.mp4')?'<div class="im"><video src="'+img+'" autoplay muted loop playsinline></video></div>':'<div class="im"><img src="'+img+'"></div>')+(cap?'<div class="cap">'+cap+'</div>':'');setTimeout(()=>side.classList.add('on'),1600);}
 else side.classList.remove('on');return true;};
const setSide=(h)=>{side.classList.remove('on');setTimeout(()=>{side.innerHTML=h;side.classList.add('on');},500);};
window.npxMap=(m)=>{if(!window.d3||!window.topojson||!window.__world||SIDE==='none')return false;
 const fc=topojson.feature(__world,__world.objects.countries),pt=[+m.lon,+m.lat];
 const india=fc.features.find(f=>f.properties.name==='India'),tgt=fc.features.find(f=>d3.geoContains(f,pt));const inI=!tgt||tgt===india;
 const fit={type:'FeatureCollection',features:inI?[india]:[india,tgt]};
 const pr=d3.geoMercator().fitExtent([[22,22],[368,238]],fit),path=d3.geoPath(pr);
 let v='<svg width="382" height="252" viewBox="0 0 390 260">';
 fc.features.forEach(f=>{const d=path(f);if(d)v+='<path d="'+d+'" fill="'+(f===india?'#8fd19e':(f===tgt&&!inI?'#ffb74d':'#f6f2e6'))+'" stroke="#8a9" stroke-width=".7"/>';});
 const [x,y]=pr(pt),[dx,dy]=pr([77.21,28.61]);
 if(!inI)v+='<path class="npx-arc" d="M'+dx+' '+dy+' Q'+((dx+x)/2)+' '+(Math.min(dy,y)-55)+' '+x+' '+y+'" fill="none" stroke="#e53935" stroke-width="3" stroke-dasharray="7 6"/><circle cx="'+dx+'" cy="'+dy+'" r="5" fill="#0d3b8c"/>';
 v+='<circle cx="'+x+'" cy="'+y+'" r="7" fill="#e53935" stroke="#fff" stroke-width="2"><animate attributeName="r" values="6;11;6" dur="1.4s" repeatCount="indefinite"/></circle></svg>';
 setSide('<div class="im map">'+v+'</div><div class="cap">📍 '+(m.label||'')+'</div>');return true;};
window.npxChip=(k)=>{const old=chips.querySelectorAll('.npx-chip');old.forEach(c=>c.classList.add('old'));if(old.length>=5)old[0].remove();
 const c=document.createElement('span');c.className='npx-chip';c.textContent=k;chips.appendChild(c);};
const rangeIn=(el,key)=>{const w=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);const ns=[];let nd,txt='';
  while(nd=w.nextNode()){ns.push([nd,txt.length]);txt+=nd.textContent;}
  const k=txt.replace(/\s/g,' ').indexOf(key);if(k<0)return null;
  const at=(o)=>{for(let j=ns.length-1;j>=0;j--)if(ns[j][1]<=o)return [ns[j][0],o-ns[j][1]];return [ns[0][0],0];};
  const [a,ao]=at(k),[b,bo]=at(k+key.length);const rg=document.createRange();rg.setStart(a,Math.min(ao,a.textContent.length));rg.setEnd(b,Math.min(bo,b.textContent.length));return rg;};
const find=(key,i)=>{const els=[...document.querySelectorAll('.blk')].filter(e=>+e.dataset.npt===i);
 for(const el of els){const rg=rangeIn(el,key);if(!rg)continue;
   const rects=[...rg.getClientRects()].filter(r=>r.width>2).map(N);if(!rects.length)continue;
   const pg=el.closest('.pg'),pi=pages.indexOf(pg);return {el,rects,pg,pn:nat[pi]||{x:0,y:0}};}return null;};
const pen=(f,shape)=>{f.rects.forEach((r,j)=>{const x=r.x-f.pn.x,y=r.y-f.pn.y;
  const sv=document.createElementNS('http://www.w3.org/2000/svg','svg');sv.setAttribute('class','npx-pen');
  if(shape==='circle'){sv.setAttribute('width',r.w+30);sv.setAttribute('height',r.h+20);Object.assign(sv.style,{left:x-15+'px',top:y-10+'px'});
   const p=document.createElementNS('http://www.w3.org/2000/svg','ellipse');p.setAttribute('cx',(r.w+30)/2);p.setAttribute('cy',(r.h+20)/2);p.setAttribute('rx',(r.w+24)/2);p.setAttribute('ry',(r.h+14)/2);
   const len=Math.PI*(r.w+r.h+40);p.style.cssText='fill:none;stroke:#e53935;stroke-width:4;stroke-dasharray:'+len+';stroke-dashoffset:'+len+';animation:npxd .8s ease-out forwards';sv.appendChild(p);}
  else{sv.setAttribute('width',r.w+10);sv.setAttribute('height',14);Object.assign(sv.style,{left:x-4+'px',top:y+r.h-3+'px'});let d='M2 6';const seg=Math.max(2,Math.round(r.w/22));
   for(let s=1;s<=seg;s++){d+=' Q'+((s-0.5)*(r.w+6)/seg)+' '+(s%2?2:10)+' '+(s*(r.w+6)/seg)+' 6';}
   const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',d);const len=r.w*1.3+20;p.style.strokeDasharray=len;p.style.strokeDashoffset=len;p.style.animationDelay=(j*0.45)+'s';sv.appendChild(p);}
  f.pg.appendChild(sv);});};
window.npxHead=(i)=>{const h=[...document.querySelectorAll('.blk.th')].find(e=>+e.dataset.npt===i);const t=h&&h.querySelector('h2');if(!t)return 0;
 const rg=document.createRange();rg.selectNodeContents(t);const rects=[...rg.getClientRects()].filter(r=>r.width>8).map(N);const pg=t.closest('.pg');
 pen({rects,pg,pn:nat[pages.indexOf(pg)]||{x:0,y:0}},'line');return 1;};
window.npxCircle=(n)=>{const el=[...document.querySelectorAll('.blk')].find(e=>+e.dataset.npt===99&&new RegExp('^\\s*'+n+'\\.').test(e.textContent));if(!el)return 0;
 const rg=rangeIn(el,n+'.');if(!rg)return 0;const rects=[...rg.getClientRects()].filter(r=>r.width>2).map(N).slice(0,1);if(!rects.length)return 0;
 const pg=el.closest('.pg'),f={el,rects,pg,pn:nat[pages.indexOf(pg)]||{x:0,y:0}};panTo(f,99);setTimeout(()=>pen(f,'circle'),300);return 1;};
const panTo=(f,i)=>{const r0=f.rects[0],sx=r0.x*S+TX,sy=r0.y*S+TY;
 if(sy<TOP+10||sy>BOT-40||sx<0||sx+r0.w*S>W-(SIDE==='none'?20:440)){const col=colOf(f.el,i),bx=box(col);view({x:bx.x-12,y:bx.y-8,w:bx.w+24,h:bx.h+16},S,SIDE,r0.y);return 1;}return 0;};
window.npxPrep=(key,i)=>{const f=find(key.trim(),i);return f?panTo(f,i):0;};
window.npxUnder=(key,i)=>{key=key.trim();if(!key)return 0;
 {const f=find(key,i);if(f){const rects=f.rects,pg=f.pg,pn=f.pn;const moved=panTo(f,i);
   setTimeout(()=>{rects.forEach((r,j)=>{const x=r.x-pn.x,y=r.y-pn.y;
     const m=document.createElement('div');m.className='npx-mark';Object.assign(m.style,{left:x-2+'px',top:y+'px',width:r.w+4+'px',height:r.h+'px'});pg.appendChild(m);
     const sv=document.createElementNS('http://www.w3.org/2000/svg','svg');sv.setAttribute('class','npx-pen');sv.setAttribute('width',r.w+10);sv.setAttribute('height',14);
     Object.assign(sv.style,{left:x-4+'px',top:y+r.h-3+'px'});let d='M2 6';const seg=Math.max(2,Math.round(r.w/22));
     for(let s=1;s<=seg;s++){d+=' Q'+((s-0.5)*(r.w+6)/seg)+' '+(s%2?2:10)+' '+(s*(r.w+6)/seg)+' 6';}
     const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',d);const len=r.w*1.3+20;p.style.strokeDasharray=len;p.style.strokeDashoffset=len;p.style.animationDelay=(j*0.5)+'s';sv.appendChild(p);pg.appendChild(sv);});
    window.npxChip(key);},moved?1300:0);
   return moved?2:1;}}
 window.npxChip(key);return 0;};
window.npxEnd=()=>{side.classList.remove('on');dim(null);};
apply(1,0,0);
}"""

BRAND = """<html><head><meta charset="utf-8"><style>body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;
font-family:'Noto Sans Devanagari','Noto Sans',sans-serif;color:#fff;background:linear-gradient(135deg,#0b3d91,#1565c0 60%,#ff9800);overflow:hidden}
h1{font-size:86px;margin:0;letter-spacing:1px;animation:z 1.2s ease-out}h2{font-size:38px;margin:10px 0 18px;font-weight:700;color:#ffd54f;animation:z 1.6s ease-out}
.d{background:#fff;color:#0b3d91;border-radius:999px;padding:10px 34px;font-size:34px;font-weight:800;animation:z 2s ease-out}
.r{position:absolute;bottom:34px;left:0;right:0;display:flex;justify-content:center;gap:40px;font-size:26px;font-weight:700}
@keyframes z{from{opacity:0;transform:scale(.8)}}</style></head><body><h1>📚 Naukari Pakki</h1><h2>__TITLE__</h2><div class="d">__DATE__</div>
<div class="r"><span>🌐 naukaripakki.in</span><span>📲 t.me/Naukaripakki</span><span>📄 Free PDF · Quiz</span></div></body></html>"""

SEARCH = """<html><head><meta charset="utf-8"><style>body{margin:0;font-family:'Noto Sans',sans-serif;background:#f6f8fc}
.top{display:flex;flex-direction:column;align-items:center;padding-top:150px;transition:padding .6s}.top.r{padding-top:30px}
.lg{font-size:54px;font-weight:800;color:#0d3b8c;margin-bottom:22px}.lg span{color:#ff9800}
.box{width:640px;display:flex;align-items:center;background:#fff;border-radius:30px;box-shadow:0 2px 10px #0002;padding:12px 22px;font-size:22px}
.box input{border:0;outline:0;font-size:22px;flex:1;margin-left:10px}
#res{width:700px;margin:26px auto;display:none}.it{background:#fff;border-radius:14px;padding:16px 20px;margin:12px 0;box-shadow:0 1px 6px #0001}
.it .u{color:#188038;font-size:15px}.it .t{color:#1a0dab;font-size:23px;margin:4px 0}.it .s{color:#444;font-size:16px}.it.o{opacity:.5}</style></head>
<body><div class="top" id="tp"><div class="lg">🔍 Web <span>Search</span></div><div class="box">🔎<input id="q" autocomplete="off"></div></div>
<div id="res"><div class="it" id="hit"><div class="u">https://naukaripakki.in</div><div class="t">Naukari Pakki – Free Daily Current Affairs PDF, Quiz &amp; Mock Tests</div><div class="s">Daily, Weekly, Monthly Current Affairs (हिंदी/English) free PDF download, CA Quiz, UP PRT SuperTET, CTET mock tests…</div></div>
<div class="it o"><div class="u">naukaripakki.in › current-affairs</div><div class="t">Current Affairs 2026 – Daily, Weekly &amp; Monthly PDF</div><div class="s">Detailed current affairs with Static GK, one-liners and free PDF download…</div></div></div>
<script>q.addEventListener('keydown',e=>{if(e.key==='Enter'){tp.classList.add('r');res.style.display='block'}})</script></body></html>"""


# ---------------------------------------------------------------- screen capture (real browser on a virtual 1080p screen)
class Screen:
    def __init__(self, work, vertical=False):
        self.work, self.xvfb, self.ff = work, None, None
        self.vw, self.vh, self.disp = (720, 1280, ":98") if vertical else (1280, 720, ":99")
        self.ok = bool(subprocess.run(["which", "Xvfb"], capture_output=True).stdout.strip())

    def launch(self, p):
        if not self.ok:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(self.work / "rec"), record_video_size={"width": W, "height": H})
            return b, ctx
        self.xvfb = subprocess.Popen(["Xvfb", self.disp, "-screen", "0", f"{int(self.vw * 1.5)}x{int(self.vh * 1.5) + 220}x24", "-nolisten", "tcp"])
        time.sleep(1.5)
        b = p.chromium.launch(headless=False, env={**os.environ, "DISPLAY": self.disp}, ignore_default_args=["--enable-automation"],
                              args=["--window-position=0,0", f"--window-size={self.vw},{self.vh + 100}", "--force-device-scale-factor=1.5", "--hide-scrollbars",
                                    "--no-first-run", "--disable-features=Translate,TranslateUI,CalculateNativeWinOcclusion", "--lang=hi",
                                    "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling", "--autoplay-policy=no-user-gesture-required"])
        return b, b.new_context(no_viewport=True, locale="hi-IN")

    def start(self, pg):
        if not self.ok:
            return
        s = pg.context.new_cdp_session(pg)
        wid = s.send("Browser.getWindowForTarget")["windowId"]
        ih = pg.evaluate("innerHeight")
        s.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": 0, "top": 0, "width": self.vw, "height": self.vh + 100 + self.vh - ih}})
        pg.wait_for_timeout(700)
        top = round((pg.evaluate("outerHeight") - pg.evaluate("innerHeight")) * 1.5)
        log("page", pg.evaluate("[innerWidth,innerHeight]"), "grab offset", top)
        self.raw = self.work / ("screen_v.mkv" if self.vw < self.vh else getattr(self, "raw_name", "screen.mkv"))
        self.ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "x11grab", "-draw_mouse", "0", "-framerate", "25",
                                    "-video_size", f"{int(self.vw * 1.5)}x{int(self.vh * 1.5)}", "-i", f"{self.disp}.0+0,{top}", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
                                    str(self.raw)], stdin=subprocess.PIPE)
        time.sleep(1.0)

    def stop(self, pg):
        if not self.ok:
            return Path(pg.video.path())
        self.ff.communicate(b"q", timeout=180)
        return self.raw

    def close(self):
        if self.xvfb:
            self.xvfb.terminate()


def flash(pg):
    """Red full-screen flash for 0.4 s; found again in the video to line the sound up with the picture exactly."""
    pg.evaluate("()=>{const e=document.createElement('div');e.id='npx-flash';e.style.cssText='position:fixed;inset:0;z-index:2147483647;background:#ff0000';document.body.appendChild(e)}")
    t = time.monotonic()
    pg.wait_for_timeout(1000)
    pg.evaluate("()=>{const e=document.getElementById('npx-flash');if(e)e.remove()}")
    return t


def flash_at(raw):
    """Second in the video where the red flash first appears (None if not found)."""
    w, h = 16, 9
    pr = subprocess.run(["ffmpeg", "-loglevel", "error", "-t", "30", "-i", str(raw), "-vf", f"fps=50,scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                        capture_output=True)
    data, fs = pr.stdout, w * h * 3
    for k in range(len(data) // fs):
        fr = data[k * fs:(k + 1) * fs]
        rs, gs, bs = fr[0::3], fr[1::3], fr[2::3]
        if sum(rs) / len(rs) > 200 and sum(gs) / len(gs) < 60 and sum(bs) / len(bs) < 60:
            return k / 50.0
    return None


# ---------------------------------------------------------------- recording
QZ = 5                                   # quiz video: seconds per question


class Rec:
    """One filmed browser session; every sound is logged with the second it starts on screen."""
    def __init__(self, p, work, name, title="Daily Current Affairs Class", date_label=""):
        self.scr = Screen(work)
        self.scr.raw_name = name
        self.b, self.ctx = self.scr.launch(p)
        self.pg = self.ctx.new_page()
        self.pg.set_content(BRAND.replace("__TITLE__", title).replace("__DATE__", date_label))
        self.ctx.add_init_script(INIT)
        self.scr.start(self.pg)
        self.t0 = time.monotonic()
        self.ev, self.ticks, self.pops, self.chapters = [], [], [], []
        if self.scr.ok:
            self.pg.wait_for_timeout(1200)                  # let the fresh browser paint before the sync flash
        self.flash_t = flash(self.pg) - self.t0 if self.scr.ok else None
        self.cut = 0.0
        try:                                                # warm the website caches so pages open at once while filming
            self.pg.evaluate("""async(u)=>{try{const r=await fetch(u+'/current-affairs/?type=daily');const h=await r.text();
                const m=h.match(/https:[^"']*current-affairs\\/issue\\/[^"'?]*/);if(m){fetch(m[0]);fetch(m[0]+'?quiz=1&video=1');}
                fetch(u+'/current-affairs/?type=quiz');fetch(u+'/');}catch(e){}}""", SITE)
        except Exception:  # noqa: BLE001
            pass

    def now(self):
        return time.monotonic() - self.t0

    def until(self, T):
        ms = int((T - self.now()) * 1000)
        if ms > 0:
            self.pg.wait_for_timeout(ms)

    def play(self, item):
        self.ev.append((self.now(), item[0]))
        return self.now() + item[1]

    def point(self, loc, click=True, wait=600):
        try:
            loc.scroll_into_view_if_needed(timeout=3000)
            bb = loc.bounding_box()
            if not bb:
                return False
            x, y = bb["x"] + min(bb["width"] / 2, 60), bb["y"] + bb["height"] / 2
            self.pg.evaluate("([x,y])=>npxMove(x,y)", [x, y])
            self.pg.wait_for_timeout(wait)
            if click:
                self.pg.evaluate("([x,y])=>npxClick(x,y)", [x, y])
                self.pg.wait_for_timeout(300)
            return True
        except Exception as e:  # noqa: BLE001
            log("point:", str(e)[:120])
            return False

    def goto(self, url, settle=900):
        try:
            self.pg.goto(url, wait_until="domcontentloaded", timeout=25000)
        except Exception as e:  # noqa: BLE001
            log("goto:", url, str(e)[:120])
        self.pg.wait_for_timeout(settle)

    def glide(self, px, secs):
        steps = max(1, int(secs / 0.5))
        for _ in range(steps):
            self.pg.evaluate("y=>window.scrollBy({top:y,behavior:'smooth'})", px / steps)
            self.pg.wait_for_timeout(500)

    def search(self, words):
        self.pg.click("#q")
        self.pg.keyboard.type(words, delay=35)
        self.pg.keyboard.press("Enter")
        self.pg.wait_for_timeout(700)
        self.point(self.pg.locator("#hit"), wait=500)

    def end_card(self, item):
        self.pg.evaluate("""()=>{const e=document.createElement('div');e.id='npx-end';e.innerHTML='<h1>Naukari Pakki</h1><p>Current Affairs PDF · Quiz · Mock Test</p><p>सब कुछ <b style=\"color:#ffd54f\">बिल्कुल FREE</b></p><p class=\"b\">🌐 naukaripakki.in</p><p class=\"b\">📲 t.me/Naukaripakki</p>';document.body.appendChild(e)}""")
        self.until(self.play(item) + 1.5)

    def close(self):
        total = self.now()
        raw = self.scr.stop(self.pg)
        self.ctx.close(); self.b.close(); self.scr.close()
        shift = 0.0
        if self.flash_t is not None:
            v = flash_at(raw)
            off = (v - self.flash_t) if v is not None else 0.95   # typical capture start delay
            self.cut = (v if v is not None else self.flash_t + 0.95) + 1.1   # the video starts right after the red flash
            shift = off - self.cut
            log(f"sync: flash at {v}s in video vs {self.flash_t:.2f}s on the clock -> sound moved by {shift:+.2f}s")
        self.ev = [(t + shift, f) for t, f in self.ev]
        self.ticks = [t + shift for t in self.ticks]
        self.pops = [t + shift for t in self.pops]
        self.chapters = [(0 if k == 0 else t + shift, n) for k, (t, n) in enumerate(self.chapters)]
        return Path(raw), total + shift


def find_issue(r, date):
    slug = f"{date.day}-{MON[date.month]}-{date.year}"
    card = r.pg.locator(f"a[href*='{slug}']").first
    try:
        return card, card.get_attribute("href", timeout=5000)
    except Exception:  # noqa: BLE001
        return card, None


def record_class(date, sc, V, media, sheet_html, work):
    from playwright.sync_api import sync_playwright
    pics, vids = media
    ntop, nol = len(sc["topics"]), len(sc["oneliners"])
    d = json.loads((ROOT / "ca" / "data" / "daily" / f"{date.isoformat()}.json").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        r = Rec(p, work, "screen.mkv", "Daily Current Affairs Class", sc["label"])
        pg = r.pg
        # quick, lively start: on the PDF in about 12 seconds, the words follow the screen
        r.chapters.append((0, "Introduction"))
        end = r.play(V["nav0"])
        pg.wait_for_timeout(1800)
        pg.set_content(SEARCH)
        r.search("naukaripakki.in current affairs")
        r.goto(SITE + "/current-affairs/?type=daily", 500)
        card, issue = find_issue(r, date)
        r.until(end - 0.3)
        end = r.play(V["nav1"])
        r.point(card, wait=500)
        if issue:
            r.goto(issue.split("?")[0], 600)
            r.point(pg.locator("a:has-text('PDF Download')").first, wait=500)
        pg.goto(sheet_html.resolve().as_uri())
        pg.wait_for_function("window.__pages > 0", timeout=60000)
        for lib in ("d3.js", "topojson.js"):
            if (work / lib).exists():
                pg.add_script_tag(path=str(work / lib))
        if (work / "world.json").exists():
            pg.add_script_tag(content="window.__world=" + (work / "world.json").read_text())
        pg.evaluate(VIEWER, f"{date.isoformat()}-current-affairs.pdf")
        r.until(end)
        r.until(r.play(V["nav2"]) + 0.2)

        def section(idx, name, part, cands, side="", mp=None, first=True, pdf_lines=(), circles=()):
            if first:
                pg.evaluate("i=>npxOverview(i)", idx)
                pg.wait_for_timeout(1400)
                pg.evaluate("([i,m,c])=>npxTopic(i,m,c)", [idx, side, ""])
                pg.wait_for_timeout(1100)
            mp3, dur = V[name]
            say = part["say"]
            todo = [(T, "key", k) for T, k in key_times(say, mp3, dur, list(cands) + auto_phrases(say, pdf_lines))]
            if idx != 99:
                todo.append((0.4, "head", idx))
            for c_n, c_text in circles:                  # one-liners: circle the number when its explanation starts
                tm = key_times(say, mp3, dur, auto_phrases(say, [c_text], 3)[:1])
                todo.append(((tm[0][0] - 1.2) if tm else None, "circle", c_n))
            if circles:
                known = [x for x in todo if x[1] == "circle"]
                for k_, x in enumerate(known):
                    if x[0] is None:
                        todo[todo.index(x)] = (dur * k_ / max(1, len(known)) + 0.3, "circle", x[2])
            todo = [x for x in todo if x[0] is not None]
            if mp and isinstance(mp, dict) and mp.get("lat") is not None:
                tm = [T for T, k in key_times(say, mp3, dur, [str(mp.get("place", ""))])] if mp.get("place") else []
                todo.append(((tm[0] if tm else dur * 0.35) - 0.6, "map", mp))
            st = r.now()
            r.ev.append((st, mp3))
            for T, kind, x in sorted(todo, key=lambda z: z[0]):
                if kind == "head":
                    r.until(st + T)
                    pg.evaluate("i=>npxHead(i)", x)
                    continue
                if kind == "circle":
                    r.until(st + max(0.2, T))
                    pg.evaluate("n=>npxCircle(n)", x)
                    r.pops.append(r.now() + 0.05)
                    continue
                if kind == "map":
                    r.until(st + T)
                    try:
                        pg.evaluate("m=>npxMap(m)", x)
                    except Exception as e:  # noqa: BLE001
                        log("map:", str(e)[:100])
                    continue
                r.until(st + T - 1.4)                    # bring the line into view first, then draw exactly on the word
                pg.evaluate("([k,i])=>npxPrep(k,i)", [x, idx])
                r.until(st + T)
                pg.evaluate("([k,i])=>npxUnder(k,i)", [x, idx])
                r.pops.append(r.now() + 0.05)
            r.until(st + dur + 0.6)
            pg.evaluate("npxEnd()")

        for i in range(ntop):
            t = sc["topics"][i]
            src = d["topics"][i] if i < len(d["topics"]) else {}
            cands = [k for k in t.get("keys", []) if isinstance(k, str)] + bold_terms(src.get("points", []) + src.get("static_gk", []))
            side = (vids[i] if i < len(vids) and vids[i] else "") or (pics[i] if i < len(pics) else "")
            r.chapters.append((r.now(), clean(t.get("title") or f"Topic {i + 1}")[:60]))
            section(i + 1, f"t{i}", t, cands, side, t.get("map"), pdf_lines=src.get("points", []) + src.get("static_gk", []))
        if nol:
            r.chapters.append((r.now(), "One Liners"))
        ols = d.get("one_liners", [])
        per = max(1, round(len(ols) / max(1, nol)))
        for k in range(nol):
            o = sc["oneliners"][k]
            mine = [(j + 1, ols[j]) for j in range(k * per, min(len(ols), (k + 1) * per))] if k < nol - 1 else [(j + 1, ols[j]) for j in range(k * per, len(ols))]
            section(99, f"o{k}", o, [x for x in o.get("keys", []) if isinstance(x, str)] + bold_terms([x for _, x in mine]),
                    first=(k == 0), pdf_lines=[x for _, x in mine], circles=mine)
        r.end_card(V["class_outro"])
        raw, total = r.close()
    return raw, r.ev, r.ticks, r.pops, total, r.chapters, r.cut


def record_quiz(date, sc, V, work):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        r = Rec(p, work, "screen_quiz.mkv", "Current Affairs Quiz", sc["label"])
        pg = r.pg
        r.chapters.append((0, "Introduction"))
        end = r.play(V["qn0"])
        pg.wait_for_timeout(1800)
        pg.set_content(SEARCH)
        r.search("naukaripakki.in current affairs quiz")
        r.goto(SITE + "/current-affairs/?type=quiz", 700)
        card, issue = find_issue(r, date)
        r.point(card, wait=500)
        r.until(end - 0.2)
        if not issue:
            raise RuntimeError("quiz not on the website")
        r.goto(issue.split("?")[0] + "?quiz=1&video=1", 700)
        pg.wait_for_selector("#npq-box", timeout=15000)
        setq = """([n,S])=>{NPQ.show(n);document.getElementById('npq-t').textContent=S;document.getElementById('npq-bar').style.width='100%';
                  document.getElementById('npq-tw').classList.remove('low');document.getElementById('npq-box').scrollIntoView({block:'center'})}"""
        pg.evaluate(setq, [0, QZ])
        r.until(r.play(V["qn1"]) + 0.3)
        r.chapters.append((r.now(), "Quiz"))
        for n in range(1, len(sc["quiz"]) + 1):
            pg.evaluate(setq, [n - 1, QZ])
            pg.wait_for_timeout(400)
            r.until(r.play(V[f"q{n}"]) + 0.15)
            r.ticks.append(r.now())
            for left in range(QZ - 1, -1, -1):           # the countdown is driven from here, second by second, so it matches the clock sound
                pg.wait_for_timeout(1000)
                pg.evaluate("([l,S])=>{document.getElementById('npq-t').textContent=l;document.getElementById('npq-bar').style.width=(l/S*100)+'%';"
                            "document.getElementById('npq-tw').classList.toggle('low',l<=2)}", [left, QZ])
            pg.evaluate("NPQ.reveal()")
            pg.wait_for_timeout(250)
            r.until(r.play(V[f"a{n}"]) + 0.9)
        r.chapters.append((r.now(), "Naukari Pakki website & Telegram"))
        pg.set_content(SEARCH)
        end = r.play(V["site_tour"])
        r.search("naukaripakki.in")
        r.goto(SITE + "/", 900)
        for txt in ("Mock", "Current Affairs", "Quiz"):
            r.point(pg.locator(f"a:visible:has-text('{txt}')").first, click=False)
        left = end - r.now()
        if left > 3:
            r.glide(1600, left - 2)
        r.until(end + 0.2)
        r.point(pg.locator("a[href*='t.me']").first)
        r.goto(TG, 900)
        end = r.play(V["tg_tour"])
        try:
            pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pg.wait_for_timeout(1200)
            r.glide(-900, max(2, end - r.now() - 3))
        except Exception:  # noqa: BLE001
            pass
        r.until(end + 0.2)
        r.end_card(V["outro"])
        raw, total = r.close()
    return raw, r.ev, r.ticks, r.pops, total, r.chapters, r.cut


# ---------------------------------------------------------------- short (9:16): one-liners in about a minute
SHORT = """<html><head><meta charset="utf-8"><style>body{margin:0;width:720px;height:1280px;overflow:hidden;font-family:'Noto Sans Devanagari',sans-serif;
background:linear-gradient(170deg,#0b3d91,#1565c0 55%,#ff9800)}
.hd{padding:46px 36px 10px;color:#fff;text-align:center}.hd .t{font-size:44px;font-weight:800}.hd .d{display:inline-block;margin-top:12px;background:#ffd54f;color:#0b3d91;border-radius:999px;padding:8px 26px;font-size:30px;font-weight:800}
#cards{padding:20px 30px}.c{background:#fff;border-radius:22px;padding:22px 24px;margin:18px 0;font-size:29px;line-height:1.45;color:#13264d;box-shadow:0 10px 30px #0004;opacity:0;transform:translateY(40px);transition:all .6s}
.c.on{opacity:1;transform:none}.c b{color:#e65100}
.ft{position:absolute;bottom:0;left:0;right:0;background:#0d3b8c;color:#fff;text-align:center;padding:22px;font-size:26px;font-weight:700}.ft b{color:#ffd54f}
#end{position:absolute;inset:0;display:none;flex-direction:column;align-items:center;justify-content:center;text-align:center;color:#fff;background:linear-gradient(160deg,#0b3d91,#e65100)}
#end .a{font-size:46px;font-weight:800;padding:0 40px}#end .b{margin-top:30px;background:#e53935;border-radius:16px;padding:18px 40px;font-size:38px;font-weight:800}#end .c2{margin-top:24px;font-size:30px}</style></head>
<body><div class="hd"><div class="t">⚡ Current Affairs One Liners</div><div class="d">__DATE__</div></div><div id="cards"></div>
<div class="ft">पूरी detail class: <b>YouTube – Naukari Pakki</b><br>📲 t.me/Naukaripakki · 🌐 naukaripakki.in</div>
<div id="end"><div class="a">हर topic का पूरा Detail Explanation + Quiz</div><div class="b">▶ Naukari Pakki channel</div><div class="c2">Subscribe करें · Telegram से जुड़ें</div></div>
<script>window.show=(items)=>{const c=document.getElementById('cards');c.innerHTML='';items.forEach((t,i)=>{const e=document.createElement('div');e.className='c';e.innerHTML=t;c.appendChild(e);setTimeout(()=>e.classList.add('on'),150+i*700);});};
window.fin=()=>{document.getElementById('end').style.display='flex';};</script></body></html>"""


def make_short(date, sc, V, d, work):
    from playwright.sync_api import sync_playwright
    import html as _h
    ols = [str(x) for x in d.get("one_liners", [])]
    parts, tot = [], 0.0
    for k in range(len(sc["oneliners"])):
        if tot + V[f"o{k}"][1] > 85 and parts:
            break
        parts.append(k); tot += V[f"o{k}"][1]
    if not parts:
        return None
    per = max(1, round(len(ols) / max(1, len(sc["oneliners"]))))
    ev = []
    scr = Screen(work, vertical=True)
    with sync_playwright() as p:
        b, ctx = scr.launch(p)
        pg = ctx.new_page()
        pg.set_content(SHORT.replace("__DATE__", sc["label"]))
        scr.start(pg)
        t0 = time.monotonic()
        if scr.ok:
            pg.wait_for_timeout(1200)
        ft = flash(pg) - t0 if scr.ok else None
        pg.wait_for_timeout(400)
        for k in parts:
            items = ols[k * per:(k + 1) * per] or ols[:3]
            pg.evaluate("x=>show(x)", [re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", _h.escape(x)) for x in items])
            ev.append((time.monotonic() - t0, V[f"o{k}"][0]))
            pg.wait_for_timeout(int((V[f"o{k}"][1] + 0.4) * 1000))
        pg.evaluate("fin()")
        ev.append((time.monotonic() - t0, V["short_outro"][0]))
        pg.wait_for_timeout(int((V["short_outro"][1] + 1.0) * 1000))
        total = time.monotonic() - t0
        raw = scr.stop(pg)
        ctx.close(); b.close()
    scr.close()
    scut = 0.0
    if ft is not None:
        v = flash_at(raw)
        sh = (v - ft) if v is not None else 0.95
        scut = (v if v is not None else ft + 0.95) + 1.1
        ev = [(t + sh - scut, f) for t, f in ev]
        total += sh - scut
    mix = work / "short_mix.m4a"
    cmd, fl = ["ffmpeg", "-y"], []
    for k, (s0, f) in enumerate(ev):
        cmd += ["-i", str(f)]
        ms = int(s0 * 1000)
        fl.append(f"[{k}:a]aresample=24000,aformat=channel_layouts=mono,adelay={ms}|{ms}[a{k}]")
    fl.append("".join(f"[a{k}]" for k in range(len(ev))) + f"amix=inputs={len(ev)}:normalize=0,apad,atrim=0:{total:.2f}[m]")
    run(cmd + ["-filter_complex", ";".join(fl), "-map", "[m]", "-c:a", "aac", "-b:a", "128k", str(mix)])
    out = work / f"CA-short-{date.isoformat()}.mp4"
    run(["ffmpeg", "-y", "-ss", f"{scut:.3f}", "-i", str(raw), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-vf", "scale=1080:1920,fps=30,format=yuv420p",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy", "-t", f"{total:.2f}", "-movflags", "+faststart", str(out)])
    log(f"short {total:.0f}s")
    return out


# ---------------------------------------------------------------- audio + encode
def build(vid, ev, ticks, pops, total, work, name="class", qsec=QZ, cut=0.0):
    tick, pop = work / f"tick{qsec}.wav", work / "pop.wav"
    # KBC-style soft clock: gentle wooden "tik ... tok" (smooth attack, no click), a little stronger in the last 3 seconds
    run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         f"aevalsrc='(0.16+0.08*gte(t\\,{qsec - 2}))*(sin(2*PI*(560+180*mod(floor(t)\\,2))*t)+0.45*sin(2*PI*140*t))*45*mod(t\\,1)*exp(-45*mod(t\\,1))':s=24000:d={qsec}",
         "-af", "lowpass=f=2500", str(tick)])
    # soft bubble for a new keyword chip
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "aevalsrc='0.10*sin(2*PI*(620+380*t)*t)*60*t*exp(-30*t)':s=24000:d=0.25", "-af", "lowpass=f=2200", str(pop)])
    items = [(s, f, 1.0) for s, f in ev] + [(s, tick, 1.0) for s in ticks] + [(s, pop, 1.0) for s in pops]
    cmd, fl = ["ffmpeg", "-y"], []
    for k, (s, f, v) in enumerate(items):
        cmd += ["-i", str(f)]
        ms = max(0, int(s * 1000))
        fl.append(f"[{k}:a]aresample=24000,aformat=channel_layouts=mono,volume={v},adelay={ms}|{ms}[a{k}]")
    fl.append("".join(f"[a{k}]" for k in range(len(items))) + f"amix=inputs={len(items)}:normalize=0:duration=longest,apad,atrim=0:{total:.2f},loudnorm=I=-16:TP=-2:LRA=11,alimiter=limit=0.8:attack=3:release=60[m]")
    mix = work / "mix.m4a"
    run(cmd + ["-filter_complex", ";".join(fl), "-map", "[m]", "-c:a", "aac", "-b:a", "128k", str(mix)])
    mix2 = work / f"mix_{name}.m4a"
    mix.replace(mix2); mix = mix2
    hq, tgv = work / f"hq_{name}.mp4", work / f"preview_{name}.mp4"
    run(["ffmpeg", "-y", "-ss", f"{cut:.3f}", "-i", str(vid), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-vf", "scale=1920:1080,fps=25,format=yuv420p",
         "-c:v", "libx264", "-preset", "superfast", "-crf", "21", "-g", "50", "-tune", "stillimage", "-c:a", "copy", "-t", f"{total:.2f}", "-movflags", "+faststart", str(hq)])
    kb = max(250, int(47 * 8 * 1024 / max(60, total)) - 70)
    run(["ffmpeg", "-y", "-i", str(hq), "-vf", "scale=1280:720", "-c:v", "libx264", "-preset", "veryfast", "-b:v", f"{kb}k",
         "-maxrate", f"{kb}k", "-bufsize", "2M", "-tune", "stillimage", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", str(tgv)])
    return hq, tgv


# ---------------------------------------------------------------- YouTube
_YT = {}


def _yt_access():
    """Access token for the Current Affairs channel (linked once with the yt-link workflow; token kept on the server)."""
    if _YT.get("t") and time.time() - _YT["at"] < 3000:
        return _YT["t"]
    r = http("GET", f"{SITE}/vfbot/yt_store.php?key=ca", headers={"X-VF-Sig": notify._sig()}, retries=2)
    j = r.json() if r.status_code == 200 else {}
    if not j.get("ok") or not j.get("refresh_token"):
        raise RuntimeError("Current Affairs YouTube channel is not linked yet (run 'Link a YouTube channel')")
    t = http("POST", "https://oauth2.googleapis.com/token", data={"client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
             "refresh_token": j["refresh_token"], "grant_type": "refresh_token"})
    if t.status_code >= 400:
        raise RuntimeError(f"YouTube token error {t.status_code}: {t.text[:200]}")
    _YT.update(t=t.json()["access_token"], at=time.time())
    return _YT["t"]

def yt_upload(path, title, desc, privacy, tags):
    tok = _yt_access()
    meta = {"snippet": {"title": title[:100], "description": desc[:4900], "tags": tags, "categoryId": "27", "defaultLanguage": "hi", "defaultAudioLanguage": "hi"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    r = http("POST", "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
             headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "X-Upload-Content-Type": "video/mp4"}, json=meta, retries=2)
    up = r.headers.get("Location")
    if not up:
        raise RuntimeError(f"YouTube upload start failed {r.status_code}: {r.text[:300]}")
    with open(path, "rb") as f:
        r = http("PUT", up, headers={"Content-Type": "video/mp4"}, data=f, timeout=1800, retries=1)
    vid = r.json().get("id")
    if not vid:
        raise RuntimeError(f"YouTube upload failed {r.status_code}: {r.text[:300]}")
    log("youtube:", vid, privacy)
    return vid


def long_allowed():
    """Videos over 15 minutes need a verified YouTube channel."""
    try:
        r = http("GET", "https://www.googleapis.com/youtube/v3/channels?part=status&mine=true",
                 headers={"Authorization": f"Bearer {_yt_access()}"}, retries=1)
        st = ((r.json().get("items") or [{}])[0].get("status") or {}).get("longUploadsStatus", "")
        log("longUploadsStatus:", st or r.text[:200])
        return st == "allowed"
    except Exception as e:  # noqa: BLE001
        log("long upload check:", e)
        return False


def split_parts(total, chapters, limit=890):
    """Cut points at chapter starts so every part stays under ~15 minutes."""
    cuts, start = [0.0], 0.0
    marks = [c for c, _ in chapters if c > 0] + [total]
    while total - start > limit:
        ok = [m for m in marks if start + 60 < m <= start + limit]
        nxt = ok[-1] if ok else start + limit
        cuts.append(nxt); start = nxt
    return [(cuts[k], cuts[k + 1] if k + 1 < len(cuts) else total) for k in range(len(cuts))]


def yt_texts(date, sc, chapters, part="", kind="class"):
    dl = f"{date.day} {EMON[date.month]} {date.year}"
    title = (f"{dl} Current Affairs{part} | Daily Current Affairs in Hindi | Detail Explanation | Naukari Pakki" if kind == "class" else
             f"{dl} Current Affairs Quiz{part} | {len(sc.get('quiz', []))} Important Questions | Naukari Pakki")
    ch = ""
    if chapters and len(chapters) >= 3:
        ch = "\n\n⏱ Chapters\n" + "\n".join(f"{int(s // 60)}:{int(s % 60):02d} {n}" for s, n in chapters)
    topics = "\n".join(f"{i}. {clean(t.get('title', ''))}" for i, t in enumerate(sc.get("topics", []), 1) if t.get("title"))
    tp = ("\n📌 Topics\n" + topics) if topics else ""
    desc = (f"{dl} का Current Affairs – हर topic teacher की तरह समझाया गया, Static GK, One Liners और Quiz.\n"
            f"📄 Free PDF + Daily Quiz: https://naukaripakki.in/current-affairs/\n📲 Telegram (daily current affairs + job news): https://t.me/Naukaripakki\n"
            f"{tp}{ch}\n\n#CurrentAffairs #DailyCurrentAffairs #CurrentAffairsQuiz #NaukariPakki #UPSC #SSC #UPPSC #Railway")
    tags = ["current affairs", f"{dl} current affairs", "daily current affairs", "current affairs in hindi", "current affairs quiz",
            "naukari pakki", "today current affairs", "gk", "ssc", "upsc", "uppsc", "railway", "static gk"]
    return title, desc, tags


def publish_class(date, sc, out, total, chapters, privacy, work, kind="class"):
    """Uploads the class (one video, or parts under 15 min when the channel is not verified) -> list of (text, url)."""
    if total <= 895 or long_allowed():
        segs = [(0.0, total)]
    else:
        segs = split_parts(total, chapters)
        log("channel not verified for long videos -> parts:", [(round(a), round(b)) for a, b in segs])
    links = []
    for n, (a, b) in enumerate(segs, 1):
        f, part = out, ""
        if len(segs) > 1:
            f = work / f"{kind}_part{n}.mp4"
            run(["ffmpeg", "-y", "-ss", f"{a:.2f}", "-i", str(out), "-t", f"{b - a:.2f}", "-c", "copy", "-movflags", "+faststart", str(f)])
            part = f" (Part {n}/{len(segs)})"
        chs = [(0.0, chapters[0][1])] + [(c - a, nm) for c, nm in chapters if a < c < b] if len(segs) > 1 else chapters
        chs = [c for k, c in enumerate(chs) if k == 0 or c[0] - chs[k - 1][0] >= 10]
        title, desc, tags = yt_texts(date, sc, chs, part, kind)
        vid = yt_upload(f, title, desc, privacy, tags)
        nm = "Detail Explanation" if kind == "class" else "Quiz"
        label = (f"▶️ {nm} देखें" if kind == "class" else "🧠 Quiz Video देखें") if len(segs) == 1 else f"▶️ {nm} – Part {n}/{len(segs)}"
        links.append((label, f"https://youtu.be/{vid}", vid))
    return links


def publish_approved():
    """'Approve' in the bot for job ca-DATE -> the unlisted YouTube video becomes public."""
    files = sorted(VDIR.glob("*.yt.json"))
    if not any(json.loads(f.read_text()).get("privacy") == "unlisted" for f in files):
        return False
    dec = (notify.bot_api("decisions") or {}).get("decisions", {})
    for f in files:
        info = json.loads(f.read_text())
        if info.get("privacy") != "unlisted":
            continue
        st = (dec.get(f"ca-{info['date']}") or {}).get("status")
        if st == "approved":
            tok = _yt_access()
            r = http("PUT", "https://www.googleapis.com/youtube/v3/videos?part=status", headers={"Authorization": f"Bearer {tok}"},
                     json={"id": info["id"], "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}, retries=2)
            if r.status_code >= 300:
                continue
            info["privacy"] = "public"
        elif st == "rejected":
            info["privacy"] = "rejected"
        else:
            continue
        f.write_text(json.dumps(info))
    return True


def channel_post(date, sc, links, short_url, quiz_url, pdf_url):
    vids = [{"text": t, "url": u} for t, u, _ in links] + ([{"text": "⚡ 1 मिनट में One Liners (Short)", "url": short_url}] if short_url else [])
    r = http("POST", f"{SITE}/quizbot/ca_video_post.php", headers={"X-VF-Sig": notify._sig(), "Content-Type": "application/json"},
             data=json.dumps({"label": sc["label"], "videos": vids, "quiz": quiz_url or "", "pdf": pdf_url or ""}, ensure_ascii=False).encode(), timeout=60, retries=2)
    log("telegram channel post:", r.status_code, r.text[:200])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--quiz-only", action="store_true")
    ap.add_argument("--publish-approved", action="store_true")
    ap.add_argument("--upload-file", default="")
    ap.add_argument("--privacy", default="public")
    a = ap.parse_args()
    from factory import notify as _nt
    if _nt.paused("ca"):
        print("paused from Telegram: ca"); return
    if a.publish_approved:
        publish_approved()
        return
    date = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    VDIR.mkdir(parents=True, exist_ok=True)
    saved = VDIR / f"{date.isoformat()}.json"
    if a.upload_file:
        sc = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
        title, desc, tags = yt_texts(date, sc, [])
        vid = yt_upload(a.upload_file, title, desc, a.privacy, tags)
        notify.text(f"▶️ CA Class {date.isoformat()} YouTube पर ({a.privacy}):\nhttps://youtu.be/{vid}", owner_only=True)
        return
    src = ROOT / "ca" / "data" / "daily" / f"{date.isoformat()}.json"
    if not src.exists():
        log("no sheet for", date)
        return
    t_start = time.time()
    d = json.loads(src.read_text(encoding="utf-8"))
    sc = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
    if "quiz_nav" not in sc:                                     # current script format
        sc = make_script(d, date)
    saved.write_text(json.dumps(sc, ensure_ascii=False, indent=1), encoding="utf-8")
    res = upload_quiz(date, sc["quiz"]) if len(sc["quiz"]) >= 5 else {}
    if a.quiz_only:
        return
    work = ROOT / "out" / "ca-video" / date.isoformat()
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / "ca" / "render.py"), str(src), str(work)], check=True)
    media = images(sc, work)
    V = voices(sc, work)
    log("voices ready:", round(sum(x[1] for x in V.values())), "s")
    raw, ev, ticks, pops, total, chapters, cut = record_class(date, sc, V, media, work / f"{date.isoformat()}.html", work)
    hq, tgv = build(raw, ev, ticks, pops, total, work, "class", cut=cut)
    out = work / f"CA-class-{date.isoformat()}.mp4"
    hq.replace(out)
    qout, qtotal, qch, qtgv = None, 0, [], None
    try:
        if os.environ.get("CA_QUIZ_VIDEO") != "1":      # quiz video paused on the owner's request (the website quiz stays)
            raise RuntimeError("quiz video off")
        raw, ev, ticks, pops, qtotal, qch, qcut = record_quiz(date, sc, V, work)
        qhq, qtgv = build(raw, ev, ticks, pops, qtotal, work, "quiz", QZ, qcut)
        qout = work / f"CA-quiz-{date.isoformat()}.mp4"
        qhq.replace(qout)
    except Exception as e:  # noqa: BLE001
        log("quiz video:", e)
    short = None
    try:
        short = make_short(date, sc, V, d, work)
    except Exception as e:  # noqa: BLE001
        log("short error:", e)
    mins = (time.time() - t_start) / 60
    log(f"class {total / 60:.1f} min, quiz {qtotal / 60:.1f} min, made in {mins:.1f} min")
    links, short_url = [], ""
    try:
        links = publish_class(date, sc, out, total, chapters, a.privacy, work, "class")
        if qout:
            links += publish_class(date, sc, qout, qtotal, qch, a.privacy, work, "quiz")
        (VDIR / f"{date.isoformat()}.yt.json").write_text(json.dumps({"id": links[0][2], "ids": [x[2] for x in links], "date": date.isoformat(), "privacy": a.privacy}))
        if short:
            dl = f"{date.day} {EMON[date.month]} {date.year}"
            sid = yt_upload(short, f"{dl} Current Affairs One Liners ⚡ | 1 मिनट में | Naukari Pakki #shorts",
                            f"{dl} के important one liners. पूरा Detail Explanation + Quiz: Naukari Pakki channel पर आज की class देखें.\n"
                            f"{links[0][1] if links else ''}\n📲 https://t.me/Naukaripakki\n#shorts #currentaffairs #onelinergk", a.privacy,
                            ["current affairs shorts", "one liner gk", "naukari pakki", "daily current affairs"])
            short_url = f"https://youtube.com/shorts/{sid}"
    except Exception as e:  # noqa: BLE001
        log("youtube upload error:", e)
    if links and a.privacy == "public":
        try:
            channel_post(date, sc, links, short_url, res.get("url"), res.get("issue"))
        except Exception as e:  # noqa: BLE001
            log("channel post error:", e)
    yt = "\n".join(f"{t}: {u}" for t, u, _ in links) + (f"\n⚡ Short: {short_url}" if short_url else "")
    notify.video(str(tgv), f"🎓 <b>Current Affairs Class – {sc['label']}</b>\nClass {int(total // 60)}:{int(total % 60):02d} · Quiz {int(qtotal // 60)}:{int(qtotal % 60):02d} · बनने में {mins:.0f} मिनट\n"
                           + (f"YouTube ({a.privacy}):\n{yt}" + ("\nTelegram channel पर बटन लग गया." if a.privacy == "public" else "") if links else "⚠️ YouTube upload नहीं हो पाया – log देखें."))

    for f, cap in ((qtgv, f"🧠 <b>Current Affairs Quiz – {sc['label']}</b>"), (short, f"⚡ <b>One Liners Short – {sc['label']}</b>")):
        try:
            if f and Path(f).exists():
                notify.video(str(f), cap)
        except Exception as e:  # noqa: BLE001
            log("bot send error:", e)


if __name__ == "__main__":
    main()
