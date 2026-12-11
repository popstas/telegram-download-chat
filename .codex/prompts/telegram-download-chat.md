---
description: Use when downloading, exporting or converting Telegram chats with the telegram-download-chat CLI — a chat, group, channel or folder, filtered by date, user or keyword, with media or reply threads, JSON to TXT/HTML/PDF («скачать чат телеграм»).
argument-hint: optional chat id, username, or json export path
---
<!-- GENERATED from skills/telegram-download-chat/SKILL.md by scripts/gen_agent_plugins.py — do not edit; run the script to regenerate. -->

The target (chat id, username, or JSON export path) is provided as `$ARGUMENTS` when present; otherwise ask the user for it.

# telegram-download-chat

Turn the user's request into one `telegram-download-chat` command, run it, report the output paths. The GUI, MCP server, web interface and changes to the project source are out of scope.

## Workflow

1. **Check the CLI:** `telegram-download-chat --version`, or `python -m telegram_download_chat --version`. If neither works, offer `pip install telegram-download-chat` (or `uvx telegram-download-chat <args>` without installing) and wait for the user's OK.
2. **Build the command** from the rules and the CLI reference below. Always add `--results-json`.
3. **Confirm the scope** when a live chat or folder has no limit, no date range, and neither `--unread` nor `--subchat`: ask whether to download everything or cap it with `--last-days` or `-l`.
4. **Run it.** A long download may go to the background once a session is saved.
5. **Report** the paths from the results, or the error.

## Target

| `CHAT` | What happens |
|---|---|
| `@name`, phone, numeric id, `-100…` | live download; `t.me/c/123/…` links mean chat `-100123` |
| `folder:Work` | live download of every chat in that Telegram folder |
| `path/messages.json` | converts an existing export to TXT, plus `--html` / `--pdf`, next to the input |
| `@a,@b` | each one in turn |

Never run it without `CHAT`: that opens the GUI.

## Rule 1: a partial download gets its own `-o` file

Without `-o`, a live download writes `<downloads>/<chat>/messages.json`, the chat's full history. An existing file is merged with the new messages and written back, so on an existing export a date range or `-l` returns the old history as well. `--keywords` writes to `messages_keywords.json`, but in version 0.16.0 and older it replaces the history with only the matches.

Whenever the request is for less than the whole chat, `--keywords` included, pass a new file:

```bash
telegram-download-chat @chat --keywords invoice,payment --last-days 90 -o ./chat/invoice.json --results-json
telegram-download-chat @chat --min-date 2025-01-01 --max-date 2025-03-31 -o ./chat/2025-q1.json --results-json
```

- `-o` is relative to the current directory. If the chat already has an export, put the new file next to it.
- One `-o` holds one chat: with several chats, run one command per chat.
- To refresh a partial file, rerun with the same `-o` and `--overwrite`.
- `--unread` already uses its own file, `messages_unread.json`.

## Rule 2: filter a JSON export with `jq`, then convert

With a `.json` input only `--subchat` filters messages. `--keywords` just lists the matches in the results, `--user` just renames the TXT (it filters only a Telegram Desktop archive export), and date flags and `-l` do nothing. `--split topics` falls back to years: splitting by topic means downloading the whole forum live, so ask the user first (workflow step 3).

```bash
jq '[.[] | select((.message // "") | test("invoice"; "i"))]' chat/messages.json > chat/invoice.json
telegram-download-chat chat/invoice.json --html --results-json
```

