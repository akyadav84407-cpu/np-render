"""Comment manager for the owner's OWN connected accounts: natural Hinglish replies, never repeated, risky comments flagged."""
import difflib
import html

from . import dateprompt, llm, notify
from .common import env, http, log
from .publish import GRAPH, yt_token

RULES = """You manage comments for "{name}", an Indian exam-preparation channel. Decide for ONE viewer comment.
- action "reply": thanks, praise, simple questions (when is next video, which exam, how to join), doubts you can answer with a
  well-known, certain fact. Reply in natural, warm Hindi-English mix (Devanagari or Roman like the viewer), 1-2 short lines, max 200 chars,
  no emojis spam (max 1). Sometimes (about 1 in 5) add a soft request to subscribe/follow or join {telegram}.
- action "flag": abuse, hate, politics/religion, personal data, complaints, legal/medical/financial questions, anything you are not sure about,
  any factual question whose answer you are not 100% sure of, spam with links.
- action "ignore": only pure spam / bot comments. Short praise like "nice" or emojis still gets a short, varied thank-you reply.
Never copy these earlier replies (write differently): {recent}
Also rate how good / meaningful the comment is: quality 1 (empty, "nice") to 5 (thoughtful question, detailed praise, useful doubt).
Return JSON {{"action":"reply|flag|ignore","quality":1-5,"reply":"text or empty","reason":"short"}}
COMMENT: {comment}"""


def _decide(channel, comment, state):
    recent = " | ".join(state.get("recent_replies", [])[-15:])
    d = llm.ask_json(RULES.format(name=channel["name"], telegram=channel.get("telegram_link", ""), recent=recent, comment=comment[:800]))
    reply = (d.get("reply") or "").strip()[:280]
    if d.get("action") == "reply":
        for old in state.get("recent_replies", [])[-200:]:
            if difflib.SequenceMatcher(None, old, reply).ratio() > 0.8:
                d = llm.ask_json(RULES.format(name=channel["name"], telegram=channel.get("telegram_link", ""),
                                              recent=recent + " | " + reply, comment=comment[:800]) + "\nWrite a DIFFERENT reply.")
                reply = (d.get("reply") or "").strip()[:280]
                break
    try:
        q = int(d.get("quality", 3))
    except (TypeError, ValueError):
        q = 3
    return d.get("action", "flag"), reply, d.get("reason", ""), q


def _handle(channel, state, cid, text, link, send_reply, mode, report):
    """Collects candidates; the best ~30-40% get a reply in finish() (not every comment is answered)."""
    if cid in state.setdefault("replied_comments", []):
        return
    if channel.get("comment_reply_all"):        # personal reply for every comment, written in batches in finish()
        report.setdefault("raw", []).append({"cid": cid, "text": text, "link": link, "send": send_reply, "kind": report.get("kind_of", {}).get(link, "")})
        return
    action, reply, why, quality = _decide(channel, text, state)
    state["replied_comments"].append(cid)
    if action == "reply" and reply:
        report["candidates"].append({"q": quality, "text": text, "reply": reply, "link": link, "send": send_reply})
    elif action == "flag":
        report["flagged"].append(f"⚠️ {html.escape(text[:200])}\n({html.escape(why)}) {link}")


def _finish_all(channel, state, mode, report):
    """Reply-all channels: every normal comment gets its own reply (capped per run; the rest wait for the next run)."""
    raw = report.get("raw", [])[: int(channel.get("comment_reply_cap", 180))]
    recent = state.setdefault("recent_replies", [])
    by_kind = {}
    for c in raw:
        by_kind.setdefault(c["kind"] or "jodi", []).append(c)
    for kind, group in by_kind.items():
        try:
            answers = dateprompt.replies(channel, kind, [c["text"] for c in group], recent)
        except Exception as e:  # noqa: BLE001
            log("batch replies failed:", e); continue
        for c, (action, reply) in zip(group, answers):
            state["replied_comments"].append(c["cid"])
            if action == "skip" or not reply:
                continue
            if mode == "auto":
                try:
                    c["send"](reply); recent.append(reply); report["replied"] += 1
                except Exception as e:  # noqa: BLE001
                    log("reply failed:", e)
            else:
                report["drafts"].append(f"💬 {html.escape(c['text'][:150])}\n↪️ {html.escape(reply)}\n{c['link']}")
    state["replied_comments"] = state["replied_comments"][-40000:]
    state["recent_replies"] = recent[-300:]


def finish(channel, state, mode, report):
    import math
    import random
    if channel.get("comment_reply_all"):
        return _finish_all(channel, state, mode, report)
    rate = float(channel.get("comment_reply_rate", 0.35))
    cands = [c for c in report["candidates"] if c["q"] >= 3]
    cands.sort(key=lambda c: (c["q"], random.random()), reverse=True)
    n = math.ceil(len(cands) * rate) if cands else 0
    for c in cands[:n]:
        if mode == "auto":
            try:
                c["send"](c["reply"])
                state.setdefault("recent_replies", []).append(c["reply"])
                report["replied"] += 1
            except Exception as e:  # noqa: BLE001
                log("reply failed:", e)
        else:
            report["drafts"].append(f"💬 {html.escape(c['text'][:150])}\n↪️ {html.escape(c['reply'])}\n{c['link']}")


