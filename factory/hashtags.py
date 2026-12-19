"""Hashtags chosen from real data, per platform rules (not random).

Platform rules used (2025-26):
- Instagram: hard limit 5 hashtags per Reel; hashtags help topic search/classification, not raw reach -> 3-5 specific, relevant tags.
- YouTube: the first 3 hashtags of the description show above the title; more than 60 hashtags makes YouTube ignore all of them ->
  #Shorts + 2 topic tags in the description, plus keyword "tags" from top-performing videos on the same topic.
- Facebook: 2-3 relevant hashtags.

Data sources: YouTube Data API search (top viewed Indian videos on the topic in the last 30 days -> their tags/hashtags weighted by
views), Instagram Hashtag Search API (engagement of top posts of each candidate tag, max 30 new tags per 7 days), and the script
writer's own candidates as fallback.
"""
import collections
import datetime as dt
import re

from .common import GRAPH_URL, env, http, log


def _norm(t):
    t = re.sub(r"[^\wऀ-ॿ]", "", str(t).lstrip("#"))
    return t if 2 < len(t) <= 30 else ""


def youtube_research(query):
    """Returns (hashtag_scores, keyword_tags) from the most viewed recent Indian videos on the topic."""
    key = env("YT_API_KEY")
    if not key:
        return {}, []
    after = (dt.datetime.utcnow() - dt.timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = http("GET", "https://www.googleapis.com/youtube/v3/search", params={
        "key": key, "part": "id", "q": query, "type": "video", "regionCode": "IN", "relevanceLanguage": "hi",
        "order": "viewCount", "publishedAfter": after, "maxResults": 25, "videoDuration": "short"})
    ids = [i["id"]["videoId"] for i in r.json().get("items", []) if i.get("id", {}).get("videoId")]
    if not ids:
        return {}, []
    v = http("GET", "https://www.googleapis.com/youtube/v3/videos", params={"key": key, "part": "snippet,statistics", "id": ",".join(ids)}).json()
    tags_w, kw_w = collections.Counter(), collections.Counter()
    for it in v.get("items", []):
        views = int(it.get("statistics", {}).get("viewCount", 0))
        w = max(1.0, views ** 0.5)                       # big videos count more, but do not swamp everything
        sn = it.get("snippet", {})
        for h in re.findall(r"#([\wऀ-ॿ]+)", sn.get("title", "") + " " + sn.get("description", "")):
            if _norm(h):
                tags_w[_norm(h).lower()] += w
        for t in sn.get("tags", [])[:20]:
            if len(t) <= 40:
                kw_w[t.lower()] += w
    return dict(tags_w), [k for k, _ in kw_w.most_common(15)]


def instagram_scores(ch, candidates, state):
    """Average engagement of top posts per hashtag (respects the 30 new tags / 7 days API limit)."""
    tok, ig = env(ch["secrets"].get("meta_token", "")), env(ch["secrets"].get("instagram_user_id", ""))
    if not tok or not ig:
        return {}
    used = state.setdefault("ig_tag_lookups", [])
    week = (dt.date.today() - dt.timedelta(days=7)).isoformat()
    used[:] = [u for u in used if u["d"] >= week]
    known = {u["t"] for u in used}
    out = {}
    for t in candidates:
        if t not in known and len(known) >= 28:
            continue
        try:
            r = http("GET", f"{GRAPH_URL}/ig_hashtag_search", params={"user_id": ig, "q": t, "access_token": tok}).json()
            hid = (r.get("data") or [{}])[0].get("id")
            if t not in known:
                used.append({"t": t, "d": dt.date.today().isoformat()}); known.add(t)
            if not hid:
                continue
            m = http("GET", f"{GRAPH_URL}/{hid}/top_media", params={"user_id": ig, "fields": "like_count,comments_count", "limit": 25, "access_token": tok}).json()
            eng = [x.get("like_count", 0) + 3 * x.get("comments_count", 0) for x in m.get("data", [])]
            if eng:
                out[t] = sum(eng) / len(eng)
        except Exception as e:  # noqa: BLE001
            log("ig hashtag:", e)
    return out


def choose(ch, script, topic, state):
    """Returns {'instagram': [...5], 'youtube': [...3], 'facebook': [...3], 'yt_tags': [...]} with leading '#'."""
    cands = [_norm(h).lower() for h in script.get("hashtags", []) if _norm(h)]
    yt_scores, yt_kw = {}, []
    try:
        yt_scores, yt_kw = youtube_research(script.get("topic_key") or topic)
    except Exception as e:  # noqa: BLE001
        log("yt hashtag research:", e)
    # relevance first: keep researched tags that share a word with the topic/script candidates, plus the writer's candidates
    topic_words = set(re.findall(r"[\wऀ-ॿ]{3,}", (topic + " " + script.get("topic_key", "")).lower()))
    researched = [t for t, _ in sorted(yt_scores.items(), key=lambda x: -x[1]) if any(w in t for w in topic_words) or t in cands][:8]
    pool = list(dict.fromkeys(researched + cands))
    ig = instagram_scores(ch, pool[:10], state) if pool else {}
    def rank(lst, scores):
        return sorted(lst, key=lambda t: -(scores.get(t, 0) + (1 if t in cands else 0)))
    ig_pick = rank(pool, ig)
    # Instagram: mix 1-2 strongest (by measured engagement) + specific ones; never generic tags like #reels/#viral/#explore
    banned = {"reels", "viral", "explore", "trending", "fyp", "foryou", "instagood", "shorts"}
    ig_final = [t for t in ig_pick if t not in banned][:5]
    yt_final = ["shorts"] + [t for t in rank(pool, yt_scores) if t not in banned][:2]
    fb_final = [t for t in ig_pick if t not in banned][:3]
    return {"instagram": ["#" + t for t in ig_final], "youtube": ["#" + t for t in yt_final], "facebook": ["#" + t for t in fb_final],
            "yt_tags": (yt_kw + [t for t in pool])[:15]}
