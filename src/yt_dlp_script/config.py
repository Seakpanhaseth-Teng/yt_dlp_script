"""Application-wide constants: theme, layout, download defaults and paths."""

import os
import sys
from pathlib import Path

VERSION: str = "1.1.0"
APP_NAME: str = "YouTube Downloader"

# ── Theme ──────────────────────────────────────────────────────────────────────
WINDOW_BG: str = "#111318"
CARD_BG: str = "#1A1D24"
BORDER_COLOR: str = "#2A2F3A"
INPUT_BG: str = "#12151B"
PRIMARY_COLOR: str = "#1AABFF"
PRIMARY_HOVER: str = "#1590D6"
PRIMARY_TEXT: str = "#06121C"
SECONDARY_BTN: str = "#2A2F3A"
SECONDARY_HOVER: str = "#353B48"
DANGER_COLOR: str = "#D64545"
DANGER_HOVER: str = "#B33939"
TEXT_COLOR: str = "#E6E9EF"
TEXT_MUTED: str = "#8B93A1"
SUCCESS_COLOR: str = "#3DD68C"
WARNING_COLOR: str = "#F5B841"
ERROR_COLOR: str = "#FF6B6B"
DISABLED_TEXT: str = "#5C6370"

# ── Layout ─────────────────────────────────────────────────────────────────────
WINDOW_GEOMETRY: str = "700x720"
WINDOW_MIN_SIZE: tuple[int, int] = (620, 700)
OUTER_PAD: int = 20
CARD_PAD: int = 14
CARD_GAP: int = 10
CORNER_RADIUS: int = 10
BUTTON_HEIGHT: int = 34
BUTTON_HEIGHT_LARGE: int = 42
BUTTON_WIDTH_SMALL: int = 80
BUTTON_WIDTH_DOWNLOAD: int = 220
BUTTON_WIDTH_CANCEL: int = 120
PROGRESS_BAR_HEIGHT: int = 12
WRAP_LENGTH: int = 560

# ── Fonts ──────────────────────────────────────────────────────────────────────
FONT_NAME: str = "Segoe UI"
FONT: tuple[str, int] = (FONT_NAME, 13)
FONT_SMALL: tuple[str, int] = (FONT_NAME, 11)
FONT_BOLD: tuple[str, int, str] = (FONT_NAME, 13, "bold")
FONT_TITLE: tuple[str, int, str] = (FONT_NAME, 20, "bold")
FONT_BUTTON_LARGE: tuple[str, int, str] = (FONT_NAME, 15, "bold")

# ── Timing ─────────────────────────────────────────────────────────────────────
PIP_TIMEOUT: int = 300
STARTUP_PIP_TIMEOUT: int = 120  # the user is waiting on the splash screen
PYPI_TIMEOUT: int = 5
# Set this environment variable (to anything) to skip the update check on launch.
AUTO_UPDATE_DISABLE_ENV: str = "YTDLP_SCRIPT_NO_AUTO_UPDATE"
UI_POLL_MS: int = 50
PROGRESS_THROTTLE_S: float = 0.1

# ── Download options ───────────────────────────────────────────────────────────
MODE_VIDEO: str = "Video"
MODE_AUDIO: str = "Audio only"
MODES: tuple[str, ...] = (MODE_VIDEO, MODE_AUDIO)

RESOLUTION_BEST: str = "Best"
RESOLUTIONS: tuple[str, ...] = (
    RESOLUTION_BEST,
    "2160p",
    "1440p",
    "1080p",
    "720p",
    "480p",
    "360p",
)
VIDEO_FORMATS: tuple[str, ...] = ("mp4", "mkv", "webm", "mov", "avi", "flv")
AUDIO_FORMATS: tuple[str, ...] = ("mp3", "m4a", "opus", "flac", "wav")
AUDIO_NONE: str = "None"

DEFAULT_MODE: str = MODE_VIDEO
DEFAULT_RESOLUTION: str = "1080p"
DEFAULT_VIDEO_FORMAT: str = "mp4"
DEFAULT_AUDIO_FORMAT: str = "mp3"
DEFAULT_AUDIO_QUALITY: str = "192"
PLAYLIST_DEFAULT: bool = False
MAX_RETRIES: int = 5
MAX_FRAGMENT_RETRIES: int = 5
MAX_ERROR_LENGTH: int = 300

# ── URLs ───────────────────────────────────────────────────────────────────────
PYPI_API_URL: str = "https://pypi.org/pypi/yt-dlp/json"

# ── Paths ──────────────────────────────────────────────────────────────────────
FFMPEG_EXECUTABLE: str = os.environ.get(
    "YTDLP_FFMPEG_EXECUTABLE", "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
)
_SCRIPT_DIR: Path = Path(__file__).resolve().parent
# When frozen by PyInstaller, bundled data lives under sys._MEIPASS.
PROJECT_ROOT: Path = Path(getattr(sys, "_MEIPASS", _SCRIPT_DIR.parent.parent))
DEFAULT_DOWNLOAD_DIR: Path = Path.home() / "Downloads"
APP_DATA_DIR: Path = Path(os.environ.get("YTDLP_SCRIPT_HOME", str(Path.home() / ".yt_dlp_script")))
SETTINGS_FILE: Path = APP_DATA_DIR / "settings.json"
LOG_FILE: Path = APP_DATA_DIR / "yt_dlp_script.log"
LOG_MAX_BYTES: int = 1_000_000
LOG_BACKUP_COUNT: int = 3
