"""Keep yt-dlp current: check PyPI for a newer release and install it with pip.

This module must not import yt_dlp. The launcher runs :func:`auto_update`
before yt_dlp is loaded, so a freshly installed version is the one the app
imports. Upgrading after import would need a restart to take effect.
"""

import http.client
import importlib
import importlib.metadata
import json
import logging
import os
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from yt_dlp_script.config import (
    AUTO_UPDATE_DISABLE_ENV,
    PIP_TIMEOUT,
    PYPI_API_URL,
    PYPI_TIMEOUT,
)

logger = logging.getLogger(__name__)

_NO_WINDOW_FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)

StatusCallback = Callable[[str], None]


@dataclass(frozen=True)
class UpdateOutcome:
    """Result of the startup update step.

    Attributes:
        current: yt-dlp version that will be used after this step.
        latest: Newest version on PyPI, or None if the check failed or was skipped.
        updated: True if a newer version was installed.
        message: Short human-readable summary.
        error: True if checking or installing failed.
    """

    current: str | None
    latest: str | None
    updated: bool = False
    message: str = ""
    error: bool = False


# ── Version lookup ─────────────────────────────────────────────────────────────


def get_current_version() -> str | None:
    """Return the installed yt-dlp version, or None if it is not installed."""
    try:
        return importlib.metadata.version("yt-dlp")
    except importlib.metadata.PackageNotFoundError:
        return None


def fetch_latest_version() -> str | None:
    """Return the newest yt-dlp version on PyPI, or None on any network/parse failure."""
    try:
        with urllib.request.urlopen(PYPI_API_URL, timeout=PYPI_TIMEOUT) as response:
            data: dict[str, Any] = json.loads(response.read().decode("utf-8"))
            version = data["info"]["version"]
            return version if isinstance(version, str) else None
    # URLError and socket timeouts are OSError; JSONDecodeError/UnicodeError are ValueError.
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        return None


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version))


def is_newer_version(latest: str | None, current: str | None) -> bool:
    """Return True when *latest* is strictly newer than *current*.

    yt-dlp uses date versions (``2026.03.17``), so ``2026.3.17`` and
    ``2026.03.17`` compare equal and a local dev build is never "outdated".
    """
    if not latest or not current:
        return False
    latest_key, current_key = _version_key(latest), _version_key(current)
    if latest_key and current_key:
        return latest_key > current_key
    return latest != current


# ── Installing ─────────────────────────────────────────────────────────────────


def _in_virtualenv() -> bool:
    return sys.prefix != sys.base_prefix


def _pip_upgrade_command() -> list[str]:
    command = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--upgrade",
        "--disable-pip-version-check",
        "yt-dlp",
    ]
    if not _in_virtualenv():
        # Outside a venv, install for this user only: no admin rights needed and
        # the system-wide Python stays untouched.
        command.append("--user")
    return command


def install_latest_yt_dlp(timeout: int = PIP_TIMEOUT) -> tuple[bool, str]:
    """Run ``pip install --upgrade yt-dlp``.

    Returns:
        ``(succeeded, message)``. Never raises.
    """
    if getattr(sys, "frozen", False):
        return False, "Updating is not supported in the standalone app. Download a newer release."
    try:
        result = subprocess.run(
            _pip_upgrade_command(),
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_NO_WINDOW_FLAGS,
        )
    except subprocess.TimeoutExpired:
        return False, "Update failed: timed out."
    except OSError as e:
        return False, f"Update failed: {e}"

    if result.returncode == 0:
        return True, "Update successful! Please restart the application."
    logger.error("pip upgrade failed:\n%s", result.stderr)
    stderr_lines = [line for line in (result.stderr or "").splitlines() if line.strip()]
    detail = stderr_lines[-1] if stderr_lines else f"pip exited with code {result.returncode}"
    return False, f"Update failed: {detail}"


def update_yt_dlp() -> str:
    """Upgrade yt-dlp while the app is running (the manual "Update" button).

    Returns:
        A human-readable status message.
    """
    return install_latest_yt_dlp()[1]


# ── Startup auto-update ────────────────────────────────────────────────────────


def auto_update(
    on_status: StatusCallback | None = None, timeout: int = PIP_TIMEOUT
) -> UpdateOutcome:
    """Install a newer yt-dlp if PyPI has one. Never raises.

    Must run before yt_dlp is imported so the new version is the one loaded.

    Args:
        on_status: Optional callback receiving progress text for a splash screen.
        timeout: Maximum seconds to let pip run.
    """

    def report(text: str) -> None:
        logger.info(text)
        if on_status is not None:
            on_status(text)

    current = get_current_version()
    if os.environ.get(AUTO_UPDATE_DISABLE_ENV):
        return UpdateOutcome(current, None, message="Automatic updates are turned off.")
    if getattr(sys, "frozen", False):
        return UpdateOutcome(
            current, None, message="Automatic updates are off in the standalone app."
        )

    report("Checking for yt-dlp updates…")
    latest = fetch_latest_version()
    if latest is None:
        return UpdateOutcome(
            current, None, message="Couldn't check for yt-dlp updates (offline?).", error=True
        )
    if not is_newer_version(latest, current):
        return UpdateOutcome(current, latest, message=f"yt-dlp {current} is up to date.")

    report(f"Updating yt-dlp {current} → {latest}…")
    ok, pip_message = install_latest_yt_dlp(timeout=timeout)
    if not ok:
        return UpdateOutcome(current, latest, message=pip_message, error=True)

    importlib.invalidate_caches()
    installed = get_current_version()
    if installed is None or is_newer_version(latest, installed):
        # pip succeeded but this process still sees the old copy (e.g. a new user
        # site-packages folder that isn't on sys.path until the next launch).
        return UpdateOutcome(
            current,
            latest,
            updated=True,
            message=f"yt-dlp {latest} was installed and will be used next time you open the app.",
        )
    return UpdateOutcome(
        installed, latest, updated=True, message=f"yt-dlp updated: {current} → {installed}."
    )
