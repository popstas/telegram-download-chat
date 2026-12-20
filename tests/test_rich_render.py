"""Renderer of Telegram articles (``Message.rich_message``) to markdown.

Fixtures are synthetic: real ``telethon.tl.types`` objects, checked both live
and in the ``to_dict()`` form the JSON export stores.
"""

import pytest
from telethon.tl import types as t

from telegram_download_chat.core.rich_render import (
    RICH_PARTIAL_MARKER,
    is_rich_message,
    render_rich_message,
    rich_segments,
)


def P(text):
    return t.TextPlain(text=text)


def para(text):
    return t.PageBlockParagraph(text=P(text) if isinstance(text, str) else text)


def rich(*blocks, photos=(), part=False):
    return t.RichMessage(
        blocks=list(blocks), photos=list(photos), documents=[], part=part
    )


def both(r):
    """The live object and its to_dict() form must render the same."""
    live = render_rich_message(r)
    assert render_rich_message(r.to_dict()) == live
    return live


def test_is_rich_message_checks_shape():
    assert is_rich_message(rich(para("x")))
    assert is_rich_message(rich(para("x")).to_dict())
    assert not is_rich_message(None)
    assert not is_rich_message({"blocks": None})
    assert not is_rich_message("text")


def test_headings_and_paragraphs():
    out = both(
        rich(
            t.PageBlockHeading1(text=P("Title")),
            t.PageBlockHeading2(text=P("Section")),
            para("Body"),
        )
    )
    assert out == "# Title\n\n## Section\n\nBody"


def test_lists_ordered_unordered_task_and_nested():
    nested = t.PageListItemBlocks(
        blocks=[
            para("outer"),
            t.PageBlockList(items=[t.PageListItemText(text=P("inner"))]),
        ]
    )
    out = both(
        rich(
            t.PageBlockList(items=[t.PageListItemText(text=P("a")), nested]),
            t.PageBlockOrderedList(
                items=[
                    t.PageListOrderedItemText(text=P("one"), num="1"),
                    t.PageListOrderedItemText(text=P("two"), num="2"),
                ]
            ),
            t.PageBlockList(
                items=[
                    t.PageListItemText(text=P("done"), checkbox=True, checked=True),
                    t.PageListItemText(text=P("todo"), checkbox=True),
                ]
            ),
        )
    )
    assert "- a\n- outer\n\n  - inner" in out
    assert "1. one\n2. two" in out
    assert "- [x] done\n- [ ] todo" in out


def test_table_with_alignment():
    def cell(text, **kw):
        return t.PageTableCell(text=P(text), **kw)

    out = both(
        rich(
            t.PageBlockTable(
                title=P(""),
                rows=[
                    t.PageTableRow(
                        cells=[cell("Name", header=True), cell("Qty", header=True)]
                    ),
                    t.PageTableRow(
                        cells=[
                            cell("a", align_center=True),
                            cell("1", align_right=True),
                        ]
                    ),
                ],
            )
        )
    )
    assert out == "| Name | Qty |\n| :---: | ---: |\n| a | 1 |"


def test_quote_and_code():
    out = both(
        rich(
            t.PageBlockBlockquote(text=P("said"), caption=P("")),
            t.PageBlockPreformatted(text=P("x = 1"), language="python"),
        )
    )
    assert out == "> said\n\n```python\nx = 1\n```"


def test_inline_formatting():
    text = t.TextConcat(
        texts=[
            t.TextBold(text=P("b")),
            P(" "),
            t.TextItalic(text=P("i")),
            P(" "),
            t.TextStrike(text=P("s")),
            P(" "),
            t.TextSpoiler(text=P("sp")),
            P(" "),
            t.TextUrl(text=P("t"), url="https://x", webpage_id=0),
        ]
    )
    assert both(rich(para(text))) == "**b** *i* ~~s~~ ||sp|| [t](https://x)"


