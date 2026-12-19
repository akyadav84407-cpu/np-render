"""Daily "date + comment karo, reply milega" videos (Jodi / Aaj ka din) and their personal comment replies.

The video is written from fixed, tested templates (no AI cost, never fails); a change request from the approval bot is applied by
the AI on top of the template. Every reply is warm and always positive, for entertainment only (the disclaimer is in the video
and the captions), never predicts anything bad, never asks for personal data, and never guesses the viewer's gender: it speaks
about "aapke partner" unless the viewer said it themselves (e.g. "main ladki hoon", "boy", "meri girlfriend").
"""
import datetime as dt
import json
import random

from . import llm

MONTHS_HI = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
DAYS_HI = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]

KINDS = {
    "jodi": {
        "ask": "comment में अपने नाम का पहला अक्षर और अपने partner या जिसे आप पसंद करते हैं, उसके नाम का पहला अक्षर लिखिए",
        "example": "जैसे: R ❤️ S", "say": "जैसे R और S",
        "promise": "आपकी जोड़ी कैसी रहेगी और आगे का future कैसा होगा, वो आपको reply में मिलेगा",
        "screen": ["अपना अक्षर ❤️ उनका अक्षर", "जैसे: R ❤️ S", "जोड़ी का future 🔮", "Reply पक्का आएगा ✅"],
        "visuals": ["couple silhouette sunset", "romantic city lights night", "two hands heart shape", "starry night sky"],
        "title": "{d} – अपना और उनका पहला अक्षर लिखो ❤️ जोड़ी कैसी रहेगी? #Shorts",
        "tags": ["#jodi", "#namejodi", "#lovecalculator", "#rashifal", "#shayari", "#love", "#trending"],
    },
    "aaj_ka_din": {
        "ask": "comment में बस अपना नाम लिखिए",
        "example": "जैसे: Priya, Rahul, Aman", "say": "जैसे प्रिया, राहुल या अमन",
        "promise": "आज आपका दिन कैसा रहेगा, आपके नाम के हिसाब से 2-3 line में reply में मिलेगा",
        "screen": ["अपना नाम लिखो ✍️", "जैसे: Priya, Rahul", "आज का दिन कैसा? 🌞", "Reply पक्का आएगा ✅"],
        "visuals": ["sunrise golden sky", "morning sun rays clouds", "happy person sunrise", "flowers morning light"],
        "title": "{d} – अपना नाम लिखो, आज का दिन कैसा रहेगा? 🌞 #Shorts",
        "tags": ["#aajkadin", "#rashifal", "#horoscope", "#naamrashifal", "#positivevibes", "#dailyrashifal", "#trending"],
    },
    "naam_secret": {
        "ask": "comment में अपना नाम लिखिए", "say": "जैसे अंजलि, विकास या सोनू",
        "example": "जैसे: Anjali, Vikas, Sonu",
        "promise": "आपके नाम में छुपी आपकी सबसे बड़ी खूबी क्या है, वो reply में मिलेगी",
        "screen": ["अपना नाम लिखो ✍️", "जैसे: Anjali, Vikas", "नाम की छुपी खूबी 💎", "Reply पक्का आएगा ✅"],
        "visuals": ["sparkle bokeh lights", "golden glitter slow motion", "night sky stars", "sunlight through leaves"],
        "title": "{d} – अपना नाम लिखो, आपके नाम का secret 💎 #Shorts",
        "tags": ["#naamkasecret", "#namemeaning", "#rashifal", "#positivevibes", "#trending", "#comment"],
    },
    "lucky": {
        "ask": "comment में अपने नाम का पहला अक्षर लिखिए", "say": "जैसे A, R या S",
        "example": "जैसे: A, R, S",
        "promise": "इस हफ़्ते का आपका lucky रंग, lucky number और एक खुशखबरी reply में मिलेगी",
        "screen": ["नाम का पहला अक्षर ✍️", "जैसे: A, R, S", "Lucky रंग + number 🍀", "Reply पक्का आएगा ✅"],
        "visuals": ["four leaf clover", "colorful flowers field", "rainbow sky", "golden coins bokeh"],
        "title": "{d} – पहला अक्षर लिखो, इस हफ़्ते का lucky रंग और number 🍀 #Shorts",
        "tags": ["#luckynumber", "#luckycolour", "#rashifal", "#weeklyrashifal", "#trending", "#comment"],
    },
    "special": {
        "ask": "comment में अपना नाम और जिसे आप पसंद करते हैं उसका पहला अक्षर लिखिए",
        "example": "जैसे: Rahul ❤️ S", "say": "जैसे राहुल और S",
        "promise": "इस हफ़्ते आपकी जोड़ी और आपकी किस्मत, दोनों का हाल reply में मिलेगा",
        "screen": ["नाम ❤️ उनका अक्षर", "जैसे: Rahul ❤️ S", "जोड़ी + हफ़्ता 🔮", "Reply पक्का आएगा ✅"],
        "visuals": ["couple walking beach sunset", "night sky shooting star", "candle light warm", "city lights bokeh"],
        "title": "{d} – Sunday Special: नाम + उनका अक्षर लिखो ❤️ #Shorts",
        "tags": ["#jodi", "#weeklyrashifal", "#lovejodi", "#rashifal", "#sundayspecial", "#trending"],
    },
}


def kind_for(channel, date):
    rot = channel.get("prompt_rotation") or ["jodi", "aaj_ka_din"]
    return rot[dt.date.fromisoformat(date).weekday() % len(rot)]


def idea(channel, date, version=1):
    k = kind_for(channel, date)
    return {"id": f"dp-{date}-{k}", "channel": channel["key"], "topic": f"{date} {k}", "style": "date_prompt", "date": date,
            "prompt_kind": k, "variant": str(version), "duration_sec": str(channel.get("duration_sec", 15)), "status": "pending"}


