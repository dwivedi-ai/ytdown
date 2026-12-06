# ytdown

**YouTube to MP4 & MP3, on your own computer.** Paste links, and they download in parallel into a dated
folder. Every MP4 is H.264 + AAC, so it drops straight into Adobe Premiere Pro.

<img alt="ytdown: a link box, MP4/MP3 and quality pickers, and a queue of downloads" src="docs/screenshot.png">

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://ffmpeg.org). Works on **Windows** and
**Linux** (macOS should work too). Nothing is uploaded anywhere; it runs entirely on your machine.

---

## Features

- **MP4 or MP3, nothing else.** MP4 at 4K, 1440p, 1080p, 720p, 480p or 360p. MP3 at 320, 256, 192 or 128 kbps.
- **Premiere-ready MP4s.** Always H.264 video + AAC audio. 1440p and 4K are re-encoded to H.264 automatically,
  because YouTube only offers those as VP9/AV1, which Premiere can't import.
- **Parallel downloads.** 3 at a time by default, adjustable from 1 to 8 while it runs.
- **Organised by date.** `Downloads/ytdown/2026-12-06/…`, using the day you added the link. Choose another
  folder, or turn date folders off, in **Settings**.
- **Clean filenames.** Emoji and symbols are removed, and names are always valid on Windows.
- **Reliable.**
  - Failed downloads retry automatically.
  - The queue survives restarts, and unfinished downloads resume from where they stopped.
  - Half-finished files never show up in your folders.
- **Playlists and channels.** Paste one and every video gets queued.
- **Dark interface.** Charcoal like Adobe's apps, so it sits comfortably next to Premiere.

---

## Installation

You need four things. Each is a one-time install.

| What | Why |
|---|---|
| **Python 3.9+** | Runs ytdown |
| **ffmpeg** | Joins video + audio, makes MP3s, converts 4K for Premiere |
| **Deno** *or* **Node.js** | YouTube requires a JavaScript runtime for downloads to work |
| **This folder** | Download it from GitHub |

You don't need to install yt-dlp yourself; ytdown does it.

### Windows

