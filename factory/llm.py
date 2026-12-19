"""Script writing with a free LLM: Gemini (free tier) first, Groq (free tier) as fallback."""
import json
import re

from .common import env, http, log

GEMINI_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-2.5-flash"]
GROQ_MODELS = ["openai/gpt-oss-120b", "llama-3.3-70b-versatile"]


_LIVE_MODELS = None
_ERRS = []


def _models(key):
    """Flash models this key can really use (asks Google once per run, newest first); falls back to the fixed list."""
    global _LIVE_MODELS
    if _LIVE_MODELS is None:
        try:
            r = http("GET", "https://generativelanguage.googleapis.com/v1beta/models", params={"pageSize": 200},
                     headers={"x-goog-api-key": key}, retries=1, timeout=30)
            names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            flash = [n for n in names if "flash" in n and not any(x in n for x in ("image", "tts", "live", "audio", "exp", "preview-0", "thinking"))]
            def ver(n):
                import re as _r
                m = _r.search(r"(\d+(?:\.\d+)?)", n); return float(m.group(1)) if m else 0
            flash.sort(key=lambda n: (-ver(n), "lite" in n, "preview" in n, len(n)))
            _LIVE_MODELS = flash[:6] or GEMINI_MODELS
            log("gemini models:", _LIVE_MODELS)
        except Exception as e:  # noqa: BLE001
            log("gemini model list failed:", e); _LIVE_MODELS = GEMINI_MODELS
    return _LIVE_MODELS


def _gemini(prompt, search=False, json_out=True, fast=False):
    keys = [k for k in ((env("GEMINI_API_KEY_2"), env("GEMINI_API_KEY")) if search else (env("GEMINI_API_KEY"), env("GEMINI_API_KEY_2"))) if k]
    if not keys:
        raise RuntimeError("GEMINI_API_KEY missing")
    last = ""
    models = _models(keys[0])
    for model in (models[:3] if fast else models):
        for key in keys:
            body = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.7}}
            if search:
                body["tools"] = [{"google_search": {}}]        # grounding cannot be combined with JSON mime type
            elif json_out:
                body["generationConfig"]["responseMimeType"] = "application/json"
            try:                                                    # a busy (503) or retired (404) model: just try the next one
                r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                         headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body, retries=1, timeout=(10 if fast else 120))
            except Exception as e:  # noqa: BLE001
                last = f"{model}: {str(e)[:120]}"
                import re as _r
                m = _r.search(r'"message":\s*"([^"]{0,160})', str(e))
                _ERRS.append(f"{model}/k{keys.index(key) + 1}:{(m.group(1) if m else str(e)[-80:])}")
                continue
            if r.status_code >= 400:
                last = f"{model} HTTP {r.status_code} {r.text[:200]}"
                _ERRS.append(f"{model}:{r.status_code}")
                continue
            parts = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
            txt = "".join(p.get("text", "") for p in parts).strip()
            if txt:
                return txt
    raise RuntimeError("gemini failed (" + ", ".join(_ERRS[-8:]) + "): " + last)


