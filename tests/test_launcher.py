"""Tests for the startup splash and entry point (no display required)."""

import queue
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import customtkinter as ctk
import pytest

from yt_dlp_script.launcher import UpdateSplash, main
from yt_dlp_script.updater import StatusCallback, UpdateOutcome

OUTCOME = UpdateOutcome("2026.12.12", "2026.12.12", message="yt-dlp 2026.12.12 is up to date.")


@pytest.fixture
def splash() -> Iterator[UpdateSplash]:
    """UpdateSplash with __init__ bypassed and widgets mocked (see conftest.py)."""
    with patch.object(UpdateSplash, "__init__", return_value=None):
        obj = UpdateSplash.__new__(UpdateSplash)
    obj.outcome = None
    obj._messages = queue.SimpleQueue()
    obj.status_label = MagicMock(name="status_label")
    obj.progress_bar = MagicMock(name="progress_bar")
    obj.after = MagicMock(name="after")
    obj.destroy = MagicMock(name="destroy")
    obj.after_cancel = MagicMock(name="after_cancel")
    obj.tk = MagicMock(name="tk")
    obj.tk.splitlist.return_value = ("after#1", "after#2")
    with patch.object(ctk.ScalingTracker, "update_loop_running", True):
        yield obj


class TestUpdateSplash:
    def test_task_receives_status_callback_and_delivers_outcome(self, splash: UpdateSplash) -> None:
        def task(on_status: StatusCallback) -> UpdateOutcome:
            on_status("Checking…")
            return OUTCOME

        splash._task = task
        splash._run_task()
        assert splash._messages.get_nowait() == "Checking…"
        assert splash._messages.get_nowait() == OUTCOME

    def test_crashing_task_still_delivers_outcome(self, splash: UpdateSplash) -> None:
        splash._task = MagicMock(side_effect=RuntimeError("boom"))
        with patch("yt_dlp_script.launcher.get_current_version", return_value="1.0"):
            splash._run_task()
        outcome = splash._messages.get_nowait()
        assert isinstance(outcome, UpdateOutcome)
        assert outcome.error is True
        assert outcome.current == "1.0"

    def test_poll_shows_status_and_keeps_polling(self, splash: UpdateSplash) -> None:
        splash._messages.put("Updating yt-dlp…")
        splash._poll()
        splash.status_label.configure.assert_called_once_with(text="Updating yt-dlp…")
        splash.after.assert_called_once()
        splash.destroy.assert_not_called()

    def test_poll_closes_on_outcome(self, splash: UpdateSplash) -> None:
        splash._messages.put("Checking…")
        splash._messages.put(OUTCOME)
        splash._poll()
        assert splash.outcome == OUTCOME
        splash.progress_bar.stop.assert_called_once()
        splash.destroy.assert_called_once()
        splash.after.assert_not_called()

    def test_close_cancels_leftover_timers(self, splash: UpdateSplash) -> None:
        """Regression: orphaned customtkinter timers printed Tcl errors after destroy."""
        splash._close()
        splash.tk.call.assert_called_once_with("after", "info")
        assert [c.args[0] for c in splash.after_cancel.call_args_list] == ["after#1", "after#2"]
        assert ctk.ScalingTracker.update_loop_running is False
        splash.destroy.assert_called_once()


class TestMain:
    @pytest.fixture(autouse=True)
    def quiet_setup(self) -> Iterator[None]:
        with (
            patch("yt_dlp_script.launcher.configure_logging"),
            patch("yt_dlp_script.launcher.ctk.set_appearance_mode"),
            patch("yt_dlp_script.launcher.ctk.set_default_color_theme"),
        ):
            yield

    def test_opens_app_with_update_outcome(self) -> None:
        with (
            patch("yt_dlp_script.launcher.run_startup_update", return_value=OUTCOME),
            patch("yt_dlp_script.gui.YTDLPDownloader") as app_cls,
        ):
            main()
        app_cls.assert_called_once_with(startup_update=OUTCOME)
        app_cls.return_value.mainloop.assert_called_once()

    def test_closing_splash_quits_without_opening_app(self) -> None:
        with (
            patch("yt_dlp_script.launcher.run_startup_update", return_value=None),
            patch("yt_dlp_script.gui.YTDLPDownloader") as app_cls,
        ):
            main()
        app_cls.assert_not_called()
