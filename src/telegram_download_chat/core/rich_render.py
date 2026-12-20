"""Render a Telegram *article* (``Message.rich_message``) to markdown.

An article arrives with an empty ``message`` and no ``media``: its body is
``RichMessage(blocks, photos, documents, rtl, part)``, a ``PageBlock*`` tree
with ``RichText`` inline text. :func:`render_rich_message` turns it into the
Telegram markdown dialect (headings, lists, task lists, tables with alignment,
quotes, fenced code, ``~~strike~~``, ``||spoiler||``...), so every reader of
the ``message`` field (TXT, keyword filters, MCP, citations) sees the article.

Ported from telegram-assistant ``messages/rich_render.py``. It works on both
the live Telethon objects and their ``to_dict()`` form (the class name is the
``"_"`` key), never raises, and cuts nesting past :data:`MAX_RENDER_DEPTH`.
Media are placeholders: ``[photo: caption]``, ``[video]``, ``[audio]``.

:func:`rich_segments` returns the same text cut around photos, so HTML/PDF
can put a downloaded photo at its place. Both come from one walk: a photo is
emitted wrapped in private-use sentinels that :func:`render_rich_message`
strips and :func:`rich_segments` splits on.
"""

from __future__ import annotations

from typing import Any, Dict, List

#: Recursion bound for nested blocks/text (the server caps articles at 16).
MAX_RENDER_DEPTH = 64

#: Placeholder when a whole article could not be rendered at all.
UNRENDERABLE = "[rich message]"

#: Appended to an article whose full body could not be fetched.
RICH_PARTIAL_MARKER = "[…truncated: only the article preview could be read]"

_NBSP = "\u00a0"
_PHOTO_OPEN = "\ue000"
_PHOTO_MID = "\ue001"
_PHOTO_CLOSE = "\ue002"
_SENTINELS = {ord(c): None for c in (_PHOTO_OPEN, _PHOTO_MID, _PHOTO_CLOSE)}

_HEADINGS = {
    "PageBlockHeading1": "#",
    "PageBlockHeading2": "##",
    "PageBlockHeading3": "###",
    "PageBlockHeading4": "####",
    "PageBlockHeading5": "#####",
    "PageBlockHeading6": "######",
    "PageBlockTitle": "#",
    "PageBlockHeader": "##",
    "PageBlockSubtitle": "##",
    "PageBlockSubheader": "###",
}

_MEDIA_BLOCKS = {"PageBlockVideo": "video", "PageBlockAudio": "audio"}

_WRAPPERS = {
    "TextBold": ("**", "**"),
    "TextItalic": ("*", "*"),
    "TextStrike": ("~~", "~~"),
    "TextMarked": ("==", "=="),
    "TextSpoiler": ("||", "||"),
    "TextUnderline": ("<u>", "</u>"),
    "TextSubscript": ("<sub>", "</sub>"),
    "TextSuperscript": ("<sup>", "</sup>"),
}

_TRANSPARENT_TEXT = {
    "TextAutoUrl",
    "TextAutoEmail",
    "TextAutoPhone",
    "TextHashtag",
    "TextCashtag",
    "TextBotCommand",
    "TextBankCard",
    "TextMention",
    "TextAnchor",
    "TextDate",
}


# ---------------------------------------------------------------------------
# Node access: live Telethon object or its to_dict() form
# ---------------------------------------------------------------------------


def _name(node: Any) -> str:
    if isinstance(node, dict):
        name = node.get("_")
        return name if isinstance(name, str) else ""
    return type(node).__name__


def _get(node: Any, key: str) -> Any:
    if isinstance(node, dict):
        return node.get(key)
    return getattr(node, key, None)


def _has(node: Any, key: str) -> bool:
    if isinstance(node, dict):
        return key in node
    return hasattr(node, key)


def _str(node: Any, key: str) -> str:
    """A string field, with our segment sentinels removed."""
    value = _get(node, key)
    return _clean(value) if isinstance(value, str) else ""


def _clean(text: str) -> str:
    return text.translate(_SENTINELS)


