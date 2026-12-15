import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import yt_dlp

from yt_dlp_script.config import AUDIO_NONE
from yt_dlp_script.downloader import (
    DownloadCancelledError,
    DownloadManager,
    DownloadRequest,
    _YtDlpLogger,
    build_format_selector,
    calculate_progress,
    classify_error,
    describe_postprocessor,
    describe_progress,
    parse_height,
)
from yt_dlp_script.exceptions import ValidationError

URL = "https://youtu.be/test"


@pytest.fixture
def manager() -> Iterator[DownloadManager]:
    with patch("yt_dlp_script.downloader.detect_ffmpeg", return_value="/ffmpeg"):
        yield DownloadManager()


def _request(**overrides: Any) -> DownloadRequest:
    params: dict[str, Any] = {"url": URL, "folder": "/tmp"}
    params.update(overrides)
    return DownloadRequest(**params)


def _mock_ydl(mock_cls: MagicMock, **download_kwargs: Any) -> MagicMock:
    ydl = MagicMock()
    ydl.download.configure_mock(**download_kwargs)
    mock_cls.return_value.__enter__.return_value = ydl
    return ydl


# ── Pure helpers ───────────────────────────────────────────────────────────


class TestParseHeight:
    @pytest.mark.parametrize(
        ("value", "expected"), [("1080p", 1080), ("720", 720), ("2160p", 2160)]
    )
    def test_numeric(self, value: str, expected: int) -> None:
        assert parse_height(value) == expected

    @pytest.mark.parametrize("value", ["Best", "best", " BEST "])
    def test_best_means_unlimited(self, value: str) -> None:
        assert parse_height(value) is None

    @pytest.mark.parametrize("value", ["", "high", "10p", "abcp"])
    def test_invalid(self, value: str) -> None:
        with pytest.raises(ValidationError):
            parse_height(value)


class TestBuildFormatSelector:
    def test_mp4_prefers_native_streams(self) -> None:
        selector = build_format_selector(1080, "mp4", has_ffmpeg=True)
        assert selector.startswith("bv*[height<=1080][ext=mp4]+ba[ext=m4a]/")
        assert selector.endswith("/b")

    def test_webm_prefers_webm_audio(self) -> None:
        assert "[ext=webm]+ba[ext=webm]" in build_format_selector(720, "webm", has_ffmpeg=True)

    def test_mkv_has_no_ext_filter(self) -> None:
        assert "ext=" not in build_format_selector(720, "mkv", has_ffmpeg=True)

    def test_best_has_no_height_filter(self) -> None:
        assert "height" not in build_format_selector(None, "mp4", has_ffmpeg=True)

    def test_without_ffmpeg_avoids_merging(self) -> None:
        selector = build_format_selector(720, "mp4", has_ffmpeg=False)
        assert selector == "b[height<=720]/b"
        assert "+" not in selector


class TestCalculateProgress:
    def test_from_bytes(self) -> None:
        assert calculate_progress({"downloaded_bytes": 500, "total_bytes": 1000}) == 0.5

    def test_from_bytes_estimate(self) -> None:
        data = {"downloaded_bytes": 250, "total_bytes_estimate": 1000}
        assert calculate_progress(data) == 0.25

    def test_from_percent_float(self) -> None:
        assert calculate_progress({"_percent": 42.5}) == pytest.approx(0.425)

    def test_from_percent_str(self) -> None:
        assert calculate_progress({"_percent_str": "42.50%"}) == pytest.approx(0.425)

    def test_percent_str_with_ansi_codes(self) -> None:
        assert calculate_progress({"_percent_str": "\x1b[0;94m 42.5%\x1b[0m"}) == pytest.approx(
            0.425
        )

    def test_from_fragments(self) -> None:
        assert calculate_progress({"fragment_index": 3, "fragment_count": 12}) == 0.25

    def test_clamped_to_one(self) -> None:
        assert calculate_progress({"downloaded_bytes": 1500, "total_bytes": 1000}) == 1.0

    def test_unknown_returns_none(self) -> None:
        assert calculate_progress({}) is None

    def test_zero_total_falls_through(self) -> None:
        assert calculate_progress({"downloaded_bytes": 500, "total_bytes": 0}) is None

    def test_garbage_percent_str(self) -> None:
        assert calculate_progress({"_percent_str": "N/A"}) is None


