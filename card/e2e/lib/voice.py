"""Speak lines with Piper: voice.py VOICE.onnx LINES.json OUTDIR -> OUTDIR/<i>.wav, prints the durations as JSON."""

import json
import sys
import wave
from pathlib import Path

from piper import PiperVoice, SynthesisConfig

voice = PiperVoice.load(sys.argv[1])
# livelier than the default: faster, and more variation in the pitch and the rhythm
config = SynthesisConfig(length_scale=0.85, noise_scale=0.8, noise_w_scale=0.95)
lines = json.loads(Path(sys.argv[2]).read_text())
out = Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
durations = []
for i, text in enumerate(lines):
    with wave.open(str(out / f"{i}.wav"), "wb") as w:
        voice.synthesize_wav(text, w, syn_config=config)
    with wave.open(str(out / f"{i}.wav")) as w:
        durations.append(w.getnframes() / w.getframerate())
print(json.dumps(durations))