Message fields: `id`, `date`, `message` (text), `from_id.user_id` (sender; null on the other person's messages in a private chat). To select a sender: `select((.from_id.user_id? // .peer_id.user_id?) == 12345)`. To only show matches to the user, print them with `jq` and skip the conversion; a message link is `https://t.me/<username>/<id>`, or `https://t.me/c/<peer_id.channel_id>/<id>` for a private channel or supergroup.

## Login and credentials

Live downloads and `.json` conversion both need API credentials and a saved session. The CLI checks them itself and exits 1 with an instruction:

- **No session:** ask the user to run `! telegram-download-chat login`, or `! telegram-download-chat login --qr` to scan a code, in a real terminal. Login asks for a phone, a code and a 2FA password, so never run it yourself or in the background.
- **No `api_id` / `api_hash`:** they come only from https://my.telegram.org, and the user adds them to the config file. Never invent them. `--show-config` prints the config path and also the secret `api_hash`: never repeat that value.

## CLI reference

`telegram-download-chat --help` shows the live flag set.

### Output

- `-o`, `--output` — output file path (default: `<chat_name>.json`).
- `--split {month,year,topics}` — split output by month, by year, or by forum topic (one `<chat>/<topic_slug>/` subdirectory per topic). Note: `topics` only works on a live download of a forum/supergroup; on a `.json` convert it silently falls back to year-bucketing.
- `--overwrite` — replace existing output files instead of resuming.
- `--results-json` — print a results summary as JSON to stdout (preferred machine-readable output).

### Limits & range

- `-l`, `--limit` — maximum number of messages to download (default: `0` = no limit).
- `--since-id` — start downloading after the specified message ID.
- `--unread` — only the messages after the account's read position in the chat (nothing is marked as read; the output is replaced, not appended to; without `-o` it goes to `<chat>/messages_unread.json`, so the full `messages.json` export is left alone). A chat you are not a member of fails with an error. Incompatible with `--since-id` and with a `.json` input. `--results-json` adds `unread_count`, `read_inbox_max_id` and `unread_downloaded` (incoming messages saved; own messages after the read position are kept as context but not counted). With nothing unread it downloads nothing and exits 0. Forums: `--subchat <topic>` uses that topic's read position; without it, every topic with unread messages is included, each from its own position (`unread_topics` in the results). `--limit N` keeps the N newest unread.
- `--min-date` — only messages on or after this date (`YYYY-MM-DD`).
- `--max-date` — only messages on or before this date (`YYYY-MM-DD`). Also the base date for `--last-days`.
- Do not use the aliases `--from` and `--until`: they are reversed (`--from` is `--max-date`, the latest date).
- `--last-days` — number of days back from `--max-date` (or today) to download.

### Filtering

- `--user` — sender identifier (`12345` or `user12345`). **Caveat:** it only actually *filters* when converting a Telegram Desktop **archive** export (a JSON dict containing `about`/`chats`). For a normal message-list JSON it does NOT filter — it only tags the output filename (`..._user_<id>.txt`). Live downloads ignore it entirely. To get one sender's messages, download the chat and filter the JSON (Rule 2).
- `--keywords` — comma-separated, case-insensitive; a live download keeps messages containing any of them. On a `.json` input it only reports matches (Rule 2).
- `--subchat` — keep one reply thread or forum topic (its first message included) by message id or `t.me/c/<chat>/<id>` URL. Works on JSON→TXT conversion, and on live downloads when combined with `-o/--output` (without `-o`, an existing `.json` input is required). Live, in a supergroup/forum only that thread is fetched, not the whole chat; if a `<output>.part.jsonl` from an earlier whole-chat run sits next to `-o`, delete it or pass `--overwrite`, or newer thread messages are missed.
- `--subchat-name` — name for the subchat directory (default: `subchat_<subchat_id>`).

### Sort

- `--sort {asc,desc}` — sort messages by date (default: `asc`).

### Media

- `--media` — download all media attachments (images, videos, audio, documents, etc.).
- `--no-fast-download` — disable parallel multi-connection media downloads (use single-stream Telethon downloader).
- `--media-placeholders` — insert media type indicators (e.g. `[photo]`, `[file=name.pdf]`) in TXT output.

### Comments (channels only)

- `--comments` — download post comments from the channel's linked discussion group (a no-op on other entities and on channels without comments). Comments are merged into the same `messages.json`/`.txt`/`.html` and nested under their post.
- `--comments-limit` — max comments fetched per post (requires `--comments`; omit for unlimited).
- `--comments-min-reactions` — drop comments whose total reaction count is below N (requires `--comments`; `0` = keep all). Applied after `--comments-limit`, so the limit caps how many are fetched and this trims the low-reaction ones.

### Enrichment

- `--reactions` — append each message's reactions as an inline suffix (e.g. `[👍5 ❤️2]`) in the TXT output.
- `--stt` — transcribe voice messages and round video notes via Telegram's speech-to-text. **Requires a Telegram Premium account**; without one the pass is skipped with a warning and makes no API calls. Transcripts appear as a `transcript` field in JSON, a `[stt] …` line in TXT, and an italic block in HTML/PDF. Results are cached locally (keyed by the audio's document id), so a re-download — or the same audio in another chat — is never transcribed twice.

### Export

- `--html` — export chat as a Telegram-style HTML file.
- `--html-media-links` — show clickable file path captions under each media element in HTML export.
- `--pdf` — export chat as a PDF document.

### Config & debug

- `-c`, `--config` — path to config file (default: OS-specific location).
- `--show-config` — show the current configuration file location and contents, then exit.
- `--debug` — enable debug logging.
- `--preset` — name of a preset from config to use.
- `--proxy-url` — proxy URL for the Telegram connection (e.g. `socks5://host:1080`, `http://host:8080`).

### Info

- `-v`, `--version` — print version and exit.
- `-h`, `--help` — show help and exit.

## Results

`--results-json` prints `{"results": [...]}`, one entry per chat: `chat_title`, `messages` (count), `from`, `to`, `result_json`, `result_txt`, and when produced `result_html`, `result_pdf`, `result_attachments`, `result_topics`. With `--split` a path may be a list. `keywords` holds each word's `count` and its matching messages with `text` and `url`. `--unread` adds `unread_count` and `unread_downloaded`.

- **A failed chat** has an entry with `error`, e.g. `{"chat_id": "@b", "error": "failed to resolve chat"}`, and the exit code is 1 even if the other chats succeeded.
- **Missing media files:** with `--media`, a chat whose files did not all download has `failed_media` (`[{"id": 123, "reason": "..."}]`, plus `"comment": true` for channel comments). The messages are saved and the exit code is 3 (1 wins if a chat failed). Repeat the command for that chat only (one `-o` holds one chat, so not the whole multi-chat or `folder:` run) with a new `-o` in the same folder (e.g. `<chat>/messages_retry.json`, in place of any earlier `-o`): files already on disk are kept and the saved export is not changed. Do not use `--overwrite` for this: it replaces the export with only what the command selects. With `--split topics` there is no safe repeat, only the ids.
- **Exit 0 without files:** no messages matched, or `results` is empty because the folder was not found.