def _items(value: Any) -> Any:
    return value if isinstance(value, (list, tuple)) else ()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def is_rich_message(rich: Any) -> bool:
    """Whether ``rich`` looks like a ``RichMessage`` (object or dict) with blocks.

    Checks the shape, not truthiness, so a ``MagicMock`` message is not
    mistaken for an article.
    """
    if rich is None or isinstance(rich, (str, bytes)):
        return False
    if not isinstance(rich, dict) and type(rich).__name__ != "RichMessage":
        return False
    return isinstance(_get(rich, "blocks"), (list, tuple))


def _render_raw(rich: Any) -> str:
    return _render_blocks(_get(rich, "blocks"), 0).strip("\n")


def render_rich_message(rich: Any) -> str:
    """Render a ``RichMessage`` to markdown (never raises)."""
    try:
        raw = _render_raw(rich)
    except Exception:  # pragma: no cover - defensive: never fail an export
        return UNRENDERABLE
    out: List[str] = []
    for seg in _split(raw):
        out.append(seg["text"])
    return "".join(out)


def rich_segments(rich: Any) -> List[Dict[str, str]]:
    """The rendered article as ordered text / photo segments (never raises).

    ``{"type": "text", "text": ...}`` or
    ``{"type": "photo", "photo_id": "<id>", "text": "[photo: caption]"}``;
    joining every ``text`` gives :func:`render_rich_message`.
    """
    try:
        raw = _render_raw(rich)
    except Exception:  # pragma: no cover - defensive
        return [{"type": "text", "text": UNRENDERABLE}]
    return _split(raw)


def _split(raw: str) -> List[Dict[str, str]]:
    segments: List[Dict[str, str]] = []
    rest = raw
    while True:
        start = rest.find(_PHOTO_OPEN)
        if start < 0:
            break
        mid = rest.find(_PHOTO_MID, start)
        end = rest.find(_PHOTO_CLOSE, mid)
        if mid < 0 or end < 0:  # pragma: no cover - our own markers are balanced
            break
        if rest[:start]:
            segments.append({"type": "text", "text": rest[:start]})
        segments.append(
            {
                "type": "photo",
                "photo_id": rest[start + 1 : mid],
                "text": rest[mid + 1 : end],
            }
        )
        rest = rest[end + 1 :]
    rest = _clean(rest)
    if rest:
        segments.append({"type": "text", "text": rest})
    return segments


# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


def _render_blocks(blocks: Any, depth: int) -> str:
    parts = [_render_block(block, depth).strip("\n") for block in _items(blocks)]
    return "\n\n".join(part for part in parts if part)


