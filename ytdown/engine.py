"""Download queue: parallel yt-dlp jobs with retries, persistence and a Premiere-safe MP4 check."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yt_dlp
from yt_dlp.postprocessor.common import PostProcessor
from yt_dlp.cookies import CookieLoadError
from yt_dlp.utils import DownloadCancelled

from .config import BROWSER_NAMES, NO_WINDOW, Settings, Tools, hide_path

MP4_QUALITIES = (2160, 1440, 1080, 720, 480, 360)
MP3_BITRATES = (320, 256, 192, 128)
MAX_ATTEMPTS = 3
HISTORY_LIMIT = 300
PLAYLIST_LIMIT = 1000

ACTIVE = {"queued", "resolving", "starting", "downloading", "processing", "retrying"}
FINISHED = {"done", "error", "cancelled"}

YT_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtu.be", "www.youtu.be", "youtube-nocookie.com", "www.youtube-nocookie.com",
}
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
ANSI = re.compile(r"\x1b\[[0-9;]*m")

# Errors that will not go away by trying again.
PERMANENT = re.compile(
    r"private video|video (?:is )?unavailable|no longer available|has been removed|not available in your country|"
    r"members[- ]only|join this channel|copyright|sign in to confirm your age|"
    r"this live event will begin|premieres in|is not a valid url|unsupported url|"
    r"account associated with this video has been terminated|confirm you.?re not a bot",
    re.I,
)


class Cancelled(DownloadCancelled):
    msg = "Cancelled"


def video_format(quality: int) -> tuple[str, list[str]]:
    """(format selector, format sort) for an MP4 at the given quality.

    Up to 1080p YouTube serves H.264 (avc1) + AAC (mp4a), which Premiere reads natively, so take
    exactly that. Above 1080p only VP9/AV1 exist; those get re-encoded to H.264 afterwards.
    The cap uses the sort key "res", which is the *smaller* side, so a vertical 1080x1920 Short
    counts as 1080p (a plain [height<=1080] filter would drop it to 720p).
    """
    aac = "ba[acodec^=mp4a][format_id!$=-drc]"  # AAC, skipping YouTube's "DRC" (volume-compressed) copy
    if quality <= 1080:
        chain = [
            f"bv*[vcodec^=avc]+{aac}",
            "bv*[vcodec^=avc]+ba[acodec^=mp4a]",
            "b[vcodec^=avc][acodec^=mp4a]",
            "bv*[vcodec^=avc]+ba",
        ]
    else:
        chain = [f"bv*+{aac}", "bv*+ba[acodec^=mp4a]"]
    chain += ["bv*+ba", "b"]  # last resorts; converted afterwards if not H.264/AAC
    return "/".join(chain), [f"res:{quality}"]


_BAD_CATS = {"So", "Sk", "Cs", "Co", "Cn", "Cf", "Cc", "Mn", "Me"}  # emoji/symbols, invisible & control chars, stray marks
_WIN_BAD = re.compile(r'[<>:"/\\|?*]+')


def clean_title(title: str, fallback: str = "video", limit: int = 100) -> str:
    """A tidy, portable filename stem: no emoji or symbols, fancy Unicode letters normalised,
    Windows-forbidden characters replaced. Letters of every script (Hindi, Japanese, ...) are kept."""
    t = unicodedata.normalize("NFKC", title or "")  # ｜ -> |, 𝓯𝓪𝓷𝓬𝔂 -> fancy, ① -> 1
    out = []
    for ch in t:
        cat = unicodedata.category(ch)
        if ch in "\u200d\ufe0f":
            continue
        if cat in _BAD_CATS:
            # keep combining marks that belong to a letter (e.g. Devanagari vowel signs)
            if cat in ("Mn", "Me") and out and out[-1] != " ":
                out.append(ch)
            else:
                out.append(" ")
        else:
            out.append(ch)
    t = "".join(out)
    t = _WIN_BAD.sub(" - ", t)
    t = re.sub(r"\s*-\s*(?:-\s*)+", " - ", t)       # collapse "- -" runs
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\(\s*\)|\[\s*\]", "", t)          # brackets left empty after removing emoji
    t = t.strip(" .-_")
    if len(t) > limit:
        t = t[:limit].rsplit(" ", 1)[0].rstrip(" .-_") or t[:limit]
    return t or fallback


def quality_label(q: int) -> str:
    return "4K" if q >= 2160 else f"{q}p"


def classify_url(raw: str) -> tuple[str, str]:
    """Return (kind, url) where kind is 'video' or 'collection'. Raises ValueError for non-YouTube input."""
    s = raw.strip().strip("<>\"'")
    if VIDEO_ID.match(s):
        return "video", f"https://www.youtube.com/watch?v={s}"
    if not re.match(r"^https?://", s, re.I):
        s = "https://" + s
    u = urlparse(s)
    host = (u.hostname or "").lower()
    if host not in YT_HOSTS:
        raise ValueError("Not a YouTube link")
    path = u.path or "/"
    q = parse_qs(u.query)
    if host.endswith("youtu.be"):
        vid = path.strip("/").split("/")[0]
        if VIDEO_ID.match(vid):
            return "video", f"https://www.youtube.com/watch?v={vid}"
        raise ValueError("Not a video link")
    if path.startswith("/watch"):
        vid = (q.get("v") or [""])[0]
        if VIDEO_ID.match(vid):
            return "video", f"https://www.youtube.com/watch?v={vid}"
        raise ValueError("Link has no video id")
    m = re.match(r"^/(shorts|live|embed|v)/([A-Za-z0-9_-]{11})", path)
    if m:
        if m.group(1) == "shorts":
            return "video", f"https://www.youtube.com/shorts/{m.group(2)}"
        return "video", f"https://www.youtube.com/watch?v={m.group(2)}"
    if path.startswith("/playlist") and q.get("list"):
        return "collection", f"https://www.youtube.com/playlist?list={q['list'][0]}"
    if re.match(r"^/(@[^/]+|channel/|c/|user/)", path):
        return "collection", s
    raise ValueError("Unrecognised YouTube link")


def clean_error(e: BaseException) -> str:
    msg = ANSI.sub("", str(e)).strip()
    msg = re.sub(r"^ERROR:\s*", "", msg)
    msg = re.sub(r"^\[[\w:]+\]\s*[\w-]{11}:\s*", "", msg)
    return msg.split("\n")[0][:400] or e.__class__.__name__


COOKIE_TROUBLE = re.compile(r"cookie database|cookies database|failed to load cookies|DPAPI|keyring|Local State", re.I)
BOT_CHECK = re.compile(r"confirm you.?re not a bot", re.I)


def cookie_failure(e: BaseException) -> str:
    """The underlying message if `e` came from reading the browser's cookies, else ""."""
    seen = set()
    chain, cur = [], e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        chain.append(cur)
        cur = cur.__cause__ or cur.__context__
    if not any(isinstance(x, CookieLoadError) or COOKIE_TROUBLE.search(str(x)) for x in chain):
        return ""
    # The innermost exception says what actually went wrong (locked file, DPAPI, ...).
    for x in reversed(chain):
        if str(x) and not isinstance(x, CookieLoadError):
            return clean_error(x)
    return "failed to load cookies"


