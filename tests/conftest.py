"""Test fixtures for GUI tests.

Mock strategy:
  YTDLPDownloader's __init__ creates real CTk widgets (needs display).
  Instead we bypass __init__ and manually wire up mock widget attributes,
  then test each logic method by calling it and inspecting mock call history.
"""

from __future__ import annotations

import queue
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

if TYPE_CHECKING:
    from yt_dlp_script.gui import YTDLPDownloader

WIDGET_NAMES: tuple[str, ...] = (
    "url_entry",
    "paste_btn",
    "clear_btn",
    "folder_entry",
    "browse_btn",
    "open_folder_btn",
    "mode_selector",
    "res_dropdown",
    "video_format_dropdown",
    "audio_dropdown",
    "playlist_checkbox",
    "ssl_checkbox",
    "download_btn",
    "cancel_btn",
    "update_btn",
    "progress_bar",
    "percent_label",
    "status_label",
    "version_label",
    "ffmpeg_label",
)


@pytest.fixture
def app(tmp_path: Path) -> Iterator[YTDLPDownloader]:
    """YTDLPDownloader instance with all widget dependencies mocked.

    Widget attributes are MagicMock objects so we can assert .configure()
    and .set() calls.  Tkinter variables are MagicMock with .get() / .set()
    pre-configured with sensible defaults.  Settings go to ``tmp_path``.
    """
    from yt_dlp_script.downloader import DownloadManager
    from yt_dlp_script.gui import YTDLPDownloader

    with patch.object(YTDLPDownloader, "__init__", return_value=None):
        obj = YTDLPDownloader.__new__(YTDLPDownloader)

    # ── Real dependencies ──────────────────────────────────────────────
    with patch("yt_dlp_script.downloader.detect_ffmpeg", return_value="/usr/bin"):
        obj.manager = DownloadManager()
    obj._settings_path = tmp_path / "settings.json"
    obj._ui_queue = queue.SimpleQueue()
    obj._closing = False
    obj._busy = False
    obj._updating = False
    obj._ffmpeg_warned = False
    obj._last_progress_post = 0.0

    # ── Mock tkinter variables ─────────────────────────────────────────
    def _make_var(default: object = "") -> MagicMock:
        m: MagicMock = MagicMock()
        m.get.return_value = default
        return m

    obj.url_var = _make_var("")
    obj.folder_var = _make_var(str(tmp_path))
    obj.mode_var = _make_var("Video")
    obj.resolution_var = _make_var("1080p")
    obj.video_format_var = _make_var("mp4")
    obj.audio_var = _make_var("mp3")
    obj.ssl_bypass_var = _make_var(False)
    obj.playlist_var = _make_var(False)

    # ── Mock widgets ───────────────────────────────────────────────────
    for widget_name in WIDGET_NAMES:
        setattr(obj, widget_name, MagicMock(name=widget_name))

    # CTk base-class methods used directly on self
    obj.after = MagicMock(name="after")
    obj.destroy = MagicMock(name="destroy")
    obj.clipboard_get = MagicMock(name="clipboard_get", return_value="")

    obj.manager.on_progress(obj._on_progress_hook)

    yield obj
