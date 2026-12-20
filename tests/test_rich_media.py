"""Article photos under ``--media`` (synthetic fixtures)."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from telethon.tl import types as t

from telegram_download_chat.core import TelegramChatDownloader
from telegram_download_chat.core.comments import download_post_comments

PEER = t.PeerChannel(channel_id=1)
DATE = datetime(2026, 12, 20, tzinfo=timezone.utc)


def P(text):
    return t.TextPlain(text=text)


def photo(pid):
    return t.Photo(
        id=pid,
        access_hash=1,
        file_reference=b"",
        date=DATE,
        sizes=[t.PhotoSize(type="x", w=10, h=10, size=100)],
        dc_id=2,
    )


def article(msg_id=10, pids=(7, 8), **kw):
    blocks = [t.PageBlockParagraph(text=P("intro"))]
    blocks += [
        t.PageBlockPhoto(photo_id=p, caption=t.PageCaption(text=P(""), credit=P("")))
        for p in pids
    ]
    rich = t.RichMessage(
        blocks=blocks, photos=[photo(p) for p in pids], documents=[], part=False
    )
    return t.Message(
        id=msg_id, peer_id=PEER, date=DATE, message="intro", rich_message=rich, **kw
    )


def _downloader(failing=()):
    d = TelegramChatDownloader()
    d.logger = MagicMock()
    d.client = MagicMock()
    d._premium_checked = True
    d._is_premium = False
    d._fast_dl_settings = (False, 1, 0)
    events = []
    d._progress_sink = events.append
    d.events = events

    async def binary(message, media, download_to, message_id):
        if media.photo.id in failing:
            raise OSError("boom")
        download_to.write_bytes(b"jpg")
        return download_to

    d._download_binary_media = AsyncMock(side_effect=binary)
    return d


@pytest.mark.asyncio
async def test_download_all_media_fetches_article_photos(tmp_path):
    d = _downloader()
    results = await d.download_all_media([article()], tmp_path)

    assert results == {}
    assert d._rich_downloads == {"10": {"7": "images/10_7.jpg", "8": "images/10_8.jpg"}}
    assert (tmp_path / "images" / "10_7.jpg").exists()
    media_events = [e for e in d.events if e.get("type") == "media"]
    assert media_events[-1]["total"] == 2


@pytest.mark.asyncio
async def test_save_messages_records_only_downloaded_photos(tmp_path):
    d = _downloader(failing={8})
    out = tmp_path / "chat" / "messages.json"

    await d.save_messages([article()], str(out), download_media=True)

    saved = json.loads(out.read_text(encoding="utf-8"))[0]
    assert saved["rich_attachments"] == {"7": "images/10_7.jpg"}
    assert ("10", False) in d._media_failures


@pytest.mark.asyncio
async def test_save_messages_without_media_has_no_rich_attachments(tmp_path):
    d = _downloader()
    out = tmp_path / "chat" / "messages.json"

    await d.save_messages([article()], str(out))

    saved = json.loads(out.read_text(encoding="utf-8"))[0]
    assert "rich_attachments" not in saved
    d._download_binary_media.assert_not_awaited()


@pytest.mark.asyncio
async def test_resumed_dict_keeps_existing_photo_files_only(tmp_path):
    d = _downloader()
    out = tmp_path / "chat" / "messages.json"
    images = out.parent / "attachments" / "images"
    images.mkdir(parents=True)
    (images / "10_7.jpg").write_bytes(b"jpg")
    resumed = article().to_dict()
    resumed["date"] = DATE.isoformat()
    resumed["rich_attachments"] = {"7": "images/10_7.jpg", "8": "images/10_8.jpg"}

    await d.save_messages([resumed], str(out), download_media=True)

    saved = json.loads(out.read_text(encoding="utf-8"))[0]
    assert saved["rich_attachments"] == {"7": "images/10_7.jpg"}


@pytest.mark.asyncio
async def test_comment_article_photos_are_downloaded(tmp_path):
    root = t.Message(
        id=900,
        peer_id=PEER,
        date=DATE,
        message="",
        fwd_from=t.MessageFwdHeader(date=DATE, channel_post=5),
    )
    comment = article(
        901, pids=(7,), reply_to=t.MessageReplyHeader(reply_to_msg_id=900)
    )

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
    d.client.iter_messages = MagicMock(side_effect=lambda e: _Iter([comment, root]))
    d.get_entity = AsyncMock(return_value=PEER)

    comments = await download_post_comments(
        d,
        99,
        [5],
        silent=True,
        download_media=True,
        attachments_dir=tmp_path / "attachments",
    )

    assert comments[0]["rich_attachments"] == {"7": "images/901_7.jpg"}
    assert (tmp_path / "attachments" / "images" / "901_7.jpg").exists()


@pytest.mark.asyncio
async def test_downloaded_count_log_includes_article_photos(tmp_path):
    d = _downloader()
    plain_photo = t.Message(
        id=3,
        peer_id=PEER,
        date=DATE,
        message="",
        media=t.MessageMediaPhoto(photo=photo(5)),
    )

    await d.download_all_media([plain_photo, article()], tmp_path)

    logged = [c.args[0] for c in d.logger.info.call_args_list if c.args]
    assert f"Downloaded 3 media files to {tmp_path}" in logged
