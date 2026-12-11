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
2. **Build the command** from the rules and the flag table below. Always add `--results-json`.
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

Message fields: `id`, `date`, `message` (text), `from_id.user_id` (sender), e.g. `select(.from_id.user_id? == 12345)`. To only show matches to the user, print them with `jq` and skip the conversion; a message link is `https://t.me/<username>/<id>`, or `https://t.me/c/<peer_id.channel_id>/<id>` for a private channel or supergroup.

## Login and credentials

Live downloads and `.json` conversion both need API credentials and a saved session. The CLI checks them itself and exits 1 with an instruction:

- **No session:** ask the user to run `! telegram-download-chat login`, or `! telegram-download-chat login --qr` to scan a code, in a real terminal. Login asks for a phone, a code and a 2FA password, so never run it yourself or in the background.
- **No `api_id` / `api_hash`:** they come only from https://my.telegram.org, and the user adds them to the config file. Never invent them. `--show-config` prints the config path and also the secret `api_hash`: never repeat that value.

## Flags

| Flag | Meaning |
|---|---|
| `--min-date D`, `--max-date D` | from / to, inclusive, `YYYY-MM-DD`. The aliases are reversed (`--from` is the latest date), so do not use them |
| `--last-days N` | N days back from `--max-date` or today |
| `-l N` | the newest N messages |
| `--since-id ID` | only messages after this id |
| `--unread` | only messages after the read position, marks nothing as read; in forums works per topic; members only; not with `--since-id` |
| `--keywords a,b` | messages containing any of the words |
| `--subchat ID_OR_URL` | one reply thread or forum topic; a live download needs `-o` |
| `--subchat-name NAME` | output name for `--subchat` on a `.json` input |
| `--split month\|year\|topics` | one file per period, or a folder per forum topic |
| `--sort desc` | newest first |
| `--overwrite` | replace the output instead of merging into it |
| `--media` | download attachments into `attachments/`; `--no-fast-download` if they stall |
| `--media-placeholders`, `--reactions` | show `[photo]` / `[👍5 ❤️2]` in TXT |
| `--comments` | channel posts with their comments; cap per post with `--comments-limit N`, drop unpopular ones with `--comments-min-reactions N` |
| `--stt` | transcribe voice and round video messages; needs Telegram Premium, otherwise skipped with a warning |
| `--html`, `--pdf` | extra formats; `--html-media-links` adds file paths under media |
| `--proxy-url URL` | `socks5://host:1080`, `http://host:8080`; keep a proxy the user has configured |
| `--preset NAME`, `-c PATH`, `--debug` | config preset, another config file, verbose log |

## Results

`--results-json` prints `{"results": [...]}`, one entry per chat: `chat_title`, `messages` (count), `from`, `to`, `result_json`, `result_txt`, and when produced `result_html`, `result_pdf`, `result_attachments`, `result_topics`. With `--split` a path may be a list. `keywords` holds each word's `count` and its matching messages with `text` and `url`. `--unread` adds `unread_count` and `unread_downloaded`.

- **A failed chat** has an entry with `error`, e.g. `{"chat_id": "@b", "error": "failed to resolve chat"}`, and the exit code is 1 even if the other chats succeeded.
- **Exit 0 without files:** no messages matched, or `results` is empty because the folder was not found.