class TestDescribeProgress:
    def test_full_description(self) -> None:
        update = describe_progress(
            {
                "downloaded_bytes": 50,
                "total_bytes": 100,
                "speed": 2 * 1024 * 1024,
                "eta": 65,
                "info_dict": {"playlist_index": 2, "n_entries": 9, "acodec": "none"},
            }
        )
        assert update.fraction == 0.5
        assert "Item 2 of 9" in update.text
        assert "Video stream" in update.text
        assert "50.0%" in update.text
        assert "2.0 MiB/s" in update.text
        assert "ETA 01:05" in update.text

    def test_audio_stream(self) -> None:
        assert "Audio stream" in describe_progress({"info_dict": {"vcodec": "none"}}).text

    def test_unknown_size(self) -> None:
        update = describe_progress({"downloaded_bytes": 2048})
        assert update.fraction is None
        assert "2.0 KiB downloaded" in update.text


class TestDescribePostprocessor:
    def test_known(self) -> None:
        assert describe_postprocessor("ExtractAudio") == "Extracting audio…"

    @pytest.mark.parametrize("name", [None, "", "FixupM3u8"])
    def test_unknown(self, name: str | None) -> None:
        assert describe_postprocessor(name) == "Processing…"


class TestClassifyError:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("ERROR: HTTP Error 429: Too Many Requests", "Rate limited"),
            ("Sign in to confirm you're not a bot", "not a bot"),
            ("ERROR: [youtube] x: Private video. Sign in", "private"),
            ("Sign in to confirm your age. This video may be inappropriate", "age-restricted"),
            ("Video unavailable: not available in your geographic region", "region"),
            ("The uploader has not made this video available in your country", "region"),
            ("Requested format is not available", "format"),
            ("ffprobe and ffmpeg not found", "FFmpeg"),
            ("[Errno 28] No space left on device", "disk space"),
            ("[Errno 13] Permission denied: 'x.part'", "Permission"),
            ("Unable to download webpage: <urlopen error getaddrinfo failed>", "Network"),
            ("ERROR: [youtube] abc: Video unavailable", "unavailable"),
            ("Join this channel to get access to members-only content", "members"),
        ],
    )
    def test_known_errors(self, raw: str, expected: str) -> None:
        assert expected.lower() in classify_error(raw).lower()

    def test_page_is_not_mistaken_for_age(self) -> None:
        """Regression: a bare 'age' substring matched 'page', 'message', 'storage'..."""
        msg = classify_error("Failed to parse page message from storage")
        assert "age-restricted" not in msg
        assert msg.startswith("Download error:")

    def test_strips_prefix_and_ansi(self) -> None:
        assert classify_error("\x1b[0;31mERROR:\x1b[0m something odd") == (
            "Download error: something odd"
        )

    def test_long_messages_truncated(self) -> None:
        assert len(classify_error("x" * 1000)) < 350


class TestYtDlpLogger:
    def test_collects_errors(self) -> None:
        log = _YtDlpLogger()
        log.debug("[youtube] Extracting URL")
        log.info("info")
        log.warning("careful")
        log.error("\x1b[0;31mERROR:\x1b[0m bad")
        log.error("   ")
        assert log.errors == ["ERROR: bad"]


# ── build_options ──────────────────────────────────────────────────────────


