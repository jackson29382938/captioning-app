import http.client
import json
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

import numpy as np

from captioning.decode import FIXTURES, RATE, FixtureDecoder, Stitcher, Word, describe_model
from captioning.server import App, Server
from captioning.session import MAX_AUDIO, Session
from captioning.source import read_wav


class Stitching(unittest.TestCase):
    def test_model_manifest_hashes_an_optional_preprocessor_when_present(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            required = {"config.json", "model.bin", "tokenizer.json", "vocabulary.txt"}
            for name in required:
                (path / name).write_text("model file")
            self.assertEqual(describe_model(path).keys(), required)
            (path / "preprocessor_config.json").write_text("{}")
            self.assertEqual(describe_model(path).keys(), required | {"preprocessor_config.json"})

    def test_invalid_and_empty_replays_fail_before_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "replay.wav"
            path.write_bytes(b"not a WAV")
            with self.assertRaisesRegex(ValueError, "16 kHz mono"):
                next(read_wav(path))
            with wave.open(str(path), "wb") as output:
                output.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            with self.assertRaisesRegex(ValueError, "has no audio"):
                next(read_wav(path))

    def test_jitter_cannot_repeat_the_commit_and_an_actual_repeat_can(self):
        stitch = Stitcher(holdback=1.0)
        words = [Word(0.55, 0.9, "go"), Word(1.2, 1.45, "there")]
        final, draft = stitch.update(words, 1.8)
        self.assertEqual([w.text for w in final], ["go"])
        self.assertEqual([w.text for w in draft], ["there"])
        revised = [Word(0.65, 1.02, "Go,"), Word(1.05, 1.35, "go"), Word(1.4, 1.7, "back.")]
        final, draft = stitch.update(revised, 2.6)
        self.assertEqual([w.text for w in final], ["go", "back."])
        self.assertEqual(draft, [])

    def test_dropped_windows_and_source_gaps_are_visible(self):
        def source(s):
            s.ingest(np.zeros(MAX_AUDIO + RATE, dtype=np.float32))
            s.source_gap(s.position + RATE, "Test input gap")
            s.ingest(np.zeros(RATE, dtype=np.float32))

        session = Session(FixtureDecoder(), "Test", source)
        session.start()
        with session.changed:
            self.assertTrue(session.changed.wait_for(lambda: session.phase == "finished", 3))
            gaps = sorted((line["start"], line["end"]) for line in session.lines if line["type"] == "gap")
        self.assertEqual(gaps, [(0, 13), (13, 14)])
        self.assertEqual(session.dropped, 14)
        self.assertIn("00:00:13.000 --> 00:00:14.000", session.export("vtt"))

    def test_stop_releases_input_and_discards_only_the_uncommitted_tail(self):
        entering = threading.Event()

        def source(s):
            s.ingest(np.zeros(4 * RATE, dtype=np.float32))
            entering.set()
            s.stop_input.wait(3)

        session = Session(FixtureDecoder(), "Test", source)
        session.start()
        self.assertTrue(entering.wait(2))
        with session.changed:
            self.assertTrue(session.changed.wait_for(lambda: session.draft is not None, 2))
        session.request_stop()
        self.assertTrue(session.input_released.wait(2))
        before = session.export("txt")
        session.choose_tail(False)
        with session.changed:
            self.assertTrue(session.changed.wait_for(lambda: session.phase == "finished", 2))
        self.assertEqual(session.export("txt"), before)
        self.assertIsNone(session.draft)

    def test_wav_and_timed_reference_are_local_pcm(self):
        fixture = FixtureDecoder()
        size = sum(len(block) for block in read_wav(FIXTURES / "smoke.wav"))
        self.assertGreater(size / RATE, fixture.words[-1].end)
        self.assertEqual(" ".join(word.text for word in fixture.words),
                         " ".join((FIXTURES / "smoke.txt").read_text().split()))


class Transport(unittest.TestCase):
    def setUp(self):
        self.app = App(FixtureDecoder(), FIXTURES / "smoke.wav", None)
        self.operator = Server(("127.0.0.1", 0), self.app, True)
        self.viewer = Server(("127.0.0.1", 0), self.app, False)
        self.app.viewer_origin = f"http://127.0.0.1:{self.viewer.server_port}"
        for server in (self.operator, self.viewer):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
        self.app.action("start", {"mode": "replay"})

    def tearDown(self):
        if self.app.session:
            self.app.session.stop_input.set()

    def response(self, server, path, method="GET", body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=4)
        self.addCleanup(conn.close)
        if body is not None:
            body = json.dumps(body)
            headers.setdefault("Content-Type", "application/json")
            headers.setdefault("Origin", f"http://127.0.0.1:{server.server_port}")
        conn.request(method, path, body, headers)
        return conn, conn.getresponse()

    def pair(self):
        details = self.app.action("pair", {})
        self.assertIn("<svg", details["qr"])
        ticket = details["link"].split("#pair=")[1]
        _, response = self.response(self.viewer, "/pair", "POST", {"ticket": ticket})
        self.assertEqual(response.status, 200)
        self.assertIn("HttpOnly", response.getheader("Set-Cookie"))
        response.read()
        _, duplicate = self.response(self.viewer, "/pair", "POST", {"ticket": ticket})
        self.assertEqual(duplicate.status, 403)
        duplicate.read()
        return response.getheader("Set-Cookie").split(";")[0]

    def event(self, response):
        data = {}
        while True:
            line = response.readline().decode().rstrip()
            if not line:
                return data
            if ": " in line:
                name, value = line.split(": ", 1)
                data[name] = json.loads(value) if name == "data" else value

    def test_permissions_replay_deduplication_and_revoke(self):
        _, response = self.response(self.viewer, "/events")
        self.assertEqual(response.status, 403)
        response.read()
        _, response = self.response(self.operator, "/api/stop", "POST", {}, Origin="https://other.example")
        self.assertEqual(response.status, 403)
        response.read()
        _, response = self.response(self.operator, "/api/status", Host="other.example")
        self.assertEqual(response.status, 421)
        response.read()
        cookie = self.pair()
        for path in ("/api/status", "/recording.wav", "/export.txt", "/fixtures/smoke.wav"):
            _, response = self.response(self.viewer, path, Cookie=cookie)
            self.assertEqual(response.status, 404)
            response.read()
        _, response = self.response(self.viewer, "/api/stop", "POST", {}, Cookie=cookie)
        self.assertEqual(response.status, 404)
        response.read()
        connection, response = self.response(self.viewer, "/events", Cookie=cookie)
        first = self.event(response)
        self.assertEqual(first["data"]["type"], "snapshot")
        response.close()
        connection.close()

        session = self.app.session
        with session.changed:
            session._line("final", 0.2, 0.4, "First")
            session._line("final", 0.5, 0.8, "Second")
        _, response = self.response(self.viewer, "/events", Cookie=cookie, **{"Last-Event-ID": first["id"]})
        self.assertEqual(self.event(response)["data"]["line"]["text"], "First")
        self.assertEqual(self.event(response)["data"]["line"]["text"], "Second")
        self.assertEqual(self.event(response)["data"]["type"], "heartbeat")
        _, fresh = self.response(self.viewer, "/events", Cookie=cookie, **{"Last-Event-ID": "expired:99"})
        self.assertEqual([line["text"] for line in self.event(fresh)["data"]["lines"]], ["First", "Second"])

        self.app.action("stop", {})
        self.assertTrue(session.input_released.wait(3))
        self.app.action("tail", {"keep": False})
        with session.changed:
            self.assertTrue(session.changed.wait_for(lambda: session.phase == "finished", 3))
        _, denied = self.response(self.viewer, "/events", Cookie=cookie)
        self.assertEqual(denied.status, 403)
        denied.read()
        _, export = self.response(self.operator, "/export.txt")
        self.assertEqual(export.read().decode().splitlines(), ["First", "Second"])
        self.app.action("clear", {})
        while event := self.event(fresh):
            if event.get("data", {}).get("type") == "revoked":
                break
        self.assertEqual(event.get("data", {}).get("type"), "revoked")

    def test_old_cursor_and_expired_ticket(self):
        session = self.app.session
        ticket = session.issue_ticket()
        with session.changed:
            session.expires = time.monotonic() - 1
            for number in range(400):
                session._emit("status", state="live")
            self.assertEqual(session.payloads(f"{session.id}:0")[0]["type"], "snapshot")
        self.assertIsNone(session.pair(ticket))


if __name__ == "__main__":
    unittest.main()