def _groq(prompt):
    key = env("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY missing")
    last = ""
    for model in GROQ_MODELS:
        body = {"model": model, "temperature": 0.7, "response_format": {"type": "json_object"}, "max_completion_tokens": 4000,
                "messages": [{"role": "user", "content": prompt + "\nReturn one JSON object."}]}
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"          # else it can spend every token thinking and answer nothing
        r = http("POST", "https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, json=body)
        if r.status_code >= 400:
            last = f"groq {model} HTTP {r.status_code} {r.text[:200]}"; continue
        txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
        if txt:
            return txt
        last = f"groq {model} empty answer"
    raise RuntimeError(last)


def groq_search(prompt):
    """Groq 'compound' models search the web themselves (free tier): grounded facts when Gemini's quota is used up."""
    key = env("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY missing")
    last = ""
    for model in ("groq/compound", "compound-beta", "groq/compound-mini", "compound-beta-mini"):
        try:
            r = http("POST", "https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {key}"}, retries=1, timeout=180,
                     json={"model": model, "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]})
        except Exception as e:  # noqa: BLE001
            last = str(e)[:150]; continue
        if r.status_code >= 400:
            last = f"{model} HTTP {r.status_code} {r.text[:150]}"; log("groq search:", last); continue
        msg = r.json()["choices"][0]["message"]
        txt = (msg.get("content") or "").strip()
        tools = msg.get("executed_tools") or []
        if txt and tools:                                  # only accept answers that really used web search
            return txt
        last = f"{model}: no web search used"
        log("groq search:", last)
    raise RuntimeError("groq search failed: " + last)


def parse_json(txt):
    txt = txt.strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", txt, re.S)
        if not m:
            raise
        return json.loads(m.group(1))


def ask_json(prompt, search=False, fast=False):
    """Returns parsed JSON. With search=True Gemini uses Google Search grounding (for fresh facts). fast=True: live chat (few seconds)."""
    try:
        return parse_json(_gemini(prompt, search=search, fast=fast))
    except Exception as e:  # noqa: BLE001
        log("Gemini failed, trying Groq:", str(e)[:160])
        return parse_json(_groq(prompt))


def ask_text(prompt):
    try:
        return _gemini(prompt, json_out=False)
    except Exception:  # noqa: BLE001
        return parse_json(_groq(prompt + '\nReturn {"text": "..."}')).get("text", "")


def write_script(topic, style, channel, duration, recent_topics, feedback="", previous=None, source=""):
    lang = channel.get("language", "hi")
    words = int(duration * (1.75 if lang == "hi" else 2.3))
    lang_rule = ("Hindi in Devanagari, but keep names, organisations, science/tech terms and numbers in English/Roman "
                 "(e.g. 'ISRO ने Gaganyaan का crew module test किया')") if lang == "hi" else "simple Indian English"
    prompt = f"""You write viral, 100% factual YouTube Shorts / Instagram Reels scripts for "{channel['name']}" ({channel.get('style','')}).
Topic: {topic}
Style: {style}
Target length: about {duration} seconds of voice-over = about {words} words in total. Language of narration and on-screen text: {lang_rule}.

RULES (this is a CINEMATIC study video: real footage, dramatic sound, kinetic text - people must stop scrolling)
- FIRST LINE is a shocking hook (max 9 words): a surprising fact, a "what if", or a mystery question. No greeting, no "दोस्तों".
- DENSE FACTS ONLY: every sentence must carry a new, important fact (what, who, where, how it works, key number, why it matters).
  No filler, no repetition, no long descriptive build-up, no opinions. Keep the flow gripping with short sharp sentences.
- NEVER mention exams, SSC, UPSC, Railway, "exam में आएगा", "याद रखें exam के लिए" or study advice. Just state the facts.
- Every fact must be true and checkable. Never invent numbers, dates, names or quotes. If unsure, leave the detail out.
- {'12 to 16' if duration > 90 else '6 to 9'} scenes. Each scene has:
  "narration": 8-22 words,
  "headline": a punchy on-screen title of max 4 words (e.g. "1,200 किलो का दरवाज़ा", "असली वजह?"),
  "keywords": 1-3 exact words FROM the narration to glow in colour (names, numbers, key terms),
  "image_prompt": an English prompt for ONE photo-real cinematic still that shows exactly this scene (subject, setting, action,
  camera angle, light; e.g. "close-up of an Indian scientist in a clean lab holding a glowing vial, blue rim light, low angle"),
  "sfx": 2-4 English words for the REAL sound you would hear in this scene (e.g. "rocket launch rumble", "laboratory ambience",
  "ocean waves", "crowd cheering", "typing keyboard office", "wind mountains"),
  "visual", "visual2", "visual3": three DIFFERENT English stock-footage searches that SHOW exactly what is being said,
  cinematic and concrete (3-5 words, e.g. "rocket launch slow motion", "aerial dam water spillway", "close up green leaf sunlight",
  "astronaut floating space station"). Use GENERIC things a free stock library surely has (objects, nature, machines, labs, 3D
  animation); never names of people, events, ceremonies, speeches, logos or places with signboards (stock clips of those show wrong
  countries / foreign text). Avoid abstract words (no "concept", "success", "information").
- HARD LENGTH LIMIT: total narration of all scenes together must stay under {words} words (the video must be about {round(duration / 60, 1)} minutes).
- DOCUMENTARY CARDS: give only 2-3 middle scenes a "card" that SHOWS the fact visually (only with true data from the topic/source):
  {{"type":"stat","value":"2 घंटे","label":"में रिज़ल्ट"}} | {{"type":"definition","term":"BK Virus","text":"one-line meaning"}} |
  {{"type":"timeline","title":"...","points":[{{"label":"2019","text":"..."}},...max 4]}} |
  {{"type":"compare","title":"...","items":[{{"label":"पुराना टेस्ट","value":"3 दिन"}},{{"label":"नया टेस्ट","value":"2 घंटे"}}]}} |
  {{"type":"fact","text":"one striking fact, max 14 words"}}.
- VOICE: talk TO the viewer, warm and rhythmic, short punchy lines - but CONTENT FIRST: every line must carry a real, specific fact
  (number, name, place, cause, effect). No filler, no "दोस्तों/सोचिए/अब असली बात सुनिए" type padding, never mention RJ, radio, voice or style.
- The LAST TWO scenes: (1) a quick recap scene with card {{"type":"recap","points":["3 key facts"]}}; (2) a strong closing line with the
  single most important fact to remember, card {{"type":"fact","text":"that fact, max 14 words"}}, then "Follow करें" (no quiz question).
- Do not repeat these recent topics: {', '.join(recent_topics[-30:]) or 'none'}.
- Titles: curiosity + keyword first, no clickbait lies, max 70 characters for YouTube (add " #Shorts" at the end).
- Hashtags: 5-8 relevant to the topic (mix Hindi/English), no banned/irrelevant tags.

Return ONLY JSON:
{{"topic_key":"3-6 english words","hook":"...","scenes":[{{"narration":"...","headline":"...","keywords":["..."],"visual":"...","visual2":"...","visual3":"..."}}],
"title_youtube":"...","description_youtube":"2-3 lines summary + key facts (no links, they are added later)",
"caption_instagram":"2-3 short lines + question to drive comments","caption_facebook":"2-3 short lines",
"hashtags":["#..."],"first_comment":"short question to start discussion","sources":["publication or official site names used"]}}"""
    if source:
        prompt += ("\n\nSOURCE POST (the channel's own news post). Build the whole video ONLY from the facts in it; you may add widely known "
                   "background science (how it works) but no new numbers, names or dates:\n" + source)
    prompt += ("\nVISUAL TIP: for science, prefer searches that return 3D animation, macro, microscope, space or slow-motion footage "
               "(e.g. \"3d animation virus cell\", \"microscope bacteria\", \"dna helix 3d\", \"lab scientist pipette\").")
    if feedback:
        prompt += (f"\n\nOWNER FEEDBACK ON THE PREVIOUS VERSION - follow it exactly (it overrides the rules above where they conflict, "
                   f"except the rule that facts must be true):\n{feedback}\n")
        if previous:
            prompt += "\nPREVIOUS VERSION (improve it, keep what the owner did not ask to change):\n" + json.dumps(
                {k: previous.get(k) for k in ("hook", "scenes", "title_youtube")}, ensure_ascii=False)[:6000]
    if channel.get("visual_source") == "wan":
        prompt += ("\n\nVISUALS ARE AI VIDEO: give every scene an extra field \"video_prompt\": one detailed English sentence for an AI video "
                   "model (who, action, expression, place, camera, light), same characters in every scene as described here: "
                   f"{channel.get('character_bible', '')}. Original characters only, no real people, no brands, no text in the video.")
    data = ask_json(prompt)
    scenes = [s for s in data.get("scenes", []) if str(s.get("narration", "")).strip()]
    for s in scenes:
        s.setdefault("on_screen", s.get("headline", ""))
    _ensure_cards(scenes, source)
    if len(scenes) < 4:
        raise RuntimeError("script has too few scenes")
    data["scenes"] = scenes[:10]
    return data


def _ensure_cards(scenes, source=""):
    """Documentary info-cards are required: ask once more if the script came without them, then fill the end screens."""
    have = [s for s in scenes if isinstance(s.get("card"), dict) and s["card"].get("type")]
    if len(have) < 3:
        listing = "\n".join(f"{i}. {s.get('headline', '')} | {s.get('narration', '')}" for i, s in enumerate(scenes))
        try:
            d = ask_json("For this Hindi science video script, design on-screen documentary INFO CARDS. Use ONLY facts written in the scenes. "
                         "Give 3-5 cards for middle scenes (types: stat {value,label} with a real number, definition {term,text}, "
                         "timeline {title,points:[{label,text}]}, compare {title,items:[{label,value}]}, fact {text}); the second-last scene gets "
                         "{type:'recap',points:[3 short takeaways]} and the last scene {type:'fact',text} with the most important fact. Hindi in Devanagari, English terms in "
                         'Roman. Return ONLY JSON {"cards":[{"scene":index,"card":{"type":"...",...}}]}.\nSCENES:\n' + listing, fast=True)
            for c in d.get("cards", []):
                i = int(c.get("scene", -1))
                if 0 <= i < len(scenes) and isinstance(c.get("card"), dict) and not scenes[i].get("card"):
                    scenes[i]["card"] = c["card"]
        except Exception as e:  # noqa: BLE001
            log("card design failed:", e)
    if len(scenes) >= 3:
        if not (scenes[-2].get("card") or {}).get("type") == "recap":
            pts = [s.get("headline", "") for s in scenes[1:-2] if s.get("headline")][:3]
            if pts:
                scenes[-2]["card"] = {"type": "recap", "points": pts}
        if (scenes[-1].get("card") or {}).get("type") not in ("fact", "stat"):
            scenes[-1]["card"] = {"type": "fact", "text": (scenes[-1].get("headline") or scenes[-1].get("narration", ""))[:90]}