class TestBuildOptions:
    def test_video_options(self, manager: DownloadManager) -> None:
        opts = manager.build_options(_request())
        assert opts["outtmpl"] == str(Path("/tmp") / "%(title)s [%(id)s].%(ext)s")
        assert opts["noplaylist"] is True
        assert opts["retries"] == 5
        assert opts["ffmpeg_location"] == "/ffmpeg"
        assert opts["merge_output_format"] == "mp4/mkv"
        assert opts["postprocessors"][0]["key"] == "FFmpegVideoConvertor"
        assert "[height<=1080]" in opts["format"]
        assert isinstance(opts["logger"], _YtDlpLogger)
        assert "ignoreerrors" not in opts

    def test_audio_options(self, manager: DownloadManager) -> None:
        opts = manager.build_options(_request(audio_format="mp3"))
        assert opts["format"] == "bestaudio/best"
        extractor = opts["postprocessors"][0]
        assert extractor["key"] == "FFmpegExtractAudio"
        assert extractor["preferredcodec"] == "mp3"
        assert "merge_output_format" not in opts

    def test_ssl_bypass(self, manager: DownloadManager) -> None:
        assert manager.build_options(_request(ssl_bypass=True))["nocheckcertificate"] is True

    def test_ssl_on_by_default(self, manager: DownloadManager) -> None:
        assert "nocheckcertificate" not in manager.build_options(_request())

    def test_playlist_mode(self, manager: DownloadManager) -> None:
        opts = manager.build_options(_request(playlist=True))
        assert opts["noplaylist"] is False
        assert opts["ignoreerrors"] is True
        assert "%(playlist_title|Playlist)s" in opts["outtmpl"]

    def test_without_ffmpeg(self, manager: DownloadManager) -> None:
        manager.ffmpeg_dir = None
        opts = manager.build_options(_request())
        assert "ffmpeg_location" not in opts
        assert "postprocessors" not in opts
        assert "merge_output_format" not in opts
        assert "+" not in opts["format"]

    def test_percent_in_folder_is_escaped(self, manager: DownloadManager) -> None:
        opts = manager.build_options(_request(folder="/music/100% hits"))
        assert "100%% hits" in opts["outtmpl"]

    def test_best_resolution(self, manager: DownloadManager) -> None:
        assert "height" not in manager.build_options(_request(resolution="Best"))["format"]

    @pytest.mark.parametrize(
        "overrides",
        [{"resolution": "huge"}, {"video_format": "exe"}, {"audio_format": "midi"}],
    )
    def test_invalid_choices_rejected(self, manager: DownloadManager, overrides: Any) -> None:
        with pytest.raises(ValidationError):
            manager.build_options(_request(**overrides))


class TestDownloadRequest:
    def test_audio_only_flag(self) -> None:
        assert _request(audio_format="mp3").audio_only
        assert not _request(audio_format=AUDIO_NONE).audio_only
        assert not _request(audio_format="").audio_only


# ── hooks & cancellation ───────────────────────────────────────────────────


class TestHooks:
    def test_progress_forwarded_to_listeners(self, manager: DownloadManager) -> None:
        received: list[dict[str, Any]] = []
        manager.on_progress(received.append)
        manager._progress_hook({"status": "downloading"})
        assert received == [{"status": "downloading"}]

    def test_broken_listener_does_not_abort(self, manager: DownloadManager) -> None:
        received: list[dict[str, Any]] = []
        manager.on_progress(MagicMock(side_effect=RuntimeError("bad listener")))
        manager.on_progress(received.append)
        manager._progress_hook({"status": "downloading"})
        assert len(received) == 1

    def test_progress_hook_raises_when_cancelled(self, manager: DownloadManager) -> None:
        manager.cancel()
        with pytest.raises(DownloadCancelledError):
            manager._progress_hook({"status": "downloading"})

    def test_finished_not_interrupted_by_cancel(self, manager: DownloadManager) -> None:
        manager.cancel()
        manager._progress_hook({"status": "finished"})

    def test_postprocessor_start_respects_cancel(self, manager: DownloadManager) -> None:
        manager.cancel()
        with pytest.raises(DownloadCancelledError):
            manager._postprocessor_hook({"status": "started", "postprocessor": "Merger"})

    def test_postprocessor_start_notifies(self, manager: DownloadManager) -> None:
        received: list[dict[str, Any]] = []
        manager.on_progress(received.append)
        manager._postprocessor_hook({"status": "started", "postprocessor": "Merger"})
        assert received == [{"status": "processing", "postprocessor": "Merger"}]

    def test_postprocessor_finished_records_filepath(self, manager: DownloadManager) -> None:
        manager._postprocessor_hook({"status": "finished", "info_dict": {"filepath": "/a/b.mp4"}})
        assert manager._last_filepath == "/a/b.mp4"

    def test_cancelled_error_is_ytdlp_download_cancelled(self) -> None:
        """yt-dlp only re-raises DownloadCancelled subclasses when ignoreerrors is on."""
        assert issubclass(DownloadCancelledError, yt_dlp.utils.DownloadCancelled)

    def test_cancel_and_reset(self, manager: DownloadManager) -> None:
        manager.cancel()
        assert manager.cancel_event.is_set()
        manager.reset()
        assert not manager.cancel_event.is_set()


