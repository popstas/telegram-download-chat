"""Every download path completes articles (synthetic fixtures).

Paths: main ``download_chat`` (also ``--unread``, ``--subchat`` and MCP), the
partial file it writes, outside-window citations, channel comments, and
``save_messages`` for dicts that skipped the live step (resume).
"""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telethon.tl import types as t
from telethon.tl.functions.messages import (
    GetHistoryRequest,
    GetRepliesRequest,
    GetRichMessageRequest,
)

from telegram_download_chat.core import TelegramChatDownloader
from telegram_download_chat.core.citations import fetch_cited_messages
from telegram_download_chat.core.comments import download_post_comments

PEER = t.PeerChannel(channel_id=1)
DATE = datetime(2026, 12, 20, tzinfo=timezone.utc)
FULL_TEXT = "# Title\n\npreview\n\nthe rest"


def P(text):
    return t.TextPlain(text=text)


def body(*paras, part=False):
    blocks = [t.PageBlockHeading1(text=P("Title"))]
    blocks += [t.PageBlockParagraph(text=P(x)) for x in paras]
    return t.RichMessage(blocks=blocks, photos=[], documents=[], part=part)


def article(msg_id, part=True, **kw):
    rich = body("preview", part=True) if part else body("preview", "the rest")
    return t.Message(
        id=msg_id, peer_id=PEER, date=DATE, message="", rich_message=rich, **kw
    )


def plain(msg_id, text="hello"):
    return t.Message(id=msg_id, peer_id=PEER, date=DATE, message=text)


def rich_reply(request):
    return SimpleNamespace(
        messages=[
            t.Message(
                id=request.id,
                peer_id=PEER,
                date=DATE,
                message="",
                rich_message=body("preview", "the rest"),
            )
        ]
    )


def _downloader():
    d = TelegramChatDownloader()
    d.logger = MagicMock()
    d.get_entity = AsyncMock(return_value=PEER)
    return d


def _history_client(pages):
    rich_requests = []

    async def call(request):
        if isinstance(request, GetRichMessageRequest):
            rich_requests.append(request)
            return rich_reply(request)
        assert isinstance(request, (GetHistoryRequest, GetRepliesRequest))
        return SimpleNamespace(messages=pages.pop(0) if pages else [])

    client = MagicMock(side_effect=call)
    client.rich_requests = rich_requests
    return client


@pytest.mark.asyncio
async def test_download_chat_completes_articles_before_partial_save(tmp_path):
    d = _downloader()
    d.client = _history_client([[article(11), plain(10)], []])
    out = tmp_path / "chat" / "messages.json"

    result = await d.download_chat("chat", output_file=str(out), silent=True)

    by_id = {m.id: m for m in result}
    assert by_id[11].message == FULL_TEXT
    assert by_id[10].message == "hello"
    assert [r.id for r in d.client.rich_requests] == [11]
    partial = d.get_temp_file_path(out).read_text(encoding="utf-8")
    assert "the rest" in partial


@pytest.mark.asyncio
async def test_mcp_fetch_messages_returns_article_text():
    pytest.importorskip("mcp.server.fastmcp")
    from telegram_download_chat.mcp.server import _fetch_messages

    d = _downloader()
    d.client = _history_client([[article(11)], []])
    d._get_user_display_name = AsyncMock(return_value="u")

    msgs = await _fetch_messages(
        d,
        "chat",
        datetime(2026, 12, 1, tzinfo=timezone.utc),
        datetime(2026, 12, 31, tzinfo=timezone.utc),
        10,
    )
    assert msgs[0]["text"] == FULL_TEXT


@pytest.mark.asyncio
async def test_cited_articles_are_completed():
    cited = article(7)

    async def call(request):
        return rich_reply(request)

    client = MagicMock(side_effect=call)
    client.get_messages = AsyncMock(return_value=[cited])
    downloader = SimpleNamespace(client=client, logger=MagicMock())
    replying = plain(8)
    replying.reply_to = t.MessageReplyHeader(reply_to_msg_id=7)

    fetched = await fetch_cited_messages(downloader, PEER, [replying], silent=True)

    assert fetched[0].message == FULL_TEXT


@pytest.mark.asyncio
async def test_comment_articles_are_completed():
    root = t.Message(
        id=900,
        peer_id=PEER,
        date=DATE,
        message="",
        fwd_from=t.MessageFwdHeader(date=DATE, channel_post=5),
    )
    comment = article(901, reply_to=t.MessageReplyHeader(reply_to_msg_id=900))

    class _Iter:
        def __init__(self, items):
            self.items = list(items)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop(0)

    async def call(request):
        return rich_reply(request)

    d = _downloader()
    client = MagicMock(side_effect=call)
    client.iter_messages = MagicMock(side_effect=lambda e: _Iter([comment, root]))
    d.client = client

    comments = await download_post_comments(d, 99, [5], silent=True)

    assert comments[0]["message"] == FULL_TEXT
    assert comments[0]["comment_of"] == 5


@pytest.mark.asyncio
async def test_save_messages_marks_articles_and_fills_resumed_dicts(tmp_path):
    d = _downloader()
    d.client = None
    live = article(12, part=False)
    live.message = FULL_TEXT
    resumed = article(11, part=True).to_dict()
    resumed["date"] = DATE.isoformat()
    out = tmp_path / "chat" / "messages.json"

    await d.save_messages([resumed, live, plain(10).to_dict()], str(out))

    saved = {m["id"]: m for m in json.loads(out.read_text(encoding="utf-8"))}
    assert saved[12]["rich"] is True and "rich_partial" not in saved[12]
    assert saved[11]["rich"] is True and saved[11]["rich_partial"] is True
    assert saved[11]["message"].startswith("# Title\n\npreview\n\n[…truncated")
    assert "rich" not in saved[10]
    txt = out.with_suffix(".txt").read_text(encoding="utf-8")
    assert "# Title" in txt and "the rest" in txt


@pytest.mark.asyncio
async def test_thread_root_article_is_completed():
    d = _downloader()
    client = _history_client([[plain(12)], []])
    client.get_messages = AsyncMock(return_value=article(11))
    d.client = client

    result = await d.download_chat("chat", save_partial=False, silent=True, reply_to=11)

    root = next(m for m in result if m.id == 11)
    assert root.message == FULL_TEXT


@pytest.mark.asyncio
async def test_comments_without_articles_do_not_resolve_entity_again():
    root = t.Message(
        id=900,
        peer_id=PEER,
        date=DATE,
        message="",
        fwd_from=t.MessageFwdHeader(date=DATE, channel_post=5),
    )
    comment = plain(901)
    comment.reply_to = t.MessageReplyHeader(reply_to_msg_id=900)

    class _Iter:
        def __init__(self, items):
            self.items = list(items)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.items:
                raise StopAsyncIteration
            return self.items.pop(0)

    d = _downloader()
    d.client = MagicMock()
    d.client.iter_messages = MagicMock(side_effect=lambda e: _Iter([comment, root]))

    comments = await download_post_comments(d, 99, [5], silent=True)

    assert comments[0]["message"] == "hello"
    assert d.get_entity.await_count == 1
