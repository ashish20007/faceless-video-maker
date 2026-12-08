# Word-level timestamps for a voice file with faster-whisper -> <file>.words.json
#   python tools/words.py voice.mp3 [model]      (model default: small.en; medium.en is more exact but slower)
# Use with tools/align.py to re-time an existing .srt to a new recording.
import json
import os
import subprocess
import sys

import numpy as np
from faster_whisper import WhisperModel

if len(sys.argv) < 2:
    sys.exit("usage: python tools/words.py voice.mp3 [model]")
src = sys.argv[1]
model_name = sys.argv[2] if len(sys.argv) > 2 else "small.en"
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                     capture_output=True, check=True).stdout
audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count())
segments, _ = model.transcribe(audio, word_timestamps=True, beam_size=5)
words = [{"w": x.word.strip(), "s": x.start, "e": x.end} for s in segments for x in s.words]
json.dump(words, open(src + ".words.json", "w", encoding="utf-8"), indent=0)
print(len(words), "words ->", src + ".words.json")
