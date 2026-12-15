"""Download orchestration around yt-dlp, independent of any GUI toolkit."""

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp

from yt_dlp_script.config import (
    AUDIO_FORMATS,
    AUDIO_NONE,
    DEFAULT_AUDIO_QUALITY,
    DEFAULT_RESOLUTION,
    DEFAULT_VIDEO_FORMAT,
    MAX_ERROR_LENGTH,
    MAX_FRAGMENT_RETRIES,
    MAX_RETRIES,
    RESOLUTION_BEST,
    VIDEO_FORMATS,
)
from yt_dlp_script.exceptions import ValidationError, YTDLPError
from yt_dlp_script.utils import (
    detect_ffmpeg,
    format_bytes,
    format_eta,
    format_speed,
    strip_ansi,
)

logger = logging.getLogger(__name__)


class DownloadCancelledError(YTDLPError, yt_dlp.utils.DownloadCancelled):  # type: ignore[misc]
    """Raised when the user cancels an active download.

    Subclasses yt-dlp's ``DownloadCancelled`` so yt-dlp re-raises it instead
    of swallowing it when ``ignoreerrors`` is enabled (playlist mode).
    """


ProgressHook = Callable[[dict[str, Any]], None]

# Containers whose native YouTube streams can be merged without re-encoding.
_PREFERRED_STREAMS: dict[str, tuple[str, str]] = {
    "mp4": ("mp4", "m4a"),
    "mov": ("mp4", "m4a"),
    "webm": ("webm", "webm"),
}


@dataclass(frozen=True)
class DownloadRequest:
    """Everything needed to perform one download."""

    url: str
    folder: str
    resolution: str = DEFAULT_RESOLUTION
    audio_format: str = AUDIO_NONE
    video_format: str = DEFAULT_VIDEO_FORMAT
    ssl_bypass: bool = False
    playlist: bool = False

    @property
    def audio_only(self) -> bool:
        """True when the user asked for an audio file instead of a video."""
        return bool(self.audio_format) and self.audio_format != AUDIO_NONE


@dataclass(frozen=True)
class DownloadResult:
    """Outcome of a download attempt."""

    success: bool
    message: str
    cancelled: bool = False
    filepath: str | None = None


@dataclass(frozen=True)
class ProgressUpdate:
    """UI-ready view of a yt-dlp progress event.

    ``fraction`` is None when the total size is unknown (indeterminate).
    """

    fraction: float | None
    text: str


class _YtDlpLogger:
    """Route yt-dlp's console output into :mod:`logging` and keep its errors."""

    def __init__(self) -> None:
        self._log = logging.getLogger("yt_dlp")
        self.errors: list[str] = []

    def debug(self, msg: str) -> None:
        self._log.debug(strip_ansi(msg))

    def info(self, msg: str) -> None:
        self._log.info(strip_ansi(msg))

    def warning(self, msg: str) -> None:
        self._log.warning(strip_ansi(msg))

    def error(self, msg: str) -> None:
        cleaned = strip_ansi(msg).strip()
        if cleaned:
            self.errors.append(cleaned)
            self._log.error(cleaned)


# ── Pure helpers ───────────────────────────────────────────────────────────────


def parse_height(resolution: str) -> int | None:
    """Turn ``"1080p"`` into ``1080``; ``"Best"`` into None (no limit).

    Raises:
        ValidationError: If the resolution is not recognised.
    """
    if resolution.strip().lower() == RESOLUTION_BEST.lower():
        return None
    match = re.fullmatch(r"\s*(\d{3,4})p?\s*", resolution)
    if not match:
        raise ValidationError(f"Unsupported resolution: {resolution!r}")
    return int(match.group(1))


def _escape_template(text: str) -> str:
    """Escape ``%`` so a folder like ``100% music`` is not read as a template field."""
    return text.replace("%", "%%")


