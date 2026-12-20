"""Loopback-only pilot. Run with python run.py and open the printed URL."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import secrets
from threading import Thread, Event
from urllib.parse import urlsplit

from backend.api import App
from backend.store import Local

ROOT = Path(__file__).parent
WEB = ROOT / "web"


class Server(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, payload, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlsplit(self.path).path
        if self.headers.get("Host") not in self.server.hosts:
            return self.send_error(403)
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/index.html#" + self.server.app.demo_token())
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        target = (WEB / path.lstrip("/")).resolve()
        if target.parent != WEB.resolve() or not target.is_file():
            return self.send_error(404)
        types = {".js": "text/javascript", ".svg": "image/svg+xml"}
        self.respond(200, target.read_bytes(), types.get(target.suffix) or mimetypes.guess_type(path)[0])

    def do_POST(self):
        if self.headers.get("Host") not in self.server.hosts or not self.path.startswith("/api/"):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 8192:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            status, body = self.server.app.request(self.path[5:], token, data)
        except ValueError:
            status, body = 400, {"message": "Invalid submission."}
        except Exception as exc:
            print("Request failed", type(exc).__name__)
            status, body = 500, {"message": "Could not process this request."}
        self.respond(status, json.dumps(body).encode())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--fresh", action="store_true", help="Start a new, independent demo roster")
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--weather", action="store_true", help="Check public weather feeds at startup")
    parser.add_argument("--schedule", action="store_true", help="Run the one-shot check-in schedule")
    args = parser.parse_args()
    directory = ROOT / ".local"
    if args.fresh:
        directory = directory / secrets.token_hex(6)
    app = App(Local(directory), secrets.token_bytes(32), timeout=args.timeout)
    app.bootstrap()
    if args.weather:
        app.refresh()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Server)
    server.hosts = {f"{name}:{args.port}" for name in ("localhost", "127.0.0.1")}
    server.app = app
    stop = Event()

    def timer():
        while not stop.wait(1):
            try:
                app.tick()
                if args.schedule:
                    app.schedule()
            except Exception as exc:
                print("Timer deferred", type(exc).__name__)

    Thread(target=timer, daemon=True).start()
    print(f"HIMAKAVACH local demo http://127.0.0.1:{args.port}/", flush=True)
    try:
        server.serve_forever()
    finally:
        stop.set()
        server.server_close()


if __name__ == "__main__":
    main()
