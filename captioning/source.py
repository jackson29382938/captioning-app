import queue
import threading
import time
import wave
from contextlib import contextmanager

import numpy as np
import soxr

from .decode import FIXTURES, RATE

REPLAY_WINDOW = 0.02


def devices():
    try:
        import sounddevice as sd

        return [
            {"id": index, "name": device["name"], "rate": int(device["default_samplerate"])}
            for index, device in enumerate(sd.query_devices())
            if device["max_input_channels"] >= 1
        ], None
    except Exception:
        return [], "PortAudio is unavailable. The prerecorded replay is ready to use."


@contextmanager
def open_replay(path):
    format_error = "Replay needs a 16 kHz mono 16-bit PCM WAV."
    try:
        with wave.open(str(path), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
                raise ValueError(format_error)
            if not wav.getnframes():
                raise ValueError("The replay WAV has no audio.")
            yield wav
    except (EOFError, wave.Error) as exc:
        raise ValueError(format_error) from exc


def read_wav(path):
    with open_replay(path) as wav:
        while data := wav.readframes(round(REPLAY_WINDOW * RATE)):
            yield np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768


def replay(session, path=FIXTURES / "smoke.wav"):
    start = time.monotonic()
    position = 0
    for audio in read_wav(path):
        position += len(audio)
        if session.stop_input.wait(max(0, start + position / RATE - time.monotonic())):
            break
        session.ingest(audio)


def microphone(session, device):
    import sounddevice as sd

    rate = int(sd.query_devices(device, "input")["default_samplerate"])
    pending = queue.Queue(maxsize=48)
    reported_stop = threading.Event()
    previous_adc = None
    previous_size = 0
    position = 0

    def callback(indata, frames, timing, status):
        nonlocal previous_adc, previous_size, position
        adc = timing.inputBufferAdcTime
        missing = 0
        if previous_adc is not None and adc and previous_adc:
            interval = round((adc - previous_adc) * rate)
            if interval - previous_size > rate * 0.005:
                missing = interval - previous_size
        estimated = bool(status.input_overflow and not missing)
        if estimated:
            missing = frames
        position += missing
        try:
            pending.put_nowait((position, indata[:, 0].copy(), estimated))
        except queue.Full:
            pass  # The next queued callback carries its absolute native sample position.
        position += frames
        previous_adc, previous_size = adc, frames

    stream = sd.InputStream(
        device=device, channels=1, dtype="float32", samplerate=rate,
        callback=callback, finished_callback=reported_stop.set,
    )
    resampler = soxr.ResampleStream(rate, RATE, 1, dtype="float32")
    expected = 0

    def drain(block):
        nonlocal resampler, expected
        native_start, audio, estimated = block
        if native_start > expected:
            session.ingest(resampler.resample_chunk(np.empty(0, dtype=np.float32), last=True))
            session.source_gap(
                round(native_start * RATE / rate),
                "Capture interrupted (estimated)" if estimated else "Audio input dropped samples",
            )
            resampler = soxr.ResampleStream(rate, RATE, 1, dtype="float32")
        expected = native_start + len(audio)
        session.ingest(resampler.resample_chunk(audio))

    with stream:
        while not session.stop_input.is_set():
            try:
                drain(pending.get(timeout=0.2))
            except queue.Empty:
                if reported_stop.is_set() or not stream.active:
                    break
        failed = not session.stop_input.is_set()
    while not pending.empty():
        drain(pending.get_nowait())
    session.ingest(resampler.resample_chunk(np.empty(0, dtype=np.float32), last=True))
    if position > expected:
        session.source_gap(round(position * RATE / rate), "Audio input dropped samples at stop")
    if failed:
        session.source_gap(session.position + RATE // 5, "Audio input ended unexpectedly")
        raise RuntimeError("Input device disconnected. Reconnect it or select replay.")
