import http.client
import importlib.metadata
import logging
import subprocess
import urllib.error
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from yt_dlp_script.exceptions import (
    FolderNotFoundError,
    FolderNotWritableError,
    ValidationError,
)
from yt_dlp_script.utils import (
    URL_PATTERN,
    configure_logging,
    detect_ffmpeg,
    fetch_latest_version,
    format_bytes,
    format_duration,
    format_eta,
    format_speed,
    get_current_version,
    is_newer_version,
    is_playlist_url,
    normalize_url,
    open_folder,
    resolve_folder,
    strip_ansi,
    update_yt_dlp,
    validate_folder,
    validate_url,
)


class TestValidateURL:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://youtu.be/dQw4w9WgXcQ",
            "https://www.youtube.com/shorts/abc123",
            "https://www.youtube.com/embed/dQw4w9WgXcQ",
            "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
            "https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "https://youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
            "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
            "https://www.youtube.com/live/dQw4w9WgXcQ",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf&index=1",
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ&feature=shared",
            "https://youtu.be/dQw4w9WgXcQ?t=30",
            "www.youtube.com/watch?v=dQw4w9WgXcQ",
            "  https://youtu.be/dQw4w9WgXcQ  ",
            "HTTPS://WWW.YOUTUBE.COM/watch?v=dQw4w9WgXcQ",
        ],
    )
    def test_valid(self, url: str) -> None:
        validate_url(url)

    @pytest.mark.parametrize("url", ["", "   "])
    def test_empty_raises(self, url: str) -> None:
        with pytest.raises(ValidationError, match="Please enter a URL"):
            validate_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            "https://example.com",
            "not a url at all",
            "https://vimeo.com/12345",
            "https://youtu.be/abc def",
            "https://youtube.com.evil.com/watch?v=x",
            "https://www.youtube.com/watch?",
        ],
    )
    def test_invalid_raises(self, url: str) -> None:
        with pytest.raises(ValidationError, match="YouTube link"):
            validate_url(url)

    def test_pattern_matches_youtube(self) -> None:
        assert URL_PATTERN.match("https://www.youtube.com/watch?v=abc123")


class TestNormalizeUrl:
    def test_adds_scheme(self) -> None:
        assert normalize_url("youtu.be/x") == "https://youtu.be/x"

    def test_keeps_scheme(self) -> None:
        assert normalize_url(" http://youtu.be/x ") == "http://youtu.be/x"


class TestIsPlaylistUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.youtube.com/playlist?list=PL1",
            "https://music.youtube.com/playlist?feature=x&list=PL1",
        ],
    )
    def test_playlist(self, url: str) -> None:
        assert is_playlist_url(url)

    @pytest.mark.parametrize(
        "url",
        ["https://www.youtube.com/watch?v=a&list=PL1", "https://youtu.be/a"],
    )
    def test_not_playlist(self, url: str) -> None:
        assert not is_playlist_url(url)


class TestValidateFolder:
    def test_writable_folder(self, tmp_path: Path) -> None:
        validate_folder(str(tmp_path))

    def test_not_writable(self, tmp_path: Path) -> None:
        with (
            patch("yt_dlp_script.utils.os.access", return_value=False),
            pytest.raises(FolderNotWritableError),
        ):
            validate_folder(str(tmp_path))

    def test_does_not_exist(self, tmp_path: Path) -> None:
        with pytest.raises(FolderNotFoundError):
            validate_folder(str(tmp_path / "nope"))

    def test_file_is_not_folder(self, tmp_path: Path) -> None:
        file_path = tmp_path / "f.txt"
        file_path.write_text("x")
        with pytest.raises(ValidationError, match="not a folder"):
            validate_folder(str(file_path))

    @pytest.mark.parametrize("folder", ["", "   "])
    def test_empty_raises(self, folder: str) -> None:
        with pytest.raises(ValidationError, match="Please choose a folder"):
            validate_folder(folder)

    def test_resolve_expands_home(self) -> None:
        assert resolve_folder("~") == Path.home()


class TestDetectFFmpeg:
    @patch("yt_dlp_script.utils.BUNDLED_FFMPEG_DIR")
    def test_bundled_ffmpeg_found(self, mock_bundled: MagicMock) -> None:
        mock_bundled.__truediv__.return_value.exists.return_value = True
        assert detect_ffmpeg() == str(mock_bundled)

    @patch("yt_dlp_script.utils.BUNDLED_FFMPEG_DIR")
    @patch("yt_dlp_script.utils.shutil.which", return_value="/usr/bin/ffmpeg")
    def test_system_ffmpeg_found(self, mock_which: MagicMock, mock_bundled: MagicMock) -> None:
        mock_bundled.__truediv__.return_value.exists.return_value = False
        result = detect_ffmpeg()
        assert result is not None
        assert "usr" in result

    @patch("yt_dlp_script.utils.BUNDLED_FFMPEG_DIR")
    @patch("yt_dlp_script.utils.shutil.which", return_value=None)
    def test_no_ffmpeg_found(self, mock_which: MagicMock, mock_bundled: MagicMock) -> None:
        mock_bundled.__truediv__.return_value.exists.return_value = False
        assert detect_ffmpeg() is None


