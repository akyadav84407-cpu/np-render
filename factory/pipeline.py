"""Idea -> script -> voice -> visuals -> render -> QC. Returns a job dict with the master video and all platform texts."""
import json
import shutil
import time
import xml.etree.ElementTree as ET

from . import cinema, doc3d, dateprompt, llm, qc, render, tts, visuals, wan
from .common import OUT, http, log, read_ideas, write_ideas


def _trending_headlines(n=25):
    items = []
    for q in ["science discovery", "ISRO NASA space mission", "India achievement record", "current affairs India government scheme"]:
        try:
            r = http("GET", "https://news.google.com/rss/search", params={"q": q + " when:3d", "hl": "en-IN", "gl": "IN", "ceid": "IN:en"}, retries=2, timeout=30)
            root = ET.fromstring(r.content)
            items += [i.findtext("title") for i in root.iter("item")][:7]
        except Exception:  # noqa: BLE001
            pass
    return items[:n]


def pick_idea(channel, state):
    rows = read_ideas()
    for row in rows:
        if row.get("channel") == channel["key"] and row.get("status", "pending") == "pending" and row.get("topic"):
            return row, rows
    # no idea left from the owner: create one from fresh, real headlines
    heads = _trending_headlines()
    prompt = (f"Channel: {channel['name']} ({channel.get('style','')}). From ONLY these recent real headlines choose ONE topic that "
              f"exam aspirants will find useful and interesting for a 60-second Short. Avoid politics/crime/rumours and these recent topics: "
              f"{', '.join(state.get('recent_topics', [])[-30:])}.\nHEADLINES:\n" + "\n".join(f"- {h}" for h in heads) +
              '\nReturn JSON {"topic":"topic in Hinglish","style":"facts + exam points"}')
    d = llm.ask_json(prompt)
    row = {"id": f"auto-{int(time.time())}", "channel": channel["key"], "topic": d.get("topic", ""), "style": d.get("style", "facts"),
           "duration_sec": str(channel.get("duration_sec", 60)), "status": "pending", "notes": "auto from headlines"}
    if not row["topic"]:
        raise RuntimeError("could not find a topic")
    rows.append(row)
    return row, rows


def _voice_from_feedback(channel, feedback):
    ch = dict(channel)
    f = (feedback or "").lower()
    if any(w in f for w in ("female", "ladki", "mahila", "लड़की", "महिला", "lady")):
        ch["voice"] = "hi-IN-SwaraNeural" if ch.get("language", "hi") == "hi" else "en-IN-NeerjaNeural"
    elif any(w in f for w in ("male voice", "ladka", "purush", "लड़का", "पुरुष")):
        ch["voice"] = "hi-IN-MadhurNeural" if ch.get("language", "hi") == "hi" else "en-IN-PrabhatNeural"
    if any(w in f for w in ("slow", "dheere", "धीरे", "dhire")):
        ch["voice_rate"] = "-4%"
    elif any(w in f for w in ("fast", "tez", "तेज", "jaldi")):
        ch["voice_rate"] = "+15%"
    return ch


