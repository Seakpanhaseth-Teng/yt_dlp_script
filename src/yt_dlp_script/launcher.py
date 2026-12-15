"""Application entry point: update yt-dlp behind a splash screen, then open the app.

Import order matters. Nothing imported at module level here may import yt_dlp;
the GUI (which does) is imported only after :func:`auto_update` has finished,
so a freshly installed yt-dlp is the version that gets loaded.
"""

import logging
import queue
import threading
from collections.abc import Callable

import customtkinter as ctk

from yt_dlp_script.config import (
    APP_NAME,
    FONT,
    FONT_TITLE,
    INPUT_BG,
    LOG_FILE,
    PRIMARY_COLOR,
    STARTUP_PIP_TIMEOUT,
    TEXT_COLOR,
    TEXT_MUTED,
    UI_POLL_MS,
    WINDOW_BG,
)
from yt_dlp_script.updater import StatusCallback, UpdateOutcome, auto_update, get_current_version
from yt_dlp_script.utils import configure_logging

logger = logging.getLogger(__name__)

UpdateTask = Callable[[StatusCallback], UpdateOutcome]


def _default_task(on_status: StatusCallback) -> UpdateOutcome:
    return auto_update(on_status=on_status, timeout=STARTUP_PIP_TIMEOUT)


class UpdateSplash(ctk.CTk):  # type: ignore[misc]  # customtkinter ships no type stubs
    """Small window shown while yt-dlp is checked and updated.

    After ``mainloop()`` returns, :attr:`outcome` holds the result, or None if
    the user closed the window (meaning: quit without opening the app).
    """

    def __init__(self, task: UpdateTask = _default_task) -> None:
        """Build the splash and start *task* on a worker thread."""
        super().__init__(fg_color=WINDOW_BG)
        self.title(APP_NAME)
        self.resizable(False, False)
        self._center(420, 150)

        self.outcome: UpdateOutcome | None = None
        self._messages: queue.SimpleQueue[str | UpdateOutcome] = queue.SimpleQueue()
        self._task = task

        ctk.CTkLabel(self, text=APP_NAME, font=FONT_TITLE, text_color=TEXT_COLOR).pack(pady=(24, 6))
        self.status_label = ctk.CTkLabel(self, text="Starting…", font=FONT, text_color=TEXT_MUTED)
        self.status_label.pack(pady=(0, 12))
        self.progress_bar = ctk.CTkProgressBar(
            self, mode="indeterminate", width=320, fg_color=INPUT_BG, progress_color=PRIMARY_COLOR
        )
        self.progress_bar.pack()
        self.progress_bar.start()

        threading.Thread(target=self._run_task, daemon=True).start()
        self.after(UI_POLL_MS, self._poll)

    def _center(self, width: int, height: int) -> None:
        x = (self.winfo_screenwidth() - width) // 2
        y = (self.winfo_screenheight() - height) // 3
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _run_task(self) -> None:
        """Worker thread: run the update, always delivering an outcome."""
        try:
            outcome = self._task(self._messages.put)
        except Exception:
            logger.exception("Startup update failed unexpectedly")
            outcome = UpdateOutcome(
                get_current_version(), None, message="Couldn't update yt-dlp.", error=True
            )
        self._messages.put(outcome)

    def _poll(self) -> None:
        """Tk thread: show status messages; close once the outcome arrives."""
        while True:
            try:
                message = self._messages.get_nowait()
            except queue.Empty:
                break
            if isinstance(message, UpdateOutcome):
                self.outcome = message
                self._close()
                return
            self.status_label.configure(text=message)
        self.after(UI_POLL_MS, self._poll)

    def _close(self) -> None:
        """Destroy the splash without leaving customtkinter timers behind.

        customtkinter schedules internal ``after`` callbacks (animation, DPI
        checks) on this window. Left pending, they fire after ``destroy()`` and
        print "invalid command name" errors, and the orphaned DPI-check loop
        would never be restarted for the main window.
        """
        self.progress_bar.stop()
        for after_id in self.tk.splitlist(self.tk.call("after", "info")):
            self.after_cancel(after_id)
        ctk.ScalingTracker.update_loop_running = False  # main window restarts the loop
        self.destroy()


def run_startup_update(task: UpdateTask = _default_task) -> UpdateOutcome | None:
    """Show the splash until the update finishes. Returns None if the user closed it."""
    splash = UpdateSplash(task)
    splash.mainloop()
    return splash.outcome


def main() -> None:
    """Entry point for ``python -m yt_dlp_script`` and the console script."""
    configure_logging(LOG_FILE)
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("dark-blue")

    outcome = run_startup_update()
    if outcome is None:
        logger.info("Splash closed before the update finished; exiting.")
        return
    logger.info("Startup update: %s", outcome.message)

    from yt_dlp_script.gui import YTDLPDownloader  # imports yt_dlp: must come after the update

    app = YTDLPDownloader(startup_update=outcome)
    app.mainloop()
