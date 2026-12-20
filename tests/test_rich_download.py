"""Completing Telegram articles at download time (synthetic fixtures)."""

import logging
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from telethon.errors import FloodWaitError, RPCError
from telethon.tl import types as t
from telethon.tl.functions.messages import GetRichMessageRequest

from telegram_download_chat.core.rich import (
    complete_rich_messages,
    rich_photo_messages,
    stamp_rich_dict,
)
from telegram_download_chat.core.rich_render import RICH_PARTIAL_MARKER

PEER = t.PeerUser(user_id=42)
DATE = datetime(2026, 12, 20, tzinfo=timezone.utc)


def P(text):
    return t.TextPlain(text=text)


def rich(*texts, part=False, photos=()):
    blocks = [t.PageBlockHeading1(text=P(texts[0]))]
    blocks += [t.PageBlockParagraph(text=P(x)) for x in texts[1:]]
    return t.RichMessage(blocks=blocks, photos=list(photos), documents=[], part=part)


def article(msg_id=10, body=None, message=""):
    return t.Message(
        id=msg_id,
        peer_id=PEER,
        date=DATE,
        message=message,
        rich_message=body if body is not None else rich("Title", "preview", part=True),
    )


def photo(pid):
    return t.Photo(
        id=pid,
        access_hash=1,
        file_reference=b"",
        date=DATE,
        sizes=[t.PhotoSize(type="x", w=10, h=10, size=100)],
        dc_id=2,
    )


class FakeClient:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    async def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def full_reply(msg_id, body):
    # messages.Messages gained fields across layers; the code reads only .messages.
    return SimpleNamespace(
        messages=[
            t.Message(id=msg_id, peer_id=PEER, date=DATE, message="", rich_message=body)
        ]
    )


@pytest.mark.asyncio
async def test_part_preview_is_replaced_by_full_body():
    msg = article()
    client = FakeClient(full_reply(10, rich("Title", "preview", "rest of the article")))
    await complete_rich_messages(client, PEER, [msg])
    req = client.requests[0]
    assert isinstance(req, GetRichMessageRequest)
    assert req.peer == PEER and req.id == 10
    assert not msg.rich_message.part
    assert msg.message == "# Title\n\npreview\n\nrest of the article"


@pytest.mark.asyncio
async def test_failed_fetch_keeps_preview_with_marker(caplog):
    msg = article()
    client = FakeClient(RPCError(None, "boom", 400))
    with caplog.at_level(logging.WARNING):
        await complete_rich_messages(client, PEER, [msg], logging.getLogger("t"))
    assert msg.rich_message.part
    assert msg.message == f"# Title\n\npreview\n\n{RICH_PARTIAL_MARKER}"
    assert "preview" in caplog.text
    stamped = stamp_rich_dict(msg.to_dict())
    assert stamped["rich"] is True and stamped["rich_partial"] is True
    assert stamped["message"] == msg.message


@pytest.mark.asyncio
async def test_flood_wait_sleeps_and_retries(monkeypatch):
    slept = []

    async def fake_sleep(sec):
        slept.append(sec)

    monkeypatch.setattr("telegram_download_chat.core.rich.asyncio.sleep", fake_sleep)
    msg = article()
    client = FakeClient(FloodWaitError(None, 5), full_reply(10, rich("Title", "full")))
    await complete_rich_messages(client, PEER, [msg])
    assert slept == [6]
    assert msg.message == "# Title\n\nfull"


@pytest.mark.asyncio
async def test_stop_during_flood_wait_keeps_preview(monkeypatch):
    async def fake_sleep(sec):
        pass

    monkeypatch.setattr("telegram_download_chat.core.rich.asyncio.sleep", fake_sleep)
    msg = article()
    client = FakeClient(FloodWaitError(None, 5), full_reply(10, rich("Title", "full")))
    await complete_rich_messages(client, PEER, [msg], should_stop=lambda: True)
    assert msg.rich_message.part
    assert msg.message.endswith(RICH_PARTIAL_MARKER)


@pytest.mark.asyncio
async def test_complete_article_needs_no_request_and_is_idempotent():
    msg = article(body=rich("Title", "all"))
    client = FakeClient()
    await complete_rich_messages(client, PEER, [msg])
    await complete_rich_messages(client, PEER, [msg])
    assert client.requests == []
    assert msg.message == "# Title\n\nall"


@pytest.mark.asyncio
async def test_ordinary_and_mock_messages_untouched():
    plain = t.Message(id=1, peer_id=PEER, date=DATE, message="hello")
    mock = MagicMock()
    mock.message = ""
    client = FakeClient()
    await complete_rich_messages(client, PEER, [plain, mock, {"id": 3}])
    assert client.requests == []
    assert plain.message == "hello"
    assert mock.message == ""


@pytest.mark.asyncio
async def test_article_with_text_keeps_its_text():
    msg = article(body=rich("Title", "x"), message="server text")
    await complete_rich_messages(FakeClient(), PEER, [msg])
    assert msg.message == "server text"
    d = stamp_rich_dict(msg.to_dict())
    assert d["message"] == "server text" and d["rich"] is True
    assert "rich_partial" not in d


def test_stamp_fills_empty_dict_message():
    d = article(body=rich("Title", "body")).to_dict()
    assert d["message"] == ""
    out = stamp_rich_dict(d)
    assert out["message"] == "# Title\n\nbody"
    assert out["rich"] is True


def test_stamp_leaves_ordinary_dict_alone():
    d = {"id": 1, "message": "", "rich_message": None}
    assert stamp_rich_dict(dict(d)) == d
    d2 = {"id": 2, "message": "x"}
    assert stamp_rich_dict(dict(d2)) == d2


def test_stamp_empty_article():
    d = article(body=t.RichMessage(blocks=[], photos=[], documents=[])).to_dict()
    out = stamp_rich_dict(d)
    assert out["rich"] is True and out["message"] == ""


def test_rich_photo_messages_builds_synthetic_photo_messages():
    from telegram_download_chat.core.media import MediaMixin

    msg = article(body=rich("T", photos=[photo(7), photo(8), t.PhotoEmpty(id=9)]))
    jobs = rich_photo_messages(msg)
    assert [pid for pid, _ in jobs] == ["7", "8"]
    pid, synth = jobs[0]
    assert synth.id == 10 and isinstance(synth.media, t.MessageMediaPhoto)
    assert MediaMixin().get_filename(synth.media) == "7.jpg"


def test_rich_photo_messages_ignores_non_articles():
    assert (
        rich_photo_messages(t.Message(id=1, peer_id=PEER, date=DATE, message="x")) == []
    )
    assert rich_photo_messages(MagicMock()) == []
    assert rich_photo_messages({"id": 1}) == []
