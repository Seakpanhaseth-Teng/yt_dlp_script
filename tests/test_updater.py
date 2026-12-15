import http.client
import importlib.metadata
import subprocess
import sys
import urllib.error
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from yt_dlp_script.config import AUTO_UPDATE_DISABLE_ENV
from yt_dlp_script.updater import (
    UpdateOutcome,
    auto_update,
    fetch_latest_version,
    get_current_version,
    install_latest_yt_dlp,
    is_newer_version,
    update_yt_dlp,
)

MODULE = "yt_dlp_script.updater"


@pytest.fixture
def venv() -> Iterator[None]:
    with patch(f"{MODULE}.sys.prefix", "/venv"), patch(f"{MODULE}.sys.base_prefix", "/system"):
        yield


@pytest.fixture
def no_venv() -> Iterator[None]:
    with patch(f"{MODULE}.sys.prefix", "/system"), patch(f"{MODULE}.sys.base_prefix", "/system"):
        yield


@pytest.fixture(autouse=True)
def auto_update_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(AUTO_UPDATE_DISABLE_ENV, raising=False)


def _completed(returncode: int = 0, stderr: str = "") -> MagicMock:
    return MagicMock(returncode=returncode, stderr=stderr)


# ── version lookup ─────────────────────────────────────────────────────────


class TestGetCurrentVersion:
    def test_installed(self) -> None:
        with patch(f"{MODULE}.importlib.metadata.version", return_value="2024.1.0"):
            assert get_current_version() == "2024.1.0"

    def test_missing(self) -> None:
        error = importlib.metadata.PackageNotFoundError
        with patch(f"{MODULE}.importlib.metadata.version", side_effect=error):
            assert get_current_version() is None


class TestFetchLatestVersion:
    @staticmethod
    def _response(body: bytes) -> MagicMock:
        response = MagicMock()
        response.read.return_value = body
        response.__enter__.return_value = response
        return response

    def test_success(self) -> None:
        response = self._response(b'{"info": {"version": "2024.2.0"}}')
        with patch(f"{MODULE}.urllib.request.urlopen", return_value=response):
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
    def test_network_failures(self, error: Exception) -> None:
        with patch(f"{MODULE}.urllib.request.urlopen", side_effect=error):
            assert fetch_latest_version() is None

    @pytest.mark.parametrize(
        "body", [b"not json", b"{}", b'{"info": null}', b'{"info": {"version": 1}}']
    )
    def test_bad_payload(self, body: bytes) -> None:
        with patch(f"{MODULE}.urllib.request.urlopen", return_value=self._response(body)):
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


# ── installing ─────────────────────────────────────────────────────────────


class TestInstallLatest:
    @pytest.mark.usefixtures("venv")
    def test_venv_upgrades_in_place(self) -> None:
        with patch(f"{MODULE}.subprocess.run", return_value=_completed()) as run:
            ok, message = install_latest_yt_dlp()
        assert ok is True
        assert "successful" in message.lower()
        command = run.call_args[0][0]
        assert command[:4] == [sys.executable, "-m", "pip", "install"]
        assert "yt-dlp" in command
        assert "--user" not in command

    @pytest.mark.usefixtures("no_venv")
    def test_outside_venv_installs_for_user(self) -> None:
        with patch(f"{MODULE}.subprocess.run", return_value=_completed()) as run:
            ok, _ = install_latest_yt_dlp()
        assert ok is True
        assert "--user" in run.call_args[0][0]

    @pytest.mark.usefixtures("venv")
    def test_failure_reports_last_stderr_line(self) -> None:
        completed = _completed(1, "noise\nERROR: no matching distribution\n\n")
        with patch(f"{MODULE}.subprocess.run", return_value=completed):
            assert install_latest_yt_dlp() == (
                False,
                "Update failed: ERROR: no matching distribution",
            )

    @pytest.mark.usefixtures("venv")
    def test_failure_without_stderr(self) -> None:
        with patch(f"{MODULE}.subprocess.run", return_value=_completed(2)):
            assert "code 2" in install_latest_yt_dlp()[1]

    @pytest.mark.usefixtures("venv")
    def test_timeout(self) -> None:
        error = subprocess.TimeoutExpired(cmd=["pip"], timeout=30)
        with patch(f"{MODULE}.subprocess.run", side_effect=error):
            assert install_latest_yt_dlp() == (False, "Update failed: timed out.")

    @pytest.mark.usefixtures("venv")
    def test_os_error(self) -> None:
        with patch(f"{MODULE}.subprocess.run", side_effect=OSError("permission denied")):
            assert "permission denied" in install_latest_yt_dlp()[1]

    def test_frozen_app_refuses(self) -> None:
        with (
            patch(f"{MODULE}.sys.frozen", True, create=True),
            patch(f"{MODULE}.subprocess.run") as run,
        ):
            ok, message = install_latest_yt_dlp()
        assert ok is False
        assert "standalone" in message
        run.assert_not_called()

    def test_timeout_passed_to_pip(self) -> None:
        with patch(f"{MODULE}.subprocess.run", return_value=_completed()) as run:
            install_latest_yt_dlp(timeout=42)
        assert run.call_args.kwargs["timeout"] == 42

    def test_update_yt_dlp_returns_message(self) -> None:
        with patch(f"{MODULE}.install_latest_yt_dlp", return_value=(True, "ok!")):
            assert update_yt_dlp() == "ok!"


