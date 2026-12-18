# YouTube Downloader (yt-dlp Wrapper)

A modern desktop GUI for downloading YouTube videos and audio, built with
CustomTkinter and yt-dlp.

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![yt-dlp](https://img.shields.io/badge/yt--dlp-latest-red.svg)
![License](https://img.shields.io/badge/License-MIT-green.svg)

## Features

- **Video or audio-only mode** – one switch; only the relevant options are enabled
- **Quality up to 4K** – or pick *Best* for the highest available
- **Smart format selection** – prefers streams that fit your container (e.g. H.264/AV1 + AAC for
  MP4) so files are merged without slow re-encoding
- **Audio extraction** – MP3, M4A, Opus, FLAC or WAV
- **Playlists** – download a whole playlist into its own sub-folder; unavailable items are skipped
  and reported instead of aborting the batch
- **Live progress** – percentage, speed, ETA, current stream and playlist position
- **Reliable cancellation** – works for single videos, playlists and during post-processing
- **Friendly errors** – rate limits, private/age-restricted/region-locked videos, disk full,
  network problems and more are explained in plain language
- **Remembers your choices** – folder, mode, quality and formats persist between sessions
- **Download history log** – every download is recorded in a rotating log file
- **Automatic yt-dlp updates** – every launch checks PyPI and installs a newer yt-dlp before the
  window opens, so YouTube changes don't break downloads (a manual *Update now* button remains
  as a fallback)
- **Safe shutdown** – closing during a download asks for confirmation first

## Prerequisites

- Python 3.10 or higher
- Windows 10/11 (FFmpeg is bundled), or Linux/macOS with FFmpeg installed
- **Recommended: [Deno](https://deno.com/)** – recent yt-dlp versions need a JavaScript runtime
  for YouTube. Without it some formats may be missing, and YouTube support may stop working in
  future yt-dlp releases. On Windows: `winget install DenoLand.Deno`

## Installation

```bash
git clone https://github.com/Seakpanhaseth/yt_dlp_script.git
cd yt_dlp_script

python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
source .venv/bin/activate

pip install -e .
pip install -r requirements-dev.txt   # optional: tests, linters
```

### FFmpeg

FFmpeg is bundled for Windows (`ffmpeg-master-latest-win64-gpl/`). On Linux or macOS:

```bash
sudo apt install ffmpeg   # Ubuntu/Debian
brew install ffmpeg       # macOS
```

Without FFmpeg the app still downloads video, but only as a single pre-merged file (usually lower
quality), and audio-only mode is disabled.

## Usage

```bash
yt-dlp-downloader          # installed console script
yt-dlp-downloader-gui      # same app, no console window (good target for a desktop shortcut)
python -m yt_dlp_script    # or as a module
```

On Windows, find the GUI launcher with `where.exe yt-dlp-downloader-gui` (or look in your Python
`Scripts` folder). Then right-click it and choose *Send to → Desktop (create shortcut)* so you can
start the app with a double-click.

1. **Paste a link** – use the *Paste* button or Ctrl+V
2. **Choose a folder** – defaults to your Downloads folder; *Open* reveals it in your file manager
3. **Pick Video or Audio only**, then quality and format
4. **Press Download** (or Enter). Press **Esc** or *Cancel* to stop

### Options

| Option              | Description                                                        |
|---------------------|--------------------------------------------------------------------|
| **Quality**         | Maximum video height, or *Best* (video mode only)                  |
| **Video format**    | Output container: MP4, MKV, WebM, MOV, AVI, FLV                    |
| **Audio format**    | MP3, M4A, Opus, FLAC or WAV (audio-only mode)                      |
| **Entire playlist** | Download every video in the playlist instead of just the one video |
| **Skip SSL check**  | Disable certificate verification. Insecure; never remembered       |

Pasting a pure playlist link (`/playlist?list=…`) asks before downloading every item.

### Files

| File                               | Purpose                         |
|------------------------------------|---------------------------------|
| `~/.yt_dlp_script/settings.json`   | Saved preferences               |
| `~/.yt_dlp_script/yt_dlp_script.log` | Download history and diagnostics |

Set `YTDLP_SCRIPT_HOME` to store them elsewhere, and `YTDLP_FFMPEG_EXECUTABLE` to change the
FFmpeg executable name.

### Automatic updates

Each time the app opens, a small splash window checks PyPI for a newer yt-dlp and installs it
with pip before the main window appears. This takes about half a second when nothing has changed,
and a few seconds when an update is installed. Inside a virtual environment yt-dlp is upgraded
there; otherwise it is installed for the current user only (`pip install --user`), so no admin
rights are needed. If you're offline or the update fails, the app opens anyway with the installed
version and says so. Set `YTDLP_SCRIPT_NO_AUTO_UPDATE=1` to skip the check.

## Project Structure

```
src/yt_dlp_script/
├── __init__.py      # Package metadata
├── __main__.py      # `python -m yt_dlp_script`
├── config.py        # Theme, layout, option lists, paths
├── exceptions.py    # Custom exception hierarchy
├── launcher.py      # Entry point: update splash, then opens the main window
├── updater.py       # yt-dlp version check + pip upgrade (never imports yt_dlp)
├── settings.py      # Load/save user preferences (validated, atomic writes)
├── utils.py         # Validation, FFmpeg, formatting, logging, OS helpers
├── downloader.py    # DownloadManager + pure helpers (format selection, progress, errors)
└── gui.py           # YTDLPDownloader – CustomTkinter window
tests/               # pytest suite, runs headless (widgets are mocked)
```

### Design notes

- `DownloadManager` knows nothing about Tk; it takes a `DownloadRequest` and returns a
  `DownloadResult`, so it is fully unit-testable.
- yt-dlp runs on a worker thread. Workers never touch Tk widgets: they post callbacks to a queue
  that the Tk main loop drains, which avoids cross-thread Tk errors and crashes on window close.
- Progress updates are throttled to ~10/s to keep the UI responsive.
- The auto-update must run before `yt_dlp` is imported, otherwise the new version would only load
  after a restart. `launcher`, `updater`, `utils` and `exceptions` therefore never import
  `yt_dlp`; a test enforces this.

## Development

```bash
pytest -v --cov=yt_dlp_script   # tests
ruff check src/ tests/          # lint
ruff format src/ tests/         # format
mypy src/ tests/                # type check (strict)
make ci                         # everything CI runs
pre-commit install              # run checks on every commit
```

## Supported URL Formats

- `https://www.youtube.com/watch?v=VIDEO_ID` (also `m.` and `music.` subdomains)
- `https://youtu.be/VIDEO_ID`
- `https://www.youtube.com/shorts/VIDEO_ID`
- `https://www.youtube.com/live/VIDEO_ID`
- `https://www.youtube.com/embed/VIDEO_ID` and `youtube-nocookie.com/embed/VIDEO_ID`
- `https://www.youtube.com/playlist?list=PLAYLIST_ID`

## Troubleshooting

| Message                                   | What to do                                                    |
|-------------------------------------------|---------------------------------------------------------------|
| *Rate limited by YouTube*                 | Wait a few minutes and try again                              |
| *Confirm you're not a bot*                | Wait a while, then reopen the app (it updates yt-dlp on launch) |
| *Video unavailable in your region*        | The uploader geo-blocked it; a VPN/proxy may help             |
| *Selected quality/format isn't available* | Choose *Best* or a lower resolution                           |
| *FFmpeg not found*                        | Restore the bundled folder or install FFmpeg system-wide      |
| *Some formats may be missing* (in log)    | Install Deno (see Prerequisites)                              |

Details for every download are in `~/.yt_dlp_script/yt_dlp_script.log`.

## License

MIT License – see [LICENSE](LICENSE) for details.
