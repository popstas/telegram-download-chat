"""A ``--media`` file that cannot be downloaded must show up in the result and
the exit code (3), not only in a warning."""

import hashlib
import json
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from telegram_download_chat.cli import commands, exit_code
from telegram_download_chat.cli.arguments import CLIOptions
from telegram_download_chat.core import TelegramChatDownloader
from telegram_download_chat.core.media import EXIT_MEDIA_FAILED, MediaMixin

# --- download_all_media ------------------------------------------------------


def _mixin():
    d = MediaMixin.__new__(MediaMixin)
    d.logger = MagicMock()
    d.client = MagicMock()
    d._current_entity = None
    d._stop_requested = False
    d._progress_sink = None
    d._premium_checked = True
    d._is_premium = False
    d._fast_dl_settings = (False, 1, 0)
    d.get_filename = lambda media: "x.bin"
    d._get_media_category = lambda media: "documents"
    d._serialize_synthetic_media = lambda media, to: False
    return d


def _msg(msg_id):
    return {"id": msg_id, "media": object()}


def _binary(failing, error=OSError("disk full")):
    async def download(message, media, download_to, message_id):
        if message_id in failing:
            raise error
        download_to.write_bytes(b"data")
        return str(download_to)

    return AsyncMock(side_effect=download)


async def test_one_failed_file_is_listed_and_the_other_kept(tmp_path):
    d = _mixin()
    d._download_binary_media = _binary({"2"})

    results = await d.download_all_media([_msg(1), _msg(2)], tmp_path)

    assert list(results) == ["1"]
    assert d._media_failures == {("2", False): {"id": 2, "reason": "disk full"}}


async def test_error_before_the_download_try_is_a_failure_with_its_id(tmp_path):
    d = _mixin()
    d._download_binary_media = _binary(set())
    (tmp_path / "documents").write_text("a file where the folder should be")

    await d.download_all_media([_msg(5)], tmp_path)

    [failure] = d._media_failures.values()
    assert failure["id"] == 5 and failure["reason"]


async def test_failures_of_several_passes_add_up_and_mark_comments(tmp_path):
    d = _mixin()
    d._download_binary_media = _binary({"1", "2"})

    await d.download_all_media([_msg(1)], tmp_path)
    await d.download_all_media([_msg(2)], tmp_path)
    # A comment's id may equal a post id: both are kept.
    await d.download_all_media([_msg(1)], tmp_path, comments=True)

    assert [f["id"] for f in d._media_failures.values()] == [1, 2, 1]
    assert [f.get("comment") for f in d._media_failures.values()] == [None, None, True]


async def test_a_stop_is_not_a_failure(tmp_path):
    d = _mixin()

    async def stopped(message, media, download_to, message_id):
        d._stop_requested = True
        raise ConnectionError("cancelled")

    d._download_binary_media = AsyncMock(side_effect=stopped)

    await d.download_all_media([_msg(1)], tmp_path)

    assert not getattr(d, "_media_failures", {})


async def test_message_without_a_downloadable_file_is_not_a_failure(tmp_path):
    d = _mixin()
    d.get_filename = lambda media: None
    d._download_binary_media = _binary(set())

    await d.download_all_media([_msg(1)], tmp_path)

    assert not getattr(d, "_media_failures", {})


async def test_repeat_fetching_all_messages_gets_the_missing_file_and_keeps_the_rest(
    tmp_path,
):
    d = _mixin()
    d._download_binary_media = _binary({"2"})
    await d.download_all_media([_msg(1), _msg(2)], tmp_path)

    # Every message comes from Telegram again (a new -o, or --overwrite).
    d._media_failures = {}
    d._download_binary_media = _binary(set())
    results = await d.download_all_media([_msg(1), _msg(2)], tmp_path)

    assert sorted(results) == ["1", "2"]
    assert d._media_failures == {}
    assert d._media_stats.cached_files == 1 and d._media_stats.downloaded_files == 1


async def test_a_plain_repeat_does_not_retry_saved_messages(tmp_path):
    """Resumed messages are dicts from messages.json: no downloadable media."""
    d = _mixin()
    del d.get_filename  # the real one: a dict has no Telethon media
    d.download_message_media = AsyncMock()

    await d.download_all_media(
        [{"id": 2, "attachment_path": None, "media": {"_": "MessageMediaPhoto"}}],
        tmp_path,
    )

    d.download_message_media.assert_not_called()


# --- process_chat_download ---------------------------------------------------


def _chat_msg(msg_id, date):
    return {"id": msg_id, "date": date, "message": f"m{msg_id}", "media": "doc"}


