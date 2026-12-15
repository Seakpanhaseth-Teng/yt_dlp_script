"""CustomTkinter front end for :class:`~yt_dlp_script.downloader.DownloadManager`.

Threading model: yt-dlp runs on a daemon worker thread. Worker threads never
touch Tk directly; they enqueue callables with :meth:`YTDLPDownloader._post`,
and the Tk main loop drains that queue every ``UI_POLL_MS`` milliseconds.
"""

import logging
import os
import queue
import threading
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

import customtkinter as ctk

from yt_dlp_script.config import (
    APP_NAME,
    AUDIO_FORMATS,
    AUDIO_NONE,
    BORDER_COLOR,
    BUTTON_HEIGHT,
    BUTTON_HEIGHT_LARGE,
    BUTTON_WIDTH_CANCEL,
    BUTTON_WIDTH_DOWNLOAD,
    BUTTON_WIDTH_SMALL,
    CARD_BG,
    CARD_GAP,
    CARD_PAD,
    CORNER_RADIUS,
    DANGER_COLOR,
    DANGER_HOVER,
    DISABLED_TEXT,
    ERROR_COLOR,
    FONT,
    FONT_BOLD,
    FONT_BUTTON_LARGE,
    FONT_SMALL,
    FONT_TITLE,
    INPUT_BG,
    MODE_AUDIO,
    MODES,
    OUTER_PAD,
    PRIMARY_COLOR,
    PRIMARY_HOVER,
    PRIMARY_TEXT,
    PROGRESS_BAR_HEIGHT,
    PROGRESS_THROTTLE_S,
    RESOLUTIONS,
    SECONDARY_BTN,
    SECONDARY_HOVER,
    SETTINGS_FILE,
    SUCCESS_COLOR,
    TEXT_COLOR,
    TEXT_MUTED,
    UI_POLL_MS,
    VIDEO_FORMATS,
    WARNING_COLOR,
    WINDOW_BG,
    WINDOW_GEOMETRY,
    WINDOW_MIN_SIZE,
    WRAP_LENGTH,
)
from yt_dlp_script.downloader import (
    DownloadManager,
    DownloadRequest,
    DownloadResult,
    ProgressUpdate,
    describe_postprocessor,
    describe_progress,
)
from yt_dlp_script.exceptions import FolderNotFoundError, ValidationError
from yt_dlp_script.settings import Settings, load_settings, save_settings
from yt_dlp_script.updater import (
    UpdateOutcome,
    fetch_latest_version,
    get_current_version,
    is_newer_version,
    update_yt_dlp,
)
from yt_dlp_script.utils import (
    is_playlist_url,
    normalize_url,
    open_folder,
    resolve_folder,
    validate_folder,
    validate_url,
)

logger = logging.getLogger(__name__)

UICallback = Callable[[], None]

STATUS_COLORS: dict[str, str] = {
    "info": TEXT_MUTED,
    "success": SUCCESS_COLOR,
    "warning": WARNING_COLOR,
    "error": ERROR_COLOR,
}


