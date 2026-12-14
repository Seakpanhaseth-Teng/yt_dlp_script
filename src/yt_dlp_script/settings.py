"""Persist the user's last-used choices between sessions."""

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from yt_dlp_script.config import (
    AUDIO_FORMATS,
    DEFAULT_AUDIO_FORMAT,
    DEFAULT_DOWNLOAD_DIR,
    DEFAULT_MODE,
    DEFAULT_RESOLUTION,
    DEFAULT_VIDEO_FORMAT,
    MODES,
    PLAYLIST_DEFAULT,
    RESOLUTIONS,
    VIDEO_FORMATS,
)

logger = logging.getLogger(__name__)


@dataclass
class Settings:
    """User preferences restored on start-up.

    SSL bypass is deliberately *not* persisted: an insecure option should
    never silently stay on across sessions.
    """

    folder: str = field(default_factory=lambda: str(DEFAULT_DOWNLOAD_DIR))
    mode: str = DEFAULT_MODE
    resolution: str = DEFAULT_RESOLUTION
    video_format: str = DEFAULT_VIDEO_FORMAT
    audio_format: str = DEFAULT_AUDIO_FORMAT
    playlist: bool = PLAYLIST_DEFAULT


_CHOICES: dict[str, tuple[str, ...]] = {
    "mode": MODES,
    "resolution": RESOLUTIONS,
    "video_format": VIDEO_FORMATS,
    "audio_format": AUDIO_FORMATS,
}


def _from_dict(raw: dict[str, Any]) -> Settings:
    """Build Settings from untrusted JSON, keeping defaults for invalid fields."""
    settings = Settings()
    folder = raw.get("folder")
    if isinstance(folder, str) and folder.strip():
        settings.folder = folder
    for name, allowed in _CHOICES.items():
        value = raw.get(name)
        if isinstance(value, str) and value in allowed:
            setattr(settings, name, value)
    playlist = raw.get("playlist")
    if isinstance(playlist, bool):
        settings.playlist = playlist
    return settings


def load_settings(path: Path) -> Settings:
    """Load settings from *path*; any missing or corrupt file yields defaults."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError) as e:
        logger.warning("Ignoring unreadable settings file %s: %s", path, e)
        return Settings()
    if not isinstance(raw, dict):
        logger.warning("Ignoring malformed settings file %s", path)
        return Settings()
    return _from_dict(raw)


def save_settings(settings: Settings, path: Path) -> bool:
    """Atomically write *settings* to *path*. Returns False if writing failed."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp:
                json.dump(asdict(settings), tmp, indent=2)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as e:
        logger.warning("Could not save settings to %s: %s", path, e)
        return False
    return True
