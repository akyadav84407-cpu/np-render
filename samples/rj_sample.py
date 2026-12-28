import struct, subprocess, sys, pathlib, tempfile
sys.path.insert(0, ".")
from factory import tts
texts = ["सोचिए... एक सौ चालीस करोड़ से ज़्यादा भारतीय, एक ही सेकंड में, एक साथ कूद पड़ें!",
         "तीन... दो... एक... कूदो!",
         "क्या हमारी धरती हिल जाएगी? जवाब सुनकर आप चौंक जाओगे!"]
d = pathlib.Path(tempfile.mkdtemp())
files = tts.rj_batch(texts, d, voice="Puck")
if not files:
    sys.exit("RJ voice not made")
for i in range(len(texts)):
    raw = (d / f"rj_{i}.pcm").read_bytes()
    print(i, len(raw), raw[:4])
    if raw[:4] == b"RIFF":                      # a WAV file: keep only the sound chunk
        p = 12
        while p + 8 <= len(raw):
            cid, n = raw[p:p + 4], struct.unpack("<I", raw[p + 4:p + 8])[0]
            print("  chunk", cid, n)
            if cid == b"data":
                pcm = raw[p + 8:p + 8 + n]
            p += 8 + n + (n & 1)
        raw = pcm
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-", "-b:a", "192k", f"samples/a1_{i}.mp3"], input=raw[:len(raw) // 2 * 2], check=True)
