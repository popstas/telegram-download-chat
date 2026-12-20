"""Telegram articles (``Message.rich_message``) at download time.

An article arrives with an empty ``message``; its body is ``rich_message``,
and a long one only as a ``part=True`` preview. :func:`complete_rich_messages`
runs right after every fetch on the live Telethon messages: it replaces a
preview with the full body (``messages.getRichMessage``) and fills the empty
``message`` with the rendered markdown. Both are TL fields, so every later
``to_dict()`` (JSON, partial file, comments, MCP) carries them and every
reader of ``message`` sees the article.

:func:`stamp_rich_dict` runs on the saved dict: it adds ``rich`` /
``rich_partial`` and fills ``message`` for a dict that skipped the live step.
Nothing here raises for a malformed article: one bad article must not fail a
chat export.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from telethon.errors import FloodWaitError
from telethon.tl import types

from .rich_render import RICH_PARTIAL_MARKER, is_rich_message, render_rich_message

_log = logging.getLogger(__name__)


def _rendered_text(rich: Any, partial: bool) -> str:
    text = render_rich_message(rich)
    if partial:
        return f"{text}\n\n{RICH_PARTIAL_MARKER}" if text else RICH_PARTIAL_MARKER
    return text


def _live_rich(msg: Any) -> Any:
    """The article body of a live Telethon message, or ``None``."""
    if not isinstance(msg, types.Message):
        return None
    rich = getattr(msg, "rich_message", None)
    return rich if is_rich_message(rich) else None


def has_rich_body(msg: Any) -> bool:
    """Whether a live Telethon message carries an article body."""
    return _live_rich(msg) is not None


async def _fetch_full(
    client: Any,
    peer: Any,
    msg_id: int,
    logger: logging.Logger,
    should_stop: Optional[Callable[[], bool]],
) -> Any:
    from telethon.tl.functions.messages import GetRichMessageRequest

    while True:
        try:
            result = await client(GetRichMessageRequest(peer=peer, id=msg_id))
            break
        except FloodWaitError as exc:
            if should_stop is not None and should_stop():
                return None
            wait = (getattr(exc, "seconds", 0) or 0) + 1
            logger.info(f"Flood-wait {wait}s while fetching article {msg_id}...")
            await asyncio.sleep(wait)
            if should_stop is not None and should_stop():
                return None
        except Exception as exc:  # noqa: BLE001 - keep the preview instead
            logger.warning(
                f"Article {msg_id}: full body unavailable ({type(exc).__name__}: "
                f"{exc}), saving the preview"
            )
            return None
    for message in getattr(result, "messages", None) or ():
        if getattr(message, "id", None) != msg_id:
            continue
        rich = getattr(message, "rich_message", None)
        if is_rich_message(rich):
            return rich
    logger.warning(f"Article {msg_id}: full body missing in reply, saving the preview")
    return None


async def complete_rich_messages(
    client: Any,
    peer: Any,
    messages: Iterable[Any],
    logger: Optional[logging.Logger] = None,
    should_stop: Optional[Callable[[], bool]] = None,
) -> None:
    """Complete the articles among freshly fetched live messages, in place.

    Idempotent: a full body (``part`` false) is never fetched again, and a
    non-empty ``message`` is never overwritten.
    """
    log = logger or _log
    for msg in messages:
        try:
            rich = _live_rich(msg)
            if rich is None:
                continue
            if getattr(rich, "part", False) and client is not None:
                full = await _fetch_full(client, peer, msg.id, log, should_stop)
                if full is not None:
                    msg.rich_message = rich = full
            if not msg.message:
                msg.message = _rendered_text(rich, bool(getattr(rich, "part", False)))
        except Exception as exc:  # noqa: BLE001 - never fail the download
            log.warning(f"Failed to complete article {getattr(msg, 'id', '?')}: {exc}")


def stamp_rich_dict(msg_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Mark an article dict (``rich``/``rich_partial``) and fill its text.

    A dict without an article body is returned untouched.
    """
    rich = msg_dict.get("rich_message") if isinstance(msg_dict, dict) else None
    if not is_rich_message(rich):
        return msg_dict
    partial = bool(rich.get("part")) if isinstance(rich, dict) else False
    msg_dict["rich"] = True
    if partial:
        msg_dict["rich_partial"] = True
    if not msg_dict.get("message"):
        msg_dict["message"] = _rendered_text(rich, partial)
    return msg_dict


def rich_photo_messages(msg: Any) -> List[Tuple[str, Any]]:
    """``(photo_id, synthetic message)`` per photo of a live article.

    The synthetic ``Message`` carries the article message's id and a
    ``MessageMediaPhoto``, so the regular media downloader saves it as
    ``images/<msg_id>_<photo_id>.jpg``.
    """
    rich = _live_rich(msg)
    if rich is None:
        return []
    jobs: List[Tuple[str, Any]] = []
    for photo in getattr(rich, "photos", None) or ():
        if not isinstance(photo, types.Photo):
            continue
        synthetic = types.Message(
            id=msg.id,
            peer_id=msg.peer_id,
            date=msg.date,
            message="",
            media=types.MessageMediaPhoto(photo=photo),
        )
        jobs.append((str(photo.id), synthetic))
    return jobs