class TestVersion:
    @patch("yt_dlp_script.utils.importlib.metadata.version", return_value="2024.1.0")
    def test_get_current_version(self, mock_version: MagicMock) -> None:
        assert get_current_version() == "2024.1.0"

    @patch(
        "yt_dlp_script.utils.importlib.metadata.version",
        side_effect=importlib.metadata.PackageNotFoundError,
    )
    def test_get_current_version_failure(self, mock_version: MagicMock) -> None:
        assert get_current_version() is None

    @staticmethod
    def _response(body: bytes) -> MagicMock:
        response = MagicMock()
        response.read.return_value = body
        response.__enter__.return_value = response
        return response

    @patch("yt_dlp_script.utils.urllib.request.urlopen")
    def test_fetch_latest_version(self, mock_urlopen: MagicMock) -> None:
        mock_urlopen.return_value = self._response(b'{"info": {"version": "2024.2.0"}}')
        assert fetch_latest_version() == "2024.2.0"

    @pytest.mark.parametrize(
        "error",
        [
            urllib.error.URLError("network error"),
            TimeoutError("read timed out"),
            ConnectionResetError("reset"),
            http.client.IncompleteRead(b""),
        ],
    )
    def test_fetch_network_failures(self, error: Exception) -> None:
        with patch("yt_dlp_script.utils.urllib.request.urlopen", side_effect=error):
            assert fetch_latest_version() is None

    @pytest.mark.parametrize(
        "body", [b"not json", b"{}", b'{"info": null}', b'{"info": {"version": 1}}']
    )
    def test_fetch_bad_payload(self, body: bytes) -> None:
        with patch("yt_dlp_script.utils.urllib.request.urlopen", return_value=self._response(body)):
            assert fetch_latest_version() is None


class TestIsNewerVersion:
    @pytest.mark.parametrize(
        ("latest", "current", "expected"),
        [
            ("2026.03.17", "2026.3.17", False),
            ("2026.04.01", "2026.03.17", True),
            ("2026.03.17", "2026.04.01", False),
            ("2026.10.1", "2026.9.30", True),
            (None, "2026.1.1", False),
            ("2026.1.1", None, False),
            ("beta", "alpha", True),
        ],
    )
    def test_compare(self, latest: str | None, current: str | None, expected: bool) -> None:
        assert is_newer_version(latest, current) is expected


class TestFormatting:
    @pytest.mark.parametrize(
        ("seconds", "expected"),
        [(0, "00:00"), (125, "02:05"), (125.7, "02:05"), (3725, "1:02:05"), (-5, "00:00")],
    )
    def test_format_duration(self, seconds: float, expected: str) -> None:
        assert format_duration(seconds) == expected

    def test_eta_from_seconds(self) -> None:
        assert format_eta({"eta": 125}) == "02:05"

    def test_eta_float_seconds(self) -> None:
        """Regression: float ETAs used to crash the ':02d' format spec."""
        assert format_eta({"eta": 61.9}) == "01:01"

    def test_eta_numeric_preferred_over_string(self) -> None:
        assert format_eta({"_eta_str": "01:30", "eta": 30}) == "00:30"

    def test_eta_from_str_strips_ansi(self) -> None:
        assert format_eta({"_eta_str": "\x1b[0;33m00:42\x1b[0m"}) == "00:42"

    @pytest.mark.parametrize("data", [{}, {"eta": None}, {"_eta_str": "Unknown"}, {"eta": -1}])
    def test_eta_unknown(self, data: dict[str, object]) -> None:
        assert format_eta(data) == "?"

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (None, "?"),
            (-1, "?"),
            (512, "512 B"),
            (1536, "1.5 KiB"),
            (5 * 1024**2, "5.0 MiB"),
            (3 * 1024**3, "3.0 GiB"),
            (2 * 1024**4, "2.0 TiB"),
        ],
    )
    def test_format_bytes(self, value: float | None, expected: str) -> None:
        assert format_bytes(value) == expected

    def test_format_speed(self) -> None:
        assert format_speed(1024 * 1024) == "1.0 MiB/s"
        assert format_speed(None) == ""
        assert format_speed(0) == ""

    def test_strip_ansi(self) -> None:
        assert strip_ansi("\x1b[0;94m 45.0%\x1b[0m") == " 45.0%"


