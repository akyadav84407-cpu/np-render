"""Daily trend research: what is going viral in India today on YouTube / Instagram / Facebook, with evidence.

Signals (all official or public):
- YouTube "Trending" chart for India (videos.list chart=mostPopular, regionCode=IN) - needs YT_API_KEY or the OAuth token
- Google Trends daily trending searches India (public RSS)
- Google News top stories India (public RSS)
- Gemini with Google Search grounding: "what is viral on Instagram Reels / Facebook in India today" (cross-check)
The LLM then picks 5 topics that are big right now AND safe to cover (true, not hateful, not exploiting tragedies), with the
evidence, best platform, angle and hook. The top one is turned into a video the same morning for approval.
"""
import xml.etree.ElementTree as ET

from . import llm
from .common import env, http, log


def youtube_trending(n=25):
    key = env("YT_API_KEY")
    if not key:
        return []
    r = http("GET", "https://www.googleapis.com/youtube/v3/videos", params={
        "key": key, "part": "snippet,statistics", "chart": "mostPopular", "regionCode": "IN", "maxResults": n})
    out = []
    for v in r.json().get("items", []):
        out.append(f"[YouTube trending #{len(out) + 1}] {v['snippet']['title'][:110]} | views {v.get('statistics', {}).get('viewCount', '?')}")
    return out


def _rss(url, label, n=15):
    try:
        root = ET.fromstring(http("GET", url, retries=2, timeout=30).content)
        out = []
        for it in root.iter("item"):
            t = it.findtext("title") or ""
            traffic = it.findtext("{https://trends.google.com/trending/rss}approx_traffic") or ""
            out.append(f"[{label}] {t[:120]}" + (f" | searches {traffic}" if traffic else ""))
            if len(out) >= n:
                break
        return out
    except Exception as e:  # noqa: BLE001
        log(label, "error:", e)
        return []


def research(channel, recent_topics):
    signals = youtube_trending()
    signals += _rss("https://trends.google.com/trending/rss?geo=IN", "Google Trends India")
    signals += _rss("https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en", "Google News India")
    social = ""
    try:
        social = llm._gemini("Using Google Search, list 8 topics, sounds or formats that are going viral on Instagram Reels and Facebook Reels "
                             "in India in the last 48 hours, each with one line of evidence (what/where). Plain text.", search=True, json_out=False)
    except Exception as e:  # noqa: BLE001
        log("social trends search failed:", e)
    focus = channel.get("trend_focus", "anything big in India today that a wide audience cares about")
    prompt = f"""You are a viral content strategist for "{channel['name']}". Focus: {focus}.
From ONLY the signals below, pick the 5 best topics to make a 45-60 second Short/Reel about TODAY so it can go viral.
Rules: must be genuinely big right now (several signals or very high numbers), facts must be verifiable, no hate, no defamation,
no misinformation, no exploiting deaths/tragedies, no explicit content, nothing that copies another creator's video. Politics only
as neutral facts. Skip anything in: {', '.join(recent_topics[-30:])}.
SIGNALS:
{chr(10).join(signals[:70])}
SOCIAL MEDIA SEARCH:
{social[:3000]}
Return JSON {{"topics":[{{"topic":"short Hinglish topic","why_now":"evidence in one line (which signals, numbers)",
"best_platform":"youtube|instagram|facebook|all","angle":"our unique angle (explain / facts / what it means for you)",
"hook":"first line max 10 words","style":"format to use","score":1-10}}]}} sorted best first."""
    data = llm.ask_json(prompt)
    topics = [t for t in data.get("topics", []) if t.get("topic")]
    return topics[:5], len(signals)
