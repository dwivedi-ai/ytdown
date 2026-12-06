"""Locating folders and external tools (ffmpeg, a JS runtime) on Linux and Windows."""
from __future__ import annotations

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