def test_photo_placeholders():
    out = both(
        rich(
            t.PageBlockPhoto(
                photo_id=7, caption=t.PageCaption(text=P("cap"), credit=P(""))
            ),
            t.PageBlockPhoto(
                photo_id=8, caption=t.PageCaption(text=P(""), credit=P(""))
            ),
        )
    )
    assert out == "[photo: cap]\n\n[photo]"


def test_unknown_block_keeps_its_text():
    data = rich(para("before")).to_dict()
    data["blocks"].append(
        {"_": "PageBlockFuture", "text": {"_": "TextPlain", "text": "kept"}}
    )
    data["blocks"].append({"_": "PageBlockStrange"})
    assert render_rich_message(data) == "before\n\nkept\n\n[strange]"


def test_depth_overflow_does_not_raise():
    block = para("deep")
    for _ in range(200):
        block = t.PageBlockBlockquoteBlocks(
            blocks=[block], caption=t.PageCaption(text=P(""), credit=P(""))
        )
    out = render_rich_message(rich(block))
    assert isinstance(out, str)
    assert isinstance(render_rich_message(rich(block).to_dict()), str)


def test_empty_article_and_nbsp_spacer():
    assert both(rich()) == ""
    assert both(rich(para("\u00a0"), para("x"))) == "x"


def test_garbage_never_raises():
    assert (
        render_rich_message({"_": "RichMessage", "blocks": [1, None, "s", {}]})
        is not None
    )
    assert rich_segments({"_": "RichMessage", "blocks": [object()]}) is not None


def test_segments_split_text_around_photos():
    r = rich(
        para("A"),
        t.PageBlockPhoto(
            photo_id=7, caption=t.PageCaption(text=P("cap"), credit=P(""))
        ),
        para("B"),
    )
    for form in (r, r.to_dict()):
        segs = rich_segments(form)
        assert [s["type"] for s in segs] == ["text", "photo", "text"]
        assert segs[1]["photo_id"] == "7"
        assert segs[1]["text"] == "[photo: cap]"
        assert "".join(s["text"] for s in segs) == render_rich_message(form)


def test_segments_without_photos_is_one_text():
    segs = rich_segments(rich(para("A"), para("B")))
    assert segs == [{"type": "text", "text": "A\n\nB"}]


def test_sentinel_chars_in_text_are_stripped():
    r = rich(para("x\ue000y\ue001z\ue002"))
    assert render_rich_message(r) == "xyz"
    assert rich_segments(r) == [{"type": "text", "text": "xyz"}]


def test_partial_marker_text():
    assert RICH_PARTIAL_MARKER == "[…truncated: only the article preview could be read]"


def _photo(pid, caption=""):
    return t.PageBlockPhoto(
        photo_id=pid, caption=t.PageCaption(text=P(caption), credit=P(""))
    )


def _caption(text):
    return t.PageCaption(text=P(text), credit=P(""))


@pytest.mark.parametrize("group", [t.PageBlockCollage, t.PageBlockSlideshow])
def test_group_without_wrapper_tags_keeps_photos_and_caption(group):
    r = rich(
        para("intro"),
        group(items=[_photo(7, "a"), _photo(8)], caption=_caption("both")),
        para("outro"),
    )
    out = both(r)
    assert out == "intro\n\n[photo: a]\n[photo]\nboth\n\noutro"
    segs = rich_segments(r)
    assert [s["type"] for s in segs] == ["text", "photo", "text", "photo", "text"]
    assert [s["photo_id"] for s in segs if s["type"] == "photo"] == ["7", "8"]
    assert segs[-1]["text"] == "\nboth\n\noutro"


@pytest.mark.parametrize("group", [t.PageBlockCollage, t.PageBlockSlideshow])
def test_group_without_caption(group):
    r = rich(group(items=[_photo(7), _photo(8)], caption=_caption("")))
    assert both(r) == "[photo]\n[photo]"


def test_empty_group_renders_nothing():
    r = rich(para("x"), t.PageBlockCollage(items=[], caption=_caption("")), para("y"))
    assert both(r) == "x\n\ny"
