"""``--keywords`` must not replace the chat's full export with the matches."""

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from telegram_download_chat.cli import commands
from telegram_download_chat.cli.arguments import CLIOptions
from telegram_download_chat.core import TelegramChatDownloader


def _msg(msg_id, text):
    return {"id": msg_id, "date": "2025-01-01T00:00:00+00:00", "message": text}


HISTORY = [_msg(1, "hello"), _msg(2, "invoice one"), _msg(3, "bye")]


def _ids(path):
    return [m["id"] for m in json.loads(path.read_text(encoding="utf-8"))]


@pytest.fixture
def chat(tmp_path, monkeypatch):
    """A chat with a full export on disk and one new matching message."""
    downloader = TelegramChatDownloader()
    downloader.client = AsyncMock()
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=1, forum=False))
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")
    monkeypatch.setattr(
        commands, "fetch_outside_window_citations", AsyncMock(return_value=[])
    )

    async def download_chat(output_file, **_):
        new = [_msg(4, "Invoice two")]
        downloader._save_partial_messages(new, commands.Path(output_file))
        return new

    downloader.download_chat = AsyncMock(side_effect=download_chat)
    full = tmp_path / "chat" / "messages.json"
    full.parent.mkdir()
    full.write_text(json.dumps(HISTORY), encoding="utf-8")

    async def run(**options):
        args = CLIOptions(chat="chat", chats=["chat"], **options)
        return await commands.download(downloader, args, tmp_path)

    run.full = full
    run.partial = downloader.get_temp_file_path(full)
    return run


async def test_matches_go_to_their_own_file(chat):
    result = await chat(keywords="invoice")

    matches = chat.full.with_name("messages_keywords.json")
    assert _ids(chat.full) == [1, 2, 3]
    assert _ids(matches) == [2, 4]
    assert result["result_json"] == str(matches)
    assert result["result_txt"] == str(matches.with_suffix(".txt"))
    # A leftover .part would make the next full download resume from it.
    assert not chat.partial.exists()


async def test_no_matches_keep_the_export_and_drop_the_partial(chat):
    result = await chat(keywords="absent")

    assert result["messages"] == 0
    assert _ids(chat.full) == [1, 2, 3]
    assert not chat.partial.exists()


async def test_explicit_output_is_used_as_given(chat, tmp_path):
    output = tmp_path / "found.json"
    result = await chat(keywords="invoice", output=str(output))

    assert result["result_json"] == str(output)
    assert _ids(output) == [4]
    assert _ids(chat.full) == [1, 2, 3]


async def test_split_by_topic_keeps_the_topic_exports(chat, monkeypatch):
    monkeypatch.setattr(commands, "fetch_forum_topics", AsyncMock(return_value={}))
    topic_dir = chat.full.parent / commands.GENERAL_KEY
    topic_dir.mkdir()
    topic_full = topic_dir / "messages.json"
    topic_full.write_text(json.dumps(HISTORY), encoding="utf-8")

    result = await chat(keywords="invoice", split="topics", export_html=True)

    matches = topic_dir / "messages_keywords.json"
    assert _ids(topic_full) == [1, 2, 3]
    assert _ids(matches) == [2, 4]
    assert result["result_json"] == [str(matches)]
    assert result["result_html"] == [str(matches.with_suffix(".html"))]
