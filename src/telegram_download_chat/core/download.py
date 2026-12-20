import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from telethon.errors import FloodWaitError
from telethon.tl.functions.messages import GetHistoryRequest, GetRepliesRequest

from ..partial import PartialDownloadManager
from .progress import emit_progress
from .rich import complete_rich_messages


class DownloadMixin:
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        logger = getattr(self, "logger", None)
        self.partial_manager = PartialDownloadManager(self.make_serializable, logger)
        self._stop_requested = False
        self._stop_file: Path | None = None
        self._current_entity: Any = None

    async def download_chat(
        self,
        chat_id: str,
        request_limit: int = 100,
        total_limit: int = 0,
        output_file: Optional[str] = None,
        save_partial: bool = True,
        silent: bool = False,
        until_date: Optional[str] = None,
        from_date: Optional[str] = None,
        since_id: Optional[int] = None,
        reply_to: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Page a chat's history backwards.

        ``reply_to`` fetches only one thread (a forum topic or a reply thread)
        via ``messages.getReplies``, plus its root message, which the replies
        listing does not include.
        """
        if not self.client:
            await self.connect()

        entity = await self.get_entity(chat_id)
        # Store the resolved entity so media downloads can refetch messages
        # (e.g. to recover expired file references during long throttled runs).
        self._current_entity = entity

        offset_id = 0  # always start from newest message
        all_messages: List[Any] = []

        output_path = Path(output_file) if output_file else None
        if output_file and save_partial:
            loaded_messages, last_id = self._load_partial_messages(output_path)
            if loaded_messages:
                all_messages = loaded_messages
                if since_id is None:
                    # Resuming a first-time download; continue backwards
                    offset_id = last_id
                    if not silent:
                        self.logger.info(
                            f"Resuming download from message ID {offset_id}..."
                        )
                else:
                    # Incremental update: offset_id=0 finds new messages;
                    # partial messages deduped below
                    offset_id = 0

        # Build existing ID set once; updated incrementally as new messages arrive
        existing_ids: set = {
            (m.get("id") if isinstance(m, dict) else getattr(m, "id", None))
            for m in all_messages
        } - {None}

        total_fetched = len(all_messages)
        last_save = asyncio.get_event_loop().time()
        save_interval = 60

        # offset_date: messages *previous* to this date (exclusive); use from_date when set
        offset_date = None
        if from_date:
            offset_date = datetime.strptime(from_date, "%Y-%m-%d").replace(
                tzinfo=timezone.utc
            ) + timedelta(days=1)
            self.logger.debug(
                "Using offset_date=%s from from_date=%s", offset_date, from_date
            )

        # Parse the date boundaries once; they are invariant for the whole run.
        until_parsed = (
            datetime.strptime(until_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if until_date
            else None
        )
        from_parsed = (
            datetime.strptime(from_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            if from_date
            else None
        )

        while True:
            if self._stop_requested or (self._stop_file and self._stop_file.exists()):
                self._stop_requested = True
                if not silent:
                    self.logger.info("Stop requested, breaking download loop...")
                break

            page_kwargs = dict(
                peer=entity,
                offset_id=offset_id,
                offset_date=offset_date,
                add_offset=0,
                limit=request_limit,
                max_id=0,
                min_id=since_id or 0,
                hash=0,
            )
            try:
                if reply_to is not None:
                    request = GetRepliesRequest(msg_id=reply_to, **page_kwargs)
                else:
                    request = GetHistoryRequest(**page_kwargs)
                history = await self.client(request)
            except FloodWaitError as e:
                wait = e.seconds + 1
                if not silent:
                    self.logger.info(f"Flood-wait {wait}s, sleeping...")

                if output_file and save_partial and all_messages:
                    self._save_partial_messages(all_messages, output_path)

                await asyncio.sleep(wait)
                continue

            if not history.messages:
                self.logger.debug("No more messages available")
                break

            new_messages = []
            hit_until_boundary = False
            for msg in history.messages:
                msg_id = getattr(msg, "id", None)
                if msg_id is None or msg_id in existing_ids:
                    continue

                if until_parsed and hasattr(msg, "date") and msg.date:
                    msg_date = msg.date
                    if msg_date.tzinfo is None:
                        msg_date = msg_date.replace(tzinfo=timezone.utc)
                    if msg_date.date() < until_parsed.date():
                        hit_until_boundary = True
                        if not silent:
                            self.logger.debug(
                                f"Reached message from {msg_date} which is older than {until_date}"
                            )
                        break

                if from_parsed and hasattr(msg, "date") and msg.date:
                    msg_date = msg.date
                    if msg_date.tzinfo is None:
                        msg_date = msg_date.replace(tzinfo=timezone.utc)
                    if msg_date.date() > from_parsed.date():
                        continue

                if since_id is None or msg.id > since_id:
                    existing_ids.add(msg_id)
                    new_messages.append(msg)

            # Articles: full body + text on the live objects, before any
            # partial save or to_dict() sees them.
            await self._complete_rich(entity, new_messages)
            all_messages.extend(new_messages)

            if not new_messages:
                if hit_until_boundary:
                    # Reached min-date boundary, stop
                    if not silent:
                        self.logger.info(
                            f"Reached messages older than {until_date}, stopping"
                        )
                    break
                if from_date:
                    # All messages in batch were too new (filtered by max-date);
                    # continue fetching older batches
                    offset_id = min(msg.id for msg in history.messages)
                    if since_id is not None and offset_id <= since_id:
                        break
                    continue
                self.logger.debug("No new messages found, stopping")
                break

            if until_date and len(new_messages) < len(history.messages):
                if not silent:
                    self.logger.info(
                        f"Reached messages older than {until_date}, stopping"
                    )
                break

            offset_id = min(msg.id for msg in history.messages)
            if since_id is not None and offset_id <= since_id:
                break
            total_fetched = len(all_messages)

            current_time = asyncio.get_event_loop().time()
            if (
                output_file
                and save_partial
                and current_time - last_save > save_interval
            ):
                self._save_partial_messages(all_messages, output_path)
                last_save = current_time

            if not silent:
                self.logger.info(
                    f"Fetched: {total_fetched} (batch: {len(new_messages)} new)"
                )
                # Structured progress: count fetched so far + the date of the
                # last (oldest) message in this batch, since we page backwards.
                batch_dates = []
                for m in new_messages:
                    msg_date = getattr(m, "date", None)
                    if msg_date is not None:
                        batch_dates.append(msg_date)
                last_date = min(batch_dates).isoformat() if batch_dates else None
                emit_progress(
                    {
                        "type": "messages",
                        "fetched": total_fetched,
                        "last_date": last_date,
                    },
                    sink=getattr(self, "_progress_sink", None),
                )

            if total_limit > 0 and total_fetched >= total_limit:
                break

        if (
            reply_to is not None
            and reply_to not in existing_ids
            and not self._stop_requested
        ):
            root = await self.client.get_messages(entity, ids=reply_to)
            if root is not None and self._in_date_window(
                getattr(root, "date", None), until_parsed, from_parsed
            ):
                existing_ids.add(reply_to)
                await self._complete_rich(entity, [root])
                all_messages.append(root)

        if output_file and save_partial and all_messages:
            self._save_partial_messages(all_messages, output_path)

        if total_limit > 0 and len(all_messages) >= total_limit:
            all_messages = all_messages[:total_limit]

        return all_messages

    async def _complete_rich(self, entity: Any, messages: List[Any]) -> None:
        await complete_rich_messages(
            self.client,
            entity,
            messages,
            self.logger,
            should_stop=lambda: self._stop_requested,
        )

    @staticmethod
    def _in_date_window(
        msg_date: Optional[datetime],
        until_parsed: Optional[datetime],
        from_parsed: Optional[datetime],
    ) -> bool:
        """Whether a date falls inside the --min-date/--max-date window."""
        if msg_date is None:
            return True
        if msg_date.tzinfo is None:
            msg_date = msg_date.replace(tzinfo=timezone.utc)
        if until_parsed and msg_date.date() < until_parsed.date():
            return False
        if from_parsed and msg_date.date() > from_parsed.date():
            return False
        return True

    def get_temp_file_path(self, output_file: Path) -> Path:
        return self.partial_manager.get_temp_file_path(output_file)

    def _save_partial_messages(
        self, messages: List[Dict[str, Any]], output_file: Path
    ) -> None:
        self.partial_manager.save_messages(messages, output_file)

    def _load_partial_messages(
        self, output_file: Path
    ) -> tuple[list[Dict[str, Any]], int]:
        return self.partial_manager.load_messages(output_file)

    def stop(self) -> None:
        self._stop_requested = True
        if self._stop_file:
            try:
                self._stop_file.touch()
            except Exception:
                pass

    def set_stop_file(self, stop_file_path: str) -> None:
        self._stop_file = Path(stop_file_path)
        if self._stop_file.exists():
            try:
                self._stop_file.unlink()
            except Exception:
                pass

    def cleanup_stop_file(self) -> None:
        if self._stop_file and self._stop_file.exists():
            try:
                self._stop_file.unlink()
            except Exception:
                pass