@pytest.fixture
def chat(tmp_path, monkeypatch):
    downloader = TelegramChatDownloader()
    downloader.client = AsyncMock()
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=1, forum=False))
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")
    downloader.get_filename = lambda media: "x.bin"
    monkeypatch.setattr(
        commands, "fetch_outside_window_citations", AsyncMock(return_value=[])
    )

    async def run(messages, failing, **options):
        async def media(message, attachments_dir):
            mid = message["id"]
            if mid in failing:
                downloader._record_failed(str(mid), "boom")
                return None
            path = attachments_dir / "documents" / f"{mid}_x.bin"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"data")
            return path

        downloader.download_message_media = AsyncMock(side_effect=media)
        downloader.download_chat = AsyncMock(return_value=messages)
        args = CLIOptions(chat="chat", chats=["chat"], media=True, **options)
        return await commands.process_chat_download(downloader, "chat", args, tmp_path)

    run.dir = tmp_path / "chat"
    run.downloader = downloader
    return run


async def test_result_lists_the_failed_file_and_keeps_the_export(chat):
    messages = [_chat_msg(1, "2025-01-05T00:00:00+00:00")]
    messages.append(_chat_msg(2, "2025-01-06T00:00:00+00:00"))

    result = await chat(messages, failing={2})

    assert result["failed_media"] == [{"id": 2, "reason": "boom"}]
    saved = json.loads((chat.dir / "messages.json").read_text(encoding="utf-8"))
    assert [m["id"] for m in saved] == [1, 2]
    assert (chat.dir / "attachments" / "documents" / "1_x.bin").exists()
    assert exit_code([result]) == EXIT_MEDIA_FAILED


async def test_a_clean_run_has_no_failed_media(chat):
    result = await chat([_chat_msg(1, "2025-01-05T00:00:00+00:00")], failing=set())

    assert "failed_media" not in result
    assert exit_code([result]) == 0


async def test_split_collects_failures_of_every_period(chat):
    messages = [
        _chat_msg(1, "2025-01-05T00:00:00+00:00"),
        _chat_msg(2, "2025-02-05T00:00:00+00:00"),
    ]

    result = await chat(messages, failing={1, 2}, split="month")

    assert [f["id"] for f in result["failed_media"]] == [1, 2]


async def test_the_next_chat_starts_with_no_failures(chat):
    await chat([_chat_msg(1, "2025-01-05T00:00:00+00:00")], failing={1})

    result = await chat([_chat_msg(2, "2025-01-05T00:00:00+00:00")], failing=set())

    assert "failed_media" not in result


# --- exit code and warning ---------------------------------------------------


def test_exit_code_prefers_a_failed_chat_over_missing_files():
    failed_media = {"chat_id": 1, "failed_media": [{"id": 1, "reason": "x"}]}

    assert exit_code([{"chat_id": 2, "error": "boom"}, failed_media]) == 1
    assert exit_code([{"chat_id": 2}, failed_media]) == EXIT_MEDIA_FAILED == 3
    assert exit_code([{"chat_id": 2}]) == 0


def test_warning_names_ids_comments_and_how_to_repeat(tmp_path):
    failed = [{"id": i, "reason": "x"} for i in range(1, 23)]
    failed[1]["comment"] = True
    saved = tmp_path / "Chat" / "messages.json"

    text = commands.media_failure_warning(
        {"chat_title": "Chat", "failed_media": failed, "result_json": str(saved)}
    )

    assert text.startswith("22 media file(s) were not downloaded in Chat")
    assert "2 (comment)" in text and "21" not in text
    assert "19, 20 and 2 more" in text
    retry = tmp_path / "Chat" / "messages_retry.json"
    assert f"Repeat the command for this chat only with -o {retry} " in text
    assert "--overwrite" not in text


def test_retry_output_takes_the_folder_from_the_result_and_picks_a_free_name(tmp_path):
    folder = tmp_path / "my chat"
    folder.mkdir()
    result = {"result_json": str(folder / "found.json")}

    assert commands.media_retry_output(result) == folder / "messages_retry.json"
    (folder / "messages_retry.txt").write_text("")
    assert commands.media_retry_output(result) == folder / "messages_retry_2.json"
    # The files of an earlier --split run use the name as a prefix.
    (folder / "messages_retry_2_2025-01.json").write_text("")
    assert commands.media_retry_output(result) == folder / "messages_retry_3.json"
    # --split month: the result lists the period files.
    split = {"result_json": [str(folder / "x_2025-01.json")]}
    assert commands.media_retry_output(split) == folder / "messages_retry_3.json"
    warning = commands.media_failure_warning(
        {"failed_media": [{"id": 1, "reason": "x"}], **result}
    )
    assert f'-o "{folder / "messages_retry_3.json"}"' in warning