def build_format_selector(height: int | None, video_format: str, has_ffmpeg: bool) -> str:
    """Build a yt-dlp format selector, falling back gracefully at each step."""
    limit = f"[height<={height}]" if height else ""
    if not has_ffmpeg:
        # Merging separate video+audio streams needs ffmpeg: use single-file formats.
        return f"b{limit}/b"
    selectors: list[str] = []
    if video_format in _PREFERRED_STREAMS:
        v_ext, a_ext = _PREFERRED_STREAMS[video_format]
        selectors.append(f"bv*{limit}[ext={v_ext}]+ba[ext={a_ext}]")
    selectors += [f"bv*{limit}+ba", f"b{limit}", "bv*+ba", "b"]
    return "/".join(selectors)


def calculate_progress(data: dict[str, Any]) -> float | None:
    """Return download progress in ``[0, 1]``, or None if it cannot be known."""
    downloaded = data.get("downloaded_bytes")
    total = data.get("total_bytes") or data.get("total_bytes_estimate")
    if isinstance(downloaded, (int, float)) and isinstance(total, (int, float)) and total > 0:
        return min(max(downloaded / total, 0.0), 1.0)

    percent = data.get("_percent")
    if isinstance(percent, (int, float)):
        return min(max(percent / 100.0, 0.0), 1.0)

    percent_str = data.get("_percent_str")
    if isinstance(percent_str, str):
        try:
            value = float(strip_ansi(percent_str).replace("%", "").strip()) / 100.0
            return min(max(value, 0.0), 1.0)
        except ValueError:
            pass

    index, count = data.get("fragment_index"), data.get("fragment_count")
    if isinstance(index, int) and isinstance(count, int) and count > 0:
        return min(max(index / count, 0.0), 1.0)
    return None


def describe_progress(data: dict[str, Any]) -> ProgressUpdate:
    """Summarise a ``downloading`` progress event for display."""
    fraction = calculate_progress(data)
    info = data.get("info_dict") or {}
    parts: list[str] = []

    index = info.get("playlist_index")
    count = info.get("n_entries") or info.get("playlist_count")
    if index and count:
        parts.append(f"Item {index} of {count}")

    if info.get("vcodec") == "none":
        parts.append("Audio stream")
    elif info.get("acodec") == "none":
        parts.append("Video stream")

    if fraction is not None:
        parts.append(f"{fraction * 100:.1f}%")
    else:
        parts.append(f"{format_bytes(data.get('downloaded_bytes'))} downloaded")

    speed = format_speed(data.get("speed"))
    if speed:
        parts.append(speed)
    eta = format_eta(data)
    if eta != "?":
        parts.append(f"ETA {eta}")
    return ProgressUpdate(fraction, "Downloading · " + " · ".join(parts))


_POSTPROCESSOR_LABELS: dict[str, str] = {
    "Merger": "Merging video and audio…",
    "VideoConvertor": "Converting video format…",
    "ExtractAudio": "Extracting audio…",
    "MoveFiles": "Finishing up…",
}


def describe_postprocessor(name: str | None) -> str:
    """Return a friendly label for a yt-dlp post-processor key (e.g. ``Merger``)."""
    return _POSTPROCESSOR_LABELS.get(name or "", "Processing…")