class TestUpdate:
    @pytest.fixture
    def venv(self) -> Iterator[None]:
        with (
            patch("yt_dlp_script.utils.sys.prefix", "/venv"),
            patch("yt_dlp_script.utils.sys.base_prefix", "/system"),
        ):
            yield

    @pytest.mark.usefixtures("venv")
    def test_success(self) -> None:
        with patch("yt_dlp_script.utils.subprocess.run", return_value=MagicMock(returncode=0)):
            assert "successful" in update_yt_dlp().lower()

    @pytest.mark.usefixtures("venv")
    def test_failure_shows_last_stderr_line(self) -> None:
        completed = MagicMock(returncode=1, stderr="noise\nERROR: no matching distribution\n\n")
        with patch("yt_dlp_script.utils.subprocess.run", return_value=completed):
            assert update_yt_dlp() == "Update failed: ERROR: no matching distribution"

    @pytest.mark.usefixtures("venv")
    def test_failure_without_stderr(self) -> None:
        completed = MagicMock(returncode=2, stderr="")
        with patch("yt_dlp_script.utils.subprocess.run", return_value=completed):
            assert "code 2" in update_yt_dlp()

    def test_no_venv_returns_warning(self) -> None:
        with (
            patch("yt_dlp_script.utils.sys.prefix", "/system"),
            patch("yt_dlp_script.utils.sys.base_prefix", "/system"),
        ):
            assert "virtual environment" in update_yt_dlp().lower()

    def test_frozen_app_refuses(self) -> None:
        with patch("yt_dlp_script.utils.sys.frozen", True, create=True):
            assert "standalone" in update_yt_dlp()

    @pytest.mark.usefixtures("venv")
    def test_timeout(self) -> None:
        error = subprocess.TimeoutExpired(cmd=["pip"], timeout=30)
        with patch("yt_dlp_script.utils.subprocess.run", side_effect=error):
            assert "timed out" in update_yt_dlp().lower()

    @pytest.mark.usefixtures("venv")
    def test_os_error(self) -> None:
        with patch("yt_dlp_script.utils.subprocess.run", side_effect=OSError("permission denied")):
            assert "permission denied" in update_yt_dlp().lower()


class TestOpenFolder:
    def test_missing_folder_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            open_folder(tmp_path / "nope")

    def test_windows(self, tmp_path: Path) -> None:
        with (
            patch("yt_dlp_script.utils.sys.platform", "win32"),
            patch("yt_dlp_script.utils.os.startfile", create=True) as startfile,
        ):
            open_folder(tmp_path)
        startfile.assert_called_once_with(tmp_path)

    @pytest.mark.parametrize(("platform", "command"), [("darwin", "open"), ("linux", "xdg-open")])
    def test_posix(self, tmp_path: Path, platform: str, command: str) -> None:
        with (
            patch("yt_dlp_script.utils.sys.platform", platform),
            patch("yt_dlp_script.utils.subprocess.Popen") as popen,
        ):
            open_folder(tmp_path)
        popen.assert_called_once_with([command, str(tmp_path)])


class TestConfigureLogging:
    @pytest.fixture(autouse=True)
    def restore_root_logger(self) -> Iterator[None]:
        root = logging.getLogger()
        saved_handlers, saved_level = root.handlers[:], root.level
        yield
        for handler in root.handlers:
            if handler not in saved_handlers:
                handler.close()
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)

    def test_writes_to_log_file(self, tmp_path: Path) -> None:
        log_file = tmp_path / "logs" / "app.log"
        configure_logging(log_file)
        logging.getLogger("test").info("hello history")
        for handler in logging.getLogger().handlers:
            handler.flush()
        assert "hello history" in log_file.read_text(encoding="utf-8")

    def test_unwritable_log_dir_falls_back(self, tmp_path: Path) -> None:
        with patch("yt_dlp_script.utils.Path.mkdir", side_effect=OSError("read-only")):
            configure_logging(tmp_path / "x" / "app.log")
        assert logging.getLogger().handlers

    def test_no_console_uses_null_handler(self, tmp_path: Path) -> None:
        with (
            patch("yt_dlp_script.utils.sys.stderr", None),
            patch("yt_dlp_script.utils.Path.mkdir", side_effect=OSError("read-only")),
        ):
            configure_logging(tmp_path / "x" / "app.log")
        assert any(isinstance(h, logging.NullHandler) for h in logging.getLogger().handlers)