def test_no_command_is_advised_for_split_topics(tmp_path):
    """--split topics ignores -o's name and rewrites each topic's messages.json."""
    result = {
        "failed_media": [{"id": 1, "reason": "x"}],
        "result_json": [str(tmp_path / "General" / "messages.json")],
        "result_topics": [str(tmp_path / "General")],
    }

    assert commands.media_retry_output(result) is None
    text = commands.media_failure_warning(result)
    assert "Message ids: 1." in text and "-o" not in text


# --- repeating with a new -o --------------------------------------------------


@pytest.fixture
def real_media(tmp_path, monkeypatch):
    """Like ``chat``, but through the real download_message_media (disk cache)."""
    downloader = TelegramChatDownloader()
    downloader.client = AsyncMock()
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=1, forum=False))
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")
    downloader.get_filename = lambda media: "x.bin"
    downloader._get_media_category = lambda media: "documents"
    downloader._serialize_synthetic_media = lambda media, to: False
    monkeypatch.setattr(
        commands, "fetch_outside_window_citations", AsyncMock(return_value=[])
    )
    fetched, failing = [], set()

    async def binary(message, media, download_to, message_id):
        fetched.append(message_id)
        if message_id in failing:
            raise OSError("boom")
        download_to.write_bytes(b"data")
        return str(download_to)

    downloader._download_binary_media = AsyncMock(side_effect=binary)
    messages = [
        _chat_msg(1, "2025-01-05T00:00:00+00:00"),
        _chat_msg(2, "2025-02-05T00:00:00+00:00"),
    ]
    downloader.download_chat = AsyncMock(side_effect=lambda **_: list(messages))

    async def run(**options):
        args = CLIOptions(chat="chat", chats=["chat"], media=True, **options)
        return await commands.process_chat_download(downloader, "chat", args, tmp_path)

    run.fetched, run.failing, run.dir = fetched, failing, tmp_path / "chat"
    return run


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


async def test_a_new_output_in_the_same_folder_fetches_only_the_missing_file(
    real_media,
):
    real_media.failing.add("2")
    first = await real_media()
    export = real_media.dir / "messages.json"
    before = _sha(export)
    assert [f["id"] for f in first["failed_media"]] == [2]

    retry = commands.media_retry_output(first)
    real_media.failing.clear()
    real_media.fetched.clear()
    second = await real_media(output=str(retry))

    assert "failed_media" not in second
    assert real_media.fetched == ["2"]  # file 1 is on disk, not fetched again
    assert (real_media.dir / "attachments" / "documents" / "2_x.bin").exists()
    assert _sha(export) == before
    assert retry.exists() and retry != export


async def test_a_new_output_with_split_month_keeps_the_period_files(real_media):
    real_media.failing.add("2")
    first = await real_media(split="month")
    old = {
        p: _sha(real_media.dir / p)
        for p in ("messages_2025-01.json", "messages_2025-02.json")
    }

    retry = commands.media_retry_output(first)
    real_media.failing.clear()
    real_media.fetched.clear()
    second = await real_media(split="month", output=str(retry))

    assert "failed_media" not in second
    assert real_media.fetched == ["2"]
    assert {p: _sha(real_media.dir / p) for p in old} == old
    assert (real_media.dir / "messages_retry_2025-02.json").exists()


async def test_cli_exits_3_and_prints_failed_media(tmp_path):
    from datetime import datetime

    from telegram_download_chat.cli import async_main

    downloader = AsyncMock()
    downloader.config = {"settings": {"save_path": str(tmp_path)}}
    downloader.logger = MagicMock()
    downloader.get_entity_name = AsyncMock(return_value="chat")
    downloader.get_entity_full_name = AsyncMock(return_value="Chat")
    downloader.get_entity = AsyncMock(return_value=MagicMock(id=123))
    msg = MagicMock(id=1, date=datetime(2025, 7, 10, 12, 0, 0))
    downloader.download_chat = AsyncMock(return_value=[msg])

    async def save(*args, **kwargs):
        downloader._media_failures[("1", False)] = {"id": 1, "reason": "boom"}

    downloader.save_messages = AsyncMock(side_effect=save)

    with patch("sys.argv", ["x", "chat", "--media", "--results-json"]), patch(
        "telegram_download_chat.cli.TelegramChatDownloader", return_value=downloader
    ), patch("sys.stdout", new_callable=StringIO) as stdout:
        code = await async_main()

    assert code == 3
    assert json.loads(stdout.getvalue())["results"][0]["failed_media"] == [
        {"id": 1, "reason": "boom"}
    ]
    warning = downloader.logger.warning.call_args.args[0]
    assert "1 media file(s)" in warning and "-o " in warning
    assert "--overwrite" not in warning
