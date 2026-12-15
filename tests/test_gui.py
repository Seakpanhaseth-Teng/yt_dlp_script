"""Tests for YTDLPDownloader GUI logic methods.

Every test constructs the object via the ``app`` fixture (see conftest.py)
which bypasses __init__ and provides mock widgets.  We call methods
directly and assert effects on the mocks.
"""

import json
import tkinter as tk
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from yt_dlp_script.config import (
    AUDIO_NONE,
    DANGER_COLOR,
    ERROR_COLOR,
    INPUT_BG,
    MODE_AUDIO,
    PRIMARY_COLOR,
    SECONDARY_BTN,
    SUCCESS_COLOR,
    WARNING_COLOR,
)
from yt_dlp_script.downloader import DownloadRequest, DownloadResult, ProgressUpdate
from yt_dlp_script.updater import UpdateOutcome

VALID_URL = "https://youtu.be/dQw4w9WgXcQ"


def _status_texts(app: Any) -> list[str]:
    return [
        c.kwargs["text"] for c in app.status_label.configure.call_args_list if "text" in c.kwargs
    ]


def _start(app: Any) -> MagicMock:
    """Run start_download with the worker thread patched out; return the Thread mock."""
    with patch("yt_dlp_script.gui.threading.Thread") as mock_thread:
        app.start_download()
    return mock_thread


# ── start_download: guards & validation ────────────────────────────────────


class TestStartDownloadGuards:
    def test_noop_when_busy(self, app: Any) -> None:
        app._busy = True
        app.url_var.get.return_value = VALID_URL
        assert not _start(app).called

    def test_noop_while_updating(self, app: Any) -> None:
        app._updating = True
        app.url_var.get.return_value = VALID_URL
        assert not _start(app).called

    def test_invalid_url_shows_inline_error(self, app: Any) -> None:
        app.url_var.get.return_value = "not-a-valid-url"
        thread = _start(app)
        assert not thread.called
        app.url_entry.configure.assert_any_call(border_color=ERROR_COLOR)
        app.url_entry.focus_set.assert_called_once()
        assert "YouTube link" in _status_texts(app)[-1]

    def test_empty_url_shows_inline_error(self, app: Any) -> None:
        app.url_var.get.return_value = "   "
        assert not _start(app).called
        assert "Please enter a URL" in _status_texts(app)[-1]

    def test_empty_folder_shows_inline_error(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = ""
        assert not _start(app).called
        app.folder_entry.configure.assert_any_call(border_color=ERROR_COLOR)


class TestStartDownloadFolder:
    def test_declining_folder_creation_aborts(self, app: Any, tmp_path: Path) -> None:
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = str(tmp_path / "missing")
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=False):
            thread = _start(app)
        assert not thread.called
        assert not (tmp_path / "missing").exists()

    def test_accepting_creates_folder_and_starts(self, app: Any, tmp_path: Path) -> None:
        new_folder = tmp_path / "a" / "b"
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = str(new_folder)
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=True):
            thread = _start(app)
        assert new_folder.is_dir()
        thread.assert_called_once()

    def test_created_but_not_writable(self, app: Any, tmp_path: Path) -> None:
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = str(tmp_path / "ro")
        with (
            patch("yt_dlp_script.gui.messagebox.askyesno", return_value=True),
            patch("yt_dlp_script.gui.os.access", return_value=False),
            patch("yt_dlp_script.gui.messagebox.showerror") as mock_error,
        ):
            thread = _start(app)
        assert not thread.called
        assert "not writable" in mock_error.call_args[0][1]

    def test_mkdir_failure_shows_error(self, app: Any, tmp_path: Path) -> None:
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = str(tmp_path / "x")
        with (
            patch("yt_dlp_script.gui.messagebox.askyesno", return_value=True),
            patch("yt_dlp_script.gui.Path.mkdir", side_effect=OSError("denied")),
            patch("yt_dlp_script.gui.messagebox.showerror") as mock_error,
        ):
            thread = _start(app)
        assert not thread.called
        assert "denied" in mock_error.call_args[0][1]

    def test_file_instead_of_folder_rejected(self, app: Any, tmp_path: Path) -> None:
        a_file = tmp_path / "file.txt"
        a_file.write_text("x")
        app.url_var.get.return_value = VALID_URL
        app.folder_var.get.return_value = str(a_file)
        assert not _start(app).called
        assert "not a folder" in _status_texts(app)[-1]


