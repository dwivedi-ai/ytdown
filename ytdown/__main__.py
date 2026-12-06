"""Start ytdown:  python -m ytdown  [--port 8765] [--parallel 3] [--dir PATH] [--cookies-from-browser firefox]"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import threading
import webbrowser
from pathlib import Path

import yt_dlp

from .config import Settings, Tools, app_dir, check_folder, default_root
from .engine import Manager
from .server import App, serve


def _running_instance(port: int) -> str | None:
    url = f"http://127.0.0.1:{port}/"
    try:
        with urllib.request.urlopen(url + "api/status", timeout=1.5) as r:
            if "ytdlp" in json.loads(r.read() or b"{}"):
                return url
    except (OSError, ValueError):
        pass
    return None


def main():
    # Windows consoles often can't encode every character (e.g. in paths); never crash on that.
    # With no console at all (pythonw, a shortcut) the streams are None.
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(line_buffering=True, errors="replace")
    ap = argparse.ArgumentParser(prog="ytdown", description="Local YouTube to MP4/MP3 downloader")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--parallel", type=int, default=None, help="downloads at once, for this run (1-8)")
    ap.add_argument("--dir", default=None, help="save folder for this run (change it for good in Settings)")
    ap.add_argument("--cookies-from-browser", default=None, metavar="BROWSER",
                    help="use your browser's YouTube login for this run, e.g. firefox (also in Settings)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser automatically")
    args = ap.parse_args()

    # Already running? Don't start a second copy working on the same queue; just open it.
    existing = _running_instance(args.port)
    if existing:
        print(f"ytdown is already running at {existing}, opening it.")
        if not args.no_browser:
            webbrowser.open(existing)
        return

    data = app_dir()
    settings = Settings(data / "settings.json")
    cli_dir = None
    if args.dir:
        try:
            cli_dir = str(check_folder(args.dir))
        except ValueError as e:
            print(f"--dir: {e}. Using the folder from Settings instead.")
    settings.override(
        download_dir=cli_dir,
        parallel=max(1, min(8, args.parallel)) if args.parallel else None,
        cookies_browser=args.cookies_from_browser.lower() if args.cookies_from_browser else None,
    )
    root = settings.root
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f"Can't use the save folder {root} ({e}); falling back to {default_root()}")
        settings.override(download_dir=str(default_root()))
        root = settings.root
        root.mkdir(parents=True, exist_ok=True)
    tools = Tools.detect()

    print(f"yt-dlp   {yt_dlp.version.__version__}")
    print(f"ffmpeg   {tools.ffmpeg or 'NOT FOUND - install it, MP4 merging and MP3 need it'}")
    print(f"JS       {tools.js_runtime or 'NOT FOUND - install Deno; YouTube may fail without it'}")
    print(f"Saving   {root}")

    manager = Manager(settings, tools, data / "state.json", legacy_state=default_root() / ".ytdown" / "state.json")
    httpd = serve(App(manager, tools), "127.0.0.1", args.port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"\n  ytdown is running at  {url}\n  (Ctrl+C to stop)\n")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped. Unfinished downloads resume next time you start ytdown.")


if __name__ == "__main__":
    main()
