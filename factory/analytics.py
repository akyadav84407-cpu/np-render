"""Reads real results of published posts (24-72 h after posting) and feeds the timing optimizer and daily count."""
import datetime as dt

from . import timing
from .common import GRAPH_URL, env, http, log

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _yt_views(ch, ids):
    from .publish import yt_token
    if not ids or not (env("YT_CLIENT_ID") and env(ch["secrets"]["youtube_refresh_token"])):
        return {}
    tok = yt_token(ch["secrets"]["youtube_refresh_token"])
    r = http("GET", "https://www.googleapis.com/youtube/v3/videos", headers={"Authorization": f"Bearer {tok}"},
             params={"part": "statistics", "id": ",".join(ids[:50])})
    return {v["id"]: int(v["statistics"].get("viewCount", 0)) for v in r.json().get("items", [])}


def _ig_views(ch, mid):
    tok = env(ch["secrets"]["meta_token"])
    r = http("GET", f"{GRAPH_URL}/{mid}/insights", params={"metric": "views,reach", "access_token": tok})
    vals = {m["name"]: (m.get("values") or [{}])[0].get("value", 0) for m in r.json().get("data", [])}
    return int(vals.get("views") or vals.get("reach") or 0)


def _fb_views(ch, vid):
    tok = env(ch["secrets"]["meta_token"])
    r = http("GET", f"{GRAPH_URL}/{vid}/video_insights", params={"metric": "blue_reels_play_count", "access_token": tok})
    for m in r.json().get("data", []):
        return int((m.get("values") or [{}])[0].get("value", 0))
    return 0


def update(state, chans):
    now = dt.datetime.now(IST)
    items = [i for items in state.get("plans", {}).values() for i in items if i.get("published")]
    for ch in chans.values():
        mine = [i for i in items if i["channel"] == ch["key"]]
        yt_ids = [i["published"]["youtube"]["id"] for i in mine if i["published"].get("youtube", {}).get("id")]
        try:
            ytv = _yt_views(ch, yt_ids)
        except Exception as e:  # noqa: BLE001
            log("analytics yt:", e); ytv = {}
        for it in mine:
            for plat, pub in it["published"].items():
                if not pub.get("id") or pub.get("scored"):
                    continue
                at = dt.datetime.fromisoformat(pub.get("at")) if pub.get("at") else None
                if not at or now - at < dt.timedelta(hours=24):
                    continue
                try:
                    views = ytv.get(pub["id"], 0) if plat == "youtube" else (_ig_views(ch, pub["id"]) if plat == "instagram" else _fb_views(ch, pub["id"]))
                except Exception as e:  # noqa: BLE001
                    log(f"analytics {plat}:", e); continue
                pub["views_24h"] = views
                hist = state.setdefault("views_hist", {}).setdefault(plat, [])
                timing.record(state, plat, at.hour, views, hist[-40:])
                hist.append(views); state["views_hist"][plat] = hist[-200:]
                pub["scored"] = True
                day = at.date().isoformat()
                dv = state.setdefault("daily_views", [])
                if not dv or dv[-1]["date"] != day:
                    dv.append({"date": day, "videos": 0, "views": 0})
                    dv.sort(key=lambda d: d["date"])
                for d in dv:
                    if d["date"] == day:
                        d["views"] += views
                        if plat == "youtube":
                            d["videos"] += 1
                state["daily_views"] = dv[-60:]
