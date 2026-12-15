"""Custom exception hierarchy for the downloader application.

This module must not import yt_dlp: the launcher imports it (via utils) before
the startup auto-update runs. ``DownloadCancelledError``, which has to subclass
a yt-dlp exception, therefore lives in :mod:`yt_dlp_script.downloader`.
"""


class YTDLPError(Exception):
    """Base exception for the yt-dlp downloader application."""


class ValidationError(YTDLPError):
    """Raised when user input fails validation."""


class FolderNotFoundError(ValidationError):
    """Raised when the specified save folder does not exist."""


class FolderNotWritableError(ValidationError):
    """Raised when the specified save folder is not writable."""