class YTDLPDownloader(ctk.CTk):  # type: ignore[misc]  # customtkinter ships no type stubs
    """Main application window."""

    def __init__(
        self,
        settings_path: Path = SETTINGS_FILE,
        startup_update: UpdateOutcome | None = None,
    ) -> None:
        """Build the window and restore saved preferences.

        Args:
            settings_path: Where preferences are loaded from and saved to.
            startup_update: Result of the launcher's update step. When None (the
                window was opened directly), the version is checked in the background.
        """
        super().__init__(fg_color=WINDOW_BG)
        self.title(f"{APP_NAME} · yt-dlp")
        self.geometry(WINDOW_GEOMETRY)
        self.minsize(*WINDOW_MIN_SIZE)

        self.manager = DownloadManager()
        self._settings_path = settings_path
        settings = load_settings(settings_path)

        self._ui_queue: queue.SimpleQueue[UICallback] = queue.SimpleQueue()
        self._closing = False
        self._busy = False
        self._updating = False
        self._ffmpeg_warned = False
        self._last_progress_post = 0.0

        self.url_var = tk.StringVar()
        self.folder_var = tk.StringVar(value=settings.folder)
        self.mode_var = tk.StringVar(value=settings.mode)
        self.resolution_var = tk.StringVar(value=settings.resolution)
        self.video_format_var = tk.StringVar(value=settings.video_format)
        self.audio_var = tk.StringVar(value=settings.audio_format)
        self.ssl_bypass_var = tk.BooleanVar(value=False)
        self.playlist_var = tk.BooleanVar(value=settings.playlist)

        self.manager.on_progress(self._on_progress_hook)

        self._create_widgets()
        self._apply_mode()
        self._bind_shortcuts()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.after(UI_POLL_MS, self._poll_ui_queue)
        if startup_update is None:
            threading.Thread(target=self._check_version_worker, daemon=True).start()
        else:
            self._show_startup_update(startup_update)
        self.url_entry.focus_set()

    # ── Widget creation ────────────────────────────────────────────────────────

    def _create_widgets(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self._create_header(row=0)
        self._create_url_section(row=1)
        self._create_folder_section(row=2)
        self._create_options_section(row=3)
        self._create_action_section(row=4)
        self._create_footer(row=6)
        self.grid_rowconfigure(5, weight=1)  # spacer keeps the footer at the bottom

    def _make_card(self, row: int, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            self,
            fg_color=CARD_BG,
            corner_radius=CORNER_RADIUS,
            border_width=1,
            border_color=BORDER_COLOR,
        )
        card.grid(row=row, column=0, sticky="ew", padx=OUTER_PAD, pady=(0, CARD_GAP))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=title, font=FONT_BOLD, text_color=TEXT_COLOR).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=CARD_PAD, pady=(CARD_PAD - 4, 4)
        )
        return card

    def _make_entry(self, parent: Any, variable: tk.StringVar) -> ctk.CTkEntry:
        return ctk.CTkEntry(
            parent,
            textvariable=variable,
            height=BUTTON_HEIGHT,
            font=FONT,
            fg_color=INPUT_BG,
            text_color=TEXT_COLOR,
            border_color=BORDER_COLOR,
        )

    def _make_button(
        self, parent: Any, text: str, command: UICallback, primary: bool = False
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            width=BUTTON_WIDTH_SMALL,
            height=BUTTON_HEIGHT,
            font=FONT,
            fg_color=PRIMARY_COLOR if primary else SECONDARY_BTN,
            hover_color=PRIMARY_HOVER if primary else SECONDARY_HOVER,
            text_color=PRIMARY_TEXT if primary else TEXT_COLOR,
            text_color_disabled=DISABLED_TEXT,
        )

    def _make_option_menu(
        self, parent: Any, variable: tk.StringVar, values: tuple[str, ...]
    ) -> ctk.CTkOptionMenu:
        return ctk.CTkOptionMenu(
            parent,
            variable=variable,
            values=list(values),
            width=110,
            height=BUTTON_HEIGHT,
            font=FONT,
            dropdown_font=FONT,
            fg_color=SECONDARY_BTN,
            button_color=SECONDARY_BTN,
            button_hover_color=SECONDARY_HOVER,
            text_color=TEXT_COLOR,
            text_color_disabled=DISABLED_TEXT,
        )

    def _make_checkbox(self, parent: Any, text: str, variable: tk.BooleanVar) -> ctk.CTkCheckBox:
        return ctk.CTkCheckBox(
            parent,
            text=text,
            variable=variable,
            font=FONT,
            text_color=TEXT_COLOR,
            text_color_disabled=DISABLED_TEXT,
            fg_color=PRIMARY_COLOR,
            hover_color=PRIMARY_HOVER,
            checkmark_color=PRIMARY_TEXT,
            border_color=TEXT_MUTED,
            checkbox_width=20,
            checkbox_height=20,
        )

    def _create_header(self, row: int) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=row, column=0, sticky="ew", padx=OUTER_PAD, pady=(OUTER_PAD, CARD_GAP))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(header, text=APP_NAME, font=FONT_TITLE, text_color=TEXT_COLOR).grid(
            row=0, column=0, sticky="w"
        )
        self.version_label = ctk.CTkLabel(
            header, text="Checking yt-dlp version…", font=FONT_SMALL, text_color=TEXT_MUTED
        )
        self.version_label.grid(row=0, column=1, sticky="e")

    def _create_url_section(self, row: int) -> None:
        card = self._make_card(row, "Video link")
        self.url_entry = self._make_entry(card, self.url_var)
        self.url_entry.grid(row=1, column=0, sticky="ew", padx=(CARD_PAD, 6))
        self.paste_btn = self._make_button(card, "Paste", self.paste_url)
        self.paste_btn.grid(row=1, column=1, padx=(0, 6))
        self.clear_btn = self._make_button(card, "Clear", self.clear_url)
        self.clear_btn.grid(row=1, column=2, padx=(0, CARD_PAD))
        ctk.CTkLabel(
            card,
            text="Videos, Shorts, live streams and playlists from youtube.com or youtu.be",
            font=FONT_SMALL,
            text_color=TEXT_MUTED,
        ).grid(row=2, column=0, columnspan=3, sticky="w", padx=CARD_PAD, pady=(2, CARD_PAD - 4))

    def _create_folder_section(self, row: int) -> None:
        card = self._make_card(row, "Save to")
        self.folder_entry = self._make_entry(card, self.folder_var)
        self.folder_entry.grid(row=1, column=0, sticky="ew", padx=(CARD_PAD, 6), pady=(0, CARD_PAD))
        self.browse_btn = self._make_button(card, "Browse…", self.browse_folder)
        self.browse_btn.grid(row=1, column=1, padx=(0, 6), pady=(0, CARD_PAD))
        self.open_folder_btn = self._make_button(card, "Open", self.open_download_folder)
        self.open_folder_btn.grid(row=1, column=2, padx=(0, CARD_PAD), pady=(0, CARD_PAD))

    def _create_options_section(self, row: int) -> None:
        card = self._make_card(row, "Options")

        self.mode_selector = ctk.CTkSegmentedButton(
            card,
            values=list(MODES),
            variable=self.mode_var,
            command=lambda _value: self._apply_mode(),
            height=BUTTON_HEIGHT,
            font=FONT,
            fg_color=INPUT_BG,
            selected_color=PRIMARY_COLOR,
            selected_hover_color=PRIMARY_HOVER,
            unselected_color=INPUT_BG,
            unselected_hover_color=SECONDARY_HOVER,
            text_color=TEXT_COLOR,
            text_color_disabled=DISABLED_TEXT,
        )
        self.mode_selector.grid(row=1, column=0, sticky="w", padx=CARD_PAD, pady=(0, 10))

        selects = ctk.CTkFrame(card, fg_color="transparent")
        selects.grid(row=2, column=0, sticky="w", padx=CARD_PAD, pady=(0, 10))
        self.res_dropdown = self._labelled_menu(
            selects, 0, "Quality", self.resolution_var, RESOLUTIONS
        )
        self.video_format_dropdown = self._labelled_menu(
            selects, 1, "Video format", self.video_format_var, VIDEO_FORMATS
        )
        self.audio_dropdown = self._labelled_menu(
            selects, 2, "Audio format", self.audio_var, AUDIO_FORMATS
        )

        checks = ctk.CTkFrame(card, fg_color="transparent")
        checks.grid(row=3, column=0, sticky="w", padx=CARD_PAD, pady=(0, CARD_PAD))
        self.playlist_checkbox = self._make_checkbox(
            checks, "Download entire playlist", self.playlist_var
        )
        self.playlist_checkbox.grid(row=0, column=0, sticky="w", padx=(0, 20))
        self.ssl_checkbox = self._make_checkbox(
            checks, "Skip SSL certificate check (insecure)", self.ssl_bypass_var
        )
        self.ssl_checkbox.grid(row=0, column=1, sticky="w")

    def _labelled_menu(
        self,
        parent: Any,
        column: int,
        label: str,
        variable: tk.StringVar,
        values: tuple[str, ...],
    ) -> ctk.CTkOptionMenu:
        ctk.CTkLabel(parent, text=label, font=FONT_SMALL, text_color=TEXT_MUTED).grid(
            row=0, column=column, sticky="w", padx=(0, 16)
        )
        menu = self._make_option_menu(parent, variable, values)
        menu.grid(row=1, column=column, sticky="w", padx=(0, 16))
        return menu

    def _create_action_section(self, row: int) -> None:
        section = ctk.CTkFrame(self, fg_color="transparent")
        section.grid(row=row, column=0, sticky="ew", padx=OUTER_PAD, pady=(4, 0))
        section.grid_columnconfigure(0, weight=1)

        buttons = ctk.CTkFrame(section, fg_color="transparent")
        buttons.grid(row=0, column=0, columnspan=2, pady=(0, 12))
        self.download_btn = ctk.CTkButton(
            buttons,
            text="Download",
            command=self.start_download,
            width=BUTTON_WIDTH_DOWNLOAD,
            height=BUTTON_HEIGHT_LARGE,
            font=FONT_BUTTON_LARGE,
            fg_color=PRIMARY_COLOR,
            hover_color=PRIMARY_HOVER,
            text_color=PRIMARY_TEXT,
            text_color_disabled=DISABLED_TEXT,
        )
        self.download_btn.grid(row=0, column=0, padx=6)
        self.cancel_btn = ctk.CTkButton(
            buttons,
            text="Cancel",
            command=self.cancel_download,
            width=BUTTON_WIDTH_CANCEL,
            height=BUTTON_HEIGHT_LARGE,
            font=FONT_BUTTON_LARGE,
            fg_color=SECONDARY_BTN,
            hover_color=DANGER_HOVER,
            text_color=TEXT_COLOR,
            text_color_disabled=DISABLED_TEXT,
            state="disabled",
        )
        self.cancel_btn.grid(row=0, column=1, padx=6)

        self.progress_bar = ctk.CTkProgressBar(
            section,
            height=PROGRESS_BAR_HEIGHT,
            fg_color=INPUT_BG,
            progress_color=INPUT_BG,
            corner_radius=PROGRESS_BAR_HEIGHT // 2,
        )
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, sticky="ew")
        self.percent_label = ctk.CTkLabel(
            section, text="", width=48, font=FONT_BOLD, text_color=TEXT_COLOR, anchor="e"
        )
        self.percent_label.grid(row=1, column=1, sticky="e", padx=(10, 0))

        self.status_label = ctk.CTkLabel(
            section,
            text="Paste a link and press Enter to start.",
            wraplength=WRAP_LENGTH,
            justify="left",
            anchor="w",
            font=FONT,
            text_color=TEXT_MUTED,
        )
        self.status_label.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))

    def _create_footer(self, row: int) -> None:
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=row, column=0, sticky="ew", padx=OUTER_PAD, pady=(CARD_GAP, OUTER_PAD - 6))
        footer.grid_columnconfigure(0, weight=1)
        if self.manager.ffmpeg_dir:
            ffmpeg_text, ffmpeg_color = "FFmpeg ready", TEXT_MUTED
        else:
            ffmpeg_text = "FFmpeg not found: audio conversion and HD merging unavailable"
            ffmpeg_color = WARNING_COLOR
        self.ffmpeg_label = ctk.CTkLabel(
            footer, text=ffmpeg_text, font=FONT_SMALL, text_color=ffmpeg_color
        )
        self.ffmpeg_label.grid(row=0, column=0, sticky="w")
        self.update_btn = self._make_button(footer, "Update yt-dlp", self.do_update)
        self.update_btn.configure(width=130, height=28, font=FONT_SMALL)
        self.update_btn.grid(row=0, column=1, sticky="e")

    def _bind_shortcuts(self) -> None:
        self.url_entry.bind("<Return>", lambda _e: self.start_download())
        self.folder_entry.bind("<Return>", lambda _e: self.start_download())
        self.bind("<Escape>", lambda _e: self.cancel_download())

    # ── UI state helpers ───────────────────────────────────────────────────────

    def _input_widgets(self) -> tuple[Any, ...]:
        return (
            self.url_entry,
            self.paste_btn,
            self.clear_btn,
            self.folder_entry,
            self.browse_btn,
            self.mode_selector,
            self.res_dropdown,
            self.video_format_dropdown,
            self.audio_dropdown,
            self.playlist_checkbox,
            self.ssl_checkbox,
        )

    def _apply_mode(self) -> None:
        """Enable only the dropdowns relevant to the selected Video/Audio mode."""
        audio_only = self.mode_var.get() == MODE_AUDIO
        self.res_dropdown.configure(state="disabled" if audio_only else "normal")
        self.video_format_dropdown.configure(state="disabled" if audio_only else "normal")
        self.audio_dropdown.configure(state="normal" if audio_only else "disabled")

    def _set_busy(self, busy: bool) -> None:
        """Lock the form while a download runs so options can't drift mid-download."""
        self._busy = busy
        state = "disabled" if busy else "normal"
        for widget in self._input_widgets():
            widget.configure(state=state)
        if not busy:
            self._apply_mode()
        self.download_btn.configure(
            state="disabled" if busy or self._updating else "normal",
            text="Downloading…" if busy else "Download",
        )
        self._set_cancel_enabled(busy)
        self.update_btn.configure(state="disabled" if busy or self._updating else "normal")

    def _set_cancel_enabled(self, enabled: bool) -> None:
        # A disabled red button still reads as "clickable"; grey it out instead.
        self.cancel_btn.configure(
            state="normal" if enabled else "disabled",
            fg_color=DANGER_COLOR if enabled else SECONDARY_BTN,
        )

    def _set_status(self, text: str, kind: str = "info") -> None:
        self.status_label.configure(text=text, text_color=STATUS_COLORS.get(kind, TEXT_MUTED))

    def _set_progress(self, fraction: float | None) -> None:
        if fraction is None:
            return
        # CTk draws a rounded cap even at 0%, so hide the fill colour until there's progress.
        self.progress_bar.configure(progress_color=PRIMARY_COLOR if fraction > 0 else INPUT_BG)
        self.progress_bar.set(fraction)
        self.percent_label.configure(text=f"{fraction * 100:.0f}%")

    def _reset_progress(self) -> None:
        self.progress_bar.configure(progress_color=INPUT_BG)
        self.progress_bar.set(0)
        self.percent_label.configure(text="")

    def _show_input_error(self, widget: Any, message: str) -> None:
        widget.configure(border_color=ERROR_COLOR)
        widget.focus_set()
        self._set_status(message, "error")

    def _clear_input_errors(self) -> None:
        self.url_entry.configure(border_color=BORDER_COLOR)
        self.folder_entry.configure(border_color=BORDER_COLOR)

    # ── Cross-thread plumbing ──────────────────────────────────────────────────

    def _post(self, callback: UICallback) -> None:
        """Schedule *callback* on the Tk thread. Safe to call from any thread."""
        if not self._closing:
            self._ui_queue.put(callback)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            try:
                callback()
            except tk.TclError:
                logger.debug("Ignoring UI update for a destroyed widget", exc_info=True)

    def _poll_ui_queue(self) -> None:
        if self._closing:
            return
        self._drain_ui_queue()
        self.after(UI_POLL_MS, self._poll_ui_queue)

    # ── Settings / lifecycle ───────────────────────────────────────────────────

    def _current_settings(self) -> Settings:
        return Settings(
            folder=self.folder_var.get().strip(),
            mode=self.mode_var.get(),
            resolution=self.resolution_var.get(),
            video_format=self.video_format_var.get(),
            audio_format=self.audio_var.get(),
            playlist=bool(self.playlist_var.get()),
        )

    def _save_settings(self) -> None:
        save_settings(self._current_settings(), self._settings_path)

    def _on_close(self) -> None:
        """Confirm before abandoning a running download, then shut down cleanly."""
        if self._busy:
            if not messagebox.askyesno(
                "Quit?",
                "A download is still running.\n\nCancel it and quit?",
                parent=self,
            ):
                return
            self.manager.cancel()
        self._save_settings()
        self._closing = True
        self.destroy()

    # ── Version check / update ─────────────────────────────────────────────────

    def _check_version_worker(self) -> None:
        current = get_current_version()
        latest = fetch_latest_version()
        self._post(lambda: self._on_version_check(current, latest))

    def _on_version_check(self, current: str | None, latest: str | None) -> None:
        if current is None:
            self.version_label.configure(text="yt-dlp not detected", text_color=ERROR_COLOR)
        elif is_newer_version(latest, current):
            self.version_label.configure(
                text=f"yt-dlp {current} · update available: {latest}",
                text_color=WARNING_COLOR,
            )
            self.update_btn.configure(
                text="Update now",
                fg_color=PRIMARY_COLOR,
                hover_color=PRIMARY_HOVER,
                text_color=PRIMARY_TEXT,
            )
        elif latest is None:  # offline: don't claim it's up to date
            self.version_label.configure(text=f"yt-dlp {current}", text_color=TEXT_MUTED)
        else:
            self.version_label.configure(
                text=f"yt-dlp {current} · up to date", text_color=TEXT_MUTED
            )

    def _show_startup_update(self, outcome: UpdateOutcome) -> None:
        """Reflect the launcher's update step in the version badge and status line."""
        self._on_version_check(outcome.current, outcome.latest)
        if outcome.updated:
            self._set_status(outcome.message, "success")
        elif outcome.error:
            self._set_status(outcome.message, "warning")

    def do_update(self) -> None:
        """Upgrade yt-dlp in the background. Not allowed during a download."""
        if self._busy or self._updating:
            return
        self._updating = True
        self.update_btn.configure(state="disabled")
        self.download_btn.configure(state="disabled")
        self._set_status("Updating yt-dlp… this can take a minute.")
        threading.Thread(target=self._update_thread, daemon=True).start()

    def _update_thread(self) -> None:
        result = update_yt_dlp()
        self._post(lambda: self._on_update_result(result))

    def _on_update_result(self, message: str) -> None:
        self._updating = False
        self.update_btn.configure(state="normal")
        self.download_btn.configure(state="normal")
        self._set_status(message, "success" if "successful" in message.lower() else "error")

    # ── Small actions ──────────────────────────────────────────────────────────

    def browse_folder(self) -> None:
        """Let the user pick the destination folder."""
        current = resolve_folder(self.folder_var.get() or str(Path.home()))
        folder_selected: str = filedialog.askdirectory(
            initialdir=str(current) if current.is_dir() else str(Path.home()),
            title="Choose where to save downloads",
        )
        if folder_selected:
            self.folder_var.set(folder_selected)
            self.folder_entry.configure(border_color=BORDER_COLOR)

    def open_download_folder(self) -> None:
        """Reveal the destination folder in the system file manager."""
        try:
            open_folder(resolve_folder(self.folder_var.get()))
        except OSError as e:
            self._set_status(f"Couldn't open folder: {e}", "error")

    def paste_url(self) -> None:
        """Replace the URL field with the clipboard contents."""
        try:
            text: str = self.clipboard_get()
        except tk.TclError:
            self._set_status("Clipboard is empty.", "warning")
            return
        self.url_var.set(text.strip())
        self.url_entry.configure(border_color=BORDER_COLOR)
        self.url_entry.focus_set()

    def clear_url(self) -> None:
        """Empty the URL field."""
        self.url_var.set("")
        self.url_entry.configure(border_color=BORDER_COLOR)
        self.url_entry.focus_set()

    # ── Download flow ──────────────────────────────────────────────────────────

    def _prepare_folder(self) -> str | None:
        """Validate (and optionally create) the destination. Returns it, or None to abort."""
        raw = self.folder_var.get().strip()
        try:
            validate_folder(raw)
        except FolderNotFoundError:
            path = resolve_folder(raw)
            if not messagebox.askyesno(
                "Create Folder?", f"The folder '{path}' does not exist.\n\nCreate it?"
            ):
                self._set_status("Choose an existing folder to save to.", "warning")
                return None
            try:
                path.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                messagebox.showerror("Error", f"Couldn't create the folder:\n{e}")
                return None
            logger.info("Created folder: %s", path)
            if not os.access(path, os.W_OK):
                messagebox.showerror("Error", f"Created folder '{path}' but it is not writable.")
                return None
        except ValidationError as e:
            self._show_input_error(self.folder_entry, str(e))
            return None
        return str(resolve_folder(raw))

    def start_download(self) -> None:
        """Validate the form and launch the download on a worker thread."""
        if self._busy or self._updating or self.manager.is_downloading:
            return

        self._clear_input_errors()
        url = self.url_var.get().strip()
        try:
            validate_url(url)
        except ValidationError as e:
            self._show_input_error(self.url_entry, str(e))
            return

        folder = self._prepare_folder()
        if folder is None:
            return

        audio_only = self.mode_var.get() == MODE_AUDIO
        if not self.manager.ffmpeg_dir:
            if audio_only:
                messagebox.showerror(
                    "FFmpeg Required",
                    "Audio-only downloads need FFmpeg to convert the audio.\n\n"
                    "Install FFmpeg (or place it in the bundled folder) and restart.",
                )
                return
            if not self._ffmpeg_warned:
                self._ffmpeg_warned = True
                messagebox.showwarning(
                    "FFmpeg Not Found",
                    "FFmpeg was not found, so video and audio can't be merged.\n\n"
                    "The download will use a single combined file, which is "
                    "usually limited to lower quality.",
                )

        playlist = bool(self.playlist_var.get())
        if is_playlist_url(url) and not playlist:
            if not messagebox.askyesno(
                "Playlist Link",
                "This link points to a playlist.\n\nDownload every video in it?",
            ):
                self._set_status("Download not started.", "warning")
                return
            playlist = True
            self.playlist_var.set(True)

        request = DownloadRequest(
            url=normalize_url(url),
            folder=folder,
            resolution=self.resolution_var.get(),
            audio_format=self.audio_var.get() if audio_only else AUDIO_NONE,
            video_format=self.video_format_var.get(),
            ssl_bypass=bool(self.ssl_bypass_var.get()),
            playlist=playlist,
        )

        self._save_settings()
        self.manager.reset()
        self._last_progress_post = 0.0
        self._set_busy(True)
        self._reset_progress()
        self._set_status("Fetching video information…")

        threading.Thread(target=self._run_download, args=(request,), daemon=True).start()

    def _run_download(self, request: DownloadRequest) -> None:
        """Worker-thread body: always reports back, even on unexpected errors."""
        try:
            result = self.manager.download(request)
        except Exception as e:
            logger.exception("Download worker crashed")
            result = DownloadResult(False, f"Unexpected error: {e}")
        self._post(lambda: self._on_download_complete(result))

    def cancel_download(self) -> None:
        """Ask the running download to stop."""
        if not self._busy:
            return
        self.manager.cancel()
        self._set_cancel_enabled(False)
        self._set_status("Cancelling…", "warning")

    def _on_progress_hook(self, data: dict[str, Any]) -> None:
        """Runs on the worker thread: throttle, then hand off to the Tk thread."""
        status = data.get("status")
        if status == "downloading":
            now = time.monotonic()
            if now - self._last_progress_post < PROGRESS_THROTTLE_S:
                return
            self._last_progress_post = now
            update = describe_progress(data)
            self._post(lambda: self._render_progress(update))
        elif status == "finished":
            self._last_progress_post = 0.0
            done = ProgressUpdate(1.0, "Download finished · preparing file…")
            self._post(lambda: self._render_progress(done))
        elif status == "processing":
            processing = ProgressUpdate(None, describe_postprocessor(data.get("postprocessor")))
            self._post(lambda: self._render_progress(processing))
        elif status == "error":
            self._post(lambda: self._set_status("Error during download", "error"))

    def _render_progress(self, update: ProgressUpdate) -> None:
        if not self._busy or self.manager.cancel_event.is_set():
            return  # stale update after completion, or user already cancelled
        self._set_progress(update.fraction)
        self._set_status(update.text)

    def _on_download_complete(self, result: DownloadResult) -> None:
        self._set_busy(False)
        if result.success:
            self._set_progress(1.0)
            if result.filepath:
                self._set_status(f"Saved: {Path(result.filepath).name}", "success")
            else:
                self._set_status(result.message, "success")
        elif result.cancelled:
            self._reset_progress()
            self._set_status(result.message, "warning")
        else:
            self._reset_progress()
            self._set_status(result.message, "error")
            messagebox.showerror("Download Failed", result.message)