def youtube(channel, state, mode, report):
    if not (env("YT_CLIENT_ID") and env(channel["secrets"]["youtube_refresh_token"])):
        return
    tok = yt_token(channel["secrets"]["youtube_refresh_token"]); h = {"Authorization": f"Bearer {tok}"}
    me = http("GET", "https://www.googleapis.com/youtube/v3/channels", params={"part": "id", "mine": "true"}, headers=h).json()
    if not me.get("items"):
        return
    ch_id = me["items"][0]["id"]
    threads, params = [], {"part": "snippet", "allThreadsRelatedToChannelId": ch_id, "maxResults": 100, "order": "time", "moderationStatus": "published"}
    for _ in range(8 if channel.get("comment_reply_all") else 1):
        r = http("GET", "https://www.googleapis.com/youtube/v3/commentThreads", headers=h, params=params).json()
        threads += r.get("items", [])
        if not r.get("nextPageToken"):
            break
        params = dict(params, pageToken=r["nextPageToken"])
    for th in threads:
        top = th["snippet"]["topLevelComment"]
        sn = top["snippet"]
        if sn.get("authorChannelId", {}).get("value") == ch_id or th["snippet"].get("totalReplyCount", 0) > 0:
            continue
        link = f"https://youtube.com/watch?v={sn.get('videoId', '')}&lc={top['id']}"
        if channel.get("comment_reply_all"):
            v = next((v for v in state.get("videos", []) if v.get("published", {}).get("youtube", {}).get("id") == sn.get("videoId")), {})
            report.setdefault("kind_of", {})[link] = (v.get("topic") or "").split()[-1] if v.get("topic") else ""

        def send(text, pid=top["id"]):
            http("POST", "https://www.googleapis.com/youtube/v3/comments?part=snippet", headers=h,
                 json={"snippet": {"parentId": pid, "textOriginal": text}})
        _handle(channel, state, "yt:" + top["id"], sn.get("textOriginal", ""), link, send, mode, report)


def meta(channel, state, mode, report):
    tok = env(channel["secrets"]["meta_token"])
    if not tok:
        return
    items = []
    mine = [v for v in state.get("videos", []) if v.get("channel", channel["key"]) == channel["key"]]
    for v in mine[-40:]:
        p = v.get("published", {})
        vkind = (v.get("topic") or "").split()[-1] if v.get("topic") else ""
        for plat, short in (("instagram", "ig"), ("facebook", "fb")):
            if p.get(plat, {}).get("id"):
                items.append((short, p[plat]["id"], p[plat].get("url", "")))
                report.setdefault("kind_of", {})[p[plat].get("url", "")] = vkind
    pages = 10 if channel.get("comment_reply_all") else 1
    for kind, mid, url in items:
        fields = "id,text,username" if kind == "ig" else "id,message,from"
        data, params = [], {"fields": fields, "limit": 50, "access_token": tok}
        for _ in range(pages):
            r = http("GET", f"{GRAPH}/{mid}/comments", params=params)
            if r.status_code >= 400:
                break
            j = r.json(); data += j.get("data", [])
            after = j.get("paging", {}).get("cursors", {}).get("after")
            if not after or not j.get("paging", {}).get("next"):
                break
            params = dict(params, after=after)
        for c in data:
            text = c.get("text") or c.get("message") or ""
            if not text:
                continue

            def send(reply, cid=c["id"], k=kind):
                path = f"{GRAPH}/{cid}/replies" if k == "ig" else f"{GRAPH}/{cid}/comments"
                http("POST", path, data={"message": reply, "access_token": tok})
            _handle(channel, state, f"{kind}:{c['id']}", text, url, send, mode, report)


def run_all(channels, state):
    for ch in channels.values():
        if not ch.get("enabled"):
            continue
        mode = ch.get("comments_mode", "auto")
        report = {"replied": 0, "drafts": [], "flagged": [], "candidates": []}
        for fn in (youtube, meta):
            try:
                fn(ch, state, mode, report)
            except Exception as e:  # noqa: BLE001
                log(f"comments {fn.__name__} error:", e)
        finish(ch, state, mode, report)
        log(f"[{ch['key']}] comments: replied {report['replied']}, drafts {len(report['drafts'])}, flagged {len(report['flagged'])}")
        if report["drafts"] or report["flagged"]:
            msg = f"<b>{html.escape(ch['name'])} – comments</b>\n"
            if report["drafts"]:
                msg += "\n<b>Suggested replies (approve mode, not posted):</b>\n" + "\n\n".join(report["drafts"][:10])
            if report["flagged"]:
                msg += "\n\n<b>Needs your attention:</b>\n" + "\n\n".join(report["flagged"][:10])
            notify.text(msg)
