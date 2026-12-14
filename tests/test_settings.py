import json
from pathlib import Path
from unittest.mock import patch

import pytest

from yt_dlp_script.config import DEFAULT_RESOLUTION, MODE_AUDIO
from yt_dlp_script.settings import Settings, load_settings, save_settings


class TestLoadSettings:
    def test_missing_file_gives_defaults(self, tmp_path: Path) -> None:
        assert load_settings(tmp_path / "missing.json") == Settings()

    def test_round_trip(self, tmp_path: Path) -> None:
        path = tmp_path / "nested" / "settings.json"
        original = Settings(
            folder=str(tmp_path),
            mode=MODE_AUDIO,
            resolution="720p",
            video_format="mkv",
            audio_format="flac",
            playlist=True,
        )
        assert save_settings(original, path) is True
        assert load_settings(path) == original

    @pytest.mark.parametrize("content", ["{not json", "[1, 2, 3]", '"text"', ""])
    def test_corrupt_file_gives_defaults(self, tmp_path: Path, content: str) -> None:
        path = tmp_path / "settings.json"
        path.write_text(content, encoding="utf-8")
        assert load_settings(path) == Settings()

    def test_invalid_values_fall_back_individually(self, tmp_path: Path) -> None:
        path = tmp_path / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "folder": 42,
                    "mode": "Hologram",
                    "resolution": "720p",
                    "video_format": "exe",
                    "audio_format": "opus",
                    "playlist": "yes",
                    "unknown_key": True,
                }
            ),
            encoding="utf-8",
        )
        loaded = load_settings(path)
        assert loaded.resolution == "720p"
        assert loaded.audio_format == "opus"
        defaults = Settings()
        assert loaded.folder == defaults.folder
        assert loaded.mode == defaults.mode
        assert loaded.video_format == defaults.video_format
        assert loaded.playlist is defaults.playlist

    def test_unreadable_file_gives_defaults(self, tmp_path: Path) -> None:
        with patch("yt_dlp_script.settings.Path.read_text", side_effect=PermissionError("no")):
            assert load_settings(tmp_path / "settings.json").resolution == DEFAULT_RESOLUTION


class TestSaveSettings:
    def test_failure_returns_false(self, tmp_path: Path) -> None:
        with patch("yt_dlp_script.settings.tempfile.mkstemp", side_effect=OSError("disk full")):
            assert save_settings(Settings(), tmp_path / "settings.json") is False

    def test_failed_write_leaves_no_temp_files(self, tmp_path: Path) -> None:
        with patch("yt_dlp_script.settings.os.replace", side_effect=OSError("locked")):
            assert save_settings(Settings(), tmp_path / "settings.json") is False
        assert list(tmp_path.iterdir()) == []

    def test_ssl_bypass_never_persisted(self, tmp_path: Path) -> None:
        path = tmp_path / "settings.json"
        save_settings(Settings(), path)
        assert "ssl" not in path.read_text(encoding="utf-8")
