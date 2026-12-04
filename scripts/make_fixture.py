"""Regenerate the original synthetic smoke test using FFmpeg with libflite."""
import json
import subprocess
import wave
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
RATE = 16_000
LINES = [
    "The microphone is connected. This is a local caption check.",
    "Today we will trace a packet through a network switch.",
    "A bounded queue prevents a slow consumer from using all available memory.",
    "The decoder processes overlapping windows and revises recent words.",
    "After a network interruption the viewer resumes from its last event.",
    "This completes the caption rehearsal.",
]

words = []
position = RATE
with wave.open(str(FIXTURES / "smoke.wav"), "wb") as wav:
    wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
    wav.writeframesraw(bytes(position * 2))
    for line in LINES:
        pcm = subprocess.check_output([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            f"flite=text='{line}':voice=kal", "-ar", str(RATE), "-ac", "1", "-f", "s16le", "-",
        ])
        length = len(pcm) // 2
        tokens = line.split()
        weights = [max(2, len(token.strip("."))) for token in tokens]
        offset = 0
        for token, weight in zip(tokens, weights):
            words.append(dict(start=round((position + length * offset / sum(weights)) / RATE, 4),
                              end=round((position + length * (offset + weight) / sum(weights)) / RATE, 4),
                              text=token))
            offset += weight
        pause = RATE // 2
        wav.writeframesraw(pcm + bytes(pause * 2))
        position += length + pause
(FIXTURES / "smoke.words.json").write_text(json.dumps(words, indent=2) + "\n")
(FIXTURES / "smoke.txt").write_text("\n".join(LINES) + "\n")
