import json
"""Official-API publishing: YouTube (Data API v3), Instagram Reels and Facebook Page Reels (Graph API, resumable upload)."""
import os
import time

from .common import GRAPH_URL as GRAPH, env, http, log


def _texts(job, channel, platform):
    s = job["script"]
    researched = (job.get("tags") or {}).get(platform)
    tags = " ".join(researched if researched else s.get("hashtags", [])[:5 if platform == "instagram" else 3])
    tg = channel.get("telegram_link", "")
    if platform == "youtube":
        title = (s.get("title_youtube") or job["topic"])[:95]
        if "#shorts" not in title.lower():
            title = (title[:86] + " #Shorts")
        desc = (f"{tags}\n{s.get('description_youtube', '')}\n\n📲 Daily free quiz + current affairs: {tg}\n🌐 {channel.get('website', '')}")
        if job.get("credits"):
            desc += "\n\nStock footage: " + ", ".join(job["credits"][:6])
        return title, desc[:4900]
    if platform == "instagram":
        return None, f"{s.get('caption_instagram', '')}\n\n📲 Telegram: link in bio\n{tags}"[:2150]
    return None, f"{s.get('caption_facebook', '')}\n\n📲 Daily quiz: {tg}\n{tags}"[:5000]


# ------------------------------------------------------------------ YouTube
_SERVER_RT = {}


def server_refresh(key):
    """Refresh token kept on naukaripakki.in/vfbot (channels linked with the 'Link a YouTube channel' workflow)."""
    if not key or not env("VF_BOT_TOKEN"):
        return ""
    if key not in _SERVER_RT:
        from .notify import _sig, bot_url
        try:
            j = http("GET", bot_url() + "yt_store.php?key=" + key, headers={"X-VF-Sig": _sig()}).json()
            _SERVER_RT[key] = j.get("refresh_token", "") if j.get("ok") else ""
        except Exception as e:  # noqa: BLE001
            log("server token read failed:", e); _SERVER_RT[key] = ""
    return _SERVER_RT[key]


def yt_refresh(channel_or_name):
    if isinstance(channel_or_name, str):
        return env(channel_or_name)
    s = channel_or_name.get("secrets", {})
    return env(s.get("youtube_refresh_token", "")) or server_refresh(s.get("youtube_server_key", ""))


def yt_token(refresh_secret_name):
    """refresh_secret_name: a GitHub secret name, or the channel dict (secret first, then the server token store)."""
    r = http("POST", "https://oauth2.googleapis.com/token", data={
        "client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
        "refresh_token": yt_refresh(refresh_secret_name), "grant_type": "refresh_token"})
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube token error {r.status_code}: {r.text[:200]}")
    return r.json()["access_token"]


def youtube(job, channel, public):
    tok = yt_token(channel)
    title, desc = _texts(job, channel, "youtube")
    meta = {"snippet": {"title": title, "description": desc, "categoryId": "27", "defaultLanguage": channel.get("language", "hi"),
                        "tags": ((job.get("tags") or {}).get("yt_tags") or [t.lstrip("#") for t in job["script"].get("hashtags", [])])[:15]},
            "status": {"privacyStatus": "public" if public else "private", "selfDeclaredMadeForKids": bool(channel.get("made_for_kids")),
                       "containsSyntheticMedia": bool(channel.get("ai_disclosure"))}}
    if job.get("publish_at"):                       # scheduled premiere time (link is known now, video goes public at that time)
        meta["status"]["privacyStatus"] = "private"; meta["status"]["publishAt"] = job["publish_at"]; public = False
    size = os.path.getsize(job["video"])
    r = http("POST", "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
             headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                      "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)}, json=meta)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube init {r.status_code}: {r.text[:300]}")
    with open(job["video"], "rb") as f:
        r = http("PUT", r.headers["Location"], headers={"Authorization": f"Bearer {tok}", "Content-Type": "video/mp4"}, data=f, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"YouTube upload {r.status_code}: {r.text[:300]}")
    vid = r.json()["id"]
    if public and job["script"].get("first_comment"):
        try:
            http("POST", "https://www.googleapis.com/youtube/v3/commentThreads?part=snippet", headers={"Authorization": f"Bearer {tok}"},
                 json={"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": job["script"]["first_comment"]}}}})
        except Exception as e:  # noqa: BLE001
            log("first comment failed:", e)
    if job["script"].get("srt"):
        try:
            captions(tok, vid, job["script"]["srt"], channel.get("language", "hi"))
        except Exception as e:  # noqa: BLE001
            log("captions failed:", e)
    return {"id": vid, "url": f"https://youtube.com/shorts/{vid}"}


def captions(tok, vid, srt, lang="hi"):
    """Uploads the subtitle track (helps search + viewers who watch without sound)."""
    import uuid
    b = uuid.uuid4().hex
    meta = json.dumps({"snippet": {"videoId": vid, "language": lang, "name": "Hindi", "isDraft": False}})
    body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n--{b}\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n{srt}\r\n--{b}--\r\n").encode("utf-8")
    r = http("POST", "https://www.googleapis.com/upload/youtube/v3/captions?uploadType=multipart&part=snippet",
             headers={"Authorization": f"Bearer {tok}", "Content-Type": f"multipart/related; boundary={b}"}, data=body)
    log("captions:", r.status_code, r.text[:120])