def _render_block(block: Any, depth: int) -> str:
    if block is None:
        return ""
    if depth > MAX_RENDER_DEPTH:
        return "[…]"
    name = _name(block)
    nxt = depth + 1

    if name == "PageBlockParagraph":
        text = _text(_get(block, "text"), nxt)
        if not text.replace(_NBSP, "").strip():
            return ""
        return text
    if name in _HEADINGS:
        text = _single_line(_text(_get(block, "text"), nxt))
        return f"{_HEADINGS[name]} {text}" if text else ""
    if name in ("PageBlockKicker", "PageBlockFooter", "PageBlockThinking"):
        return _text(_get(block, "text"), nxt)
    if name == "PageBlockDivider":
        return "---"
    if name == "PageBlockAnchor":
        anchor = _str(block, "name")
        return f'<a name="{anchor}"></a>' if anchor else ""
    if name == "PageBlockPreformatted":
        return _render_code(block, nxt)
    if name == "PageBlockMath":
        source = _str(block, "source")
        return f"$$\n{source}\n$$" if source else ""
    if name == "PageBlockList":
        return _render_list(_get(block, "items"), ordered=False, depth=nxt)
    if name == "PageBlockOrderedList":
        return _render_list(_get(block, "items"), ordered=True, depth=nxt)
    if name == "PageBlockBlockquote":
        body = _text(_get(block, "text"), nxt)
        caption = _text(_get(block, "caption"), nxt)
        return _quote("\n\n".join(p for p in (body, caption) if p))
    if name == "PageBlockBlockquoteBlocks":
        body = _render_blocks(_get(block, "blocks"), nxt)
        caption = _caption(_get(block, "caption"), nxt)
        return _quote("\n\n".join(p for p in (body, caption) if p))
    if name == "PageBlockPullquote":
        body = _text(_get(block, "text"), nxt)
        cite = _text(_get(block, "caption"), nxt)
        inner = body + (f"<cite>{cite}</cite>" if cite else "")
        return f"<aside>{inner}</aside>" if inner else ""
    if name == "PageBlockTable":
        return _render_table(block, nxt)
    if name == "PageBlockPhoto":
        placeholder = _media_placeholder("photo", _get(block, "caption"), nxt)
        photo_id = _get(block, "photo_id")
        if isinstance(photo_id, int) and not isinstance(photo_id, bool):
            return f"{_PHOTO_OPEN}{photo_id}{_PHOTO_MID}{placeholder}{_PHOTO_CLOSE}"
        return placeholder
    if name in _MEDIA_BLOCKS:
        return _media_placeholder(_MEDIA_BLOCKS[name], _get(block, "caption"), nxt)
    if name in ("PageBlockCollage", "PageBlockSlideshow"):
        return _render_group(block, name, nxt)
    if name == "PageBlockDetails":
        return _render_details(block, nxt)
    if name == "PageBlockCover":
        return _render_block(_get(block, "cover"), nxt)
    if name == "PageBlockEmbed":
        url = _str(block, "url")
        caption = _caption(_get(block, "caption"), nxt)
        label = f"embed: {caption}" if caption else "embed"
        return f"[{label}]({url})" if url else f"[{label}]"
    if name == "PageBlockEmbedPost":
        url = _str(block, "url")
        author = _str(block, "author")
        head = f"[post: {author}]({url})" if url else f"[post: {author}]"
        body = _render_blocks(_get(block, "blocks"), nxt)
        return _quote("\n\n".join(p for p in (head, body) if p))
    if name == "PageBlockMap":
        geo = _get(block, "geo")
        lat, lng = _get(geo, "lat"), _get(geo, "long")
        return (
            f"[map: {lat}, {lng}]" if lat is not None and lng is not None else "[map]"
        )
    if name == "PageBlockChannel":
        title = _str(_get(block, "channel"), "title")
        return f"[channel: {title}]" if title else "[channel]"
    if name == "PageBlockAuthorDate":
        author = _text(_get(block, "author"), nxt)
        date = _get(block, "published_date")
        if hasattr(date, "isoformat"):
            stamp = date.isoformat()
        else:
            stamp = _clean(date) if isinstance(date, str) else ""
        return ", ".join(p for p in (author, stamp) if p)
    if name == "PageBlockRelatedArticles":
        return _render_related(block, nxt)
    if name == "PageBlockUnsupported":
        return "[unsupported block]"
    return _fallback_block(block, name, nxt)


def _fallback_block(block: Any, name: str, depth: int) -> str:
    """An unknown block: keep whatever text it carries, else name it."""
    inner = _get(block, "blocks")
    if isinstance(inner, (list, tuple)):
        return _render_blocks(inner, depth)
    if _has(block, "text"):
        return _text(_get(block, "text"), depth)
    label = name[len("PageBlock") :] if name.startswith("PageBlock") else name
    return f"[{label.lower() or 'block'}]"


def _longest_run(text: str, char: str = "`") -> int:
    longest = run = 0
    for c in text:
        run = run + 1 if c == char else 0
        longest = max(longest, run)
    return longest


def _render_code(block: Any, depth: int) -> str:
    code = _plain(_get(block, "text"), depth)
    language = _str(block, "language")
    fence = "`" * max(3, _longest_run(code) + 1)
    return f"{fence}{language}\n{code}\n{fence}"


