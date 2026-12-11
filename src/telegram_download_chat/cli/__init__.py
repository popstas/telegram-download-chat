"""Command line interface for telegram-download-chat."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import signal
import sys
import tempfile
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, List

from telegram_download_chat.core import DownloaderContext, TelegramChatDownloader
from telegram_download_chat.core.auth_utils import ConfigurationError, NoSessionError
from telegram_download_chat.core.media import EXIT_MEDIA_FAILED

try:  # GUI is optional
    from telegram_download_chat.gui.main import main as gui_main
except ImportError:  # pragma: no cover - GUI optional
    gui_main = None
from telegram_download_chat.paths import (
    get_default_config_path,
    get_downloads_dir,
    get_relative_to_downloads_dir,
)

from . import commands
from .arguments import CLIOptions, parse_args, unread_conflict
from .commands import (
    analyze_keywords,
    filter_messages_by_subchat,
    split_messages_by_date,
)
from .login import ensure_session

_downloader_ctx: DownloaderContext | None = None


def setup_signal_handlers() -> None:
    """Register signal handlers for graceful shutdown."""
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)


def _signal_handler(sig, frame):
    """Handle termination signals and stop active downloads."""
    global _downloader_ctx
    if _downloader_ctx:
        try:
            loop = asyncio.get_running_loop()
            loop.call_soon_threadsafe(_downloader_ctx.stop)
        except RuntimeError:
            _downloader_ctx.stop()
    else:
        sys.exit(0)


def show_config(downloader: TelegramChatDownloader, config: str | None) -> int:
    """Display configuration file path and contents."""
    config_path = Path(config) if config else get_default_config_path()
    downloader.logger.info(f"Configuration file: {config_path}")
    if config_path.exists():
        downloader.logger.info("\nCurrent configuration:")
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                downloader.logger.info(f.read())
        except Exception as e:  # pragma: no cover - just logging
            downloader.logger.error(f"\nError reading config file: {e}")
    else:
        downloader.logger.info(
            "\nConfiguration file does not exist yet. It will be created on first run."
        )
    return 0


async def convert_json_to_txt(
    ctx: DownloaderContext,
    downloader: TelegramChatDownloader,
    args: CLIOptions,
    downloads_dir: Path,
) -> Dict[str, Any]:
    """Convert JSON file to TXT using :mod:`commands`."""
    async with ctx:
        return await commands.convert(downloader, args, downloads_dir)


async def download_folder(
    ctx: DownloaderContext,
    downloader: TelegramChatDownloader,
    args: CLIOptions,
    downloads_dir: Path,
) -> List[Dict[str, Any]]:
    """Download all chats from a folder."""
    async with ctx:
        return await commands.folder(downloader, args, downloads_dir)


async def download_chat(
    ctx: DownloaderContext,
    downloader: TelegramChatDownloader,
    args: CLIOptions,
    downloads_dir: Path,
) -> Dict[str, Any]:
    """Download a single chat."""
    async with ctx:
        return await commands.download(downloader, args, downloads_dir)


def exit_code(results: List[Any]) -> int:
    """1: a chat failed (wins); EXIT_MEDIA_FAILED: only some files are missing."""
    if not all(isinstance(r, dict) and "error" not in r for r in results):
        return 1
    return EXIT_MEDIA_FAILED if any(r.get("failed_media") for r in results) else 0


async def async_main() -> int:
    """Entry point for asynchronous CLI operations."""
    global _downloader_ctx
    args = parse_args()
    downloader = TelegramChatDownloader(config_path=args.config)
    if args.preset:
        presets = downloader.config.get("presets", [])
        preset_config = None
        if isinstance(presets, dict):
            preset_config = presets.get(args.preset)
        else:
            for p in presets:
                if p.get("name") == args.preset:
                    preset_config = p.get("args")
                    break
        if not preset_config:
            downloader.logger.error(f"Preset '{args.preset}' not found")
            return 1
        from telegram_download_chat.core.presets import apply_preset

        apply_preset(preset_config, args)
    error = unread_conflict(args)
    if error:
        downloader.logger.error(error)
        return 1
    if args.proxy_url:
        downloader.config.setdefault("settings", {})["proxy_url"] = args.proxy_url
    downloader._no_fast_download = bool(args.no_fast_download)

    ctx = DownloaderContext(downloader)
    _downloader_ctx = ctx

    try:
        if args.show_config:
            return show_config(downloader, args.config)

        if args.debug:
            downloader.logger.setLevel(logging.DEBUG)
            downloader.logger.debug("Debug logging enabled")

        if args.from_date is not None:
            try:
                datetime.strptime(args.from_date, "%Y-%m-%d")
            except ValueError:
                downloader.logger.error("Invalid date format for --max-date")
                return 1

        # --last-days takes priority over --min-date; compute until when last_days set
        if args.last_days is not None:
            base_str = args.from_date or datetime.utcnow().strftime("%Y-%m-%d")
            try:
                base_date = datetime.strptime(base_str, "%Y-%m-%d")
            except ValueError:
                downloader.logger.error("Invalid date format for --max-date")
                return 1
            # N days = base_date + (N-1) preceding days (inclusive)
            args.until = (
                base_date - timedelta(days=max(0, args.last_days - 1))
            ).strftime("%Y-%m-%d")

        chats = args.chats or ([args.chat] if args.chat else [])
        if not chats:
            downloader.logger.error("Chat identifier is required")
            return 1

        # A terminal may log in here; the GUI's stdin-less subprocess may not.
        # Reading a `.json` export back is offline, so it never asks.
        if any(not chat_id.endswith(".json") for chat_id in chats):
            if not await ensure_session(downloader):
                return 1

        stop_file = Path(tempfile.gettempdir()) / "telegram_download_stop.tmp"
        if inspect.iscoroutinefunction(downloader.set_stop_file):
            await downloader.set_stop_file(str(stop_file))
        else:
            downloader.set_stop_file(str(stop_file))

        downloads_dir = Path(
            downloader.config.get("settings", {}).get("save_path", get_downloads_dir())
        )
        downloads_dir.mkdir(parents=True, exist_ok=True)

        results = []
        for chat_id in chats:
            chat_args = replace(args, chat=chat_id, chats=[chat_id])

            if (
                chat_args.subchat
                and not chat_args.output
                and not chat_id.endswith(".json")
            ):
                downloader.logger.error(
                    "--subchat requires an existing JSON file as input"
                )
                return 1

            if chat_id.endswith(".json"):
                result = await convert_json_to_txt(
                    ctx, downloader, chat_args, downloads_dir
                )
            elif chat_id.startswith("folder:"):
                result = await download_folder(
                    ctx, downloader, chat_args, downloads_dir
                )
            else:
                result = await download_chat(ctx, downloader, chat_args, downloads_dir)

            results.append(result)

        flat_results = [i for r in results for i in (r if isinstance(r, list) else [r])]

        if args.results_json:
            print(json.dumps({"results": flat_results}, ensure_ascii=False, indent=2))

        for r in flat_results:
            if isinstance(r, dict) and r.get("failed_media"):
                downloader.logger.warning(commands.media_failure_warning(r))
        return exit_code(flat_results)

    except ConfigurationError:
        # prepare_client() already logged the message, which names
        # my.telegram.org and the config file; a traceback over it only buries
        # the instruction.
        return 1
    except NoSessionError:
        # connect() already logged how to log in; a stack trace on top of it
        # only hides the instruction (issue #91).
        return 1
    except Exception as e:  # pragma: no cover - just logging
        downloader.logger.exception(f"An error occurred: {e}")
        return 1
    finally:
        _downloader_ctx = None


def _reconfigure_utf8(stream) -> None:
    """Reconfigure a single text stream to UTF-8 in place, if it supports it."""
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is None:
        return
    try:
        reconfigure(encoding="utf-8", errors="replace")
    except (ValueError, OSError):  # pragma: no cover - detached/odd streams
        pass


def configure_console_utf8() -> None:
    """Force UTF-8 on the process's stdout/stderr.

    On Windows the default stdio encoding follows the locale codepage (e.g.
    cp1251), so log lines containing Cyrillic chat names are written as
    single-byte mojibake that the GUI — which reads the subprocess pipe as
    UTF-8 — renders as replacement characters. Reconfiguring in place keeps the
    existing stream objects valid (so the logging handler already bound to
    ``sys.stderr`` picks up the new encoding) while guaranteeing UTF-8 output.
    """
    _reconfigure_utf8(sys.stdout)
    _reconfigure_utf8(sys.stderr)


def main() -> int:
    """Synchronous entry point for the CLI."""
    configure_console_utf8()
    setup_signal_handlers()
    if len(sys.argv) >= 2 and sys.argv[1] == "login":
        from .login import parse_login_args, run_login

        opts = parse_login_args(sys.argv[2:])
        return asyncio.run(
            run_login(
                qr=opts.qr,
                config=opts.config,
                debug=opts.debug,
                proxy_url=opts.proxy_url,
            )
        )

    if (len(sys.argv) >= 2 and sys.argv[1] == "gui") or len(sys.argv) == 1:
        if gui_main is not None:
            try:
                gui_main()
                return 0
            except Exception as e:  # pragma: no cover - GUI optional
                print(f"Error starting GUI: {e}", file=sys.stderr)
                print(e, file=sys.stderr)
                return 1
        else:
            print(
                "GUI dependencies not installed. Please install with: pip install 'telegram-download-chat[gui]'",
                file=sys.stderr,
            )
            return 1

    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        print("Operation cancelled by user", file=sys.stderr)
        return 1
    except Exception as e:  # pragma: no cover - just logging
        print(f"Unhandled exception: {e}", file=sys.stderr)
        return 1


__all__ = [
    "async_main",
    "main",
    "parse_args",
    "CLIOptions",
    "commands",
    "filter_messages_by_subchat",
    "analyze_keywords",
    "show_config",
    "convert_json_to_txt",
    "download_folder",
    "download_chat",
    "get_relative_to_downloads_dir",  # used in tests via commands
]
