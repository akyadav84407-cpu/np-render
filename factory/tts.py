"""Free neural voice (Microsoft Edge TTS voices, Hindi and English) with word timings for synced captions."""
import asyncio

from .common import ffprobe_duration, log, run


async def _edge(text, voice, rate, out_mp3):
    import edge_tts
    try:
        com = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:                      # older edge-tts without the boundary argument
        com = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(out_mp3, "wb") as f:
        async for ch in com.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                words.append({"w": ch["text"], "start": ch["offset"] / 1e7, "end": (ch["offset"] + ch["duration"]) / 1e7})
    return words


def estimate_words(text, duration):
    toks = text.split()
    total = sum(len(t) + 2 for t in toks) or 1
    t, out = 0.0, []
    for tok in toks:
        d = duration * (len(tok) + 2) / total
        out.append({"w": tok, "start": t, "end": t + d})
        t += d
    return out


def speak(text, voice, rate, out_mp3):
    """Writes out_mp3; returns (duration_seconds, word_timings)."""
    words = []
    for attempt in range(3):
        try:
            words = asyncio.run(_edge(text, voice, rate, out_mp3))
            break
        except Exception as e:  # noqa: BLE001
            log(f"TTS attempt {attempt + 1} failed: {e}")
            if attempt == 2:
                raise
    dur = ffprobe_duration(out_mp3)
    if not words:
        words = estimate_words(text, dur)
    return dur, words


def silence(seconds, out_mp3):
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", f"{seconds:.2f}", "-q:a", "9", str(out_mp3)])


RJ_STYLE = ""          # never prefix spoken text (the model read the instruction aloud)
_NO_SYS = {}           # models that reject systemInstruction


def _tts_models(key):
    from .common import http
    try:
        r = http("GET", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", headers={"x-goog-api-key": key}, retries=1, timeout=30)
        names = [m["name"].split("/")[-1] for m in r.json().get("models", []) if "tts" in m["name"]]
    except Exception:  # noqa: BLE001
        names = []
    names.sort(key=lambda n: (("flash" not in n), [-int(x) if x.isdigit() else 0 for x in n.replace("-", ".").split(".")]))
    return names or ["gemini-2.5-flash-preview-tts"]


def rj_batch(texts, outdir, voice="Puck"):
    """Expressive 'radio RJ' narration with Gemini TTS (free tier), one file per scene.
    All scenes or nothing: if any scene fails, returns None so the whole video keeps one voice (Edge TTS)."""
    import base64
    import time as _t
    from .common import env, http
    keys = [k for k in (env("GEMINI_API_KEY"), env("GEMINI_API_KEY_2")) if k]
    if not keys:
        return None
    models = _tts_models(keys[0])
    out, ki = [], 0
    for i, text in enumerate(texts):
      for attempt in (0, 1):                        # 2nd try: plain text, no system instruction
          if attempt:
              for m in models[:3]:
                  _NO_SYS[m] = True
              _t.sleep(7)
          pcm, last = None, ""
          for model in models[:3]:
              for k in range(len(keys)):
                  key = keys[(ki + k) % len(keys)]
                  # style goes in the system instruction, never in the spoken text (it was being read aloud)
                  body = {"contents": [{"parts": [{"text": text}]}],
                          "generationConfig": {"responseModalities": ["AUDIO"],
                                               "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}}}
                  if not _NO_SYS.get(model):
                      body["systemInstruction"] = {"parts": [{"text": "Read the user's text exactly, word for word, nothing added. "
                                                                      "Delivery: warm, energetic Indian FM radio host, smiling, conversational, clear."}]}
                  try:
                      r = http("POST", f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                               headers={"x-goog-api-key": key, "Content-Type": "application/json"}, json=body, retries=1, timeout=120)
                  except Exception as e:  # noqa: BLE001
                      last = f"{model}: {str(e)[:160]}"; continue
                  if r.status_code == 429:
                      last = f"{model} 429"; _t.sleep(22); continue
                  if r.status_code == 400 and "systemInstruction" in body and not _NO_SYS.get(model):
                      _NO_SYS[model] = True; last = f"{model} no system instruction"; continue
                  if r.status_code >= 400:
                      last = f"{model} HTTP {r.status_code} {r.text[:160]}"; continue
                  parts = (r.json().get("candidates") or [{}])[0].get("content", {}).get("parts", [])
                  data = next((p["inlineData"]["data"] for p in parts if p.get("inlineData")), None)
                  if data:
                      pcm = base64.b64decode(data); ki = (ki + k) % len(keys); break
              if pcm:
                  break
          if not pcm:
              log(f"RJ voice failed on scene {i}: {last} -> using the normal voice for the whole video")
              return None
          raw = outdir / f"rj_{i}.pcm"; raw.write_bytes(pcm)
          mp3 = outdir / f"rj_{i}.mp3"
          run(["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(raw),
               "-af", "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse",
               "-q:a", "2", str(mp3)])
          from .common import ffprobe_duration
          nw = len(text.split())
          d, expect = ffprobe_duration(mp3), nw / 2.1 + 1.5
          lo, hi = nw / 4.6, nw / 1.3 + 4.0                # natural Hindi speaking range of this voice (it can be quick)
          if (d > hi or d < lo) and not (attempt == 1 and nw / 6.5 < d < nw / 1.1 + 8):
              log(f"RJ voice scene {i} try {attempt + 1}: {d:.1f}s but ~{expect:.1f}s expected")
              if attempt == 0:
                  continue
              log("RJ voice still wrong -> normal voice for the whole video")
              return None
          out.append(mp3)
          if i < len(texts) - 1:
              _t.sleep(7)                                  # stay inside the free per-minute limit
          break
    log(f"RJ voice ready ({models[0]}, {voice}) for {len(out)} scenes")
    return out