def comment(channel, vid, text):
    tok = yt_token(channel["secrets"]["youtube_refresh_token"])
    r = http("POST", "https://www.googleapis.com/youtube/v3/commentThreads?part=snippet", headers={"Authorization": f"Bearer {tok}"},
             json={"snippet": {"videoId": vid, "topLevelComment": {"snippet": {"textOriginal": text}}}})
    return r.status_code < 400


# ------------------------------------------------------------------ Instagram Reels
def instagram(job, channel):
    tok = env(channel["secrets"]["meta_token"]); ig = env(channel["secrets"]["instagram_user_id"])
    if not tok or not ig:
        raise RuntimeError("Instagram not configured")
    _, caption = _texts(job, channel, "instagram")
    r = http("POST", f"{GRAPH}/{ig}/media", data={"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                                                 "share_to_feed": "true", "access_token": tok})
    if r.status_code >= 400:
        raise RuntimeError(f"IG container {r.status_code}: {r.text[:300]}")
    cid, uri = r.json()["id"], r.json()["uri"]
    size = os.path.getsize(job["video"])
    with open(job["video"], "rb") as f:
        r = http("POST", uri, headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)}, data=f, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"IG upload {r.status_code}: {r.text[:300]}")
    for _ in range(60):
        st = http("GET", f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") == "ERROR":
            raise RuntimeError(f"IG processing error: {st}")
        time.sleep(10)
    r = http("POST", f"{GRAPH}/{ig}/media_publish", data={"creation_id": cid, "access_token": tok})
    if r.status_code >= 400:
        raise RuntimeError(f"IG publish {r.status_code}: {r.text[:300]}")
    mid = r.json()["id"]
    link = http("GET", f"{GRAPH}/{mid}", params={"fields": "permalink", "access_token": tok}).json().get("permalink", "")
    return {"id": mid, "url": link}


# ------------------------------------------------------------------ Facebook Page Reels
def facebook(job, channel):
    tok = env(channel["secrets"]["meta_token"]); page = env(channel["secrets"]["facebook_page_id"])
    if not tok or not page:
        raise RuntimeError("Facebook not configured")
    _, desc = _texts(job, channel, "facebook")
    r = http("POST", f"{GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": tok})
    if r.status_code >= 400:
        raise RuntimeError(f"FB start {r.status_code}: {r.text[:300]}")
    vid, url = r.json()["video_id"], r.json()["upload_url"]
    size = os.path.getsize(job["video"])
    with open(job["video"], "rb") as f:
        r = http("POST", url, headers={"Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)}, data=f, timeout=900)
    if r.status_code >= 400:
        raise RuntimeError(f"FB upload {r.status_code}: {r.text[:300]}")
    r = http("POST", f"{GRAPH}/{page}/video_reels", data={"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
                                                          "description": desc, "access_token": tok})
    if r.status_code >= 400:
        raise RuntimeError(f"FB finish {r.status_code}: {r.text[:300]}")
    return {"id": vid, "url": f"https://www.facebook.com/reel/{vid}"}


def publish_one(job, channel, name):
    """Publishes on ONE platform (each platform has its own best time)."""
    if name == "youtube":
        return youtube(job, channel, True)
    return instagram(job, channel) if name == "instagram" else facebook(job, channel)


def ready(channel, name):
    s = channel["secrets"]
    return {"youtube": lambda: bool(env("YT_CLIENT_ID") and yt_refresh(channel)),
            "instagram": lambda: bool(env(s.get("meta_token", "")) and env(s.get("instagram_user_id", ""))),
            "facebook": lambda: bool(env(s.get("meta_token", "")) and env(s.get("facebook_page_id", "")))}[name]()


def targets(chans):
    """Every channel that has at least one platform connected (keys present) -> list for the bot's 'Dusra channel' buttons."""
    out = []
    for ch in chans.values():
        plats = [p for p in ("youtube", "instagram", "facebook") if ch.get("platforms", {}).get(p) and ready(ch, p)]
        if plats:
            name = ch.get("name", ch["key"])
            if "youtube" in plats:                      # show the real YouTube channel title in the buttons
                try:
                    it = http("GET", "https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                              headers={"Authorization": f"Bearer {yt_token(ch)}"}, retries=1).json().get("items") or []
                    if it and it[0]["snippet"]["title"].strip():
                        name = it[0]["snippet"]["title"].strip()
                except Exception as e:  # noqa: BLE001
                    log("channel title read failed:", e)
            out.append({"key": ch["key"], "name": name, "platforms": plats})
    return out


def publish_all(job, channel, public=True):
    """Publishes an APPROVED video publicly on every enabled platform (public=False: YouTube private only, for tests)."""
    out = {}
    plats = channel.get("platforms", {})
    steps = [("youtube", lambda: youtube(job, channel, public))]
    if public:
        steps += [("instagram", lambda: instagram(job, channel)), ("facebook", lambda: facebook(job, channel))]
    ready = {"youtube": bool(env("YT_CLIENT_ID") and env(channel["secrets"]["youtube_refresh_token"])),
             "instagram": bool(env(channel["secrets"]["meta_token"]) and env(channel["secrets"]["instagram_user_id"])),
             "facebook": bool(env(channel["secrets"]["meta_token"]) and env(channel["secrets"]["facebook_page_id"]))}
    for name, fn in steps:
        if not plats.get(name):
            continue
        if not ready[name]:
            out[name] = {"skipped": "keys not added yet"}
            continue
        try:
            out[name] = fn()
            log(f"published on {name}: {out[name].get('url')}")
        except Exception as e:  # noqa: BLE001
            out[name] = {"error": str(e)[:300]}
            log(f"{name} failed:", e)
    return out