def _render_list(items: Any, *, ordered: bool, depth: int) -> str:
    lines: List[str] = []
    for index, item in enumerate(_items(items), start=1):
        if depth > MAX_RENDER_DEPTH:
            lines.append("- […]")
            break
        if ordered:
            num = _str(item, "num") or str(index)
            marker = f"{num}. "
        else:
            marker = "- "
        if _get(item, "checkbox"):
            marker += "[x] " if _get(item, "checked") else "[ ] "
        if _has(item, "blocks"):
            body = _render_blocks(_get(item, "blocks"), depth + 1)
        else:
            body = _text(_get(item, "text"), depth + 1)
        indent = " " * len(f"{num}. " if ordered else "- ")
        body_lines = body.split("\n") if body else [""]
        lines.append(marker + body_lines[0])
        lines.extend((indent + line) if line else "" for line in body_lines[1:])
    return "\n".join(lines)


def _render_table(block: Any, depth: int) -> str:
    rows: List[List[str]] = []
    header_aligns: List[str] = []
    body_aligns: List[str] = []
    for row in _items(_get(block, "rows")):
        cells: List[str] = []
        row_aligns: List[str] = []
        is_header = False
        for cell in _items(_get(row, "cells")):
            text = _single_line(_text(_get(cell, "text"), depth)).replace("|", "\\|")
            if _get(cell, "align_center"):
                align = ":---:"
            elif _get(cell, "align_right"):
                align = "---:"
            else:
                align = "---"
            is_header = is_header or bool(_get(cell, "header"))
            span = _get(cell, "colspan")
            span = span if isinstance(span, int) and span > 0 else 1
            cells.append(text)
            row_aligns.append(align)
            for _ in range(min(span, 64) - 1):
                cells.append("")
                row_aligns.append(align)
        rows.append(cells)
        # Telegram centres header cells whatever the source said, so the
        # column alignment is read off the first body row.
        if is_header and not header_aligns:
            header_aligns = row_aligns
        elif not is_header and not body_aligns:
            body_aligns = row_aligns
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    aligns = body_aligns or header_aligns
    aligns = (aligns + ["---"] * width)[:width]
    out = []
    title = _text(_get(block, "title"), depth)
    if title:
        out.append(f"**{_single_line(title)}**\n")
    out.append(_table_row(rows[0], width))
    out.append(_table_row(aligns, width))
    out.extend(_table_row(r, width) for r in rows[1:])
    return "\n".join(out)


def _table_row(cells: List[str], width: int) -> str:
    padded = cells + [""] * (width - len(cells))
    return "| " + " | ".join(padded) + " |"


def _render_group(block: Any, name: str, depth: int) -> str:
    tag = "tg-collage" if name == "PageBlockCollage" else "tg-slideshow"
    body = "\n".join(
        part
        for part in (
            _render_block(item, depth) for item in _items(_get(block, "items"))
        )
        if part
    )
    caption = _caption(_get(block, "caption"), depth)
    lines = [f"<{tag}>", ""]
    if body:
        lines.append(body)
    if caption:
        lines.append(f"<figcaption>{caption}</figcaption>")
    lines.extend(["", f"</{tag}>"])
    return "\n".join(lines)


def _render_details(block: Any, depth: int) -> str:
    title = _single_line(_text(_get(block, "title"), depth))
    body = _render_blocks(_get(block, "blocks"), depth)
    opening = "<details open>" if _get(block, "open") else "<details>"
    lines = [f"{opening}<summary>{title}</summary>", ""]
    if body:
        lines.extend([body, ""])
    lines.append("</details>")
    return "\n".join(lines)


def _render_related(block: Any, depth: int) -> str:
    title = _single_line(_text(_get(block, "title"), depth))
    items = []
    for article in _items(_get(block, "articles")):
        url = _str(article, "url")
        label = _str(article, "title") or url
        items.append(f"- [{label}]({url})" if url else f"- {label}")
    head = f"**{title}**" if title else ""
    return "\n\n".join(p for p in (head, "\n".join(items)) if p)


