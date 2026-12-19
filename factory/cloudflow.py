"""Cloud engine for NP Flow Studio projects (engine = cloud): runs on GitHub, so the owner's laptop can stay OFF.

Per scene:  free AI still (Pollinations FLUX, prompt = scene + character + location bible)
            -> motion: Wan 2.2 image-to-video (Replicate, paid ~$0.05/clip at 480p) ONLY when REPLICATE_API_TOKEN exists and the owner
               switched /cloudai on; otherwise a free slow camera move (zoom / pan) on the still
            -> short Hindi narration (free Edge neural voice)
Then all scenes are joined (9:16), sent to the approval bot (Approve / Dusra channel buttons) and reported to the Studio bot.
Progress, pause and stop work exactly like the PC worker (same bot API).
"""
import base64
import json
import subprocess
import time
from pathlib import Path

from . import notify, tts, visuals
from .common import OUT, env, http, log

W, H = 720, 1280


def _ff(*args):
    r = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("ffmpeg: " + r.stderr[-300:])


def _report(job, scenes, status=None, note=None, **extra):
    p = {"id": job["id"], "scenes": scenes, **extra}
    if status:
        p["status"] = status
    if note is not None:
        p["note"] = note
    return (notify.bot_api("flowupdate", p) or {}).get("status", "")


def _wan_i2v(img, prompt, out):
    tok = env("REPLICATE_API_TOKEN")
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "Prefer": "wait"}
    data = "data:image/jpeg;base64," + base64.b64encode(Path(img).read_bytes()).decode()
    r = http("POST", "https://api.replicate.com/v1/models/wan-video/wan-2.2-i2v-fast/predictions", headers=h,
             json={"input": {"image": data, "prompt": prompt[:900], "resolution": "480p"}}, timeout=180)
    if r.status_code >= 400:
        raise RuntimeError(f"wan i2v HTTP {r.status_code}: {r.text[:200]}")
    p = r.json()
    for _ in range(90):
        if p.get("status") in ("succeeded", "failed", "canceled"):
            break
        time.sleep(4)
        p = http("GET", p["urls"]["get"], headers=h).json()
    if p.get("status") != "succeeded":
        raise RuntimeError(f"wan i2v {p.get('status')}")
    url = p["output"][0] if isinstance(p["output"], list) else p["output"]
    Path(out).write_bytes(http("GET", url, timeout=180).content)


def _motion(img, out, i, secs=8.0):
    """Free camera move on a still: alternate slow push-in / pull-out / side pan."""
    n = int(secs * 25)
    z = ["min(zoom+0.0009,1.18)", "if(eq(on,1),1.18,max(zoom-0.0009,1.0))", "1.12"][i % 3]
    x = ["iw/2-(iw/zoom/2)", "iw/2-(iw/zoom/2)", f"(iw-iw/zoom)*on/{n}"][i % 3]
    _ff("-loop", "1", "-i", str(img), "-vf", f"scale={W * 2}:{H * 2},zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps=25,format=yuv420p",
        "-t", f"{secs:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", str(out))


def run_one(cloud_ai=False):
    job = (notify.bot_api("flowjob&engine=cloud") or {}).get("job")
    if not job:
        log("cloud flow: nothing to do"); return
    d = OUT / ("cloud-" + job["id"]); d.mkdir(parents=True, exist_ok=True)
    sc = job["scenes"]
    scenes = {i: {"status": "done" if s.get("status") == "done" and (d / f"s{i:02d}.mp4").exists() else "pending", "info": ""} for i, s in enumerate(sc)}
    paid = cloud_ai and bool(env("REPLICATE_API_TOKEN"))
    _report(job, scenes, "running", "☁️ Cloud engine ne kaam shuru kiya (laptop ki zarurat nahi)." + (" Wan AI motion (paid)." if paid else " Free: AI image + camera motion + Hindi voice."))
    bible = " ".join(x for x in (job.get("style", ""), job.get("character", ""), job.get("locations", "")) if x)[:600]
    for i, s in enumerate(sc):
        if scenes[i]["status"] == "done":
            continue
        st = _report(job, scenes)
        if st in ("paused", "stopped"):
            log("cloud flow halted by owner"); return
        scenes[i] = {"status": "generating", "info": "image"}; _report(job, scenes)
        img = d / f"s{i:02d}.jpg"
        prompt = f"{s.get('video_prompt', '')}. {bible}. Vertical 9:16 frame"
        if not visuals.ai_image(prompt, img, seed=100 + i) and not visuals.ai_image(prompt[:500], img, seed=200 + i):
            scenes[i] = {"status": "failed", "info": "AI image nahi bani"}
            _report(job, scenes, "blocked", f"Scene {i + 1}: free image service ne image nahi di. Thodi der baad ▶️ Resume."); return
        vid = d / f"s{i:02d}_v.mp4"
        try:
            if paid:
                scenes[i] = {"status": "generating", "info": "Wan AI motion"}; _report(job, scenes)
                _wan_i2v(img, s.get("video_prompt", ""), vid)
            else:
                _motion(img, vid, i)
        except Exception as e:  # noqa: BLE001
            log("motion failed, using free move:", e); _motion(img, vid, i)
        out = d / f"s{i:02d}.mp4"
        line = (s.get("narration") or "").strip()
        if line:
            try:
                tts.speak(line, "hi-IN-MadhurNeural", "+0%", str(d / f"s{i:02d}.mp3"))
                _ff("-i", str(vid), "-i", str(d / f"s{i:02d}.mp3"), "-filter_complex",
                    f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps=25,format=yuv420p[v];[1:a]apad,aresample=44100[a]",
                    "-map", "[v]", "-map", "[a]", "-t", "8", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-shortest", str(out))
            except Exception as e:  # noqa: BLE001
                log("voice failed:", e); line = ""
        if not line:
            _ff("-i", str(vid), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex",
                f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps=25,format=yuv420p[v]",
                "-map", "[v]", "-map", "1:a", "-t", "8", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-shortest", str(out))
        scenes[i] = {"status": "done", "info": "☁️ " + ("Wan" if paid else "free")}
        _report(job, scenes, note=f"Scene {i + 1}/{len(sc)} ready (cloud).")
    _report(job, scenes, "merging", "Sab scenes ready – final video jod raha hoon.")
    lst = d / "list.txt"
    lst.write_text("".join(f"file '{(d / f's{i:02d}.mp4').resolve()}'\n" for i in range(len(sc))))
    final = d / "final.mp4"
    _ff("-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-movflags", "+faststart", str(final))
    fjob = f"flow-{job['id']}-{time.strftime('%m%d%H%M')}"[:48]
    tok, chat = env("VF_BOT_TOKEN"), env("VF_ADMIN_ID")
    with open(final, "rb") as f:
        r = http("POST", f"https://api.telegram.org/bot{tok}/sendVideo", data={"chat_id": chat, "caption": f"🎬 {job.get('title', job['id'])}\n☁️ Cloud video\n{fjob}"[:1000],
                 "supports_streaming": "true"}, files={"video": ("video.mp4", f, "video/mp4")}, timeout=600)
    res = (r.json() if r.status_code < 400 else {}).get("result") or {}
    final_info = {"job": fjob, "msg_id": res.get("message_id", 0), "file_id": (res.get("video") or {}).get("file_id", "")}
    _report(job, scenes, "done", "☁️ Final video approval bot me bhej diya (✅ Approve / 🔀 Dusra channel).", final=final_info if final_info["msg_id"] else None)
    log("cloud flow done:", final)
