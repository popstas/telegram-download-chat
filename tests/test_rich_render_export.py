"""Articles in the HTML and PDF exports (synthetic fixtures)."""

import struct
import zlib
from datetime import datetime, timezone

import pytest
from telethon.tl import types as t

from telegram_download_chat.core.render import RenderMixin
from telegram_download_chat.core.rich import stamp_rich_dict
from telegram_download_chat.core.rich_render import RICH_PARTIAL_MARKER

DATE = datetime(2026, 12, 20, tzinfo=timezone.utc)


def P(text):
    return t.TextPlain(text=text)


def _png(path, color=0):
    def chunk(kind, data):
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    raw = b"\x00" + bytes([color, 255, 0])
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def article_dict(blocks, rich_attachments=None, part=False, msg_id=1):
    msg = t.Message(
        id=msg_id,
        peer_id=t.PeerUser(user_id=5),
        date=DATE,
        message="",
        rich_message=t.RichMessage(blocks=blocks, photos=[], documents=[], part=part),
    )
    d = msg.to_dict()
    d["date"] = DATE.isoformat()
    d["rich_message"]["part"] = part
    stamp_rich_dict(d)
    if rich_attachments is not None:
        d["rich_attachments"] = rich_attachments
    return d


def para(text):
    return t.PageBlockParagraph(text=P(text))


def photo_block(pid, caption=""):
    return t.PageBlockPhoto(
        photo_id=pid, caption=t.PageCaption(text=P(caption), credit=P(""))
    )


def render(tmp_path, messages):
    out = tmp_path / "messages.html"
    RenderMixin().render_html(messages, out, tmp_path / "attachments", "t")
    return out.read_text(encoding="utf-8")


def test_html_image_between_text_chunks(tmp_path):
    _png(tmp_path / "attachments" / "images" / "1_7.jpg")
    d = article_dict(
        [para("Alpha text"), photo_block(7, "cap"), para("Omega text")],
        {"7": "images/1_7.jpg"},
    )
    html = render(tmp_path, [d])
    a = html.index("Alpha text")
    img = html.index('src="attachments/images/1_7.jpg"')
    b = html.index("Omega text")
    assert a < img < b
    assert "[photo: cap]" not in html


def test_html_photo_without_file_stays_placeholder(tmp_path):
    _png(tmp_path / "attachments" / "images" / "1_7.jpg")
    d = article_dict(
        [para("Alpha"), photo_block(7), photo_block(8, "lost"), para("Omega")],
        {"7": "images/1_7.jpg", "8": "images/1_8.jpg"},
    )
    html = render(tmp_path, [d])
    assert "1_7.jpg" in html
    assert "[photo: lost]" in html and "1_8.jpg" not in html


def test_html_traversal_path_is_placeholder(tmp_path):
    _png(tmp_path / "evil.jpg")
    d = article_dict([para("A"), photo_block(7, "x")], {"7": "../evil.jpg"})
    html = render(tmp_path, [d])
    assert "evil.jpg" not in html
    assert "[photo: x]" in html


def test_html_partial_article_with_image_keeps_marker(tmp_path):
    _png(tmp_path / "attachments" / "images" / "1_7.jpg")
    d = article_dict([para("A"), photo_block(7)], {"7": "images/1_7.jpg"}, part=True)
    assert d["rich_partial"] is True
    html = render(tmp_path, [d])
    assert RICH_PARTIAL_MARKER in html
    assert html.index("1_7.jpg") < html.index(RICH_PARTIAL_MARKER)


def test_html_article_text_is_escaped(tmp_path):
    _png(tmp_path / "attachments" / "images" / "1_7.jpg")
    d = article_dict([para("<details>&x"), photo_block(7)], {"7": "images/1_7.jpg"})
    html = render(tmp_path, [d])
    assert "&lt;details&gt;&amp;x" in html
    assert "<details>&x" not in html


def test_html_article_without_images_uses_plain_text(tmp_path):
    d = article_dict([t.PageBlockHeading1(text=P("Head")), para("Body")])
    html = render(tmp_path, [d])
    assert "# Head" in html and "Body" in html


def test_pdf_multipage_article_with_images_builds(tmp_path):
    pytest.importorskip("reportlab")
    for pid in (7, 8, 9):
        _png(tmp_path / "attachments" / "images" / f"1_{pid}.jpg", color=pid)
    blocks = []
    for pid in (7, 8, 9):
        blocks += [para(f"Paragraph {i} " * 40) for i in range(15)]
        blocks.append(photo_block(pid, f"cap {pid}"))
    d = article_dict(
        blocks, {str(p): f"images/1_{p}.jpg" for p in (7, 8, 9)}, part=True
    )
    out = tmp_path / "messages.pdf"
    RenderMixin().render_pdf([d], out, tmp_path / "attachments", "t")
    data = out.read_bytes()
    assert data.startswith(b"%PDF")
    assert data.count(b"/Subtype /Image") >= 3
    pages = data.count(b"/Type /Page") - data.count(b"/Type /Pages")
    assert pages > 1


def test_html_collage_has_no_wrapper_tags(tmp_path):
    for pid in (7, 8):
        _png(tmp_path / "attachments" / "images" / f"1_{pid}.jpg", color=pid)
    group = t.PageBlockCollage(
        items=[photo_block(7), photo_block(8)],
        caption=t.PageCaption(text=P("Both photos"), credit=P("")),
    )
    d = article_dict(
        [para("Alpha"), group, para("Omega")],
        {"7": "images/1_7.jpg", "8": "images/1_8.jpg"},
    )
    assert "tg-collage" not in d["message"] and "figcaption" not in d["message"]
    html = render(tmp_path, [d])
    assert "tg-collage" not in html and "figcaption" not in html
    order = [
        html.index(x) for x in ("Alpha", "1_7.jpg", "1_8.jpg", "Both photos", "Omega")
    ]
    assert order == sorted(order)