def login_problem(browser: str, raw: str) -> str:
    """Explain a browser-login failure in plain words, with what to do about it."""
    name = BROWSER_NAMES.get(browser, browser.title())
    low = raw.lower()
    if "could not copy" in low:
        return (f"{name} is open, so its YouTube login can't be read. Close {name} completely, or better, "
                "log in to YouTube in Firefox and choose Firefox in Settings.")
    if "dpapi" in low or "decrypt" in low:
        return (f"{name} protects its login on Windows in a way yt-dlp can't read. Log in to YouTube in "
                "Firefox and choose Firefox in Settings.")
    if "could not find" in low:
        return f"{name} doesn't seem to be installed for this user. Choose another browser in Settings."
    if "keyring" in low:
        return f"Couldn't unlock {name}'s saved logins (system keyring). Try Firefox in Settings."
    return f"Couldn't read {name}'s YouTube login ({raw}). Try Firefox in Settings."


def check_browser_login(browser: str, timeout: float = 25) -> None:
    """Try to read `browser`'s YouTube cookies now. Raises ValueError with a plain explanation if that fails."""
    from yt_dlp.cookies import extract_cookies_from_browser

    result: dict = {}

    def work():
        try:
            result["jar"] = extract_cookies_from_browser(browser, logger=_Log())
        except BaseException as e:  # noqa: BLE001 - reported below
            result["error"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise ValueError(f"{BROWSER_NAMES.get(browser, browser)} took too long to unlock its logins. Try Firefox.")
    if "error" in result:
        e = result["error"]
        raise ValueError(login_problem(browser, cookie_failure(e) or clean_error(e)))
    if not any(c.domain.endswith("youtube.com") for c in result["jar"]):
        name = BROWSER_NAMES.get(browser, browser)
        raise ValueError(f"You're not logged in to YouTube in {name}. Log in there first, then choose it here.")


def friendly_error(msg: str, browser: str, login_problem: str = "") -> str:
    """Rewrite errors people can act on. `login_problem` is set when the browser login couldn't be read."""
    if BOT_CHECK.search(msg):
        if login_problem:
            return f"YouTube is asking to confirm you're not a bot, and the browser login can't be used: {login_problem}"
        if browser:
            name = BROWSER_NAMES.get(browser, browser)
            return (f"YouTube is asking to confirm you're not a bot, even with {name}'s login. Make sure you're "
                    f"logged in to YouTube in {name}, or try Firefox in Settings.")
        return ("YouTube is asking to confirm you're not a bot. Log in to YouTube in Firefox, then choose "
                "Firefox in Settings > Use browser login.")
    return re.sub(r"\s*See\s+https?://\S+.*$", "", msg)


@dataclass
class Job:
    id: str
    url: str
    mode: str  # "mp4" | "mp3"
    quality: int
    day: str
    kind: str = "video"
    root: str = ""    # download root when queued (holds the hidden temp folder)
    folder: str = ""  # where the finished file goes
    status: str = "queued"
    phase: str = "Waiting"
    title: str = ""
    channel: str = ""
    thumbnail: str = ""
    duration: float | None = None
    video_id: str = ""
    progress: float = 0.0
    speed: float | None = None
    eta: float | None = None
    filepath: str = ""
    filesize: int | None = None
    note: str = ""
    error: str = ""
    attempts: int = 0
    created: float = field(default_factory=time.time)
    finished: float | None = None
    # runtime only
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _sizes: dict = field(default_factory=dict, repr=False)
    _done_bytes: dict = field(default_factory=dict, repr=False)
    _proc: subprocess.Popen | None = field(default=None, repr=False)

    def public(self) -> dict:
        d = {k: getattr(self, k) for k in self.__dataclass_fields__ if not k.startswith("_")}
        d["filename"] = Path(self.filepath).name if self.filepath else ""
        return d

    def persisted(self) -> dict:
        d = self.public()
        d.pop("filename")
        return d


class _MetaPP(PostProcessor):
    """Runs after format selection, before download: fills in title/thumbnail and stream sizes."""

    def __init__(self, job: Job, manager: "Manager"):
        super().__init__()
        self.job, self.manager = job, manager

    def run(self, info):
        j = self.job
        if j._cancel.is_set():
            raise Cancelled()
        j.title = info.get("title") or j.title
        j.channel = info.get("channel") or info.get("uploader") or j.channel
        j.duration = info.get("duration") or j.duration
        j.video_id = info.get("id") or j.video_id
        j.thumbnail = j.thumbnail or _thumb(info)
        for f in info.get("requested_formats") or [info]:
            j._sizes[f.get("format_id")] = f.get("filesize") or f.get("filesize_approx") or 0
        self.manager._changed(save=True)
        return [], info


class _NamePP(PostProcessor):
    """Runs before filenames are decided: adds a cleaned-up title used only for the file name."""

    def run(self, info):
        info["clean_title"] = clean_title(info.get("title") or "", fallback=info.get("id") or "video")
        return [], info


class _FinalPP(PostProcessor):
    """Runs after the file reaches its final place: remembers where that is."""

    def __init__(self, job: Job):
        super().__init__()
        self.job = job

    def run(self, info):
        if info.get("filepath"):
            self.job.filepath = info["filepath"]
        return [], info


def _thumb(info: dict) -> str:
    vid = info.get("id")
    if vid and VIDEO_ID.match(vid):
        return f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg"
    thumbs = info.get("thumbnails") or []
    return (thumbs[-1].get("url") if thumbs else info.get("thumbnail")) or ""


class _Log:
    def __init__(self):
        self.last_error = ""

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        self.last_error = msg


class Manager:
    def __init__(self, settings: Settings, tools: Tools, state_file: Path, legacy_state: Path | None = None):
        self.settings = settings
        self.tools = tools
        # (browser, explanation) once that browser's cookies failed to load; downloads then carry on without them.
        self.login_failed: tuple[str, str] | None = None
        self.state_file = state_file
        self.jobs: dict[str, Job] = {}
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.running = 0
        self.rev = 0
        self._load(legacy_state)
        threading.Thread(target=self._dispatcher, name="dispatcher", daemon=True).start()

    @property
    def root(self) -> Path:
        return self.settings.root

    @property
    def parallel(self) -> int:
        return self.settings.get("parallel")

    def target_folder(self, day: str | None = None) -> Path:
        day = day or dt.date.today().isoformat()
        return self.root / day if self.settings.get("date_folders") else self.root

    def _tmp(self, j: Job) -> Path:
        return Path(j.root or self.root) / ".ytdown" / "tmp" / j.id

    # ---------- persistence ----------
    def _load(self, legacy_state: Path | None):
        src, legacy = self.state_file, False
        if not src.exists() and legacy_state and legacy_state.exists():
            src, legacy = legacy_state, True  # queue from before settings existed
        try:
            data = json.loads(src.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        legacy_root = legacy_state.parent.parent if legacy_state else self.root
        known = Job.__dataclass_fields__
        for raw in data.get("jobs", []):
            try:
                j = Job(**{k: v for k, v in raw.items() if k in known and not k.startswith("_")})
            except TypeError:  # a damaged entry must never stop ytdown from starting
                continue
            if not j.root:
                j.root = str(legacy_root)
            if not j.folder:
                j.folder = str(Path(j.root) / j.day)
            if j.status in ACTIVE:  # interrupted by a restart: pick it up again
                j.status = "resolving" if j.kind == "collection" else "queued"
                j.phase, j.progress, j.speed, j.eta = "Waiting (resumed)", 0.0, None, None
            self.jobs[j.id] = j
        for j in list(self.jobs.values()):
            if j.status == "resolving":
                threading.Thread(target=self._resolve, args=(j,), daemon=True).start()
        if legacy:
            self._save()

    def _save(self):
        with self.lock:
            finished = [j for j in self.jobs.values() if j.status in FINISHED]
            drop = {j.id for j in finished[:-HISTORY_LIMIT]} if len(finished) > HISTORY_LIMIT else set()
            for jid in drop:
                self.jobs.pop(jid, None)
            payload = {"jobs": [j.persisted() for j in self.jobs.values()]}
        tmp = self.state_file.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(payload, indent=1), "utf-8")
            os.replace(tmp, self.state_file)
        except OSError:
            pass

    def _changed(self, save=False):
        with self.lock:
            self.rev += 1
        if save:
            self._save()

    # ---------- public API ----------
    def snapshot(self) -> dict:
        with self.lock:
            return {"rev": self.rev, "parallel": self.parallel, "login_problem": self.login_problem(),
                    "jobs": [j.public() for j in reversed(self.jobs.values())]}

    def login_problem(self) -> str:
        b = self.settings.get("cookies_browser")
        return self.login_failed[1] if b and self.login_failed and self.login_failed[0] == b else ""

    def _cookies_failed(self, e: BaseException) -> bool:
        """If `e` is a browser-login failure, remember it and return True so the caller retries without cookies."""
        b = self.settings.get("cookies_browser")
        raw = cookie_failure(e)
        if not b or not raw or (self.login_failed and self.login_failed[0] == b):
            return False
        self.login_failed = (b, login_problem(b, raw))
        self._changed()
        return True

    def add(self, urls: list[str], mode: str, quality: int) -> dict:
        if mode not in ("mp4", "mp3"):
            raise ValueError("mode must be mp4 or mp3")
        allowed = MP4_QUALITIES if mode == "mp4" else MP3_BITRATES
        if quality not in allowed:
            raise ValueError(f"quality must be one of {allowed}")
        day = dt.date.today().isoformat()
        root, folder = str(self.root), str(self.target_folder(day))
        added, rejected = [], []
        seen = set()
        with self.cond:
            busy = {(j.url, j.mode, j.quality) for j in self.jobs.values() if j.status in ACTIVE}
            for raw in urls:
                if not raw.strip():
                    continue
                try:
                    kind, url = classify_url(raw)
                except ValueError as e:
                    rejected.append({"url": raw.strip(), "reason": str(e)})
                    continue
                key = (url, mode, quality)
                if key in busy or key in seen:
                    rejected.append({"url": raw.strip(), "reason": "Already in the queue"})
                    continue
                seen.add(key)
                j = Job(id=uuid.uuid4().hex[:12], url=url, mode=mode, quality=quality, day=day, kind=kind,
                        root=root, folder=folder)
                if kind == "collection":
                    j.status, j.phase, j.title = "resolving", "Reading playlist…", url
                else:
                    m = re.search(r"(?:v=|shorts/)([A-Za-z0-9_-]{11})", url)
                    if m:
                        j.video_id = m.group(1)
                        j.thumbnail = f"https://i.ytimg.com/vi/{j.video_id}/mqdefault.jpg"
                self.jobs[j.id] = j
                added.append(j.id)
                if kind == "collection":
                    threading.Thread(target=self._resolve, args=(j,), daemon=True).start()
            self.cond.notify_all()
        self._changed(save=True)
        return {"added": added, "rejected": rejected}

    def cancel(self, jid: str):
        with self.cond:
            j = self.jobs.get(jid)
            if not j or j.status in FINISHED:
                return
            j._cancel.set()
            if j.status in ("queued", "resolving"):
                self._finish(j, "cancelled", "Cancelled")
            elif j._proc and j._proc.poll() is None:
                j._proc.kill()
        self._changed(save=True)

    def retry(self, jid: str):
        with self.cond:
            j = self.jobs.get(jid)
            if not j or j.status not in ("error", "cancelled"):
                return
            j._cancel = threading.Event()
            j.status = "resolving" if j.kind == "collection" else "queued"
            j.phase, j.error, j.progress, j.attempts, j.finished = "Waiting", "", 0.0, 0, None
            self.jobs.pop(jid)
            self.jobs[jid] = j  # move to the top of the list
            if j.kind == "collection":
                threading.Thread(target=self._resolve, args=(j,), daemon=True).start()
            self.cond.notify_all()
        self._changed(save=True)

    def remove(self, jid: str):
        with self.cond:
            j = self.jobs.get(jid)
            if j and j.status in FINISHED:
                self.jobs.pop(jid)
        self._changed(save=True)

    def clear_finished(self):
        with self.cond:
            for jid in [k for k, j in self.jobs.items() if j.status in FINISHED]:
                self.jobs.pop(jid)
        self._changed(save=True)

    def set_parallel(self, n: int):
        with self.cond:
            self.settings.update(parallel=int(n))
            self.cond.notify_all()
        self._changed(save=True)

    # ---------- scheduling ----------
    def _dispatcher(self):
        while True:
            with self.cond:
                job = None
                while job is None:
                    if self.running < self.parallel:
                        # oldest queued first
                        job = next((j for j in self.jobs.values() if j.status == "queued"), None)
                    if job is None:
                        self.cond.wait(timeout=2)
                self.running += 1
                job.status, job.phase = "starting", "Starting…"
            self._changed()
            threading.Thread(target=self._run, args=(job,), name=f"job-{job.id}", daemon=True).start()

    def _finish(self, j: Job, status: str, phase: str, error: str = ""):
        j.status, j.phase, j.error = status, phase, error
        j.speed = j.eta = None
        j.finished = time.time()
        if status == "done":
            j.progress = 100.0

    def _run(self, j: Job):
        try:
            while True:
                if j._cancel.is_set():
                    raise Cancelled()
                j.attempts += 1
                try:
                    self._download(j)
                    self._finish(j, "done", "Saved")
                    self._cleanup_tmp(j)
                    break
                except Cancelled:
                    raise
                except Exception as e:  # noqa: BLE001 - everything else is a failed attempt
                    if j._cancel.is_set():
                        raise Cancelled() from e
                    if self._cookies_failed(e):
                        j.attempts -= 1  # not the video's fault: go again straight away, without the login
                        continue
                    raw = clean_error(e)
                    msg = friendly_error(raw, self.settings.get("cookies_browser"), self.login_problem())
                    if PERMANENT.search(raw) or j.attempts >= MAX_ATTEMPTS:
                        self._finish(j, "error", "Failed", msg)
                        break
                    wait = 5 * j.attempts
                    j.status, j.phase, j.speed, j.eta = "retrying", f"Retrying in {wait}s ({msg[:80]})", None, None
                    self._changed(save=True)
                    if j._cancel.wait(wait):
                        raise Cancelled()
        except Cancelled:
            self._finish(j, "cancelled", "Cancelled")
            self._cleanup_tmp(j)
        finally:
            with self.cond:
                self.running -= 1
                self.cond.notify_all()
            self._changed(save=True)

    def _cleanup_tmp(self, j: Job):
        shutil.rmtree(self._tmp(j), ignore_errors=True)

    # ---------- yt-dlp ----------
    def _base_opts(self, logger: _Log) -> dict:
        opts = {
            "logger": logger,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "socket_timeout": 30,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 3,
            "file_access_retries": 5,
        }
        if self.tools.js_runtime:
            opts["js_runtimes"] = {self.tools.js_runtime: {"path": self.tools.js_runtime_path}}
        if self.tools.ffmpeg:
            opts["ffmpeg_location"] = self.tools.ffmpeg
        b = self.settings.get("cookies_browser")
        if b and not (self.login_failed and self.login_failed[0] == b):
            opts["cookiesfrombrowser"] = (b,)
        return opts

    def _resolve(self, parent: Job):
        """Expand a playlist/channel link into one job per video."""
        log = _Log()
        opts = self._base_opts(log) | {"extract_flat": "in_playlist", "playlistend": PLAYLIST_LIMIT}
        entries: list[dict] = []
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(parent.url, download=False)
                stack = [info]
                while stack and len(entries) < PLAYLIST_LIMIT:
                    node = stack.pop(0)
                    for e in node.get("entries") or []:
                        if not e:
                            continue
                        if e.get("_type") == "playlist" or (e.get("ie_key") == "YoutubeTab" and e.get("url")):
                            # Channel tabs (Videos / Shorts / Live) come back as nested playlists.
                            sub = e if e.get("entries") is not None else ydl.extract_info(e["url"], download=False)
                            stack.append(sub)
                        elif e.get("id") and VIDEO_ID.match(e["id"]):
                            entries.append(e)
            title = info.get("title") or parent.url
        except Exception as e:  # noqa: BLE001
            if not parent._cancel.is_set() and self._cookies_failed(e):
                return self._resolve(parent)  # once more, without the browser login
            if not parent._cancel.is_set():
                self._finish(parent, "error", "Failed", friendly_error(clean_error(e), self.settings.get("cookies_browser"), self.login_problem()))
                self._changed(save=True)
            return
        with self.cond:
            if parent._cancel.is_set() or parent.id not in self.jobs:
                return
            if not entries:
                self._finish(parent, "error", "Failed", "No videos found in this link")
            else:
                busy = {(j.url, j.mode, j.quality) for j in self.jobs.values() if j.status in ACTIVE}
                new: dict[str, Job] = {}
                for e in entries:
                    url = f"https://www.youtube.com/watch?v={e['id']}"
                    if (url, parent.mode, parent.quality) in busy:
                        continue
                    busy.add((url, parent.mode, parent.quality))
                    c = Job(id=uuid.uuid4().hex[:12], url=url, mode=parent.mode,
                            quality=parent.quality, day=parent.day, root=parent.root, folder=parent.folder,
                            title=e.get("title") or "", channel=e.get("channel") or e.get("uploader") or "",
                            duration=e.get("duration"), video_id=e["id"], thumbnail=_thumb(e),
                            note=f"from {title}"[:120])
                    new[c.id] = c
                # Replace the playlist placeholder with its videos, in playlist order.
                rebuilt: dict[str, Job] = {}
                for k, v in self.jobs.items():
                    if k == parent.id:
                        rebuilt.update(reversed(list(new.items())))
                    else:
                        rebuilt[k] = v
                self.jobs = rebuilt
            self.cond.notify_all()
        self._changed(save=True)

    def _download(self, j: Job):
        out_dir = Path(j.folder) if j.folder else self.target_folder(j.day)
        out_dir.mkdir(parents=True, exist_ok=True)
        tmp = self._tmp(j)
        tmp.mkdir(parents=True, exist_ok=True)
        hide_path(tmp.parent.parent)  # the .ytdown folder
        j.filepath = ""
        j._sizes, j._done_bytes = {}, {}
        j.status, j.phase, j.progress = "starting", "Fetching info…", 0.0
        self._changed()

        log = _Log()
        opts = self._base_opts(log) | {
            "paths": {"home": str(out_dir), "temp": str(tmp)},
            # Quality goes in the name so 1080p and 4K copies of one video never overwrite each other.
            "outtmpl": {"default": f"%(clean_title)s [%(id)s]{' ' + quality_label(j.quality) if j.mode == 'mp4' else ''}.%(ext)s"},
            "windowsfilenames": True,  # names stay valid if the files are copied to Windows
            "noplaylist": True,
            "continuedl": True,
            "updatetime": False,  # file date = when you downloaded it
            "concurrent_fragment_downloads": 4,
            "http_chunk_size": 10 * 1024 * 1024,  # avoids YouTube throttling on long files
            "progress_hooks": [lambda d: self._on_progress(j, d)],
            "postprocessor_hooks": [lambda d: self._on_pp(j, d)],
        }
        if j.mode == "mp4":
            fmt, sort = video_format(j.quality)
            opts |= {"format": fmt, "format_sort": sort, "merge_output_format": "mp4"}
        else:
            opts |= {
                "format": "ba[acodec^=mp4a][format_id!$=-drc]/ba/b",
                "postprocessors": [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": str(j.quality)},
                    {"key": "FFmpegMetadata", "add_metadata": True},
                ],
            }

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.add_post_processor(_NamePP(), when="pre_process")
            ydl.add_post_processor(_MetaPP(j, self), when="before_dl")
            ydl.add_post_processor(_FinalPP(j), when="after_move")
            info = ydl.extract_info(j.url, download=True)
        if j._cancel.is_set():
            raise Cancelled()
        if not j.filepath:
            reqs = (info or {}).get("requested_downloads") or []
            j.filepath = (reqs[-1].get("filepath") if reqs else "") or ""
        if not j.filepath or not Path(j.filepath).is_file():
            raise RuntimeError(log.last_error or "Download finished but the file is missing")
        if j.mode == "mp4":
            self._ensure_premiere_safe(j)
        j.filesize = Path(j.filepath).stat().st_size

    def _on_progress(self, j: Job, d: dict):
        if j._cancel.is_set():
            raise Cancelled()
        info = d.get("info_dict") or {}
        fid = info.get("format_id")
        is_audio = info.get("vcodec") == "none" and len(j._sizes) > 1
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if total and fid in j._sizes:
                j._sizes[fid] = total
            j._done_bytes[fid] = done
            grand = sum(j._sizes.values())
            if grand and fid in j._sizes:
                pct = 100.0 * sum(j._done_bytes.get(k, 0) for k in j._sizes) / grand
            else:
                pct = 100.0 * done / total if total else j.progress
            j.status = "downloading"
            j.phase = "Downloading audio" if is_audio else "Downloading"
            j.progress = max(0.0, min(99.0, pct))
            j.speed, j.eta = d.get("speed"), d.get("eta")
            self._changed()
        elif d["status"] == "finished":
            if fid in j._sizes:
                j._done_bytes[fid] = j._sizes[fid] = d.get("total_bytes") or d.get("downloaded_bytes") or j._sizes[fid]

    def _on_pp(self, j: Job, d: dict):
        if d.get("status") != "started":
            return
        names = {
            "Merger": "Merging video + audio",
            "ExtractAudio": "Converting to MP3",
            "Metadata": "Writing tags",
            "MoveFilesAfterDownload": "Saving",
        }
        pp = d.get("postprocessor", "")
        if pp.startswith("_"):  # our own bookkeeping hooks
            return
        j.status, j.phase, j.speed, j.eta = "processing", names.get(pp, "Processing"), None, None
        j.progress = max(j.progress, 99.0)
        self._changed()

    # ---------- Premiere compatibility ----------
    def _probe(self, path: str) -> tuple[dict, dict]:
        out = subprocess.run(
            [self.tools.ffprobe, "-v", "error", "-show_entries",
             "stream=codec_type,codec_name,pix_fmt", "-of", "json", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, creationflags=NO_WINDOW,
        )
        streams = json.loads(out.stdout or "{}").get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), {})
        a = next((s for s in streams if s.get("codec_type") == "audio"), {})
        return v, a

    def _ensure_premiere_safe(self, j: Job):
        """If the file is not 8-bit H.264 + AAC (e.g. only VP9/AV1 existed), re-encode just what's needed."""
        if not self.tools.ffprobe:
            return
        v, a = self._probe(j.filepath)
        v_ok = not v or (v.get("codec_name") == "h264" and v.get("pix_fmt") in ("yuv420p", "yuvj420p", None))
        a_ok = not a or a.get("codec_name") == "aac"
        if v_ok and a_ok:
            return
        if not v_ok and not self.tools.h264_encoder:
            j.note = "Saved as-is: this ffmpeg has no H.264 encoder, so it could not be converted for Premiere"
            return

        src = Path(j.filepath)
        # Convert inside the hidden temp folder so a half-written file never shows up next to your videos.
        work = self._tmp(j)
        work.mkdir(parents=True, exist_ok=True)
        dst = work / "converting.mp4"
        cmd = [self.tools.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", str(src),
               "-map", "0:v:0?", "-map", "0:a:0?"]
        if v_ok:
            cmd += ["-c:v", "copy"]
        elif self.tools.h264_encoder == "libx264":
            cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
        else:
            cmd += ["-c:v", "libopenh264", "-b:v", "12M" if j.quality > 1080 else "8M", "-pix_fmt", "yuv420p"]
        cmd += ["-c:a", "copy"] if a_ok else ["-c:a", "aac", "-b:a", "192k"]
        cmd += ["-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(dst)]

        j.status, j.speed, j.eta, j.progress = "processing", None, None, 0.0
        j.phase = "Converting to H.264 for Premiere" if not v_ok else "Converting audio to AAC"
        self._changed()
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                creationflags=NO_WINDOW)
        j._proc = proc
        err_tail: list[str] = []
        t = threading.Thread(target=lambda: err_tail.extend(proc.stderr.read().splitlines()[-5:]), daemon=True)
        t.start()
        try:
            for line in proc.stdout:
                if line.startswith("out_time_us=") and j.duration:
                    try:
                        j.progress = min(99.0, int(line.split("=")[1]) / 1e4 / j.duration)
                        self._changed()
                    except ValueError:
                        pass
            proc.wait()
            t.join(timeout=5)
        finally:
            j._proc = None
        if j._cancel.is_set():
            dst.unlink(missing_ok=True)
            raise Cancelled()
        if proc.returncode != 0 or not dst.is_file():
            dst.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg conversion failed: " + " ".join(err_tail)[-300:])
        shutil.move(str(dst), str(src))
        j.note = (j.note + " · " if j.note else "") + "Converted for Premiere"