_ERROR_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("http error 429", "too many requests"),
        "Rate limited by YouTube. Please wait a few minutes and try again.",
    ),
    (
        ("not a bot",),
        "YouTube asked to confirm you're not a bot. Wait a while, or update yt-dlp.",
    ),
    (("private video",), "This video is private."),
    (
        ("confirm your age", "age-restricted", "age restricted", "inappropriate for some users"),
        "This video is age-restricted and requires a signed-in account.",
    ),
    (
        ("members-only", "join this channel"),
        "This video is only available to channel members.",
    ),
    (
        ("geographic", "geo restrict", "geo-restrict", "in your country"),
        "Video unavailable in your region. Try using a proxy or VPN.",
    ),
    (
        ("requested format is not available",),
        "The selected quality/format isn't available. Try 'Best' or a lower resolution.",
    ),
    (
        ("ffmpeg not found", "ffprobe and ffmpeg not found", "ffmpeg is not installed"),
        "FFmpeg is required for this download but was not found.",
    ),
    (("no space left", "errno 28"), "Not enough disk space to save the file."),
    (
        ("permission denied", "errno 13"),
        "Permission denied while saving. Choose a different folder.",
    ),
    (
        (
            "unable to download webpage",
            "getaddrinfo failed",
            "name or service not known",
            "timed out",
            "connection reset",
            "connection refused",
            "network is unreachable",
        ),
        "Network error. Check your internet connection and try again.",
    ),
    (("javascript runtime",), "yt-dlp needs a JavaScript runtime (Deno) for YouTube."),
    (
        ("video unavailable", "has been removed", "this video is not available"),
        "This video is unavailable (it may have been removed).",
    ),
    (("unsupported url",), "This link is not supported."),
)


def classify_error(error_msg: str) -> str:
    """Translate a raw yt-dlp error into a short, actionable message."""
    cleaned = strip_ansi(error_msg).strip()
    cleaned = re.sub(r"^ERROR:\s*", "", cleaned)
    lowered = cleaned.lower()
    for needles, friendly in _ERROR_RULES:
        if any(needle in lowered for needle in needles):
            return friendly
    if len(cleaned) > MAX_ERROR_LENGTH:
        cleaned = cleaned[: MAX_ERROR_LENGTH - 1] + "…"
    return f"Download error: {cleaned}"


# ── Manager ────────────────────────────────────────────────────────────────────