1. **Install the tools.** Open **PowerShell** (Start menu → type "PowerShell") and run:

   ```powershell
   winget install Python.Python.3.12
   winget install Gyan.FFmpeg
   winget install DenoLand.Deno
   ```

   - **Already have Node.js?** You can skip Deno. To install Node instead, run
     `winget install OpenJS.NodeJS.LTS` rather than the Deno line.
   - **Installing Python from [python.org](https://www.python.org/downloads/) instead?** Tick
     **"Add python.exe to PATH"** on the first screen of the installer.

2. **Close PowerShell and open it again**, so Windows picks up the new programs.

3. **Get ytdown.** On GitHub, click **Code → Download ZIP** and extract it, or clone it with git:

   ```powershell
   git clone https://github.com/dwivedi-ai/ytdown.git
   ```

4. **Start it.** Double-click **`run.bat`** in the ytdown folder.

   The first start takes a minute while it sets itself up. After that, your browser opens ytdown.
   Keep the black window open while you use it; closing it stops ytdown.

### Linux

1. **Install the tools.**

   ```bash
   # Fedora
   sudo dnf install python3 ffmpeg      # from RPM Fusion; plain "ffmpeg-free" also works
   # Ubuntu / Debian
   sudo apt install python3 python3-venv ffmpeg

   # JavaScript runtime: Deno (or use Node.js if you already have it)
   curl -fsSL https://deno.land/install.sh | sh
   ```

2. **Get ytdown and start it.**

   ```bash
   git clone https://github.com/dwivedi-ai/ytdown.git
   cd ytdown
   ./run.sh
   ```

### macOS

```bash
brew install python ffmpeg deno
git clone https://github.com/dwivedi-ai/ytdown.git
cd ytdown
./run.sh
```

> **Deno or Node?** Either works. ytdown uses whichever it finds. yt-dlp recommends Deno because it runs
> YouTube's challenge code in a sandbox. If you already have Node.js installed, there's no need to add Deno.

---

## Using it

1. **Paste links** into the box, one per line.
   - Videos, Shorts, playlists and channels all work.
   - **Paste** reads your clipboard, or you can drag a link onto the box.
2. **Choose MP4 or MP3**, then a quality. **1080p** is the default and the best choice for Premiere.
3. **Click Download**, or press `Ctrl + Enter`.

Each download shows its progress, speed and time left. Use the buttons on the right of each row to
**show the file in its folder**, **cancel**, **retry** or **remove** it from the list.
**Open folder** at the top opens today's folder.

Click the MP4 or MP3 highlight in the headline to switch formats too.

### Settings

Click the **gear** at the top right, or the folder path next to **Download**. Changes save straight away.

<img alt="The settings sheet" src="docs/settings.png" width="560">

| Setting | What it does |
|---|---|
| **Download folder** | Where files are saved. Click **Browse…** to pick a folder, or type a path. **Use default** goes back to `Downloads/ytdown`. |
| **Sort into date folders** | On: one folder per day (`…/ytdown/2026-12-06/`). Off: everything goes straight into the download folder. |
| **At the same time** | How many videos download in parallel (1–8). |
| **Use browser login** | Uses your YouTube login from a browser. Turn this on if you see "confirm you're not a bot". |
| **About** | The yt-dlp, ffmpeg and JavaScript runtime versions ytdown found. |

Downloads already in the queue finish in the folder they started in. New settings apply to new downloads.

To start ytdown again later, run `run.bat` or `./run.sh`. If it's already running, that just opens it in
your browser.

### Where files go

```
Downloads/
└── ytdown/
    ├── 2026-12-06/
    │   ├── Big Buck Bunny - Official Short Film [aqz-KE-bpKQ] 1080p.mp4
    │   └── Me at the zoo [jNQXAC9IVRw].mp3
    └── 2026-12-07/
        └── …
```

- **Folder:** the date folder is the day you added the link. Both the folder and the date sub-folders can be
  changed in [Settings](#settings).
- **The `[…]` part:** the YouTube video ID. It keeps names unique and lets you find the video again.
- **The quality in MP4 names:** a 1080p and a 4K copy of the same video never overwrite each other.
- **Clean names:**
  - Emoji and symbols are removed.
  - Fancy text is normalised: `｜` becomes `-` and `𝐁𝐨𝐥𝐝` becomes `Bold`.
  - Characters Windows doesn't allow are replaced.
  - Titles in any language (Hindi, Japanese, …) are kept.
- **MP3 tags:** they keep the original title, emoji included.

---

## Why the MP4s work in Premiere

A common command for "Premiere-friendly" YouTube downloads is:

```bash
yt-dlp -f "bv*[height<=1080][vcodec^=avc]+ba[acodec^=aac]/b[height<=1080]" --merge-output-format mp4 URL
```

It has two silent problems:

1. **The audio filter never matches.** YouTube labels AAC audio `mp4a.40.2`, never `aac`, so
   `ba[acodec^=aac]` finds nothing. yt-dlp falls back to `b[height<=1080]`, which is usually format 18:
   **360p**.
2. **Vertical videos lose quality.** `height<=1080` uses the real pixel height. A vertical 1080p Short is
   1080×1920, so it gets capped at 720p.

ytdown asks for H.264 (`avc1`) video + AAC (`mp4a`) audio, and caps quality by the shorter side of the video
(`-S res:1080`). After every MP4, it checks the result with ffprobe. If anything isn't H.264 + AAC, ytdown
re-encodes just that part: video with `libx264 -crf 18`, audio to AAC 192k.

---

## Options

Everything you'd normally change is in [Settings](#settings). These options exist for scripts and one-off runs.
Add them after `run.bat` or `./run.sh`:

```bash
./run.sh --port 9000                     # use a different port (default 8765)
./run.sh --no-browser                    # don't open the browser automatically
./run.sh --dir ~/Videos/YouTube          # save folder, for this run only (Windows: run.bat --dir "D:\Videos")
./run.sh --parallel 5                    # parallel downloads, for this run only
./run.sh --cookies-from-browser firefox  # browser login, for this run only
```

`--dir`, `--parallel` and `--cookies-from-browser` aren't saved. Changing the same setting in the page saves it
and replaces the flag. The `YTDOWN_DIR` environment variable changes the *default* download folder.

---

## Troubleshooting

**A yellow banner says ffmpeg or a JavaScript runtime is missing.**
Install what it names (see [Installation](#installation)), then close and reopen the ytdown window.
On Windows, open a new PowerShell and check that `ffmpeg -version` and `deno --version` (or `node --version`) work.

**`'python' is not recognized` or `Python 3.9 or newer is required` (Windows).**
Python isn't on your PATH. Reinstall it with `winget install Python.Python.3.12`, or use the python.org
installer and tick **"Add python.exe to PATH"**. Then open a new window.

**"Sign in to confirm you're not a bot", or age-restricted and members-only videos fail.**
YouTube wants a logged-in session. Log in to YouTube in Firefox, then open **Settings → Use browser login**
and choose **Firefox**. Firefox is the most reliable choice.

**Chrome or Edge login doesn't work on Windows.**
yt-dlp can't use it, for two reasons:
- **While the browser is open:** it locks its login database ("Could not copy Chrome cookie database").
- **Since Chrome 127:** Chrome encrypts logins so only Chrome itself can read them ("Failed to decrypt with
  DPAPI"). Closing it doesn't help.

ytdown checks the login as soon as you pick a browser in Settings and tells you if it can't be read. If a login
stops working later, downloads carry on without it and a note appears at the top of the page. Use Firefox.

**Downloads suddenly fail for every video.**
YouTube changed something. ytdown updates yt-dlp each time it starts, so close it and start it again.
If it's still failing, a yt-dlp fix is usually released within a day or two.

**A 4K download is slow at the end.**
That's the conversion to H.264 for Premiere. YouTube has no H.264 above 1080p, so ytdown has to re-encode.
The progress bar shows how far along it is.

**The page says "ytdown isn't running".**
The window running it was closed. Start `run.bat` or `./run.sh` again; the page reconnects by itself, and
unfinished downloads continue.

**Browse… says no folder picker is available (Linux).**
Type the path into the box instead, or install `zenity` (GNOME) or `kdialog` (KDE).

**Where are settings and the queue stored?**

| Windows | Linux | macOS |
|---|---|---|
| `%APPDATA%\ytdown\` | `~/.config/ytdown/` | `~/Library/Application Support/ytdown/` |

- **Files there:** `settings.json` holds your settings and `state.json` holds the queue.
- **Partial downloads:** they wait in a hidden `.ytdown` folder inside your download folder, which is what makes
  resuming possible.
- **Starting fresh:** delete `state.json` to reset the queue and history.

---

## How it works

```
run.bat / run.sh        create .venv on first run, update yt-dlp, start ytdown
ytdown/
├── __main__.py         command-line options, startup checks, opens the browser
├── config.py           settings, folder picker, finds Downloads, ffmpeg and the JS runtime
├── engine.py           the download queue: parallel jobs, retries, resume, Premiere check
├── server.py           small local web server (Python standard library only)
└── web/                the page: index.html, app.css, app.js
```

- **Dependencies:** yt-dlp is the only Python dependency.
- **Network access:** the server listens on `127.0.0.1` only, so other computers on your network can't reach it.
- **Protection:** it rejects requests from other websites.

---

## Note

Only download videos you have the right to download, such as your own uploads, Creative Commons content or
footage you have permission to use. Respect YouTube's Terms of Service and the creators' copyright.
