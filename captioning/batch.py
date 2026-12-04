"""Transcribe a consented local WAV in one batch for comparison with streaming."""
import argparse
from pathlib import Path

import numpy as np

from .decode import WhisperDecoder, phrase
from .session import stamp
from .source import read_wav


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--vtt", action="store_true", help="Write word-level WebVTT instead of TXT")
    args = parser.parse_args()
    try:
        decoder = WhisperDecoder(args.manifest)
        blocks = list(read_wav(args.wav))
        if not blocks:
            raise ValueError("The WAV has no audio.")
        words = decoder.decode(np.concatenate(blocks), 0)
    except (ValueError, OSError, RuntimeError, KeyError) as exc:
        parser.exit(1, f"Batch transcription failed: {exc}\n")
    if args.vtt:
        print("WEBVTT\n")
        for word in words:
            safe = word.text.strip().replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            print(f"{stamp(word.start)} --> {stamp(max(word.start + 0.05, word.end))}\n{safe}\n")
    else:
        print(phrase(words))


if __name__ == "__main__":
    main()
