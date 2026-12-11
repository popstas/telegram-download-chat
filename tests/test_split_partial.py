"""``--split`` must not leave the download's ``.part`` behind.

Split saves only per-period files, so no ``messages.json`` gives a resume cursor.
A leftover ``.part`` made the next run walk back from the oldest message and
never fetch the new ones.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from telegram_download_chat.cli import commands
from telegram_download_chat.cli.arguments import CLIOptions
from telegram_download_chat.core import TelegramChatDownloader


def _make_downloader(chat_ids):
    downloader = TelegramChatDownloader()
    downloader.client = AsyncMock()
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=1, forum=False))
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")

    async def download_chat(output_file, since_id=None, **_):
        # Like the real one: an existing .part means an interrupted download,
        # so continue backwards from its oldest message.
        path = commands.Path(output_file)
        loaded, oldest = downloader._load_partial_messages(path)
        offset = oldest if loaded and since_id is None else 0
        have = {m["id"] for m in loaded}
        new = [
            {"id": i, "date": "2025-01-01T00:00:00+00:00", "message": str(i)}
            for i in reversed(chat_ids)
            if i not in have and (not offset or i < offset)
        ]
        messages = loaded + new
        downloader._save_partial_messages(messages, path)
        return messages

    downloader.download_chat = download_chat
    return downloader


async def test_second_split_run_downloads_new_messages(tmp_path, monkeypatch):
    monkeypatch.setattr(
        commands, "fetch_outside_window_citations", AsyncMock(return_value=[])
    )
    args = CLIOptions(chat="chat", chats=["chat"], split="month")

    async def run(chat_ids):
        downloader = _make_downloader(chat_ids)
        return await commands.process_chat_download(downloader, "chat", args, tmp_path)

    assert (await run([1, 2, 3]))["messages"] == 3
    assert (await run([1, 2, 3, 4, 5]))["messages"] == 5
    assert not list((tmp_path / "chat").glob("*.part*"))
