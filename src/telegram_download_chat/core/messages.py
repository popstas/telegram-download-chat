import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..paths import get_relative_to_downloads_dir
from .media import relative_attachment_path
from .reactions import format_reactions_text, normalize_reactions
from .rich import rich_photo_messages, stamp_rich_dict
from .stt import transcript_key


class MessagesMixin:
    def convert_archive_to_messages(
        self, archive: Dict[str, Any], user_filter: str | None = None
    ) -> List[Dict[str, Any]]:
        self.logger.debug("Converting archive to messages...")
        if user_filter:
            self.logger.info(f"Filtering messages by user: {user_filter}")
            user_filter = (
                user_filter.replace("user", "")
                if user_filter.startswith("user")
                else user_filter
            )

        messages = []
        chats = archive.get("chats", {}).get("list", [])
        left_chats = archive.get("left_chats", {}).get("list", [])
        chats.extend(left_chats)

        self.logger.info(
            f"Found {len(chats)} chats, including {len(left_chats)} left chats"
        )
        for chat in chats:
            chat_id = chat.get("id")
            if not chat_id:
                continue

            for message in chat.get("messages", []):
                if message.get("type") != "message":
                    continue

                text = message.get("text", "")
                if isinstance(text, list):
                    text_parts = []
                    for part in text:
                        if isinstance(part, str):
                            text_parts.append(part)
                        elif isinstance(part, dict):
                            text_parts.append(part.get("text", ""))
                    text = "".join(text_parts)
                elif not isinstance(text, str):
                    text = str(text)

                from_id = message.get("from_id", "")
                if isinstance(from_id, str) and from_id.startswith("user"):
                    try:
                        user_id = int(from_id[4:])
                    except (ValueError, TypeError):
                        user_id = from_id
                else:
                    user_id = from_id

                if user_filter and str(user_id) != user_filter:
                    continue

                formatted = {
                    "id": message.get("id"),
                    "peer_id": {
                        "_": (
                            "PeerChat" if chat.get("type") == "group" else "PeerChannel"
                        ),
                        (
                            "channel_id"
                            if chat.get("type") in ["channel", "public_supergroup"]
                            else "user_id"
                        ): chat_id,
                    },
                    "date": message.get("date"),
                    "message": text,
                    "from_id": {"_": "PeerUser", "user_id": user_id},
                    "user_display_name": message.get("from")
                    or message.get("from_id")
                    or "",
                }

                media = self._convert_archive_media(message)
                if media:
                    formatted["media"] = media

                if "reply_to_message_id" in message:
                    formatted["reply_to_msg_id"] = message["reply_to_message_id"]

                messages.append(formatted)

        return messages

    @staticmethod
    def _convert_archive_media(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Convert Telegram Desktop export media fields to Telethon-style media dict."""
        if "photo" in message:
            return {"_": "MessageMediaPhoto"}

        media_type = message.get("media_type", "")
        file_name = message.get("file", "")
        if file_name:
            # Telegram Desktop exports use this sentinel when media wasn't downloaded
            if file_name.startswith("(File not included"):
                file_name = ""
            else:
                file_name = (
                    file_name.rsplit("/", 1)[-1] if "/" in file_name else file_name
                )

        if media_type == "sticker":
            return {
                "_": "MessageMediaDocument",
                "document": {
                    "attributes": [{"_": "DocumentAttributeSticker"}],
                },
            }

        if media_type in ("video_message", "video_file", "animation"):
            attrs = [{"_": "DocumentAttributeVideo"}]
            if file_name:
                attrs.append({"_": "DocumentAttributeFilename", "file_name": file_name})
            return {"_": "MessageMediaDocument", "document": {"attributes": attrs}}

        if media_type in ("voice_message", "audio_file"):
            attrs = [{"_": "DocumentAttributeAudio"}]
            if file_name:
                attrs.append({"_": "DocumentAttributeFilename", "file_name": file_name})
            return {"_": "MessageMediaDocument", "document": {"attributes": attrs}}

        if "contact_information" in message or "contact_vcard" in message:
            return {"_": "MessageMediaContact"}

        if "location_information" in message:
            return {"_": "MessageMediaGeo"}

        if "poll" in message:
            return {"_": "MessageMediaPoll"}

        # Generic file with no specific media_type
        if file_name:
            attrs = [{"_": "DocumentAttributeFilename", "file_name": file_name}]
            return {"_": "MessageMediaDocument", "document": {"attributes": attrs}}

        if media_type:
            return {"_": "MessageMediaDocument", "document": {"attributes": []}}

        return None

    def prepare_messages_for_txt(
        self, messages: List[Dict[str, Any]], sort_order: str = "asc"
    ) -> List[Dict[str, Any]]:
        epoch = datetime.min.replace(tzinfo=timezone.utc)

        def parse_dt(msg: Dict[str, Any]) -> datetime:
            date_str = msg.get("date")
            if not date_str:
                return epoch
            try:
                dt = datetime.fromisoformat(str(date_str).replace("Z", "+00:00"))
            except Exception:
                return epoch
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt

        # A channel comment keeps its native discussion-group id, which lives in
        # a separate id space and can collide with a real channel post id. Build
        # the parent index from posts first so a comment never shadows the post
        # it belongs to (mirrors the id-space guard in core/render.py).
        id_map: Dict[Any, Dict[str, Any]] = {}
        for m in messages:
            mid = m.get("id")
            if mid is None:
                continue
            if mid in id_map and m.get("comment_of") is not None:
                continue
            id_map[mid] = m
        children: Dict[Any, List[Dict[str, Any]]] = {}
        roots: List[Dict[str, Any]] = []

        for msg in messages:
            reply = msg.get("reply_to") or {}
            reply_id = reply.get("reply_to_msg_id") or msg.get("reply_to_msg_id")
            if reply_id and reply_id in id_map:
                children.setdefault(reply_id, []).append(msg)
            else:
                roots.append(msg)

        def sort_msgs(msgs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            return sorted(msgs, key=parse_dt, reverse=(sort_order == "desc"))

        def traverse(msg: Dict[str, Any]) -> List[Dict[str, Any]]:
            child_msgs = []
            # Comments are leaves: they are normalized to reply to their parent
            # post and never parent other messages, so never follow children by a
            # comment's own id. When that id collides with a post id, doing so
            # would recurse until RecursionError.
            if msg.get("comment_of") is None:
                for child in sort_msgs(children.get(msg.get("id"), [])):
                    child_msgs.extend(traverse(child))

            if sort_order == "desc":
                return child_msgs + [msg]
            return [msg] + child_msgs

        ordered_messages: List[Dict[str, Any]] = []
        for root in sort_msgs(roots):
            ordered_messages.extend(traverse(root))

        return ordered_messages

    @staticmethod
    def _get_media_placeholder(
        media_dict: Optional[Dict[str, Any]],
    ) -> Optional[str]:
        if not media_dict or not isinstance(media_dict, dict):
            return None

        media_type = media_dict.get("_", "")

        if media_type == "MessageMediaPhoto":
            return "[photo]"

        if media_type == "MessageMediaDocument":
            doc = media_dict.get("document")
            if isinstance(doc, dict):
                attributes = doc.get("attributes", [])
                filename = None
                has_video = False
                has_audio = False
                has_sticker = False
                for attr in attributes:
                    if not isinstance(attr, dict):
                        continue
                    attr_type = attr.get("_", "")
                    if attr_type == "DocumentAttributeFilename":
                        filename = attr.get("file_name")
                    elif attr_type == "DocumentAttributeVideo":
                        has_video = True
                    elif attr_type == "DocumentAttributeAudio":
                        has_audio = True
                    elif attr_type == "DocumentAttributeSticker":
                        has_sticker = True

                if has_sticker:
                    return "[sticker]"
                if has_video:
                    return "[video]"
                if has_audio:
                    return "[audio]"
                if filename:
                    safe_name = (
                        filename.replace("[", "(").replace("]", ")").replace("\n", " ")
                    )
                    return f"[file={safe_name}]"
            return "[file]"

        if media_type == "MessageMediaContact":
            return "[contact]"

        if media_type in (
            "MessageMediaGeo",
            "MessageMediaGeoLive",
            "MessageMediaVenue",
        ):
            return "[location]"

        if media_type == "MessageMediaPoll":
            return "[poll]"

        if media_type == "MessageMediaDice":
            return "[dice]"

        if media_type == "MessageMediaGame":
            return "[game]"

        if media_type == "MessageMediaWebPage":
            return None

        return "[media]"

    async def save_messages_as_txt(
        self,
        messages: List[Dict[str, Any]],
        txt_path: Path,
        sort_order: str = "asc",
        media_placeholders: bool = False,
        reactions: bool = False,
    ) -> int:
        saved = 0
        txt_path.parent.mkdir(parents=True, exist_ok=True)
        txt_path.write_text("", encoding="utf-8")  # Truncate for fresh overwrite

        ordered_messages = self.prepare_messages_for_txt(messages, sort_order)

        for msg in ordered_messages:
            try:
                date_str = msg.get("date", "")
                if date_str:
                    try:
                        dt = datetime.fromisoformat(
                            str(date_str).replace("Z", "+00:00")
                        )
                        date_fmt = dt.strftime("%Y-%m-%d %H:%M:%S")
                    except (ValueError, TypeError):
                        date_fmt = ""
                else:
                    date_fmt = ""

                # Prefer the name already resolved in save_messages (which knows
                # how to name channel posts); fall back to user resolution for
                # messages passed straight into the TXT path (e.g. conversions).
                sender_name = msg.get("user_display_name") or ""
                if not sender_name:
                    sender_id = self._get_sender_id(msg)
                    if sender_id:
                        sender_name = await self._get_user_display_name(sender_id)

                text = msg.get("text", "")
                if not text and "message" in msg:
                    text = msg["message"]

                if media_placeholders:
                    placeholder = self._get_media_placeholder(msg.get("media"))
                    if placeholder:
                        if text:
                            text = f"{text}\n{placeholder}"
                        else:
                            text = placeholder

                transcript = msg.get("transcript")
                if transcript:
                    stt_line = f"[stt] {transcript}"
                    text = f"{text}\n{stt_line}" if text else stt_line

                if reactions:
                    reactions_suffix = format_reactions_text(msg.get("reactions"))
                    if reactions_suffix:
                        if text:
                            text = f"{text} [{reactions_suffix}]"
                        else:
                            text = f"[{reactions_suffix}]"

                recipient_name = ""
                recipient_id = self._get_recipient_id(msg)
                if recipient_id:
                    recipient_name = await self._get_peer_display_name(recipient_id)

                if date_fmt or sender_name:
                    if recipient_name:
                        line = (
                            f"{date_fmt} {sender_name} -> {recipient_name}:\n{text}\n\n"
                        )
                    else:
                        line = f"{date_fmt} {sender_name}:\n{text}\n\n"
                else:
                    line = f"{text}\n\n"

                with open(txt_path, "a", encoding="utf-8") as f:
                    f.write(line)
                saved += 1
            except Exception as e:
                logging.warning(f"Error saving message to TXT: {e}")

        if self._fetched_usernames_count > 0 or self._fetched_chatnames_count > 0:
            self._save_config()

        return saved

    def make_serializable(self, obj):
        if isinstance(obj, dict):
            return {k: self.make_serializable(v) for k, v in obj.items()}
        elif isinstance(obj, (list, tuple)):
            return [self.make_serializable(x) for x in obj]
        elif isinstance(obj, (str, int, float, bool, type(None))):
            return obj
        else:
            try:
                return str(obj)
            except Exception:
                return None

    def get_attachments_dir(self, output_file: Path) -> Path:
        """Get the attachments directory path for a given output file.

        Returns <output_file_parent>/attachments — a sibling of the message
        files inside the chat's own directory.
        """
        return output_file.parent / "attachments"

    def _stamp_rich_attachments(
        self,
        msg: Any,
        msg_dict: Dict[str, Any],
        attachments_dir: Path,
        rich_live_ids: set,
    ) -> None:
        """Article photos (``--media``): ``rich_attachments`` = photo id -> path.

        A live article gets the predicted paths (reconciled after download);
        a dict from an earlier run keeps only the entries whose file exists.
        """
        if isinstance(msg, dict):
            existing = msg_dict.get("rich_attachments")
            if not isinstance(existing, dict):
                return
            kept = {
                str(pid): rel
                for pid, rel in existing.items()
                if isinstance(rel, str) and (attachments_dir / rel).exists()
            }
            if kept:
                msg_dict["rich_attachments"] = kept
            else:
                msg_dict.pop("rich_attachments", None)
            return
        jobs = rich_photo_messages(msg)
        if not jobs:
            return
        msg_dict["rich_attachments"] = {
            photo_id: self.get_predicted_attachment_path(
                synth.media, str(msg.id), attachments_dir
            )
            for photo_id, synth in jobs
        }
        rich_live_ids.add(str(msg.id))

    def _reconcile_rich_attachments(
        self, serializable_messages: List[Dict[str, Any]], rich_live_ids: set
    ) -> bool:
        """Keep only the article photos that were downloaded; True if changed."""
        done = getattr(self, "_rich_downloads", None) or {}
        changed = False
        for m in serializable_messages:
            mid = str(m.get("id", ""))
            if m.get("comment_of") is not None or mid not in rich_live_ids:
                continue
            got = done.get(mid, {})
            new = {
                pid: got[pid] for pid in m.get("rich_attachments") or {} if pid in got
            }
            if new != m.get("rich_attachments"):
                changed = True
                if new:
                    m["rich_attachments"] = new
                else:
                    m.pop("rich_attachments", None)
        return changed

    async def save_messages(
        self,
        messages,
        output_file: str,
        save_txt: bool = True,
        sort_order: str = "asc",
        download_media: bool = False,
        export_html: bool = False,
        export_pdf: bool = False,
        chat_title: Optional[str] = None,
        media_placeholders: bool = False,
        html_media_links: bool = False,
        reactions: bool = False,
    ) -> None:
        output_path = Path(output_file)

        attachments_dir = self.get_attachments_dir(output_path)
        transcripts = getattr(self, "_transcripts", None) or {}
        serializable_messages = []
        preserved_ids: set = set()  # IDs whose attachment_path was kept from prior run
        rich_live_ids: set = set()  # live articles with predicted photo paths
        for msg in messages:
            try:
                msg_dict = msg.to_dict() if hasattr(msg, "to_dict") else msg
                # Articles: rich/rich_partial flags, and the text for a dict
                # that skipped the live step (an older partial file).
                stamp_rich_dict(msg_dict)
                # Preserve the outside-window-citation marker: Telethon's
                # to_dict() drops attributes not in the TL schema, so re-stamp
                # it here so the saved JSON (and a later resume) can tell a
                # backfilled citation from a downloaded chat post.
                if not isinstance(msg, dict) and getattr(
                    msg, "cited_outside_window", False
                ):
                    msg_dict["cited_outside_window"] = True
                msg_dict["user_display_name"] = await self._resolve_sender_display_name(
                    msg_dict
                )
                # Replace the verbose raw Telethon reactions with a stable
                # normalized shape (idempotent for already-normalized dicts on
                # resume). Drop the key entirely when there are no reactions.
                # Speech-to-text results are keyed by media document id and
                # stamped here: Telethon's to_dict() drops attributes set on a
                # raw message, so the transcript could not ride along on it.
                if transcripts:
                    doc_id = transcript_key(msg_dict)
                    if doc_id is not None and doc_id in transcripts:
                        msg_dict["transcript"] = transcripts[doc_id]
                normalized_reactions = normalize_reactions(msg_dict.get("reactions"))
                if normalized_reactions:
                    msg_dict["reactions"] = normalized_reactions
                elif "reactions" in msg_dict:
                    del msg_dict["reactions"]
                if download_media:
                    # For dict messages (e.g. from resume), preserve existing
                    # attachment_path rather than recalculating from media
                    # (dicts have no Telethon media attribute).
                    if isinstance(msg, dict) and msg.get("attachment_path"):
                        existing = attachments_dir / msg["attachment_path"]
                        if existing.exists():
                            # Heals absolute paths stored by older versions.
                            msg_dict["attachment_path"] = relative_attachment_path(
                                existing, attachments_dir
                            )
                            # Only post ids feed the post-media reconciliation.
                            # A comment keeps its native discussion id, which can
                            # numerically collide with a post id; namespacing it
                            # out here keeps a failed post from being shielded by
                            # a same-numbered comment (see reconciliation below).
                            if msg.get("comment_of") is None:
                                mid = str(msg.get("id", ""))
                                if mid:
                                    preserved_ids.add(mid)
                        else:
                            msg_dict["attachment_path"] = None
                    else:
                        raw_media = getattr(msg, "media", None)
                        raw_id = str(getattr(msg, "id", None) or "")
                        if raw_media and raw_id:
                            msg_dict["attachment_path"] = (
                                self.get_predicted_attachment_path(
                                    raw_media, raw_id, attachments_dir
                                )
                            )
                        else:
                            msg_dict["attachment_path"] = None
                    self._stamp_rich_attachments(
                        msg, msg_dict, attachments_dir, rich_live_ids
                    )
                serializable_messages.append(self.make_serializable(msg_dict))
            except Exception as e:
                self.logger.warning(f"Failed to serialize message: {e}")

        # Forum supergroups: stamp topic titles fetched at download time so the
        # HTML/PDF export can name topics even when their topic-create messages
        # fall outside a windowed download.
        forum_titles = getattr(self, "_forum_topic_titles", None)
        if forum_titles:
            from .topics import annotate_forum_topic_titles

            annotate_forum_topic_titles(serializable_messages, forum_titles)

        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(serializable_messages, f, ensure_ascii=False, indent=2)

        if save_txt:
            txt_path = output_path.with_suffix(".txt")
            saved = await self.save_messages_as_txt(
                serializable_messages,
                txt_path,
                sort_order,
                media_placeholders=media_placeholders,
                reactions=reactions,
            )
            txt_path_relative = get_relative_to_downloads_dir(txt_path)
            self.logger.info(f"Saved {saved} messages to {txt_path_relative}")

        # Download media attachments if requested
        if download_media:
            download_results = await self.download_all_media(messages, attachments_dir)
            # Reconcile predicted paths with actual download results:
            # - null out attachment_path for messages whose downloads failed
            # - update attachment_path when Telethon used a different filename
            # Comment dicts carry their own attachment_path (downloaded during
            # the comment pass) and live in a separate id space, so they are
            # excluded from the post-media reconciliation entirely.
            ids_with_predicted_path = {
                str(m.get("id", ""))
                for m in serializable_messages
                if m.get("attachment_path") is not None
                and m.get("id")
                and m.get("comment_of") is None
            }
            if ids_with_predicted_path:
                changed = False
                for m in serializable_messages:
                    if m.get("comment_of") is not None:
                        continue
                    mid = str(m.get("id", ""))
                    if mid in preserved_ids:
                        continue
                    if m.get("attachment_path") is not None:
                        if mid not in download_results:
                            m["attachment_path"] = None
                            changed = True
                        elif m["attachment_path"] != download_results[mid]:
                            m["attachment_path"] = download_results[mid]
                            changed = True
                if changed:
                    with open(output_path, "w", encoding="utf-8") as f:
                        json.dump(
                            serializable_messages, f, ensure_ascii=False, indent=2
                        )

            if rich_live_ids and self._reconcile_rich_attachments(
                serializable_messages, rich_live_ids
            ):
                with open(output_path, "w", encoding="utf-8") as f:
                    json.dump(serializable_messages, f, ensure_ascii=False, indent=2)

        # HTML / PDF export (after media download so attachment paths are final)
        if not chat_title:
            chat_title = output_path.parent.name
        if export_html:
            html_path = output_path.with_suffix(".html")
            try:
                self.render_html(
                    serializable_messages,
                    html_path,
                    attachments_dir,
                    chat_title,
                    media_links=html_media_links,
                )
                self.logger.info(
                    f"Saved HTML to {get_relative_to_downloads_dir(html_path)}"
                )
            except Exception as exc:
                self.logger.error(f"HTML export failed: {exc}")
        if export_pdf:
            pdf_path = output_path.with_suffix(".pdf")
            try:
                self.render_pdf(
                    serializable_messages, pdf_path, attachments_dir, chat_title
                )
                self.logger.info(
                    f"Saved PDF to {get_relative_to_downloads_dir(pdf_path)}"
                )
            except Exception as exc:
                self.logger.error(f"PDF export failed: {exc}")

        partial = self.get_temp_file_path(output_path)
        if partial.exists() and not self._stop_requested:
            self.logger.debug(f"Removing partial file: {partial}")
            partial.unlink()

        output_file_relative = get_relative_to_downloads_dir(output_path)
        self.logger.info(f"Saved {len(messages)} messages to {output_file_relative}")
