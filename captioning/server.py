import argparse
import ipaddress
import json
import mimetypes
import shutil
import ssl
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import qrcode
import qrcode.image.svg

from .decode import FIXTURES, RATE, FixtureDecoder, WhisperDecoder, describe_model
from .session import Session
from .source import devices, microphone, open_replay, replay

WEB = Path(__file__).with_name("web")
ASSETS = {"/style.css", "/app.js"}
COOKIE = "caption_viewer"
HEARTBEAT = 1.0


class Meter:
    def __init__(self, device):
        self.stop_input = threading.Event()
        self.level = 0
        self.error = None
        self.position = 0
        self.thread = threading.Thread(target=self.run, args=(device,), daemon=True)
        self.thread.start()

    def run(self, device):
        try:
            microphone(self, device)
        except Exception:
            self.error = "Could not check this input. Review microphone permission and device selection."
        finally:
            self.stop_input.set()

    def ingest(self, audio):
        self.position += len(audio)
        if len(audio):
            self.level = min(1.0, float(np.max(np.abs(audio))))

    def source_gap(self, position, reason):
        self.position = position

    def stop(self):
        self.stop_input.set()
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            raise ValueError("The input is still being released.")


class App:
    def __init__(self, decoder, replay_path, viewer_origin):
        self.decoder = decoder
        self.replay_path = replay_path
        self.viewer_origin = viewer_origin
        self.session = None
        self.meter = None
        self.guard = threading.RLock()
        self.inputs, self.input_error = devices()
        self.demo_only = isinstance(decoder, FixtureDecoder)

    def action(self, name, body):
        with self.guard:
            session = self.session
            if name == "devices":
                self.inputs, self.input_error = devices()
            elif name == "meter":
                if session and session.phase not in {"finished", "failed"}:
                    raise ValueError("Stop the session before checking another input.")
                self.stop_meter()
                if body.get("device") is not None:
                    self.meter = Meter(self.device(body))
            elif name == "start":
                if session and session.phase not in {"finished", "failed"}:
                    raise ValueError("Finish the current session first.")
                if session and not session.input_released.is_set():
                    raise ValueError("Wait for the audio input to be released.")
                self.stop_meter()
                mode = body.get("mode")
                if mode == "replay":
                    label = ("Prerecorded smoke test" if self.replay_path == FIXTURES / "smoke.wav"
                             else self.replay_path.name)

                    def source(target):
                        replay(target, self.replay_path)
                elif mode == "microphone" and not self.demo_only:
                    device = self.device(body)
                    label = next(item["name"] for item in self.inputs if item["id"] == device)

                    def source(target):
                        microphone(target, device)
                else:
                    raise ValueError("Select an available audio source.")
                new = Session(self.decoder, label, source, save_audio=body.get("record") is True)
                self.clear()
                self.session = new
                new.start()
            elif name == "clear":
                if session and (session.phase not in {"finished", "failed"} or not session.input_released.is_set()):
                    raise ValueError("End capture before clearing the session.")
                self.clear()
            elif name in {"stop", "tail", "pair"}:
                if not session:
                    raise ValueError("Start a session first.")
                if name == "stop":
                    session.request_stop()
                elif name == "tail":
                    if type(body.get("keep")) is not bool:
                        raise ValueError("Choose whether to finalize the tail.")
                    session.choose_tail(body["keep"])
                else:
                    if not self.viewer_origin:
                        raise ValueError("The LAN viewer is disabled. Use the wired display.")
                    ticket = session.issue_ticket()
                    link = f"{self.viewer_origin}/#pair={ticket}"
                    qr = qrcode.make(link, image_factory=qrcode.image.svg.SvgPathFillImage, border=3)
                    return {"link": link, "qr": qr.to_string(encoding="unicode")}
            else:
                raise ValueError("Unknown operator action.")
            return self.status()

    def stop_meter(self):
        if self.meter:
            self.meter.stop()
            self.meter = None

    def clear(self):
        session = self.session
        self.session = None
        if session:
            with session.changed:
                session.lease = session.ticket = None
                session.changed.notify_all()
            if hasattr(session, "recording_dir"):
                session.recording_dir.cleanup()

    def device(self, body):
        device = body.get("device")
        if type(device) is not int or not any(item["id"] == device for item in self.inputs):
            raise ValueError("Select a valid audio input.")
        return device

    def status(self):
        with self.guard:
            session = self.session
            state = {"model": self.decoder.label, "backend": self.decoder.device,
                     "precision": self.decoder.compute, "viewer_origin": self.viewer_origin,
                     "demo_only": self.demo_only, "inputs": self.inputs,
                     "input_error": self.input_error, "phase": "idle",
                     "meter": bool(self.meter and not self.meter.stop_input.is_set()),
                     "level": self.meter.level if self.meter else 0,
                     "error": self.meter.error if self.meter else None}
            if session:
                with session.changed:
                    state.update(
                        id=session.id, phase=session.phase, state=session.viewer_state(),
                        source=session.label, backlog=round(session.backlog, 2),
                        elapsed=round(session.position / RATE, 2),
                        level=session.level if session.phase == "running" else state["level"],
                        viewers=int(session.viewers > 0 and session.phase not in {"finished", "failed"}
                                    and bool(session.lease) and time.monotonic() < session.expires),
                        decode_ms=session.decode_ms, dropped=round(session.dropped, 2),
                        error=state["error"] or session.error,
                        recording=bool(session.saved_path and not session.recording),
                        released=session.input_released.is_set(),
                    )
            return state


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 16

    def __init__(self, address, app, operator, tls=None):
        self.app = app
        self.operator = operator
        self.tls = tls is not None
        super().__init__(address, Handler)
        if tls:
            self.socket = tls.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, *_):
        pass

    @property
    def app(self):
        return self.server.app

    @property
    def route(self):
        return urlsplit(self.path).path

    def valid_host(self):
        port = self.server.server_port
        if self.server.operator:
            names = {"127.0.0.1", "localhost"}
            allowed = names | {f"{name}:{port}" for name in names}
        else:
            allowed = {urlsplit(self.app.viewer_origin).netloc}
        return self.headers.get("Host", "").lower() in allowed

    def same_origin(self):
        scheme = "https" if self.server.tls else "http"
        return self.headers.get("Origin") == f"{scheme}://{self.headers.get('Host')}"

    def headers_for(self, status, content_type, length=None, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
                         "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if length is not None:
            self.send_header("Content-Length", str(length))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def send(self, status, body, content_type, extra=()):
        if isinstance(body, str):
            body = body.encode()
        self.headers_for(status, content_type, len(body), extra)
        self.wfile.write(body)

    def json(self, status, body, extra=()):
        self.send(status, json.dumps(body), "application/json; charset=utf-8", extra)

    def do_GET(self):
        if not self.valid_host():
            self.close_connection = True
            self.json(421, {"error": "Use this service’s advertised address."})
            return
        route = self.route
        if route == "/" or route in ASSETS or (route == "/display" and self.server.operator):
            name = ("viewer.html" if route == "/display" or not self.server.operator else "operator.html"
                    ) if route in {"/", "/display"} else route.lstrip("/")
            content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
            self.send(200, (WEB / name).read_bytes(), f"{content_type}; charset=utf-8")
        elif route == "/events":
            self.stream()
        elif self.server.operator and route == "/api/status":
            self.json(200, self.app.status())
        elif self.server.operator and route in {"/export.txt", "/export.vtt", "/recording.wav"}:
            self.export(route)
        else:
            self.json(404, {"error": "Page not found."})

    def do_POST(self):
        if not self.valid_host() or not self.same_origin():
            self.close_connection = True
            self.json(403, {"error": "Same-origin request required."})
            return
        route = self.route
        if ((self.server.operator and not route.startswith("/api/"))
                or (not self.server.operator and route != "/pair")):
            self.close_connection = True
            self.json(404, {"error": "Page not found."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError("A small JSON body is required.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("A JSON object is required.")
        except (ValueError, TimeoutError):
            self.close_connection = True
            self.json(400, {"error": "Invalid request."})
            return
        if route == "/pair":
            ticket = body.get("ticket")
            with self.app.guard:
                session = self.app.session
                lease = session.pair(ticket) if session and isinstance(ticket, str) else None
            if not lease:
                self.json(403, {"error": "This link expired or was already used. Ask the operator for a new one."})
                return
            secure = "; Secure" if self.server.tls else ""
            self.json(200, {"paired": True}, [
                ("Set-Cookie", f"{COOKIE}={lease}; HttpOnly; SameSite=Strict; Path=/{secure}")
            ])
            return
        try:
            result = self.app.action(route.removeprefix("/api/"), body)
        except (ValueError, OSError) as exc:
            self.json(409, {"error": str(exc)})
        else:
            self.json(200, result)

    def lease(self):
        cookies = SimpleCookie()
        cookies.load(self.headers.get("Cookie", ""))
        return cookies[COOKIE].value if COOKIE in cookies else ""

    def stream(self):
        operator = self.server.operator
        session = None
        lease = self.lease()
        if not operator:
            with self.app.guard:
                session = self.app.session
                if session:
                    with session.changed:
                        if (session.phase not in {"finished", "failed"}
                                and session.authorized(lease)):
                            session.viewers += 1
                        else:
                            session = None
                if not session:
                    self.json(403, {"error": "An active viewer link is required."})
                    return
        self.close_connection = True
        headers = [("Connection", "close"), ("X-Accel-Buffering", "no"), ("Content-Encoding", "identity")]
        cursor = self.headers.get("Last-Event-ID")
        if not cursor and operator:
            cursor = urlsplit(self.path).query.removeprefix("cursor=") or None
        try:
            self.headers_for(200, "text/event-stream; charset=utf-8", extra=headers)
            while True:
                if operator:
                    session = self.app.session
                    if session is None:
                        if cursor != "idle":
                            self.event({"id": "", "sequence": 0, "type": "snapshot", "state": "idle",
                                        "lines": [], "draft": None}, "idle")
                            cursor = "idle"
                        time.sleep(HEARTBEAT)
                        self.event({"type": "heartbeat", "state": "idle"})
                        continue
                with session.changed:
                    allowed = operator or (session is self.app.session and session.authorized(lease))
                    if not allowed:
                        self.event({"type": "revoked"})
                        return
                    items = session.payloads(cursor)
                    state = session.viewer_state()
                for item in items:
                    cursor = f"{item['id']}:{item['sequence']}"
                    self.event(item, cursor)
                self.event({"type": "heartbeat", "state": state})
                with session.changed:
                    if not items or session.sequence == items[-1]["sequence"]:
                        session.changed.wait(timeout=HEARTBEAT)
        except (ConnectionError, TimeoutError):
            pass
        finally:
            if session and not operator:
                with session.changed:
                    session.viewers -= 1

    def event(self, item, event_id=None):
        prefix = f"id: {event_id}\n" if event_id else ""
        self.wfile.write(f"{prefix}data: {json.dumps(item, ensure_ascii=False)}\n\n".encode())
        self.wfile.flush()

    def export(self, route):
        with self.app.guard:
            session = self.app.session
            if not session or session.phase not in {"finished", "failed"} or not session.input_released.is_set():
                self.json(409, {"error": "Finish the session before downloading."})
                return
            if route == "/recording.wav":
                if not session.saved_path or not session.saved_path.is_file():
                    self.json(404, {"error": "No opt-in recording is available."})
                    return
                with session.saved_path.open("rb") as audio:
                    self.headers_for(200, "audio/wav", session.saved_path.stat().st_size,
                                     [("Content-Disposition", 'attachment; filename="recording.wav"')])
                    shutil.copyfileobj(audio, self.wfile)
            else:
                kind = route.split(".")[-1]
                self.send(200, session.export(kind), "text/vtt" if kind == "vtt" else "text/plain",
                          [("Content-Disposition", f'attachment; filename="captions.{kind}"')])


def main():
    parser = argparse.ArgumentParser(description="Local captioning host")
    sub = parser.add_subparsers(dest="command", required=True)
    pin = sub.add_parser("pin-model", help="Hash a known local model into a launch manifest")
    pin.add_argument("directory", type=Path)
    pin.add_argument("--name", default="large-v3")
    pin.add_argument("--revision", required=True)
    pin.add_argument("--device", default="mps")
    pin.add_argument("--compute-type", default="float16")
    serve = sub.add_parser("serve")
    serve.add_argument("--manifest", type=Path)
    serve.add_argument("--replay", type=Path, default=FIXTURES / "smoke.wav")
    serve.add_argument("--operator-port", type=int, default=3000)
    serve.add_argument("--viewer-bind", type=ipaddress.IPv4Address,
                       help="Selected private LAN IPv4 address. Omit for wired display only.")
    serve.add_argument("--viewer-port", type=int, default=3030)
    serve.add_argument("--cert", type=Path)
    serve.add_argument("--key", type=Path)
    args = parser.parse_args()
    if args.command == "pin-model":
        manifest = dict(directory=str(args.directory.resolve()), model=args.name,
                        revision=args.revision, device=args.device, compute_type=args.compute_type,
                        versions={"faster-whisper": "1.2.1", "ctranslate2": "4.9.1"},
                        files=describe_model(args.directory))
        print(json.dumps(manifest, indent=2))
        return
    if args.replay != FIXTURES / "smoke.wav" and not args.manifest:
        parser.error("A custom replay requires a verified Whisper model manifest.")
    if bool(args.cert) != bool(args.key) or (args.cert and not args.viewer_bind):
        parser.error("TLS requires the viewer address, certificate, and key.")
    tls = viewer_origin = None
    if args.viewer_bind:
        ip = args.viewer_bind
        if ip not in ipaddress.IPv4Network("127.0.0.0/8") and not any(
            ip in ipaddress.IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        ):
            parser.error("Choose a private LAN IPv4 address.")
        if args.cert:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(args.cert, args.key)
        if args.manifest and not tls and not ip.is_loopback:
            parser.error("A trusted certificate and key are required for networked live inference. "
                         "Use the wired display, or use the synthetic fixture for the HTTP rehearsal.")
        scheme, default_port = ("https", 443) if tls else ("http", 80)
        port_suffix = "" if args.viewer_port == default_port else f":{args.viewer_port}"
        viewer_origin = f"{scheme}://{ip}{port_suffix}"
    try:
        with open_replay(args.replay):
            pass
        print("Preparing local decoder…", flush=True)
        decoder = WhisperDecoder(args.manifest) if args.manifest else FixtureDecoder()
        app = App(decoder, args.replay, viewer_origin)
        operator = Server(("127.0.0.1", args.operator_port), app, True)
        if viewer_origin:
            viewer = Server((str(args.viewer_bind), args.viewer_port), app, False, tls)
            threading.Thread(target=viewer.serve_forever, daemon=True).start()
            print(f"Viewer ready at {viewer_origin}", flush=True)
        print(f"Operator ready at http://127.0.0.1:{args.operator_port}", flush=True)
        operator.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, KeyError, ImportError) as exc:
        parser.exit(1, f"Captioning setup failed: {exc}\n")


if __name__ == "__main__":
    main()
