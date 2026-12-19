"""Shared helpers: config, state, logging, HTTP."""
import csv
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
STATE_FILE = ROOT / "state" / "state.json"
IDEAS_FILE = ROOT / "ideas" / "ideas.csv"
GRAPH_URL = "https://graph.facebook.com/v21.0"


def log(*a):
    print(time.strftime("[%H:%M:%S]"), *a, flush=True)


def env(name, default=""):
    return os.environ.get(name, default).strip()


def load_config():
    cfg = yaml.safe_load((ROOT / "config" / "channels.yaml").read_text(encoding="utf-8"))
    d = cfg.get("defaults", {})
    out = {}
    for key, ch in (cfg.get("channels") or {}).items():
        merged = dict(d)
        merged.update(ch or {})
        merged["key"] = key
        out[key] = merged
    return out


def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"videos": [], "replied_comments": [], "recent_replies": [], "recent_topics": []}


def save_state(st):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    st["videos"] = st.get("videos", [])[-300:]
    st["replied_comments"] = st.get("replied_comments", [])[-3000:]
    st["recent_replies"] = st.get("recent_replies", [])[-200:]
    st["recent_topics"] = st.get("recent_topics", [])[-120:]
    STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def read_ideas():
    if not IDEAS_FILE.exists():
        return []
    with IDEAS_FILE.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_ideas(rows):
    if not rows:
        return
    with IDEAS_FILE.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def http(method, url, retries=3, **kw):
    kw.setdefault("timeout", 120)
    last = None
    for i in range(retries):
        try:
            r = requests.request(method, url, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"HTTP {r.status_code}: {r.text[:300]}"
                time.sleep(3 * (i + 1))
                continue
            return r
        except requests.RequestException as e:
            last = str(e)
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{method} {url.split('?')[0]} failed: {last}")


def run(cmd, input_bytes=None, **kw):
    if input_bytes is not None:
        r = subprocess.run(cmd, input=input_bytes, capture_output=True, **kw)
        if r.returncode != 0:
            raise RuntimeError(f"command failed: {' '.join(map(str, cmd[:6]))} ...\n{r.stderr.decode(errors='ignore')[-1500:]}")
        return r.stdout
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(map(str, cmd[:6]))} ...\n{r.stderr[-1500:]}")
    return r.stdout


def ffprobe_duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)])
    return float(out.strip() or 0)


def fail(msg):
    log("ERROR:", msg)
    sys.exit(1)
