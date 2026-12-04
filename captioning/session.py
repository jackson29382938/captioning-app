import math
import secrets
import tempfile
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

from .decode import RATE, Stitcher, phrase

WINDOW = 5 * RATE
HOP = int(1.25 * RATE)
FIRST = int(3 * RATE)
MAX_AUDIO = 12 * RATE
STALE = 4.0
PAIR_TTL = 45 * 60


class Session:
    def __init__(self, decoder, label, source, save_audio=False):
        self.decoder = decoder
        self.label = label
        self.source = source
        self.id = secrets.token_hex(12)
        self.changed = threading.Condition()
        self.stop_input = threading.Event()
        self.input_released = threading.Event()
        self.phase = "running"
        self.choice = None
        self.error = None
        self.position = self.base = self.processed = 0
        self.audio = np.empty(0, dtype=np.float32)
        self.level = 0
        self.last_audio = time.monotonic()
        self.lines = []
        self.draft = None
        self.events = deque(maxlen=384)
        self.sequence = 0
        self.ticket = self.lease = None
        self.expires = 0
        self.viewers = 0
        self.decode_ms = 0
        self.dropped = 0.0
        self.saved_path = None
        self.recording = None
        if save_audio:
            directory = tempfile.TemporaryDirectory(prefix="captioning-")
            self.saved_path = Path(directory.name) / "recording.wav"
            self.recording_dir = directory
            self.recording = wave.open(str(self.saved_path), "wb")
            self.recording.setparams((1, 2, RATE, 0, "NONE", "not compressed"))

    def start(self):
        threading.Thread(target=self._infer, daemon=True).start()
        threading.Thread(target=self._capture, daemon=True).start()

    def _record(self, audio):
        if self.recording is not None:
            try:
                samples = (np.clip(audio, -1, 1 - 1 / 32768) * 32768).astype("<i2")
                self.recording.writeframesraw(samples.tobytes())
            except OSError:
                self.error = "Research recording could not be written."
                try:
                    self.recording.close()
                except OSError:
                    pass
                self.recording = None
                self.saved_path = None

    def ingest(self, audio):
        if not len(audio):
            return
        with self.changed:
            self._record(audio)
            self.position += len(audio)
            self.last_audio = time.monotonic()
            self.level = min(1.0, float(np.max(np.abs(audio))))
            self.audio = np.concatenate((self.audio, audio))[-MAX_AUDIO:].copy()
            self.base = self.position - len(self.audio)
            self.changed.notify_all()

    def source_gap(self, position, reason):
        with self.changed:
            position = max(self.position, position)
            if self.recording is not None:
                for start in range(self.position, position, RATE):
                    self._record(np.zeros(min(RATE, position - start), dtype=np.float32))
            self._gap(self.position / RATE, position / RATE, reason)
            self.audio = np.empty(0, dtype=np.float32)
            self.base = self.position = position
            self.changed.notify_all()

    def _capture(self):
        try:
            self.source(self)
        except Exception as exc:
            with self.changed:
                self.error = str(exc) if isinstance(exc, RuntimeError) else "Audio source failed. Check its format or connection."
                self.stop_input.set()
        finally:
            with self.changed:
                if self.recording is not None:
                    try:
                        self.recording.close()
                    except OSError:
                        self.saved_path = None
                        self.error = "Research recording could not be finalized."
                    self.recording = None
                self.input_released.set()
                if self.phase == "failing":
                    self.phase = "failed"
                    self.ticket = None
                    self._emit("status", state="finished")
                    return
                if self.stop_input.is_set():
                    self.phase = "tail"
                else:
                    self.phase = "finalizing"
                    self.choice = True
                self._emit("status", state=self.viewer_state())

    def request_stop(self):
        with self.changed:
            if self.phase != "running":
                raise ValueError("There is no running source.")
            self.phase = "stopping"
            self.stop_input.set()
            self._emit("status", state=self.viewer_state())

    def choose_tail(self, keep):
        with self.changed:
            if self.phase != "tail":
                raise ValueError("Wait for the audio input to be released.")
            self.choice = keep
            self.phase = "finalizing"
            self._emit("status", state=self.viewer_state())

    def _emit(self, kind, **data):
        self.sequence += 1
        item = {"id": self.id, "sequence": self.sequence, "type": kind, **data}
        self.events.append(item)
        self.changed.notify_all()

    def _draft(self, words):
        updated = {"start": words[0].start, "end": words[-1].end, "text": phrase(words)} if words else None
        if updated != self.draft:
            self.draft = updated
            self._emit("draft", draft=updated)

    def _line(self, kind, start, end, text):
        item = {"type": kind, "start": start, "end": max(end, start), "text": text}
        self.lines.append(item)
        self._emit(kind, line=item)

    def _gap(self, start, end, reason):
        self.dropped += max(0, end - start)
        self._draft([])
        self._line("gap", start, end, reason)

    def _infer(self):
        stitch = Stitcher()
        try:
            self._decode_windows(stitch)
        except Exception:
            with self.changed:
                self.stop_input.set()
                self.error = "Local inference failed. Check the model and backend before restarting."
                self._gap(stitch.through, self.position / RATE, "Inference stopped")
                self.phase = "failed" if self.input_released.is_set() else "failing"
                self._emit("status", state=self.viewer_state())
                self.ticket = None

    def _decode_windows(self, stitch):
        target = FIRST
        while True:
            with self.changed:
                self.changed.wait_for(
                    lambda: self.choice is not None
                    or (self.phase == "running" and self.position >= target)
                )
                if self.choice is False:
                    self._draft([])
                    break
                final = self.choice is True
                end = self.position if final else max(target, self.position - HOP // 2)
                start = max(self.base, end - WINDOW)
                if start / RATE > stitch.through:
                    gap_end = start / RATE
                    # Source gaps are already surfaced. Mark only uncovered speech before them.
                    cursor = stitch.through
                    gaps = sorted(
                        (line["start"], line["end"]) for line in self.lines
                        if line["type"] == "gap" and line["end"] > cursor and line["start"] < gap_end
                    )
                    for gap_start, previous_end in gaps:
                        if gap_start > cursor:
                            self._gap(cursor, gap_start, "Audio was outside the available inference window")
                        cursor = max(cursor, previous_end)
                    if gap_end > cursor:
                        self._gap(cursor, gap_end, "Audio was outside the available inference window")
                    stitch.skip(gap_end)
                audio = self.audio[start - self.base:end - self.base].copy()
            tick = time.monotonic()
            words = self.decoder.decode(audio, start / RATE) if len(audio) else []
            with self.changed:
                self.decode_ms = round((time.monotonic() - tick) * 1000)
                if self.phase in {"stopping", "tail"} or (not final and self.choice is not None):
                    continue
                committed, provisional = stitch.update(words, end / RATE, final=final)
                if committed:
                    self._line("final", committed[0].start, committed[-1].end, phrase(committed))
                self._draft(provisional)
                self.processed = end
                if final:
                    break
                target = end + HOP
        with self.changed:
            self.phase = "finished"
            self.ticket = None
            self._emit("status", state="finished")

    def viewer_state(self):
        if self.phase in {"finished", "failed"}:
            return "finished"
        if self.phase != "running":
            return "finishing"
        if time.monotonic() - self.last_audio > STALE or self.backlog > STALE:
            return "delayed"
        return "live"

    @property
    def backlog(self):
        return max(0, (self.position - self.processed) / RATE)

    def issue_ticket(self):
        with self.changed:
            if self.phase not in {"running", "stopping", "tail", "finalizing"}:
                raise ValueError("Start a session before pairing a viewer.")
            self.ticket = secrets.token_urlsafe(32)
            self.lease = None
            self.expires = time.monotonic() + PAIR_TTL
            self.changed.notify_all()
            return self.ticket

    def pair(self, ticket):
        with self.changed:
            if not self.ticket or time.monotonic() >= self.expires:
                return None
            if not secrets.compare_digest(ticket.encode(), self.ticket.encode()):
                return None
            self.lease = secrets.token_urlsafe(32)
            self.ticket = None
            return self.lease

    def authorized(self, lease):
        return bool(self.lease and time.monotonic() < self.expires
                    and secrets.compare_digest(lease.encode(), self.lease.encode()))

    def payloads(self, last_id):
        if last_id is not None and last_id.startswith(self.id + ":"):
            try:
                sequence = int(last_id.rsplit(":", 1)[1])
                oldest = self.events[0]["sequence"] if self.events else self.sequence + 1
                if oldest - 1 <= sequence <= self.sequence:
                    return [event for event in self.events if event["sequence"] > sequence]
            except ValueError:
                pass
        return [{"id": self.id, "sequence": self.sequence, "type": "snapshot",
                 "lines": sorted(self.lines, key=lambda line: line["start"]),
                 "draft": self.draft, "state": self.viewer_state(), "source": self.label}]

    def export(self, kind):
        with self.changed:
            lines = sorted(self.lines, key=lambda line: line["start"])
        if kind == "txt":
            return "\n".join(
                item["text"] if item["type"] == "final" else f"[{stamp(item['start'])}] {item['text']}"
                for item in lines
            ) + "\n"
        cues = []
        for line in lines:
            start = line["start"]
            end = max(start + 0.05, line["end"])
            safe = line["text"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            cues.append(f"{stamp(start)} --> {stamp(end)}\n{safe}")
        return "WEBVTT\n\n" + "\n\n".join(cues) + "\n"


def stamp(seconds):
    millis = max(0, math.floor(seconds * 1000))
    hours, millis = divmod(millis, 3_600_000)
    minutes, millis = divmod(millis, 60_000)
    secs, millis = divmod(millis, 1000)
    return f"{hours:02}:{minutes:02}:{secs:02}.{millis:03}"
