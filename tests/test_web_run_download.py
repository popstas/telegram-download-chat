"""The web form must honour --keywords and --split like the CLI does."""

import contextlib
import importlib
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

# CI does not install the optional ``web`` extra; the form only needs ``st`` mocked.
try:
    import streamlit  # noqa: F401
except ImportError:
    for name in ("streamlit", "streamlit.web", "streamlit.web.cli"):
        sys.modules[name] = MagicMock()

from telegram_download_chat.cli import commands  # noqa: E402
from telegram_download_chat.cli.arguments import CLIOptions  # noqa: E402
from telegram_download_chat.core import TelegramChatDownloader  # noqa: E402

# ``telegram_download_chat.web`` re-exports a ``main`` function that shadows the module.
web = importlib.import_module("telegram_download_chat.web.main")


def _msg(msg_id, date, text):
    return {"id": msg_id, "date": date, "message": text}


NEW = [
    _msg(1, "2025-01-05T00:00:00+00:00", "invoice one"),
    _msg(2, "2025-02-05T00:00:00+00:00", "hello"),
    _msg(3, "2025-02-06T00:00:00+00:00", "Invoice two"),
]


@pytest.fixture
def run(tmp_path, monkeypatch):
    downloader = TelegramChatDownloader()
    downloader.config = {"settings": {"save_path": str(tmp_path)}}
    downloader.client = AsyncMock()
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=1, forum=False))
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")
    downloader.download_chat = AsyncMock(return_value=NEW)
    monkeypatch.setattr(
        commands, "fetch_outside_window_citations", AsyncMock(return_value=[])
    )
    monkeypatch.setattr(web, "TelegramChatDownloader", lambda **_: downloader)
    monkeypatch.setattr(
        web, "DownloaderContext", lambda _d: contextlib.AsyncExitStack()
    )
    monkeypatch.setattr(web, "st", MagicMock())

    async def go(**options):
        options = CLIOptions(chat="chat", chats=["chat"], **options)
        return await web.run_download(options)

    go.tmp = tmp_path
    return go


async def test_keywords_are_applied(run):
    [txt] = await run(keywords="invoice")

    assert txt == run.tmp / "chat" / "messages_keywords.txt"
    text = txt.read_text(encoding="utf-8")
    assert "invoice one" in text and "Invoice two" in text and "hello" not in text


async def test_split_returns_every_file(run):
    txts = await run(split="month")

    assert sorted(p.name for p in txts) == [
        "messages_2025-01.txt",
        "messages_2025-02.txt",
    ]
    assert all(isinstance(p, Path) and p.exists() for p in txts)


async def test_no_keyword_matches_return_nothing(run):
    assert await run(keywords="absent") == []


async def test_error_is_shown(run, monkeypatch):
    error = AsyncMock(return_value={"chat_id": "chat", "error": "boom"})
    monkeypatch.setattr(web, "process_chat_download", error)

    assert await run() == []
    web.st.error.assert_called_once_with("boom")


async def test_failed_media_is_a_warning_and_the_files_are_still_returned(
    run, monkeypatch
):
    result = {
        "chat_id": "chat",
        "result_txt": "/tmp/chat/messages.txt",
        "result_json": "/tmp/chat/messages.json",
        "failed_media": [{"id": 1, "reason": "x"}, {"id": 2, "reason": "y"}],
    }
    monkeypatch.setattr(web, "process_chat_download", AsyncMock(return_value=result))

    assert await run() == [Path("/tmp/chat/messages.txt")]
    web.st.warning.assert_called_once()
    text = web.st.warning.call_args.args[0]
    assert "2 media file(s)" in text and "/tmp/chat/messages_retry.json" in text
    assert "Overwrite" not in text
    web.st.error.assert_not_called()
