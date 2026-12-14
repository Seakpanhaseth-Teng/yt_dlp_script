"""Custom exception hierarchy for the downloader application."""

from yt_dlp.utils import DownloadCancelled


class YTDLPError(Exception):
    """Base exception for the yt-dlp downloader application."""


class ValidationError(YTDLPError):
    """Raised when user input fails validation."""


class FolderNotFoundError(ValidationError):
    """Raised when the specified save folder does not exist."""


class FolderNotWritableError(ValidationError):
    """Raised when the specified save folder is not writable."""


class DownloadCancelledError(YTDLPError, DownloadCancelled):  # type: ignore[misc]  # yt-dlp is untyped
    """Raised when the user cancels an active download.

    Subclasses yt-dlp's ``DownloadCancelled`` so yt-dlp re-raises it instead
    of swallowing it when ``ignoreerrors`` is enabled (playlist mode).
    """
