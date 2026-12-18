"""NP Editor GitHub worker: fetch a job from naukaripakki.in, edit it with refmatch, upload the HD result,
send the Telegram preview with buttons.  usage: python worker.py edit <job>   |   python worker.py register"""
import hashlib, hmac, json, os, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

BASE = "https://naukaripakki.in/npeditor"
TOK = os.environ["NP_EDITOR_BOT_TOKEN"].strip()
HERE = Path(__file__).resolve().parent
UA = {"User-Agent": "np-editor-worker"}


def sig(s):
    return hmac.new(TOK.encode(), s.encode(), hashlib.sha256).hexdigest()[:32]


def http(url, data=None, headers=None, timeout=300):
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def tg(method, **kw):
    if "chat_id" in kw and not kw["chat_id"]:     # website job (no Telegram chat)
        return {}
    for k, v in list(kw.items()):
        if isinstance(v, (dict, list)):
            kw[k] = json.dumps(v, ensure_ascii=False)
    try:
        return json.loads(http(f"https://api.telegram.org/bot{TOK}/{method}", urllib.parse.urlencode(kw).encode()))
    except Exception as e:
        print("tg error", method, e); return {}


def tg_video(chat, path, caption, markup):
    if not chat:
        return True
    cmd = ["curl", "-s", "-F", f"chat_id={chat}", "-F", f"video=@{path}", "--form-string", f"caption={caption}",
           "-F", "parse_mode=HTML", "-F", "supports_streaming=true", "--form-string", f"reply_markup={json.dumps(markup, ensure_ascii=False)}",
           f"https://api.telegram.org/bot{TOK}/sendVideo"]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    return '"ok":true' in out


def download(job, name, dest):
    url = f"{BASE}/dl.php?j={job}&f={urllib.parse.quote(name)}&s={sig(job + '|' + name)}"
    subprocess.run(["curl", "-sSfL", "--retry", "5", "-C", "-", "-A", UA["User-Agent"], "-o", str(dest), url], check=True)


def res(job, act, data=b"", ctype="application/octet-stream"):
    url = f"{BASE}/result.php?j={job}&a={act}&s={sig('res|' + job)}"
    return json.loads(http(url, data if data else b"{}", {"Content-Type": ctype}))


def buttons(job):
    hd = f"{BASE}/watch.php?j={job}&s={sig('w|' + job)}"
    return {"inline_keyboard": [
        [{"text": "⬇️ Download HD", "url": hd}],
        [{"text": "🔁 Remake", "callback_data": f"again:{job}"}, {"text": "✂️ Shorter", "callback_data": f"short:{job}"}],
        [{"text": "💬 Change with AI", "callback_data": f"ai:{job}"}, {"text": "🎵 My music", "callback_data": f"own:{job}"}],
        [{"text": "✅ Love it", "callback_data": f"like:{job}"}]]}


STYLE_NAMES = ["cinematic", "beat", "travel", "emotional", "action", "vlog", "dreamy", "dark", "retro", "hype"]


def rule_params(text):
    """AI-chat fallback without an AI key: understand common English / Hinglish requests"""
    t = (text or "").lower()
    p = {}
    import re
    m = re.search(r"(\d{1,3})\s*(s|sec|second|seconds|सेकंड)\b", t)
    if m:
        p["duration"] = max(5, min(120, int(m.group(1))))
    m = re.search(r"(\d)\s*(min|minute|मिनट)", t)
    if m:
        p["duration"] = min(180, int(m.group(1)) * 60)
    if any(w in t for w in ["fast", "tez", "तेज़", "jaldi", "quick", "speed up"]):
        p["pace"] = 1.5
    if any(w in t for w in ["slow pace", "dheere", "धीरे", "calm", "relax"]):
        p["pace"] = 0.75
    if any(w in t for w in ["slow motion", "slowmo", "slow-mo", "स्लो"]):
        p["slowmo"] = "some"
    if "zoom" in t or "ज़ूम" in t:
        p["zoom"] = 0.3 if any(w in t for w in ["no zoom", "without zoom", "zoom mat", "zoom nahi", "बिना"]) else 1.8
    if "shake" in t or "hila" in t:
        p["shake"] = 0.0 if any(w in t for w in ["no shake", "shake mat", "shake nahi"]) else 2.0
    if "flash" in t:
        p["flash"] = not any(w in t for w in ["no flash", "flash mat", "flash nahi"])
    for k, words in {"bw": ["black and white", "black & white", "b&w"], "warm": ["warm", "golden"], "cool": ["cool", "blue"],
                     "vivid": ["colorful", "colourful", "vivid", "bright"], "dark": ["dark", "moody"], "retro": ["retro", "vintage", "old film"]}.items():
        if any(w in t for w in words):
            p["color"] = k
    if any(w in t for w in ["my order", "same order", "mere order", "order mat", "don't rearrange", "dont rearrange"]):
        p["order"] = "mine"
    for st in STYLE_NAMES:
        if st in t:
            p["style"] = st
    if any(w in t for w in ["no text", "text mat", "text nahi", "likho mat", "no subtitle", "subtitle mat", "बिना टेक्स्ट"]):
        p["autotext"] = False
    if any(w in t for w in ["no sound effect", "no sfx", "sound mat", "sound nahi", "effect sound mat"]):
        p["sfx"] = "off"
    elif "no meme" in t or "meme mat" in t or "meme nahi" in t:
        p["sfx"] = "light"
    elif "meme" in t or "मीम" in t or "funny" in t or "comedy" in t:
        p["sfx"] = "meme"
    m = re.search(r"title\s*[:=-]\s*(.+)", text or "", re.I)
    if m:
        p["title"] = m.group(1).strip()[:60]
    return p


