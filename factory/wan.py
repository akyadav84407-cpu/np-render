"""AI video clips with Wan 2.2 fast through Replicate (pay per clip, roughly $0.05 at 480p / $0.10 at 720p).

Used only by channels with `visual_source: wan` and only when the REPLICATE_API_TOKEN secret exists; otherwise the
normal free stock search is used, so nothing is charged by surprise. Every clip is logged in state for the cost report.
"""
import time

from .common import env, http, log

MODEL = "wan-video/wan-2.2-t2v-fast"


def available():
    return bool(env("REPLICATE_API_TOKEN"))


def clip(prompt, out_path, resolution="480p", aspect="9:16"):
    tok = env("REPLICATE_API_TOKEN")
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Prefer": "wait"}
    body = {"input": {"prompt": prompt[:900], "aspect_ratio": aspect, "resolution": resolution}}
    r = http("POST", f"https://api.replicate.com/v1/models/{MODEL}/predictions", headers=h, json=body, timeout=180)
    if r.status_code >= 400:
        raise RuntimeError(f"wan HTTP {r.status_code}: {r.text[:200]}")
    p = r.json()
    for _ in range(90):                                     # 'Prefer: wait' returns early when it can; else poll
        if p.get("status") in ("succeeded", "failed", "canceled"):
            break
        time.sleep(4)
        p = http("GET", p["urls"]["get"], headers=h).json()
    if p.get("status") != "succeeded":
        raise RuntimeError(f"wan clip {p.get('status')}: {str(p.get('error'))[:200]}")
    url = p["output"][0] if isinstance(p["output"], list) else p["output"]
    data = http("GET", url, timeout=180).content
    with open(out_path, "wb") as f:
        f.write(data)
    log(f"wan clip ok ({resolution}): {prompt[:60]}")
    return {"kind": "video", "path": str(out_path), "credit": "", "paid": resolution}
