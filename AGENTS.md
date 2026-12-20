# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Telegram Download Chat is a Python CLI utility that downloads and analyzes Telegram chat history. It provides both command-line and GUI interfaces for downloading messages from chats, groups, channels, or archived exports and saving them in JSON/TXT formats.

### Key Components

- **Core Engine** (`core/` package): Contains `TelegramChatDownloader` plus helper modules (`auth`, `config`, `download`, `entities`, `media`, `messages`, `context`, `render`, `progress`, `comments`, `citations`, `reactions`, `update_checker`) built on Telethon
- **CLI Interface** (`cli/` package): Command-line interface with argument parsing and async message processing
- **GUI Interface** (`gui/` package): PySide6-based graphical interface with threading for async operations
- **MCP Server** (`mcp/` package): Model Context Protocol server exposing Telegram chat tools for AI assistants
- **Configuration** (`paths.py`): Handles config file management and application directories

### Architecture

The application follows a modular design:
1. **Configuration Layer**: YAML-based config with API credentials and user settings
2. **Telegram Client Layer**: Telethon wrapper for authenticated API communication
3. **Processing Layer**: Message filtering, date splitting, format conversion
4. **Interface Layer**: CLI and GUI frontends sharing the same core functionality

## Working rules

- Solve the task with the smallest complete change: reuse existing code first, then the standard library, and only then write new code. Once the fix is ready and verified, stop.
- Known failures, do not touch or investigate: `mypy src/` reports 298 errors in 35 files (not run in CI).
- `skills/telegram-download-chat/SKILL.md` is the source for generated agent plugin files: after editing it, run `python scripts/gen_agent_plugins.py`, otherwise `tests/test_agent_plugins.py` fails.

## Rules by topic

Before working on a topic, read its file. Add new topic details there, not here.

| When the task touches | Read |
|---|---|
| Login, sessions, QR, 2FA, `connect()`, exit codes (`cli/login.py`, `core/auth*.py`, `core/qr_login.py`, `gui/auth/`): **mandatory before any edit** | `docs/rules/auth.md` |
| `--subchat`, `--split`, `--user`, date filters, `--media`, parallel download, `--unread` | `docs/rules/download-options.md` |
| `--comments*`, citations of messages outside the window | `docs/rules/comments.md` |
| `--stt`, transcripts and their cache | `docs/rules/stt.md` |
| Reactions: normalization, `--reactions`, HTML reaction filter | `docs/rules/reactions.md` |
| HTML or PDF export, rich messages (articles) | `docs/rules/export-formats.md` |
| GUI progress events, GUI styles | `docs/rules/gui-progress.md` |
| Update checker, in-app updater, PyInstaller, Windows build, installer | `docs/rules/windows-build.md` |
| Building the package, releasing a version | `docs/rules/release.md` |
| MCP server | `src/telegram_download_chat/mcp/AGENTS.md` |

## Development Commands

Use `.venv` virtual environment.

### Setup Development Environment
```bash
# Install in development mode with all dependencies
pip install -e ".[dev,gui]"

# Or install from requirements
pip install -r requirements.txt
```

### Testing
```bash
# Run tests
pytest

# Run tests with async support
pytest -v

# Run specific test
pytest tests/test_telegram_download_chat.py::TestClass::test_method

# Opt-in end-to-end export tests against a live Telegram group (skipped by default).
# Requires an authenticated session and membership in the test group.
TG_E2E=1 pytest -m e2e   # override the group via TG_E2E_GROUP
```

After export/render changes, save live e2e results to the repo's `./data` directory
(gitignored; the dir is kept via `data/.gitkeep`) rather than a path outside the repo.

### Code Quality
```bash
# Format code
black src/ tests/

# Sort imports
isort src/ tests/

# Type checking
mypy src/
```

### Running
```bash
# CLI mode
python -m telegram_download_chat username

# GUI mode  
python -m telegram_download_chat gui
# or
telegram-download-chat gui

# From source
python main.py  # Launches GUI by default
```

## Configuration

- Config file auto-created at OS-specific locations (see `paths.py`)
- Requires Telegram API credentials from https://my.telegram.org
- Example config in `config.example.yml`
- Supports optional proxy via `proxy_url` in config or `--proxy-url` CLI flag (socks5/socks4/http)
- GUI provides config editing interface

## Key Features to Understand

### Message Processing
- Downloads via Telethon's `iter_messages()` with pagination
- Supports resume from interruption using temporary files
- Can filter by date ranges, specific users, or message threads
- Outputs JSON (full metadata), TXT (human-readable), and optionally HTML/PDF formats
- Output is organized per-chat: `<chat_name>/messages.json`, `<chat_name>/messages.txt`, optionally `messages.html`/`messages.pdf`, and `<chat_name>/attachments/`
