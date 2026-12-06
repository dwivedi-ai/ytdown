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

from .config import BROWSERS, IS_WINDOWS, available_browsers, Tools, check_folder, default_root, pick_folder
from .engine import MP3_BITRATES, MP4_QUALITIES, Manager, check_browser_login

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


def pretty(p: Path) -> str:
    """Path for display: home folder shortened to ~ (Linux/macOS only, where that's familiar)."""
    s = str(p)
    if not IS_WINDOWS:
        home = str(Path.home())
        if s == home or s.startswith(home + "/"):
            s = "~" + s[len(home):]
    return s


class App:
    def __init__(self, manager: Manager, tools: Tools):
        self.manager = manager
        self.tools = tools

    def settings(self) -> dict:
        m = self.manager
        d = m.settings.as_dict()
        d |= {
            "root_display": pretty(m.root),
            "today": str(m.target_folder()),
            "today_display": pretty(m.target_folder()),
            "default_root": str(default_root()),
            "browsers": available_browsers(),
        }
        return d

    def status(self) -> dict:
        t = self.tools
        return {
            "ytdlp": yt_dlp.version.__version__,
            "ffmpeg": t.ffmpeg_version if t.ffmpeg else None,
            "ffmpeg_path": t.ffmpeg,
            "ffprobe": bool(t.ffprobe),
            "h264": t.h264_encoder,
            "js": t.js_runtime,
            "js_path": t.js_runtime_path,
            "mp4": list(MP4_QUALITIES),
            "mp3": list(MP3_BITRATES),
            "settings": self.settings(),
        }

    def update_settings(self, body: dict) -> dict:
        m = self.manager
        changes = {}
        if "download_dir" in body:
            raw = str(body["download_dir"] or "").strip()
            changes["download_dir"] = "" if not raw else str(check_folder(raw))
        if "date_folders" in body:
            changes["date_folders"] = bool(body["date_folders"])
        if "parallel" in body:
            changes["parallel"] = int(body["parallel"])
        if "cookies_browser" in body:
            b = str(body["cookies_browser"] or "").lower()
            if b and b not in BROWSERS:
                raise ValueError("Unknown browser")
            if b and b != m.settings.get("cookies_browser"):
                check_browser_login(b)  # say so now, not as a stuck download later
            changes["cookies_browser"] = b
        if changes:
            with m.cond:
                m.settings.update(**changes)
                if "cookies_browser" in changes:
                    m.login_failed = None
                m.cond.notify_all()
            m._changed()
        return self.settings()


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
            if path == "/api/settings":
                return self._json(app.settings())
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
                if path == "/api/settings":
                    return self._json(app.update_settings(body))
                if path == "/api/pick-folder":
                    try:
                        chosen = pick_folder(str(m.root))
                    except RuntimeError as e:
                        return self._json({"error": str(e)}, 501)
                    return self._json({"path": chosen})
                if path == "/api/parallel":
                    m.set_parallel(int(body.get("value", 3)))
                    return self._json({"ok": True})
                if path == "/api/clear":
                    m.clear_finished()
                    return self._json({"ok": True})
                if path == "/api/open":
                    target = m.root if body.get("root") else m.target_folder()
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
                            reveal(Path(j.folder) if j and j.folder and Path(j.folder).exists() else m.root)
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
