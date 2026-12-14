# Project: yt_dlp_script

## Goal
Transform a monolithic YouTube downloader script into a modular, industry-standard Python project with clean architecture, tests, type checking, CI, and professional tooling. All code must demonstrate clean practices for employer showcase.

## Execution Preferences
- Write tests for every code change; use `pytest -v --cov=yt_dlp_script` and `python -m mypy src/ tests/` to verify.
- The `ruff` exe is blocked by Windows policy, but `python -m ruff check src/ tests/` and `python -m ruff format src/ tests/` work; run them before finishing.
- The project `.venv` lacks dev tools; use the system `python` (has pytest, mypy, ruff, customtkinter, yt-dlp).
- Package is installed in editable mode via `pip install -e .`.
- Python 3.11.9, customtkinter 5.2.2, yt-dlp 2026.3.17.
- Tests use mock strategy: bypass `__init__`, wire MagicMock widgets (see `tests/conftest.py`).

## Recent Work (Sessions 1-3)

### Session 1 — Initial Restructure
- Monolithic `downloader.py` → `src/yt_dlp_script/` package: `config.py`, `exceptions.py`, `utils.py`, `downloader.py`, `gui.py`, `__init__.py`, `__main__.py`.
- Fixed `PAD_X_DEFAULT` NameError bug (missing constant in `config.py`).
- Renamed `my_hook` → `_progress_hook`; dead code `check_for_updates()` removed.
- Separated `DownloadManager` (business logic) from `YTDLPDownloader` (GUI).
- Custom exceptions: `YTDLPError`, `ValidationError`, `FolderNotFoundError`, `FolderNotWritableError`, `DownloadCancelledError`.
- URL regex expanded with `music.`/`m.` subdomains, `/live/`, extra params.
- Cross-platform `outtmpl` via `Path(folder) / "%(title)s.%(ext)s"`.
- Fixed false completed-as-cancelled: removed `cancel_event.is_set()` check after successful download.
- Professional tooling: `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, `Makefile`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `LICENSE`.
- 89 tests across `test_utils.py`, `test_downloader.py`, `test_gui.py`.

### Session 2 — Playlist + Code Quality
- **Playlist support**: Added "Download entire playlist" checkbox. `build_options()` accepts `playlist=False` param; sets `noplaylist` and `ignoreerrors`. Threaded through GUI → manager. Test count: 90.
- **Fixed mypy**: Collection.abc `Iterator` for generator fixtures; `TYPE_CHECKING` import in conftest.
- **Refactored `_create_widgets`** (200-line monolith → 7 focused methods: `_create_url_section`, `_create_folder_section`, `_create_options_section`, `_create_checkboxes`, `_create_update_button`, `_create_action_buttons`, `_create_status_section`).
- **Removed dead imports** in `main()` (`logging`, `sys` — already at top level; added `sys` to top).
- **Fixed Makefile**: Cross-platform `clean` target (`$(OS)` conditional); `ci` now includes `format-check`.
- **Fixed critical issues**:
  - `get_current_version()`: `except PackageNotFoundError` instead of bare `Exception`.
  - `fetch_latest_version()`: `except (URLError, JSONDecodeError, KeyError)` instead of bare `Exception`.
  - `update_yt_dlp()`: venv guard (`sys.prefix != sys.base_prefix`) + specific `except` clauses (`TimeoutExpired`, `CalledProcessError`, `OSError`).
- **Added 3 new tests**: `test_update_no_venv_returns_warning`, `test_update_timeout`, `test_update_os_error`. Total: 93 tests (utils coverage 99%).

### Session 3 — Bug Hunt + UX Overhaul
- **Bugs fixed**: cancel silently ignored in playlist mode (`DownloadCancelledError` now subclasses yt-dlp `DownloadCancelled`, which yt-dlp re-raises under `ignoreerrors`); `classify_error` matched "age" inside "page"/"message"; `format_eta` crashed on float ETA; ANSI codes leaked into UI; version check overwrote the download status; `fetch_latest_version` missed read timeouts; Enter key could double-start downloads; pure playlist URLs ignored the checkbox; partial playlist failures reported "complete"; cancel showed an error popup; no-FFmpeg still requested merged formats; `%` in folder broke outtmpl; files accepted as folders; `yt-dlp<2026` pin contradicted installed version.
- **Architecture**: `DownloadRequest` dataclass replaces 7 positional args; pure helpers (`build_format_selector`, `calculate_progress`, `describe_progress`, `classify_error`) are module-level; manager uses a lock (one download at a time); yt-dlp output routed through `_YtDlpLogger`.
- **Threading**: workers never touch Tk; they `_post()` callbacks to a `SimpleQueue` drained every 50 ms. Progress throttled to 10/s. `WM_DELETE_WINDOW` confirms quitting mid-download.
- **UX**: card layout (grid, resizable), Video/Audio-only segmented switch, Best quality, Opus/FLAC, Paste/Clear/Open buttons, inline validation errors, speed/ETA/stream/playlist-position status, saved preferences (`settings.py`, SSL bypass never saved), rotating log file in `~/.yt_dlp_script/`.
- CI was red (37 lint errors, 7 unformatted files); now clean. 250 tests, 100% coverage outside widget construction.

## Next Steps (Highest Impact First)

1. **Download queue** — multiple URL input, sequential processing, job tracking (queued → downloading → done/failed).
2. **Deno detection** — yt-dlp needs a JS runtime for YouTube; show its status in the footer like FFmpeg.
3. **PyInstaller `.exe`** — standalone distribution (`config.PROJECT_ROOT` already honours `sys._MEIPASS`; updater refuses when frozen).
4. **Pre-commit hooks** — run `pre-commit install`.
5. **CI badge** in README — once CI runs on GitHub.

## Project Layout
```
src/yt_dlp_script/
├── __init__.py          # Package marker
├── __main__.py          # Entry point
├── config.py            # Constants, colors, dimensions, defaults
├── exceptions.py        # Custom exception classes
├── settings.py          # Persisted user preferences (validated, atomic write)
├── utils.py             # Validation, FFmpeg, versions, formatting, logging, open_folder
├── downloader.py        # DownloadManager + DownloadRequest/Result + pure helpers
└── gui.py               # YTDLPDownloader — CustomTkinter GUI
tests/
├── conftest.py          # Fixture: bypass __init__, mock widgets
├── test_utils.py
├── test_downloader.py
├── test_settings.py
└── test_gui.py          # no display required
```

## Key Architectural Decisions
- `noplaylist: True` is default (checkbox to enable). Prevents accidental full-playlist downloads.
- GUI tests mock widgets: `__init__` patched, object via `__new__`, all widget attrs as `MagicMock`. Headless CI works.
- Download cancellation is best-effort (works during progress hook callbacks only).
- No `.env` support (no `python-dotenv` dep needed). FFmpeg overridable via `YTDLP_FFMPEG_EXECUTABLE` env var.
- `update_yt_dlp()` refuses to run outside a virtual environment.

## Commands
```bash
pytest -v --cov=yt_dlp_script          # Run all tests
python -m mypy src/ tests/              # Type check
make test                               # Tests
make lint                               # Ruff lint
make typecheck                          # mypy src/ tests/
make ci                                 # Full CI pipeline (lint + format-check + typecheck + test)
```

## Git Status
Session 3 changes are uncommitted on `main`.
