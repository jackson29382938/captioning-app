import hashlib
import importlib.metadata
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

RATE = 16_000
FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str

    @property
    def middle(self):
        return (self.start + self.end) / 2

    @property
    def key(self):
        return re.sub(r"[^\w]", "", self.text.casefold())


def phrase(words):
    return " ".join(word.text.strip() for word in words)


class Stitcher:
    def __init__(self, holdback=1.65):
        self.through = 0.0
        self.anchor = []
        self.holdback = holdback

    def update(self, words, end, final=False):
        horizon = max(self.through, end if final else end - self.holdback)
        kept = []
        for word in sorted(words, key=lambda item: item.middle):
            if word.middle <= self.through or not word.text.strip():
                continue
            # Suppress timestamp jitter around an already committed word.
            if word.start < self.through and any(
                word.key and word.key == old.key
                and abs(word.middle - old.middle) < 0.22 for old in self.anchor
            ):
                continue
            kept.append(word)
        committed = [word for word in kept if word.middle <= horizon]
        provisional = [word for word in kept if word.middle > horizon]
        self.anchor = [word for word in self.anchor + committed if word.end >= horizon - 0.5]
        self.through = horizon
        return committed, provisional

    def skip(self, end):
        self.through = max(self.through, end)
        self.anchor = []


def sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def describe_model(directory):
    directory = Path(directory).resolve(strict=True)
    if not directory.is_dir():
        raise ValueError("The model must be a local CTranslate2 directory.")
    files = {}
    for file in sorted(directory.iterdir()):
        if file.is_file() and not file.name.startswith("."):
            files[file.name] = sha256(file)
    # Some publisher conversions use faster-whisper's default 80-mel extractor.
    required = {"model.bin", "config.json", "tokenizer.json"}
    if not required <= files.keys() or not any(name.startswith("vocabulary.") for name in files):
        raise ValueError("Model directory needs weights, configuration, tokenizer, and vocabulary.")
    return files


class FixtureDecoder:
    label = "Timed fixture"
    device = "Scripted"
    compute = "—"

    def __init__(self):
        self.words = [Word(**word) for word in json.loads((FIXTURES / "smoke.words.json").read_text())]

    def decode(self, audio, start):
        end = start + len(audio) / RATE
        return [word for word in self.words if word.start >= start and word.end <= end]


class WhisperDecoder:
    def __init__(self, manifest_path):
        import ctranslate2
        from faster_whisper import WhisperModel

        path = Path(manifest_path).resolve()
        manifest = json.loads(path.read_text())
        directory = (path.parent / manifest["directory"]).resolve()
        for name in ("faster-whisper", "ctranslate2"):
            installed = importlib.metadata.version(name)
            if manifest["versions"][name] != installed:
                raise ValueError(f"{name}: expected {manifest['versions'][name]}, found {installed}.")
        if manifest["files"] != describe_model(directory):
            raise ValueError("Local model SHA-256 verification failed.")
        device, compute = manifest["device"], manifest["compute_type"]
        if device == "auto" or compute in {"auto", "default"}:
            raise ValueError("Pin the backend and compute type explicitly.")
        if compute not in ctranslate2.get_supported_compute_types(device):
            raise ValueError(f"{device} does not report support for {compute}.")
        self.model = WhisperModel(str(directory), device=device, compute_type=compute, local_files_only=True)
        self.device = str(self.model.model.device).lower()
        self.compute = str(self.model.model.compute_type).lower()
        if (self.device, self.compute) != (device, compute):
            raise ValueError(f"Loaded {self.device}/{self.compute}; expected {device}/{compute}.")
        self.label = f"{manifest['model']} · {manifest['revision']}"
        self.decode(np.zeros(3 * RATE, dtype=np.float32), 0.0)

    def decode(self, audio, start):
        segments, _ = self.model.transcribe(
            audio, language="en", beam_size=1, word_timestamps=True,
            condition_on_previous_text=False, vad_filter=False, temperature=0.0,
        )
        end = start + len(audio) / RATE
        return [
            Word(max(start, min(end, start + word.start)),
                 max(start, min(end, start + word.end)), word.word)
            for segment in segments for word in (segment.words or [])
            if word.word.strip()
        ]
