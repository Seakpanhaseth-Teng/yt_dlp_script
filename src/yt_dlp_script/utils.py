"""Pure helpers: validation, FFmpeg detection, formatting, logging and OS glue.

Must not import yt_dlp (the launcher uses it before the startup auto-update).
"""

import logging
import logging.handlers
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from yt_dlp_script.config import (
    FFMPEG_EXECUTABLE,
    LOG_BACKUP_COUNT,
    LOG_MAX_BYTES,
    PROJECT_ROOT,
)
from yt_dlp_script.exceptions import (
    FolderNotFoundError,
    FolderNotWritableError,
    ValidationError,
)

logger = logging.getLogger(__name__)

BUNDLED_FFMPEG_DIR: Path = (
    PROJECT_ROOT / "ffmpeg-master-latest-win64-gpl" / "ffmpeg-master-latest-win64-gpl" / "bin"
)

URL_PATTERN: re.Pattern[str] = re.compile(
    r"^(https?://)?"
    r"((www|music|m)\.)?"
    r"(youtube\.com/(watch\?|shorts/|playlist\?|live/|embed/)"
    r"|youtube-nocookie\.com/embed/"
    r"|youtu\.be/)"
    r"\S+$",
    re.IGNORECASE,
)

PLAYLIST_URL_PATTERN: re.Pattern[str] = re.compile(
    r"youtube\.com/playlist\?(\S*&)?list=", re.IGNORECASE
)

ANSI_ESCAPE_PATTERN: re.Pattern[str] = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

_NO_WINDOW_FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ── Validation ─────────────────────────────────────────────────────────────────


def validate_url(url: str) -> None:
    """Raise ``ValidationError`` unless *url* looks like a supported YouTube link."""
    if not url or not url.strip():
        raise ValidationError("Please enter a URL.")
    if not URL_PATTERN.match(url.strip()):
        raise ValidationError(
            "That doesn't look like a YouTube link. Paste a video, Shorts, live or playlist URL."
        )


def normalize_url(url: str) -> str:
    """Strip whitespace and add an ``https://`` scheme when it is missing."""
    url = url.strip()
    if not re.match(r"^https?://", url, re.IGNORECASE):
        url = f"https://{url}"
    return url


def is_playlist_url(url: str) -> bool:
    """Return True for pure playlist links (``/playlist?list=...``).

    yt-dlp's ``noplaylist`` option only affects watch links that carry a
    ``list`` parameter; a pure playlist link always downloads every entry.
    """
    return bool(PLAYLIST_URL_PATTERN.search(url))


def resolve_folder(folder: str) -> Path:
    """Expand ``~`` and environment variables in a user-typed folder path."""
    return Path(os.path.expandvars(folder.strip())).expanduser()


def validate_folder(folder: str) -> None:
    """Raise a ``ValidationError`` subclass unless *folder* is a writable directory."""
    if not folder or not folder.strip():
        raise ValidationError("Please choose a folder to save the file.")
    path = resolve_folder(folder)
    if not path.exists():
        raise FolderNotFoundError(f"The folder '{path}' does not exist.")
    if not path.is_dir():
        raise ValidationError(f"'{path}' is a file, not a folder.")
    if not os.access(path, os.W_OK):
        raise FolderNotWritableError("Folder is not writable. Please choose a different location.")


# ── FFmpeg ─────────────────────────────────────────────────────────────────────


def detect_ffmpeg() -> str | None:
    """Return the directory containing ffmpeg, preferring the bundled copy."""
    bundled_exe = BUNDLED_FFMPEG_DIR / FFMPEG_EXECUTABLE
    if bundled_exe.exists():
        logger.info("Using bundled ffmpeg: %s", BUNDLED_FFMPEG_DIR)
        return str(BUNDLED_FFMPEG_DIR)
    system_ffmpeg: str | None = shutil.which("ffmpeg")
    if system_ffmpeg:
        ffmpeg_dir: str = os.path.dirname(system_ffmpeg)
        logger.info("Using system ffmpeg: %s", ffmpeg_dir)
        return ffmpeg_dir
    logger.warning("ffmpeg not found. Video/audio processing may fail.")
    return None


# ── Formatting ─────────────────────────────────────────────────────────────────


def strip_ansi(text: str) -> str:
    """Remove terminal colour codes that yt-dlp may embed in its strings."""
    return ANSI_ESCAPE_PATTERN.sub("", text)


def format_duration(seconds: float) -> str:
    """Format seconds as ``MM:SS`` or ``H:MM:SS``."""
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_eta(data: dict[str, Any]) -> str:
    """Return a readable ETA from a yt-dlp progress dict, or ``"?"`` if unknown."""
    eta = data.get("eta")
    if isinstance(eta, (int, float)) and eta >= 0:
        return format_duration(eta)
    eta_str = data.get("_eta_str")
    if isinstance(eta_str, str):
        cleaned = strip_ansi(eta_str).strip()
        if cleaned and cleaned.lower() not in ("unknown", "n/a"):
            return cleaned
    return "?"


def format_bytes(num_bytes: float | None) -> str:
    """Format a byte count using binary units (``1.5 MiB``)."""
    if num_bytes is None or num_bytes < 0:
        return "?"
    value = float(num_bytes)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def format_speed(bytes_per_second: float | None) -> str:
    """Format a transfer rate, or return an empty string when unknown."""
    if not bytes_per_second or bytes_per_second <= 0:
        return ""
    return f"{format_bytes(bytes_per_second)}/s"


# ── OS integration ─────────────────────────────────────────────────────────────


def open_folder(folder: str | Path) -> None:
    """Open *folder* in the platform's file manager.

    Raises:
        OSError: If the folder does not exist or no file manager could be launched.
    """
    path = Path(folder)
    if not path.is_dir():
        raise FileNotFoundError(f"Folder not found: {path}")
    if sys.platform == "win32":
        os.startfile(path)  # type: ignore[attr-defined,unused-ignore]  # Windows-only API
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def configure_logging(log_file: Path, level: int = logging.INFO) -> None:
    """Log to a rotating file (download history) and to the console if one exists."""
    handlers: list[logging.Handler] = []
    if sys.stderr is not None:  # None under pythonw / windowed executables
        handlers.append(logging.StreamHandler(sys.stderr))
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_file,
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
        )
    except OSError as e:
        if sys.stderr is not None:
            print(f"Could not open log file {log_file}: {e}", file=sys.stderr)
    if not handlers:
        handlers.append(logging.NullHandler())
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