def make_video(channel, state, idea=None, feedback="", previous=None):
    channel = _voice_from_feedback(channel, feedback)
    if idea is None:
        idea, rows = pick_idea(channel, state)
    else:
        rows = read_ideas()
    duration = int(idea.get("duration_sec") or channel.get("duration_sec", 60))
    log(f"[{channel['key']}] topic: {idea['topic']}")
    if idea.get("prompt_kind"):          # daily date + "comment karo" video (Jodi / Aaj ka din channel)
        script = dateprompt.script(channel, idea, feedback, previous)
    else:
        script = llm.write_script(idea["topic"], idea.get("style", ""), channel, duration, state.get("recent_topics", []), feedback, previous,
                                  source=idea.get("source_text", ""))

    job_id = time.strftime("%Y%m%d-%H%M%S") + "-" + channel["key"]
    work = OUT / job_id
    work.mkdir(parents=True, exist_ok=True)
    (work / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")

    scenes = script["scenes"]
    hook = script.get("hook", "").strip()
    if hook and hook.split()[0] not in scenes[0]["narration"]:
        scenes[0]["narration"] = hook + " " + scenes[0]["narration"]

    cinematic = channel.get("edit_style", "cinematic") == "cinematic"
    used, clips, audios, timeline, credits, ambients, durs = set(), [], [], [], [], [], []
    t = 0.0
    from .common import run, ffprobe_duration
    rj = None
    if channel.get("rj_voice", True):          # RJ voice in every video (falls back to the normal voice)
        try:
            rj = tts.rj_batch([sc["narration"] for sc in scenes], work, channel.get("rj_voice_name", "Puck"))
        except Exception as e:  # noqa: BLE001
            log("RJ voice error:", e); rj = None
    # radio-style voice chain: clean low end, gentle compression, presence, steady loudness
    vchain = "highpass=f=75,acompressor=threshold=-20dB:ratio=3:attack=5:release=90:makeup=2,equalizer=f=3200:t=q:w=1.1:g=2.5,equalizer=f=180:t=q:w=1:g=1.5"
    for i, sc in enumerate(scenes):
        mp3 = work / f"voice_{i}.mp3"
        if rj:
            mp3 = rj[i]
            dur = ffprobe_duration(mp3)
            words = tts.estimate_words(sc["narration"], dur)
        else:
            dur, words = tts.speak(sc["narration"], channel["voice"], channel.get("voice_rate", "+0%"), mp3)
        sc_dur = dur + (0.25 if cinematic else 0.18)
        wav = work / f"voice_{i}.wav"
        run(["ffmpeg", "-y", "-i", str(mp3), "-af", f"{vchain},apad=whole_dur={sc_dur:.3f}", "-ar", "44100", "-ac", "2", str(wav)])
        last = i == len(scenes) - 1
        if cinematic:
            queries = [q for q in [sc.get("visual"), sc.get("visual2"), sc.get("visual3")] if q] or [idea["topic"]]
            lens = cinema.plan_shots(sc_dur)
            if not last:
                lens[-1] += cinema.T                         # overlap for the transition into the next scene
            shot_paths, st = [], t
            for j, ln in enumerate(lens):
                src = None
                if channel.get("visual_source") == "wan" and wan.available():
                    try:
                        prompt = (channel.get("character_bible", "") + " " + (sc.get("video_prompt") or queries[0])).strip()
                        src = wan.clip(prompt, work / f"src_{i}_{j}.mp4", channel.get("wan_resolution", "480p"))
                        state.setdefault("paid_clips", []).append({"t": time.strftime("%Y-%m-%d"), "channel": channel["key"], "res": src["paid"]})
                    except Exception as e:  # noqa: BLE001
                        log("wan failed, using stock:", e)
                if src is None and sc.get("image_prompt") and channel.get("ai_images", True):
                    angle = ["", ", wide establishing shot", ", dramatic close-up detail shot", ", low angle hero shot"][j % 4]
                    src = visuals.ai_image(sc["image_prompt"] + angle, work / f"ai_{i}_{j}.jpg", seed=i * 7 + j + len(job_id))   # scene-exact cinematic still
                if src is None:
                    src = visuals.fetch(queries[j % len(queries)], f"{i}_{j}", work, used, ln)
                if src.get("credit"):
                    credits.append(src["credit"])
                move, slow = cinema.pick_move(i, j)
                sp = work / f"shot_{i}_{j}.mp4"
                amb = cinema.shot(src, ln, sp, move, slow)
                if amb:
                    ambients.append((st, amb))
                shot_paths.append(sp); st += ln
            clip = work / f"clip_{i}.mp4"
            cinema.join_shots(shot_paths, clip)
            amb = visuals.freesound(sc.get("sfx", ""), work / f"fs_{i}.mp3", sc_dur)          # real recorded sound of the scene
            if amb:
                ambients.append((t, amb))
        else:
            src = visuals.fetch(sc.get("visual") or idea["topic"], i, work, used, sc_dur)
            if src.get("credit"):
                credits.append(src["credit"])
            clip = work / f"clip_{i}.mp4"
            render.scene_clip(src, sc_dur, clip)
        clips.append(clip); audios.append(wav); durs.append(sc_dur)
        timeline.append({"start": t, "dur": sc_dur, "on_screen": sc.get("on_screen", ""),
                         "headline": sc.get("headline") or sc.get("on_screen", ""), "keywords": sc.get("keywords", []),
                         "card": sc.get("card") if isinstance(sc.get("card"), dict) else None,
                         "words": [{"w": w["w"], "start": t + w["start"], "end": t + w["end"]} for w in words]})
        t += sc_dur
        log(f"scene {i + 1}/{len(scenes)} ready ({sc_dur:.1f}s)")

    ass = work / "captions.ass"
    watermark = channel.get("telegram_link", "").replace("https://", "")
    master = work / "master.mp4"
    if cinematic:
        alist = work / "a.txt"
        alist.write_text("".join(f"file '{a}'\n" for a in audios))
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(alist), "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "2", str(work / "voice.wav")])
        cinema.xfade_join(clips, durs, work / "video.mp4")
        heads = [dict(x, headline=("" if (i == 0 and hook) else x["headline"])) for i, x in enumerate(timeline)]
        if hook and heads:
            heads[0]["card_delay"] = min(2.6, max(0.55, heads[0]["dur"] - 1.0))     # first card waits for the hook text
            timeline[0]["card_delay"] = heads[0]["card_delay"]
        base = work / "video.mp4"
        try:                                                  # documentary layer: 3D headings, info cards, DOF, particles
            doc3d.composite(base, heads, t, work / "doc.mp4", seed=len(job_id))
            base = work / "doc.mp4"; draw_head = False
        except Exception as e:  # noqa: BLE001
            log("doc3d layer failed, using plain cinematic edit:", e); draw_head = True
        fx = cinema.captions(timeline, ass, watermark, hook, t, draw_head=draw_head) + doc3d.card_sfx(timeline)
        fx.sort()
        kit, music = visuals.sound_kit(work, t)
        cinema.sound_bed(t, fx, ambients, work / "bed.wav", seed=len(job_id) + int(time.time()) % 1000, kit=kit, music=music)
        cinema.finish(base, work / "voice.wav", work / "bed.wav", ass, t, master)
    else:
        render.build_ass(timeline, ass, watermark, hook)
        render.assemble(work, clips, audios, ass, master)
    result = qc.check(master)
    log("QC:", result)
    try:                                                  # Hindi subtitle track for YouTube (stored inside script.json)
        def ts(x):
            return f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int((x % 1) * 1000):03d}"
        lines, n = [], 0
        for sc in timeline:
            ws = sc["words"]
            for k in range(0, len(ws), 7):
                ch = ws[k:k + 7]
                n += 1
                lines.append(f"{n}\n{ts(ch[0]['start'])} --> {ts(ch[-1]['end'] + 0.05)}\n{' '.join(w['w'] for w in ch)}\n")
        script["srt"] = "\n".join(lines)
        (work / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        log("srt failed:", e)

    # tidy: keep only the deliverables
    for p in work.iterdir():
        if p.name not in ("master.mp4", "script.json", "captions.ass"):
            p.unlink() if p.is_file() else shutil.rmtree(p, ignore_errors=True)

    idea["status"] = "made" if result["ok"] else "qc_failed"
    idea["notes"] = (idea.get("notes") or "") + f" {job_id}"
    for r in rows:
        if r.get("id") == idea.get("id"):
            r.update(idea)
    write_ideas(rows)
    state.setdefault("recent_topics", []).append(script.get("topic_key") or idea["topic"])
    return {"id": job_id, "channel": channel["key"], "topic": idea["topic"], "video": str(master), "script": script,
            "qc": result, "credits": sorted(set(credits)), "idea": idea}