class DownloadManager:
    """Runs one yt-dlp download at a time and reports progress to listeners.

    ``download()`` blocks, so callers run it on a worker thread. Progress
    callbacks are invoked on that worker thread.
    """

    def __init__(self) -> None:
        """Detect ffmpeg and prepare cancellation state."""
        self.ffmpeg_dir: str | None = detect_ffmpeg()
        self.cancel_event: threading.Event = threading.Event()
        self._lock = threading.Lock()
        self._progress_callbacks: list[ProgressHook] = []
        self._last_filepath: str | None = None

    @property
    def is_downloading(self) -> bool:
        """True while a download is running."""
        return self._lock.locked()

    def on_progress(self, callback: ProgressHook) -> None:
        """Register *callback* to receive every yt-dlp progress dict."""
        self._progress_callbacks.append(callback)

    def _notify_progress(self, data: dict[str, Any]) -> None:
        for callback in self._progress_callbacks:
            try:
                callback(data)
            except Exception:  # a broken listener must never abort the download
                logger.exception("Progress callback failed")

    def cancel(self) -> None:
        """Request cancellation; takes effect at the next progress/post-processing step."""
        self.cancel_event.set()
        logger.info("Download cancellation requested.")

    def reset(self) -> None:
        """Clear a previous cancellation. Call before starting a new download."""
        self.cancel_event.clear()

    def build_options(self, request: DownloadRequest) -> dict[str, Any]:
        """Translate a request into a yt-dlp options dict.

        Raises:
            ValidationError: If the resolution or a format is not supported.
        """
        height = parse_height(request.resolution)
        if request.video_format not in VIDEO_FORMATS:
            raise ValidationError(f"Unsupported video format: {request.video_format!r}")
        if request.audio_only and request.audio_format not in AUDIO_FORMATS:
            raise ValidationError(f"Unsupported audio format: {request.audio_format!r}")

        folder = _escape_template(str(Path(request.folder)))
        if request.playlist:
            filename = str(Path("%(playlist_title|Playlist)s") / "%(title)s [%(id)s].%(ext)s")
        else:
            filename = "%(title)s [%(id)s].%(ext)s"

        ydl_opts: dict[str, Any] = {
            "outtmpl": str(Path(folder) / filename),
            "noplaylist": not request.playlist,
            "progress_hooks": [self._progress_hook],
            "postprocessor_hooks": [self._postprocessor_hook],
            "logger": _YtDlpLogger(),
            "quiet": True,
            "noprogress": True,
            "retries": MAX_RETRIES,
            "fragment_retries": MAX_FRAGMENT_RETRIES,
            "geo_bypass": True,
            "continuedl": True,
        }

        if request.playlist:
            # Skip unavailable entries instead of aborting the whole playlist.
            ydl_opts["ignoreerrors"] = True

        if self.ffmpeg_dir:
            ydl_opts["ffmpeg_location"] = self.ffmpeg_dir

        if request.ssl_bypass:
            ydl_opts["nocheckcertificate"] = True
            logger.warning("SSL certificate verification is disabled.")

        if request.audio_only:
            ydl_opts["format"] = "bestaudio/best"
            ydl_opts["postprocessors"] = [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": request.audio_format,
                    "preferredquality": DEFAULT_AUDIO_QUALITY,
                }
            ]
        else:
            has_ffmpeg = self.ffmpeg_dir is not None
            ydl_opts["format"] = build_format_selector(height, request.video_format, has_ffmpeg)
            if has_ffmpeg:
                # Prefer the target container when merging; mkv always works as a fallback,
                # and the convertor below only re-encodes if the result still differs.
                ydl_opts["merge_output_format"] = f"{request.video_format}/mkv"
                ydl_opts["postprocessors"] = [
                    {"key": "FFmpegVideoConvertor", "preferedformat": request.video_format}
                ]

        return ydl_opts

    def _check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise DownloadCancelledError("Download cancelled by user.")

    def _progress_hook(self, data: dict[str, Any]) -> None:
        if data.get("status") == "downloading":
            self._check_cancelled()
        self._notify_progress(data)

    def _postprocessor_hook(self, data: dict[str, Any]) -> None:
        status = data.get("status")
        if status == "started":
            self._check_cancelled()
            self._notify_progress(
                {"status": "processing", "postprocessor": data.get("postprocessor")}
            )
        elif status == "finished":
            filepath = (data.get("info_dict") or {}).get("filepath")
            if isinstance(filepath, str):
                self._last_filepath = filepath

    def download(self, request: DownloadRequest) -> DownloadResult:
        """Download *request* synchronously and never raise.

        Only one download may run at a time; a concurrent call returns a
        failed result immediately.
        """
        if not self._lock.acquire(blocking=False):
            return DownloadResult(False, "A download is already in progress.")
        self._last_filepath = None
        try:
            logger.info("Starting download: %s -> %s", request.url, request.folder)
            result = self._run(request)
            log = logger.info if result.success or result.cancelled else logger.error
            log("Finished download: %s (%s)", request.url, result.message)
            return result
        finally:
            self._lock.release()

    def _run(self, request: DownloadRequest) -> DownloadResult:
        try:
            ydl_opts = self.build_options(request)
        except ValidationError as e:
            return DownloadResult(False, str(e))
        ydl_logger: _YtDlpLogger = ydl_opts["logger"]

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                retcode = ydl.download([request.url])
        except DownloadCancelledError:
            return DownloadResult(False, "Download cancelled.", cancelled=True)
        except yt_dlp.utils.DownloadError as e:
            return DownloadResult(False, classify_error(str(e)))
        except Exception as e:  # last resort: report, never crash the worker thread
            logger.exception("Unexpected error while downloading %s", request.url)
            return DownloadResult(False, f"Unexpected error: {e}")

        if retcode:
            failures = len(ydl_logger.errors)
            first = classify_error(ydl_logger.errors[0]) if ydl_logger.errors else ""
            noun = "item" if failures == 1 else "items"
            summary = f"Finished, but {failures or 'some'} {noun} failed."
            return DownloadResult(False, f"{summary} {first}".strip(), filepath=self._last_filepath)

        return DownloadResult(True, "Download complete!", filepath=self._last_filepath)