def script(channel, idea_row, feedback="", previous=None):
    date = idea_row["date"]; k = idea_row.get("prompt_kind", "jodi"); t = KINDS[k]
    d = dt.date.fromisoformat(date)
    dlabel = f"{d.day} {MONTHS_HI[d.month - 1]}"
    rnd = random.Random(f"{date}-{idea_row.get('variant', '1')}")
    openers = [f"आज {dlabel}, {DAYS_HI[d.weekday()]} है ✨", f"{dlabel} का special ✨", f"आज {dlabel} है, और आज का सवाल आपके लिए ✨"]
    follow = ["Follow करके comment कीजिए, reply पक्का आएगा।", "बस follow कीजिए और comment कीजिए, जवाब ज़रूर मिलेगा।"]
    disc = channel.get("disclaimer", "✨ Sirf manoranjan ke liye")
    scenes = [
        {"narration": rnd.choice(openers), "on_screen": f"📅 {dlabel}", "visual": rnd.choice(t["visuals"])},
        {"narration": t["ask"] + "।", "on_screen": t["screen"][0], "visual": rnd.choice(t["visuals"])},
        {"narration": t["say"] + "।", "on_screen": t["screen"][1], "visual": rnd.choice(t["visuals"])},
        {"narration": t["promise"] + "।", "on_screen": t["screen"][2], "visual": rnd.choice(t["visuals"])},
        {"narration": rnd.choice(follow), "on_screen": t["screen"][3], "visual": rnd.choice(t["visuals"])},
        {"narration": "ये सब सिर्फ़ मनोरंजन के लिए है, तो मज़े लीजिए और positive रहिए!", "on_screen": disc, "visual": rnd.choice(t["visuals"])},
    ]
    data = {
        "topic_key": f"date prompt {k} {date}", "hook": f"📅 {dlabel}", "scenes": scenes,
        "title_youtube": t["title"].format(d=dlabel)[:95],
        "description_youtube": f"{dlabel}: {t['ask']}. {t['promise']}.\n{disc}",
        "caption_instagram": f"📅 {dlabel}\n{t['ask']} 👇\n{t['example']}\n{t['promise']} ✅\n{disc}",
        "caption_facebook": f"📅 {dlabel} – {t['ask']} 👇 {t['example']}\n{disc}",
        "hashtags": t["tags"], "first_comment": f"{t['example']} 👈 ऐसे लिखिए, reply पक्का आएगा ✨", "sources": [],
    }
    if feedback:
        prompt = ("Rewrite this short Hindi Instagram/YouTube Short script exactly as the owner asks. Keep the same JSON keys, 4-6 scenes, "
                  "keep it warm and positive, keep the date and the comment instruction, never promise anything bad or real-life guarantees, "
                  f"keep the disclaimer '{disc}' in captions.\nOWNER FEEDBACK: {feedback}\nSCRIPT:\n" + json.dumps(data, ensure_ascii=False))
        new = llm.ask_json(prompt)
        if len([s for s in new.get("scenes", []) if str(s.get("narration", "")).strip()]) >= 4:
            data.update({k2: v for k2, v in new.items() if k2 in data})
    return data


REPLY_RULES = """You reply to Instagram/YouTube comments for "{name}", a fun daily channel. Today's video asked: {ask}
For EACH comment below write ONE personal reply in simple Hindi (Devanagari, a few English words are fine), 2-3 short lines, max 230 characters,
1-2 fitting emojis. Rules:
- ALWAYS positive and warm, for entertainment only. Never predict anything bad (no breakup, illness, accident, loss, death), never give money,
  health, legal or exam-result guarantees, never mention caste/religion, never ask for personal details.
- Use the letters / name the viewer wrote. NAAM SECRET: one hidden strength of the person and one happy line about it.
  LUCKY: a lucky colour, a lucky number (1-9) and one small good-news line for this week. JODI: say how the two letters match (e.g. "R ❤️ S – दोस्ती से शुरू होकर मज़बूत रिश्ता…"), one line about
  the partner's nature and one hopeful line about their future together. AAJ KA DIN: 2-3 lines about how today will go (mood, work/study, a
  small happy moment, a lucky colour or tip).
- Do NOT guess the viewer's gender. Say "आपके partner" / "आप दोनों" unless the comment itself says it (e.g. "main ladki hoon", "boy", "meri girlfriend").
- Every reply must be different from the others and from these earlier ones: {recent}
- action "skip" for comments that are spam, abusive, sexual, about self-harm or crime, look like a child talking about romance, or have no
  name/letter to work with (for those write a short friendly "{ask_short}" nudge as reply and action "nudge" instead, unless spam/abusive).
Return JSON {{"replies":[{{"i":index,"action":"reply|nudge|skip","reply":"text"}}]}}
COMMENTS:
{items}"""


def replies(channel, kind, comments, recent):
    """comments: list of str. Returns list of (action, reply) in the same order. One AI call per 20 comments (cheap)."""
    t = KINDS.get(kind, KINDS["jodi"])
    out = [("skip", "")] * len(comments)
    for start in range(0, len(comments), 20):
        batch = comments[start:start + 20]
        items = "\n".join(f"{i}. {c[:300]}" for i, c in enumerate(batch))
        d = llm.ask_json(REPLY_RULES.format(name=channel["name"], ask=t["ask"], ask_short=t["example"] + " ऐसे लिखिए 😊",
                                            recent=" | ".join(recent[-10:]), items=items))
        for r in d.get("replies", []):
            try:
                i = int(r.get("i"))
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(batch) and r.get("action") in ("reply", "nudge") and (r.get("reply") or "").strip():
                out[start + i] = (r["action"], r["reply"].strip()[:280])
    return out