# ── auto_update ────────────────────────────────────────────────────────────


class TestAutoUpdate:
    def test_up_to_date_does_not_run_pip(self) -> None:
        with (
            patch(f"{MODULE}.get_current_version", return_value="2026.12.12"),
            patch(f"{MODULE}.fetch_latest_version", return_value="2026.12.12"),
            patch(f"{MODULE}.install_latest_yt_dlp") as install,
        ):
            outcome = auto_update()
        install.assert_not_called()
        assert outcome == UpdateOutcome("2026.12.12", "2026.12.12", message=outcome.message)
        assert "up to date" in outcome.message
        assert not outcome.error

    def test_installs_newer_version(self) -> None:
        statuses: list[str] = []
        with (
            patch(f"{MODULE}.get_current_version", side_effect=["2026.3.17", "2026.12.12"]),
            patch(f"{MODULE}.fetch_latest_version", return_value="2026.12.12"),
            patch(f"{MODULE}.install_latest_yt_dlp", return_value=(True, "ok")) as install,
        ):
            outcome = auto_update(on_status=statuses.append, timeout=60)
        install.assert_called_once_with(timeout=60)
        assert outcome.updated is True
        assert outcome.current == "2026.12.12"
        assert outcome.message == "yt-dlp updated: 2026.3.17 → 2026.12.12."
        assert statuses == [
            "Checking for yt-dlp updates…",
            "Updating yt-dlp 2026.3.17 → 2026.12.12…",
        ]

    def test_installed_but_not_visible_until_restart(self) -> None:
        with (
            patch(f"{MODULE}.get_current_version", side_effect=["2026.3.17", "2026.3.17"]),
            patch(f"{MODULE}.fetch_latest_version", return_value="2026.12.12"),
            patch(f"{MODULE}.install_latest_yt_dlp", return_value=(True, "ok")),
        ):
            outcome = auto_update()
        assert outcome.updated is True
        assert outcome.current == "2026.3.17"
        assert "next time" in outcome.message

    def test_pip_failure_is_reported_not_raised(self) -> None:
        with (
            patch(f"{MODULE}.get_current_version", return_value="2026.3.17"),
            patch(f"{MODULE}.fetch_latest_version", return_value="2026.12.12"),
            patch(f"{MODULE}.install_latest_yt_dlp", return_value=(False, "Update failed: x")),
        ):
            outcome = auto_update()
        assert outcome.error is True
        assert outcome.updated is False
        assert outcome.current == "2026.3.17"
        assert outcome.message == "Update failed: x"

    def test_offline(self) -> None:
        with (
            patch(f"{MODULE}.get_current_version", return_value="2026.3.17"),
            patch(f"{MODULE}.fetch_latest_version", return_value=None),
            patch(f"{MODULE}.install_latest_yt_dlp") as install,
        ):
            outcome = auto_update()
        install.assert_not_called()
        assert outcome.error is True
        assert outcome.latest is None
        assert "offline" in outcome.message

    def test_disabled_by_env_var(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(AUTO_UPDATE_DISABLE_ENV, "1")
        with patch(f"{MODULE}.fetch_latest_version") as fetch:
            outcome = auto_update()
        fetch.assert_not_called()
        assert "turned off" in outcome.message
        assert not outcome.error

    def test_skipped_when_frozen(self) -> None:
        with (
            patch(f"{MODULE}.sys.frozen", True, create=True),
            patch(f"{MODULE}.fetch_latest_version") as fetch,
        ):
            outcome = auto_update()
        fetch.assert_not_called()
        assert "standalone" in outcome.message


class TestImportIsolation:
    def test_launcher_and_updater_do_not_import_yt_dlp(self) -> None:
        """The update must run before yt_dlp is loaded, or it only applies after a restart."""
        code = (
            "import sys, yt_dlp_script.launcher, yt_dlp_script.updater; "
            "print(sorted(m for m in sys.modules if m == 'yt_dlp' or m.startswith('yt_dlp.')))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=True, timeout=60
        )
        assert result.stdout.strip() == "[]"
