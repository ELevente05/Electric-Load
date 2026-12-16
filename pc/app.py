"""Loopback HTTP interface for the station. No generic serial or file APIs."""
import argparse
import json
import mimetypes
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from model import workbook
from station import Station, ports

HERE = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, body, content_type="application/json", status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                            f"localhost:{self.server.server_port}")

    def do_GET(self):
        if not self.valid_host():
            return self.send_error(403)
        if self.path in ("/", "/style.css", "/app.js", "/example.xlsx"):
            path = HERE / (self.path[1:] or "index.html")
            return self.send_data(path.read_bytes(), mimetypes.guess_type(path)[0] or "application/octet-stream")
        if self.path == "/samples.csv":
            station = self.server.station
            with station.lock:
                if not station.folder:
                    return self.send_error(404)
                path = station.folder / "samples.csv"
                length = path.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", f'attachment; filename="{path.parent.name}.csv"')
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with path.open("rb") as file:
                while length:
                    chunk = file.read(min(65536, length))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    length -= len(chunk)
            return
        self.send_error(404)

    def do_POST(self):
        # A custom header blocks cross-origin form submissions. Never enable CORS.
        if not self.valid_host() or self.headers.get("X-Station") != "1":
            return self.send_error(403)
        station = self.server.station
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1_000_000:
                raise ValueError("Request must be smaller than 1 MB.")
            body = self.rfile.read(length)
            if self.path == "/profile":
                return self.send_data(workbook(body))
            if self.path != "/api":
                return self.send_error(404)
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Expected an object.")
            if data.get("op") == "status":
                return self.send_data(station.status(int(data.get("after", 0)), data.get("run")))
            if data.get("op") == "ports":
                return self.send_data(ports())
            station.command(data)
            self.send_data({"ok": True})
        except (ValueError, TypeError, OverflowError, RecursionError, OSError) as exc:
            self.send_data({"error": str(exc)}, status=400)


def serve(server):
    done = threading.Event()

    def work():
        while not done.wait(0.01):
            server.station.tick(time.monotonic())

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    try:
        server.serve_forever()
    finally:
        done.set()
        worker.join()
        server.station.disconnect()
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8173)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    http = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    http.station = Station()
    url = f"http://127.0.0.1:{http.server_port}/"
    print(f"Discharge Station · {url} · Ctrl+C to exit", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        serve(http)
    except KeyboardInterrupt:
        pass
