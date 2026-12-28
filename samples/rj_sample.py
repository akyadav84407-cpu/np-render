import shutil, sys, pathlib, tempfile
sys.path.insert(0, ".")
from factory import tts
texts = ["रात के ठीक दो बजे थे... तभी दरवाज़े के बाहर से माँ ने आवाज़ दी, बेटा, दरवाज़ा खोलो! लेकिन रुकिए... माँ तो रसोई में खड़ी थी।"]
d = pathlib.Path(tempfile.mkdtemp())
files = tts.rj_batch(texts, d, voice="Puck")
if not files:
    sys.exit("RJ voice not made")
shutil.copy(files[0], "samples/rj_sample.mp3")