def ai_params(text):
    """AI chat: turn the user's request into edit settings with Gemini (free key), else the rule parser"""
    if not (text or "").strip():
        return {}
    keys = [k for k in (os.environ.get("GEMINI_API_KEY", ""), os.environ.get("GEMINI_API_KEY_2", "")) if k.strip()]
    ask = ("You convert a video-edit request (English, Hindi or Hinglish) into JSON settings. Keys (all optional): "
           "duration (seconds), pace (0.5-2, >1 = faster cuts), zoom (0-3 multiplier), shake (0-3), flash (true/false), "
           "color (one of natural, vivid, warm, cool, bw, dark, retro, soft, dreamy, teal, punchy), slowmo (\"some\" or \"all\"), "
           "order (\"smart\" or \"mine\"), style (one of " + ", ".join(STYLE_NAMES) + "), texts (list of short lines to show on the video, "
           "only if the user asks for text), autotext (false if the user wants NO text/subtitles), sfx (\"off\" = no sound effects, "
           "\"light\" = effects without meme sounds, \"meme\" = funny meme sounds), title (exact title if the user gives one). Reply with JSON only.\nRequest: " + text[:600])
    for key in keys:
        try:
            body = json.dumps({"contents": [{"parts": [{"text": ask}]}],
                               "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}).encode()
            r = json.loads(http("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=" + key,
                                body, {"Content-Type": "application/json"}, timeout=60))
            out = json.loads(r["candidates"][0]["content"]["parts"][0]["text"])
            if isinstance(out, dict):
                print("AI chat ->", out)
                return out
        except Exception as e:  # noqa: BLE001
            print("gemini failed:", str(e)[:120])
    out = rule_params(text)
    print("AI chat (rules) ->", out)
    return out


def edit(job):
    wd = Path("work"); wd.mkdir(exist_ok=True)
    download(job, "job.json", wd / "job.json")
    j = json.loads((wd / "job.json").read_text())
    chat = j["chat"]
    res(job, "start")
    try:
        clips = []
        for c in j["clips"]:
            download(job, c, wd / c); clips.append(str(wd / c))
        music = j.get("music", "ref")
        params = ai_params(j.get("prompt", ""))
        if j.get("style") and not params.get("style"):
            params["style"] = j["style"]
        if j.get("order") and not params.get("order"):
            params["order"] = j["order"]
        if params.get("texts") and not j.get("texts"):
            j["texts"] = [str(x)[:80] for x in params["texts"]][:20]
        (wd / "params.json").write_text(json.dumps(params, ensure_ascii=False), encoding="utf-8")
        refarg = ["--ref", str(wd / j["ref"])] if j.get("ref") else []
        if refarg:
            download(job, j["ref"], wd / j["ref"])
        own = []
        if music == "own" and j.get("own"):
            download(job, j["own"], wd / j["own"]); own = ["--own-music", str(wd / j["own"])]
        auto, title = None, ""
        if not refarg and params.get("autopilot", True) is not False:
            # no reference: the AI decides best parts, title, subtitles / lines and sound effects
            try:
                subprocess.run([sys.executable, str(HERE / "autopilot.py"), "--clips", *clips, "--params", str(wd / "params.json"),
                                "--out", str(wd / "x.mp4"), "--plan-out", str(wd / "plan.json")], check=True)
                auto = json.loads((wd / "plan.json").read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                print("autopilot plan failed:", e)
        cmd = None
        if auto and auto.get("talking"):
            r = subprocess.run([sys.executable, str(HERE / "autopilot.py"), "--clips", *clips, "--params", str(wd / "params.json"),
                                "--plan", str(wd / "plan.json"), "--out", str(wd / "result.mp4"), "--preview", str(wd / "preview.mp4"),
                                "--report", str(wd / "report.json"), *own])
            if r.returncode != 0:
                print("autopilot render failed, using the normal editor"); auto = None
        if not (auto and auto.get("talking")):
            if auto and params.get("autotext", True) is not False:
                title = params.get("title") or auto.get("title") or ""
                if not j.get("texts") and auto.get("texts"):
                    j["texts"] = [str(x)[:80] for x in auto["texts"]][:12]
            cmd = [sys.executable, str(HERE / "refmatch.py"), *refarg, "--params", str(wd / "params.json"), "--clips", *clips, "--music", music,
               "--out", str(wd / "result.mp4"), "--preview", str(wd / "preview.mp4"), "--seed", str(j.get("seed", 1)),
               "--shorter", str(j.get("shorter", 1.0)), "--report", str(wd / "report.json")]
        if cmd:
            texts = [t for t in (j.get("texts") or []) if str(t).strip()]
            if texts:
                (wd / "texts.json").write_text(json.dumps(texts, ensure_ascii=False), encoding="utf-8")
                cmd += ["--texts", str(wd / "texts.json")]
            subprocess.run(cmd + own, check=True)
            if title:
                (wd / "result.mp4").rename(wd / "result_nt.mp4")
                subprocess.run([sys.executable, str(HERE / "autopilot.py"), "--clips", "x", "--title-on", str(wd / "result_nt.mp4"),
                                "--title-text", title, "--out", str(wd / "result.mp4"), "--preview", str(wd / "preview.mp4")], check=True)
        out = wd / "result.mp4"
        res(job, "start")                                       # clears any half upload
        with open(out, "rb") as f:
            while True:
                b = f.read(4 * 1024 * 1024)
                if not b: break
                for t in range(5):
                    try: res(job, "chunk", b); break
                    except Exception as e:
                        if t == 4: raise
                        print("retry chunk", e)
        rep = json.loads((wd / "report.json").read_text()) if (wd / "report.json").exists() else {}
        res(job, "finish", json.dumps(rep).encode(), "application/json")
        mb = out.stat().st_size / 1048576
        cap = (f"✅ <b>Your video is ready!</b>\n"
               f"⏱ {rep.get('duration', '?')}s · {rep.get('width', '')}x{rep.get('height', '')} HD · {mb:.1f} MB · {rep.get('shots', '?')} cuts\n"
               f"🎨 Style: {rep.get('style', 'reference')}"
               + (f" · ✍️ {rep['text_lines']} text lines" if rep.get("text_lines") else "")
               + (f"\n📝 Title: {rep['title']}" if rep.get("title") else (f"\n📝 Title: {title}" if title else ""))
               + (f"\n🔊 Sounds: {', '.join(rep['sounds'])}" if rep.get("sounds") else "") +
               "\n👇 Tap <b>Download HD</b> (link valid 3 days)")
        if music in ("ref", "own"):
            cap += "\n\n⚠️ <i>Check the music copyright before posting on any platform.</i>"
        if not tg_video(chat, wd / "preview.mp4", cap, buttons(job)):
            tg("sendMessage", chat_id=chat, text=cap, parse_mode="HTML", reply_markup=buttons(job))
    except Exception as e:
        print("FAILED", e)
        try: res(job, "error")
        except Exception: pass
        tg("sendMessage", chat_id=chat, text="⚠️ Could not make this video (a file may be broken or too big). Try again or use other clips.",
           reply_markup={"inline_keyboard": [[{"text": "🔁 Try again", "callback_data": f"again:{job}"}]]})
        raise


def register():
    r = json.loads(http(f"{BASE}/register.php", urllib.parse.urlencode({"token": TOK}).encode()))
    print("register:", r.get("ok"), r.get("username"), "github token saved:", r.get("has_gh"))
    sec = hashlib.sha256(TOK.encode()).hexdigest()[:32]
    print("webhook:", tg("setWebhook", url=f"{BASE}/webhook.php", secret_token=sec, allowed_updates=["message", "callback_query"], drop_pending_updates="true").get("ok"))
    tg("setMyCommands", commands=[{"command": "new", "description": "Create video"}, {"command": "myvideos", "description": "My videos"},
                                  {"command": "hd", "description": "Download video"}, {"command": "help", "description": "Help"}])
    tg("setMyDescription", description="🎬 NP Editor — Upload your clips (with or without a reference video). AI picks the best parts and makes a cinematic HD video. Just tap buttons.")
    tg("setMyShortDescription", short_description="AI video editor: your clips → cinematic HD video")


def deploy():
    """push the server files (tools/np_editor/server/*.php) to naukaripakki.in/npeditor via the signed deploy.php"""
    import time
    for f in sorted((HERE / "server").glob("*.php")):
        if f.name == "deploy.php":
            continue
        body = f.read_bytes(); ts = str(int(time.time()))
        mac = hmac.new(TOK.encode(), f"deploy|{f.name}|{ts}|{hashlib.sha256(body).hexdigest()}".encode(), hashlib.sha256).hexdigest()
        r = http(f"{BASE}/deploy.php?f={f.name}&t={ts}", body, {"X-NPE-Sig": mac, "Content-Type": "application/octet-stream"})
        print(f.name, r.decode()[:40])


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "register":
        register()
    elif cmd == "deploy":
        deploy(); register()
    else:
        edit(sys.argv[2])
