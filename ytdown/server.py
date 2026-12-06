"""Tiny local web server (stdlib only) that serves the UI and a JSON API."""
from __future__ import annotations

import json
import mimetypes
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yt_dlp

from .config import IS_WINDOWS, Tools
from .engine import MP3_BITRATES, MP4_QUALITIES, Manager

WEB = Path(__file__).parent / "web"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def reveal(path: Path, select: bool = False):
    """Open a folder (or highlight a file) in the system file manager."""
    if IS_WINDOWS:
        if select and path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            subprocess.Popen(["explorer", str(path if path.is_dir() else path.parent)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", *(["-R"] if select else []), str(path)])
    else:
        target = path if path.is_dir() else path.parent
        subprocess.Popen(["xdg-open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class App:
    def __init__(self, manager: Manager, tools: Tools):
        self.manager = manager
        self.tools = tools

    def status(self) -> dict:
        t = self.tools
        return {
            "ytdlp": yt_dlp.version.__version__,
            "ffmpeg": t.ffmpeg_version if t.ffmpeg else None,
            "ffprobe": bool(t.ffprobe),
            "h264": t.h264_encoder,
            "js": t.js_runtime,
            "root": str(self.manager.root),
            "mp4": list(MP4_QUALITIES),
            "mp3": list(MP3_BITRATES),
        }


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ytdown"

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

        # --- helpers ---
        def _host_ok(self) -> bool:
            # Blocks DNS-rebinding: only answer requests addressed to localhost.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
            return host in LOCAL_HOSTS

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, code: int = 200):
            self._send(code, json.dumps(data).encode(), "application/json")

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("Request too large")
            raw = self.rfile.read(n) if n else b"{}"
            return json.loads(raw or b"{}")

        # --- routes ---
        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            path = self.path.split("?", 1)[0]
            if path == "/api/state":
                return self._json(app.manager.snapshot())
            if path == "/api/status":
                return self._json(app.status())
            name = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
            if not re.fullmatch(r"[\w.-]+", name):
                return self._send(404, b"not found", "text/plain")
            f = WEB / name
            if not f.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            self._send(200, f.read_bytes(), ctype)

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            # Requiring JSON forces a CORS preflight, so other websites can't post here.
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json({"error": "JSON only"}, 415)
            try:
                body = self._body()
                m = app.manager
                path = self.path.split("?", 1)[0]
                if path == "/api/jobs":
                    urls = body.get("urls") or []
                    if isinstance(urls, str):
                        urls = urls.splitlines()
                    urls = [u for line in urls for u in re.split(r"\s+", str(line)) if u]
                    return self._json(m.add(urls, str(body.get("mode", "mp4")), int(body.get("quality", 1080))))
                if path == "/api/parallel":
                    m.set_parallel(int(body.get("value", 3)))
                    return self._json({"ok": True})
                if path == "/api/clear":
                    m.clear_finished()
                    return self._json({"ok": True})
                if path == "/api/open":
                    day = str(body.get("day") or "")
                    target = m.root / day if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) else m.root
                    target.mkdir(parents=True, exist_ok=True)
                    reveal(target)
                    return self._json({"ok": True})
                mm = re.fullmatch(r"/api/jobs/([0-9a-f]{12})/(cancel|retry|remove|reveal)", path)
                if mm:
                    jid, action = mm.groups()
                    if action == "reveal":
                        j = m.jobs.get(jid)
                        if j and j.filepath and Path(j.filepath).exists():
                            reveal(Path(j.filepath), select=True)
                        else:
                            reveal(m.root / j.day if j else m.root)
                    else:
                        getattr(m, action)(jid)
                    return self._json({"ok": True})
                return self._json({"error": "not found"}, 404)
            except (ValueError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001 - never drop the connection without an answer
                return self._json({"error": f"{e.__class__.__name__}: {e}"}, 500)

    return Handler


def serve(app: App, host: str, port: int) -> ThreadingHTTPServer:
    last = None
    for p in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer((host, p), make_handler(app))
            httpd.daemon_threads = True
            return httpd
        except OSError as e:
            last = e
    raise SystemExit(f"Could not bind a port near {port}: {last}")
