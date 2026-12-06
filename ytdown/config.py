"""Locating folders and external tools (ffmpeg, a JS runtime) on Linux and Windows."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

IS_WINDOWS = sys.platform.startswith("win")
# Keeps ffmpeg/ffprobe from flashing a console window on Windows.
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def downloads_dir() -> Path:
    """The user's real Downloads folder (honours XDG dirs and Windows/OneDrive redirection)."""
    home = Path.home()
    if IS_WINDOWS:
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            )
            value, _ = winreg.QueryValueEx(key, "{374DE290-123F-4565-9164-39C4925E467B}")
            path = Path(os.path.expandvars(value))
            if path.is_dir():
                return path
        except OSError:
            pass
    else:
        try:
            out = subprocess.run(
                ["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5
            ).stdout.strip()
            if out and Path(out) != home and Path(out).is_dir():
                return Path(out)
        except (OSError, subprocess.SubprocessError):
            pass
    return home / "Downloads"


def default_root() -> Path:
    env = os.environ.get("YTDOWN_DIR")
    return Path(env).expanduser() if env else downloads_dir() / "ytdown"


def _which(name: str, env_var: str | None = None) -> str | None:
    if env_var and os.environ.get(env_var):
        p = Path(os.environ[env_var]).expanduser()
        if p.is_file():
            return str(p)
    found = shutil.which(name)
    if found:
        return found
    if IS_WINDOWS:
        # Common install spots that are not always on PATH.
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [
            *local.glob(f"Microsoft/WinGet/Packages/*FFmpeg*/*/bin/{name}.exe"),
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ffmpeg" / "bin" / f"{name}.exe",
            Path("C:/ffmpeg/bin") / f"{name}.exe",
            Path.home() / ".deno" / "bin" / f"{name}.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
    else:
        c = Path.home() / ".deno" / "bin" / name
        if c.is_file():
            return str(c)
    return None


@dataclass
class Tools:
    ffmpeg: str | None
    ffprobe: str | None
    ffmpeg_version: str | None
    h264_encoder: str | None
    js_runtime: str | None
    js_runtime_path: str | None

    @classmethod
    def detect(cls) -> "Tools":
        ffmpeg = _which("ffmpeg", "YTDOWN_FFMPEG")
        ffprobe = None
        version = None
        encoder = None
        if ffmpeg:
            sibling = Path(ffmpeg).with_name("ffprobe" + (".exe" if IS_WINDOWS else ""))
            ffprobe = str(sibling) if sibling.is_file() else _which("ffprobe")
            try:
                out = subprocess.run(
                    [ffmpeg, "-hide_banner", "-version"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=NO_WINDOW,
                ).stdout
                version = out.split("\n", 1)[0].replace("ffmpeg version", "").split()[0]
                enc = subprocess.run(
                    [ffmpeg, "-hide_banner", "-encoders"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10, creationflags=NO_WINDOW,
                ).stdout
                for name in ("libx264", "libopenh264"):
                    if f" {name} " in enc:
                        encoder = name
                        break
            except (OSError, subprocess.SubprocessError):
                pass
        js_name = js_path = None
        for name in ("deno", "node", "bun"):
            path = _which(name)
            if path:
                js_name, js_path = name, path
                break
        return cls(ffmpeg, ffprobe, version, encoder, js_name, js_path)


# ---------------------------------------------------------------- app data & settings

def app_dir() -> Path:
    """Where ytdown keeps its own settings and queue (never inside the download folder)."""
    if IS_WINDOWS:
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    d = base / "ytdown"
    d.mkdir(parents=True, exist_ok=True)
    return d


BROWSERS = ("firefox", "chrome", "edge", "brave", "chromium", "opera", "vivaldi", "safari")
BROWSER_NAMES = {"firefox": "Firefox", "chrome": "Chrome", "edge": "Edge", "brave": "Brave",
                 "chromium": "Chromium", "opera": "Opera", "vivaldi": "Vivaldi", "safari": "Safari"}


def available_browsers() -> list[str]:
    """Browsers worth offering on this OS (Safari only exists on macOS)."""
    return [b for b in BROWSERS if b != "safari" or sys.platform == "darwin"]


class Settings:
    """User settings, saved as JSON in app_dir(). Command-line flags override them for one run
    without being saved; changing a value in the page saves it and drops the override."""

    DEFAULTS = {"download_dir": "", "date_folders": True, "parallel": 3, "cookies_browser": ""}

    def __init__(self, path: Path):
        self.path = path
        self._saved = dict(self.DEFAULTS)
        self._override: dict = {}
        try:
            data = json.loads(path.read_text("utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if k in self.DEFAULTS:
                        self._saved[k] = v
        except (OSError, ValueError):
            pass
        self._saved = self._clean(self._saved)

    @classmethod
    def _clean(cls, d: dict) -> dict:
        out = dict(cls.DEFAULTS)
        out["download_dir"] = str(d.get("download_dir") or "")
        out["date_folders"] = bool(d.get("date_folders", True))
        try:
            out["parallel"] = max(1, min(8, int(d.get("parallel", 3))))
        except (TypeError, ValueError):
            pass
        b = str(d.get("cookies_browser") or "").lower()
        out["cookies_browser"] = b if b in BROWSERS else ""
        return out

    def get(self, key: str):
        return self._override.get(key, self._saved[key])

    def override(self, **kw):
        self._override.update({k: v for k, v in kw.items() if v is not None})

    def update(self, **kw) -> None:
        merged = self._clean({**self._saved, **{k: v for k, v in kw.items() if k in self.DEFAULTS}})
        for k in kw:
            self._override.pop(k, None)
        self._saved = merged
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._saved, indent=2), "utf-8")
        os.replace(tmp, self.path)

    @property
    def root(self) -> Path:
        d = self.get("download_dir")
        return Path(d).expanduser() if d else default_root()

    def as_dict(self) -> dict:
        return {k: self.get(k) for k in self.DEFAULTS} | {"root": str(self.root)}


def check_folder(raw: str) -> Path:
    """Validate a folder the user typed or picked: absolute, creatable and writable."""
    p = Path(os.path.expandvars(raw.strip().strip('"'))).expanduser()
    if not raw.strip() or not p.is_absolute():
        raise ValueError("Use a full path, like " + (r"D:\Videos" if IS_WINDOWS else "~/Videos/ytdown"))
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".ytdown-write-test"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise ValueError(f"Can't save there: {e.strerror or e}") from e
    return p


def hide_path(p: Path) -> None:
    """Mark a folder hidden on Windows (dot-folders are hidden elsewhere already)."""
    if IS_WINDOWS:
        try:
            import ctypes
            ctypes.windll.kernel32.SetFileAttributesW(str(p), 0x02)
        except (OSError, AttributeError):
            pass


def pick_folder(initial: str = "") -> str | None:
    """Show the system's folder picker. Returns the folder, None if cancelled.
    Raises RuntimeError if this system has no picker we can use."""
    initial = initial if initial and Path(initial).is_dir() else str(Path.home())
    title = "Choose where ytdown saves downloads"
    attempts: list[list[str]] = []
    if IS_WINDOWS:
        ps = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
            f"$d.Description='{title}';$d.SelectedPath=$env:YTDOWN_INITIAL;$d.ShowNewFolderButton=$true;"
            "$o=New-Object System.Windows.Forms.Form -Property @{TopMost=$true};"
            "if($d.ShowDialog($o) -eq 'OK'){[Console]::Out.Write($d.SelectedPath)}"
        )
        attempts.append(["powershell", "-NoProfile", "-STA", "-Command", ps])
    elif sys.platform == "darwin":
        attempts.append(["osascript", "-e", f'POSIX path of (choose folder with prompt "{title}")'])
    else:
        if shutil.which("zenity"):
            attempts.append(["zenity", "--file-selection", "--directory", f"--title={title}",
                             f"--filename={initial.rstrip('/')}/"])
        if shutil.which("kdialog"):
            attempts.append(["kdialog", "--getexistingdirectory", initial, "--title", title])
    # Tk works everywhere Python ships with it; run it in its own process so it can't upset the server.
    tk = (
        "import sys,tkinter as t,tkinter.filedialog as f;r=t.Tk();r.withdraw();r.attributes('-topmost',1);"
        "p=f.askdirectory(initialdir=sys.argv[1],title=sys.argv[2],mustexist=False);"
        "sys.stdout.write(p or '')"
    )
    attempts.append([sys.executable, "-c", tk, initial, title])

    env = dict(os.environ, YTDOWN_INITIAL=initial)
    for cmd in attempts:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=900, env=env, creationflags=NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            continue
        if cmd[0] == sys.executable and r.returncode != 0 and "tkinter" in (r.stderr or ""):
            continue  # Python built without Tk
        out = (r.stdout or "").strip()
        if out:
            return out.rstrip("/\\") if len(out) > 3 else out
        if r.returncode in (0, 1):  # opened, then cancelled
            return None
    raise RuntimeError("No folder picker available here. Type the folder path instead.")