# ── download ───────────────────────────────────────────────────────────────


@patch("yt_dlp_script.downloader.yt_dlp.YoutubeDL")
class TestDownload:
    def test_success(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        ydl = _mock_ydl(mock_cls, return_value=0)
        result = manager.download(_request())
        assert result.success is True
        assert result.message == "Download complete!"
        ydl.download.assert_called_once_with([URL])
        assert not manager.is_downloading

    def test_success_reports_final_file(
        self, mock_cls: MagicMock, manager: DownloadManager
    ) -> None:
        def fake_download(_urls: list[str]) -> int:
            manager._postprocessor_hook({"status": "finished", "info_dict": {"filepath": "/o.mp4"}})
            return 0

        _mock_ydl(mock_cls, side_effect=fake_download)
        assert manager.download(_request()).filepath == "/o.mp4"

    def test_cancelled(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        _mock_ydl(mock_cls, side_effect=DownloadCancelledError("cancelled"))
        result = manager.download(_request())
        assert result.success is False
        assert result.cancelled is True
        assert "cancelled" in result.message

    def test_ytdlp_error_is_classified(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        _mock_ydl(mock_cls, side_effect=yt_dlp.utils.DownloadError("ERROR: HTTP Error 429"))
        result = manager.download(_request())
        assert result.success is False
        assert "Rate limited" in result.message

    def test_partial_playlist_failure(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        def fake_download(_urls: list[str]) -> int:
            mock_cls.call_args[0][0]["logger"].error("ERROR: [youtube] x: Private video")
            return 1

        _mock_ydl(mock_cls, side_effect=fake_download)
        result = manager.download(_request(playlist=True))
        assert result.success is False
        assert "1 item failed" in result.message
        assert "private" in result.message.lower()

    def test_nonzero_retcode_without_errors(
        self, mock_cls: MagicMock, manager: DownloadManager
    ) -> None:
        _mock_ydl(mock_cls, return_value=1)
        assert "some items failed" in manager.download(_request()).message

    def test_unexpected_error(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        mock_cls.side_effect = Exception("Network error")
        result = manager.download(_request())
        assert result.success is False
        assert "Network error" in result.message
        assert not manager.is_downloading

    def test_invalid_request(self, mock_cls: MagicMock, manager: DownloadManager) -> None:
        result = manager.download(_request(resolution="nope"))
        assert result.success is False
        mock_cls.assert_not_called()

    def test_concurrent_download_rejected(
        self, mock_cls: MagicMock, manager: DownloadManager
    ) -> None:
        started, release = threading.Event(), threading.Event()

        def slow_download(_urls: list[str]) -> int:
            started.set()
            release.wait(timeout=5)
            return 0

        _mock_ydl(mock_cls, side_effect=slow_download)
        worker = threading.Thread(target=manager.download, args=(_request(),))
        worker.start()
        assert started.wait(timeout=5)
        assert manager.is_downloading
        second = manager.download(_request())
        release.set()
        worker.join(timeout=5)
        assert second.success is False
        assert "already in progress" in second.message
        assert not manager.is_downloading