def _media_placeholder(kind: str, caption: Any, depth: int) -> str:
    text = _single_line(_caption(caption, depth))
    return f"[{kind}: {text}]" if text else f"[{kind}]"


def _caption(caption: Any, depth: int) -> str:
    """A ``PageCaption(text, credit)`` as one string (``text — credit``)."""
    if caption is None:
        return ""
    if _name(caption) != "PageCaption":
        return _text(caption, depth)
    text = _text(_get(caption, "text"), depth)
    credit = _text(_get(caption, "credit"), depth)
    return " — ".join(p for p in (text, credit) if p)


def _quote(body: str) -> str:
    if not body:
        return ""
    return "\n".join(f"> {line}" if line else ">" for line in body.split("\n"))


def _single_line(text: str) -> str:
    return " ".join(text.split("\n")).strip()


# ---------------------------------------------------------------------------
# Inline text
# ---------------------------------------------------------------------------


def _text(node: Any, depth: int) -> str:
    """Render a ``RichText`` node to inline markdown."""
    if node is None:
        return ""
    if isinstance(node, str):
        return _clean(node)
    if depth > MAX_RENDER_DEPTH:
        return ""
    name = _name(node)
    nxt = depth + 1

    if name == "TextPlain":
        return _str(node, "text")
    if name == "TextEmpty":
        return ""
    if name == "TextConcat":
        return "".join(_text(part, nxt) for part in _items(_get(node, "texts")))
    if name in _WRAPPERS:
        inner = _text(_get(node, "text"), nxt)
        if not inner.strip():
            return inner
        opening, closing = _WRAPPERS[name]
        return f"{opening}{inner}{closing}"
    if name == "TextFixed":
        return _code_span(_plain(_get(node, "text"), nxt))
    if name == "TextMath":
        source = _str(node, "source")
        return f"${source}$" if source else ""
    if name == "TextUrl":
        return _link(_text(_get(node, "text"), nxt), _str(node, "url"))
    if name == "TextEmail":
        email = _str(node, "email")
        return _link(_text(_get(node, "text"), nxt), f"mailto:{email}", bare=email)
    if name == "TextPhone":
        phone = _str(node, "phone")
        return _link(_text(_get(node, "text"), nxt), f"tel:{phone}", bare=phone)
    if name == "TextMentionName":
        user_id = _get(node, "user_id")
        label = _text(_get(node, "text"), nxt)
        return f"[{label}](tg://user?id={user_id})" if user_id else label
    if name == "TextCustomEmoji":
        return _str(node, "alt")
    if name == "TextImage":
        return ""
    if name in _TRANSPARENT_TEXT:
        return _text(_get(node, "text"), nxt)
    inner = _get(node, "text")
    if inner is not None:
        return _text(inner, nxt)
    texts = _get(node, "texts")
    if isinstance(texts, (list, tuple)):
        return "".join(_text(part, nxt) for part in texts)
    return ""


def _plain(node: Any, depth: int) -> str:
    """The text of a ``RichText`` node with every formatting marker dropped."""
    if node is None:
        return ""
    if isinstance(node, str):
        return _clean(node)
    if depth > MAX_RENDER_DEPTH:
        return ""
    name = _name(node)
    if name == "TextPlain":
        return _str(node, "text")
    if name == "TextConcat":
        return "".join(_plain(p, depth + 1) for p in _items(_get(node, "texts")))
    if name == "TextMath":
        return _str(node, "source")
    if name == "TextCustomEmoji":
        return _str(node, "alt")
    inner = _get(node, "text")
    return _plain(inner, depth + 1) if inner is not None else ""


def _link(label: str, url: str, *, bare: str | None = None) -> str:
    if not url:
        return label
    if not label or label == url or (bare is not None and label == bare):
        return bare if bare else url
    return f"[{label}]({url})"


def _code_span(code: str) -> str:
    if not code:
        return ""
    ticks = "`" * (_longest_run(code) + 1)
    pad = " " if code.startswith("`") or code.endswith("`") else ""
    return f"{ticks}{pad}{code}{pad}{ticks}"