class TestStartDownloadFFmpeg:
    def test_warns_once_when_missing_in_video_mode(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.manager.ffmpeg_dir = None
        with patch("yt_dlp_script.gui.messagebox.showwarning") as mock_warn:
            _start(app)
            app._busy = False  # simulate the first download finishing
            _start(app)
        mock_warn.assert_called_once()

    def test_audio_mode_without_ffmpeg_is_blocked(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.mode_var.get.return_value = MODE_AUDIO
        app.manager.ffmpeg_dir = None
        with patch("yt_dlp_script.gui.messagebox.showerror") as mock_error:
            thread = _start(app)
        assert not thread.called
        mock_error.assert_called_once()

    def test_no_warning_when_present(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        with patch("yt_dlp_script.gui.messagebox.showwarning") as mock_warn:
            _start(app)
        mock_warn.assert_not_called()


class TestStartDownloadPlaylist:
    PLAYLIST_URL = "https://www.youtube.com/playlist?list=PL123"

    def test_playlist_link_prompts_and_aborts_on_no(self, app: Any) -> None:
        app.url_var.get.return_value = self.PLAYLIST_URL
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=False) as ask:
            thread = _start(app)
        ask.assert_called_once()
        assert not thread.called

    def test_playlist_link_yes_enables_playlist(self, app: Any) -> None:
        app.url_var.get.return_value = self.PLAYLIST_URL
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=True):
            thread = _start(app)
        request: DownloadRequest = thread.call_args.kwargs["args"][0]
        assert request.playlist is True
        app.playlist_var.set.assert_called_once_with(True)

    def test_no_prompt_when_playlist_already_checked(self, app: Any) -> None:
        app.url_var.get.return_value = self.PLAYLIST_URL
        app.playlist_var.get.return_value = True
        with patch("yt_dlp_script.gui.messagebox.askyesno") as ask:
            _start(app)
        ask.assert_not_called()


class TestStartDownloadLaunch:
    def test_ui_locked_while_downloading(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        _start(app)
        assert app._busy is True
        app.download_btn.configure.assert_any_call(state="disabled", text="Downloading…")
        app.cancel_btn.configure.assert_any_call(state="normal", fg_color=DANGER_COLOR)
        app.url_entry.configure.assert_any_call(state="disabled")
        app.update_btn.configure.assert_any_call(state="disabled")
        app.progress_bar.set.assert_any_call(0)

    def test_builds_video_request(self, app: Any, tmp_path: Path) -> None:
        app.url_var.get.return_value = "www.youtube.com/watch?v=abc"
        app.resolution_var.get.return_value = "720p"
        app.video_format_var.get.return_value = "mkv"
        app.ssl_bypass_var.get.return_value = True
        thread = _start(app)

        thread.assert_called_once()
        kwargs = thread.call_args.kwargs
        assert kwargs["target"] == app._run_download
        assert kwargs["daemon"] is True
        request: DownloadRequest = kwargs["args"][0]
        assert request == DownloadRequest(
            url="https://www.youtube.com/watch?v=abc",
            folder=str(tmp_path),
            resolution="720p",
            audio_format=AUDIO_NONE,
            video_format="mkv",
            ssl_bypass=True,
            playlist=False,
        )
        thread.return_value.start.assert_called_once()

    def test_builds_audio_request(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.mode_var.get.return_value = MODE_AUDIO
        app.audio_var.get.return_value = "flac"
        request: DownloadRequest = _start(app).call_args.kwargs["args"][0]
        assert request.audio_only
        assert request.audio_format == "flac"

    def test_resets_previous_cancel(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.manager.cancel_event.set()
        _start(app)
        assert not app.manager.cancel_event.is_set()

    def test_saves_settings(self, app: Any) -> None:
        app.url_var.get.return_value = VALID_URL
        app.resolution_var.get.return_value = "480p"
        _start(app)
        saved = json.loads(app._settings_path.read_text(encoding="utf-8"))
        assert saved["resolution"] == "480p"
        assert "ssl_bypass" not in saved


# ── cancel_download ────────────────────────────────────────────────────────


class TestCancelDownload:
    def test_sets_cancel_event_when_busy(self, app: Any) -> None:
        app._busy = True
        app.cancel_download()
        assert app.manager.cancel_event.is_set()
        app.cancel_btn.configure.assert_called_with(state="disabled", fg_color=SECONDARY_BTN)
        assert _status_texts(app)[-1] == "Cancelling…"

    def test_noop_when_idle(self, app: Any) -> None:
        app.cancel_download()
        assert not app.manager.cancel_event.is_set()


# ── mode switching ─────────────────────────────────────────────────────────


class TestApplyMode:
    def test_video_mode(self, app: Any) -> None:
        app._apply_mode()
        app.res_dropdown.configure.assert_called_with(state="normal")
        app.video_format_dropdown.configure.assert_called_with(state="normal")
        app.audio_dropdown.configure.assert_called_with(state="disabled")

    def test_audio_mode(self, app: Any) -> None:
        app.mode_var.get.return_value = MODE_AUDIO
        app._apply_mode()
        app.res_dropdown.configure.assert_called_with(state="disabled")
        app.video_format_dropdown.configure.assert_called_with(state="disabled")
        app.audio_dropdown.configure.assert_called_with(state="normal")


# ── version check / update ─────────────────────────────────────────────────


class TestOnVersionCheck:
    def test_not_detected(self, app: Any) -> None:
        app._on_version_check(None, None)
        assert "not detected" in app.version_label.configure.call_args.kwargs["text"]

    def test_update_available_highlights_button(self, app: Any) -> None:
        app._on_version_check("2024.1.1", "2024.2.1")
        assert "update available" in app.version_label.configure.call_args.kwargs["text"]
        assert app.update_btn.configure.call_args.kwargs["text"] == "Update now"

    def test_up_to_date(self, app: Any) -> None:
        app._on_version_check("2024.01.01", "2024.1.1")
        assert "up to date" in app.version_label.configure.call_args.kwargs["text"]
        app.update_btn.configure.assert_not_called()

    def test_offline_makes_no_up_to_date_claim(self, app: Any) -> None:
        app._on_version_check("2024.1.1", None)
        assert app.version_label.configure.call_args.kwargs["text"] == "yt-dlp 2024.1.1"

    def test_never_touches_download_status(self, app: Any) -> None:
        app._on_version_check("2024.1.1", "2024.2.1")
        app.status_label.configure.assert_not_called()

    def test_worker_posts_result(self, app: Any) -> None:
        with (
            patch("yt_dlp_script.gui.get_current_version", return_value="1"),
            patch("yt_dlp_script.gui.fetch_latest_version", return_value="2"),
        ):
            app._check_version_worker()
        app._drain_ui_queue()
        assert "update available" in app.version_label.configure.call_args.kwargs["text"]


class TestShowStartupUpdate:
    def test_successful_update(self, app: Any) -> None:
        outcome = UpdateOutcome(
            "2026.12.12", "2026.12.12", updated=True, message="yt-dlp updated: a → b."
        )
        app._show_startup_update(outcome)
        assert "up to date" in app.version_label.configure.call_args.kwargs["text"]
        app.status_label.configure.assert_called_once_with(
            text="yt-dlp updated: a → b.", text_color=SUCCESS_COLOR
        )

    def test_failed_update_offers_manual_retry(self, app: Any) -> None:
        outcome = UpdateOutcome("2026.3.17", "2026.12.12", message="Update failed: x", error=True)
        app._show_startup_update(outcome)
        assert app.update_btn.configure.call_args.kwargs["text"] == "Update now"
        app.status_label.configure.assert_called_once_with(
            text="Update failed: x", text_color=WARNING_COLOR
        )

    def test_already_current_leaves_status_alone(self, app: Any) -> None:
        app._show_startup_update(UpdateOutcome("2026.12.12", "2026.12.12", message="ok"))
        app.status_label.configure.assert_not_called()


class TestDoUpdate:
    def test_starts_thread_and_locks_buttons(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.threading.Thread") as mock_thread:
            app.do_update()
        assert app._updating is True
        app.update_btn.configure.assert_any_call(state="disabled")
        app.download_btn.configure.assert_any_call(state="disabled")
        mock_thread.return_value.start.assert_called_once()

    def test_refused_while_downloading(self, app: Any) -> None:
        app._busy = True
        with patch("yt_dlp_script.gui.threading.Thread") as mock_thread:
            app.do_update()
        mock_thread.assert_not_called()

    def test_result_re_enables_buttons(self, app: Any) -> None:
        app._updating = True
        app._on_update_result("Update successful! Please restart the application.")
        assert app._updating is False
        app.update_btn.configure.assert_called_with(state="normal")
        app.download_btn.configure.assert_called_with(state="normal")

    def test_update_thread_posts_result(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.update_yt_dlp", return_value="Update failed: x"):
            app._update_thread()
        app._drain_ui_queue()
        assert _status_texts(app)[-1] == "Update failed: x"


# ── small actions ──────────────────────────────────────────────────────────


class TestSmallActions:
    def test_browse_sets_folder(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.filedialog.askdirectory", return_value="/some/folder"):
            app.browse_folder()
        app.folder_var.set.assert_called_with("/some/folder")

    def test_browse_cancelled_keeps_folder(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.filedialog.askdirectory", return_value=""):
            app.browse_folder()
        app.folder_var.set.assert_not_called()

    def test_open_folder_success(self, app: Any, tmp_path: Path) -> None:
        with patch("yt_dlp_script.gui.open_folder") as mock_open:
            app.open_download_folder()
        mock_open.assert_called_once_with(tmp_path)

    def test_open_folder_failure_shows_status(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.open_folder", side_effect=OSError("nope")):
            app.open_download_folder()
        assert "nope" in _status_texts(app)[-1]

    def test_paste_url(self, app: Any) -> None:
        app.clipboard_get.return_value = "  https://youtu.be/abc  \n"
        app.paste_url()
        app.url_var.set.assert_called_once_with("https://youtu.be/abc")

    def test_paste_empty_clipboard(self, app: Any) -> None:
        app.clipboard_get.side_effect = tk.TclError("empty")
        app.paste_url()
        app.url_var.set.assert_not_called()
        assert _status_texts(app)[-1] == "Clipboard is empty."

    def test_clear_url(self, app: Any) -> None:
        app.clear_url()
        app.url_var.set.assert_called_once_with("")


# ── worker thread / progress ───────────────────────────────────────────────


class TestRunDownload:
    def test_posts_completion(self, app: Any) -> None:
        request = DownloadRequest(url=VALID_URL, folder="/tmp")
        result = DownloadResult(True, "Download complete!")
        app._busy = True
        with patch.object(app.manager, "download", return_value=result) as mock_dl:
            app._run_download(request)
        mock_dl.assert_called_once_with(request)
        app._drain_ui_queue()
        assert app._busy is False

    def test_unexpected_exception_still_restores_ui(self, app: Any) -> None:
        app._busy = True
        with (
            patch.object(app.manager, "download", side_effect=RuntimeError("boom")),
            patch("yt_dlp_script.gui.messagebox.showerror") as mock_error,
        ):
            app._run_download(DownloadRequest(url=VALID_URL, folder="/tmp"))
            app._drain_ui_queue()
        assert app._busy is False
        assert "boom" in mock_error.call_args[0][1]


class TestOnProgressHook:
    def test_downloading_renders_progress(self, app: Any) -> None:
        app._busy = True
        app._on_progress_hook(
            {"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "eta": 30}
        )
        app._drain_ui_queue()
        app.progress_bar.set.assert_called_with(0.5)
        app.percent_label.configure.assert_called_with(text="50%")
        assert "ETA 00:30" in _status_texts(app)[-1]

    def test_downloading_is_throttled(self, app: Any) -> None:
        app._busy = True
        data = {"status": "downloading", "downloaded_bytes": 1, "total_bytes": 10}
        app._on_progress_hook(data)
        app._on_progress_hook(data)
        app._drain_ui_queue()
        assert app.progress_bar.set.call_count == 1

    def test_finished_sets_full_bar(self, app: Any) -> None:
        app._busy = True
        app._on_progress_hook({"status": "finished"})
        app._drain_ui_queue()
        app.progress_bar.set.assert_called_with(1.0)

    def test_processing_shows_postprocessor(self, app: Any) -> None:
        app._busy = True
        app._on_progress_hook({"status": "processing", "postprocessor": "Merger"})
        app._drain_ui_queue()
        assert "Merging" in _status_texts(app)[-1]

    def test_error_status(self, app: Any) -> None:
        app._on_progress_hook({"status": "error"})
        app._drain_ui_queue()
        assert _status_texts(app)[-1] == "Error during download"

    def test_empty_bar_hides_fill_colour(self, app: Any) -> None:
        app._busy = True
        app._render_progress(ProgressUpdate(0.0, "starting"))
        app.progress_bar.configure.assert_called_with(progress_color=INPUT_BG)
        app._render_progress(ProgressUpdate(0.1, "going"))
        app.progress_bar.configure.assert_called_with(progress_color=PRIMARY_COLOR)

    def test_stale_progress_ignored_when_idle(self, app: Any) -> None:
        app._render_progress(ProgressUpdate(0.3, "late"))
        app.progress_bar.set.assert_not_called()

    def test_progress_ignored_after_cancel(self, app: Any) -> None:
        app._busy = True
        app.manager.cancel()
        app._render_progress(ProgressUpdate(0.3, "late"))
        app.progress_bar.set.assert_not_called()


# ── completion ─────────────────────────────────────────────────────────────


class TestOnDownloadComplete:
    def test_success_with_filepath(self, app: Any) -> None:
        app._busy = True
        result = DownloadResult(True, "Download complete!", filepath="/x/My Video [id].mp4")
        with patch("yt_dlp_script.gui.messagebox.showerror") as mock_err:
            app._on_download_complete(result)
        mock_err.assert_not_called()
        app.progress_bar.set.assert_called_with(1.0)
        assert _status_texts(app)[-1] == "Saved: My Video [id].mp4"

    def test_success_without_filepath(self, app: Any) -> None:
        app._on_download_complete(DownloadResult(True, "Download complete!"))
        assert _status_texts(app)[-1] == "Download complete!"

    def test_cancel_shows_no_error_dialog(self, app: Any) -> None:
        result = DownloadResult(False, "Download cancelled.", cancelled=True)
        with patch("yt_dlp_script.gui.messagebox.showerror") as mock_err:
            app._on_download_complete(result)
        mock_err.assert_not_called()
        assert _status_texts(app)[-1] == "Download cancelled."

    def test_failure_shows_error(self, app: Any) -> None:
        with patch("yt_dlp_script.gui.messagebox.showerror") as mock_err:
            app._on_download_complete(DownloadResult(False, "Something went wrong"))
        app.progress_bar.set.assert_called_with(0)
        mock_err.assert_called_once_with("Download Failed", "Something went wrong")

    def test_restores_controls(self, app: Any) -> None:
        app._busy = True
        app._on_download_complete(DownloadResult(True, "done"))
        assert app._busy is False
        app.download_btn.configure.assert_any_call(state="normal", text="Download")
        app.cancel_btn.configure.assert_any_call(state="disabled", fg_color=SECONDARY_BTN)
        app.url_entry.configure.assert_any_call(state="normal")
        # mode is re-applied after unlocking, so the audio menu stays disabled in video mode
        app.audio_dropdown.configure.assert_called_with(state="disabled")


# ── UI queue & window lifecycle ────────────────────────────────────────────


class TestUiQueue:
    def test_post_and_drain_runs_in_order(self, app: Any) -> None:
        calls: list[int] = []
        app._post(lambda: calls.append(1))
        app._post(lambda: calls.append(2))
        app._drain_ui_queue()
        assert calls == [1, 2]

    def test_tcl_errors_are_swallowed(self, app: Any) -> None:
        def broken() -> None:
            raise tk.TclError("invalid command name")

        calls: list[int] = []
        app._post(broken)
        app._post(lambda: calls.append(1))
        app._drain_ui_queue()
        assert calls == [1]

    def test_post_ignored_when_closing(self, app: Any) -> None:
        app._closing = True
        app._post(lambda: pytest.fail("should not run"))
        app._drain_ui_queue()

    def test_poll_reschedules(self, app: Any) -> None:
        app._poll_ui_queue()
        app.after.assert_called_once()

    def test_poll_stops_when_closing(self, app: Any) -> None:
        app._closing = True
        app._poll_ui_queue()
        app.after.assert_not_called()


class TestOnClose:
    def test_idle_close_saves_and_destroys(self, app: Any) -> None:
        app._on_close()
        assert app._closing is True
        app.destroy.assert_called_once()
        assert app._settings_path.exists()

    def test_busy_close_declined_keeps_running(self, app: Any) -> None:
        app._busy = True
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=False):
            app._on_close()
        app.destroy.assert_not_called()
        assert not app.manager.cancel_event.is_set()

    def test_busy_close_confirmed_cancels(self, app: Any) -> None:
        app._busy = True
        with patch("yt_dlp_script.gui.messagebox.askyesno", return_value=True):
            app._on_close()
        assert app.manager.cancel_event.is_set()
        app.destroy.assert_called_once()
