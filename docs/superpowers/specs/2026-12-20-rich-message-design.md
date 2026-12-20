# Rich messages (Telegram articles) - design

Date: 2026-12-20. Approved by Stas 2026-12-20 (with his correction on media, see "Media").
Destination in repo: `docs/superpowers/specs/2026-12-20-rich-message-design.md`.

## Why

A Telegram *rich message* (an article: headings, lists, tables, quotes, photos) is downloaded today as an
empty message. With Telethon 1.43 (layer 224) the server sends it as `MessageMediaUnsupported` with
`message == ""`, so JSON, TXT, HTML, PDF, keyword filters and the MCP server all lose the article.
Reproduced 2026-12-20 on a real article in Saved Messages (TXT body empty, `media = MessageMediaUnsupported`).

Articles are now common in our own chats (telegram-assistant sends reports as articles), so a chat export
that drops them is wrong, not just incomplete.

## Goals

- An article is downloaded with its full body and readable in every output: JSON, TXT, HTML, PDF, keyword
  filters, MCP, GUI.
- With `--media`, the article's photos are downloaded and embedded in HTML/PDF at their place in the text.

## Non-goals (v1, write them to `docs/TODO.md`)

- Real HTML/PDF layout of the article from its block tree (true `<h2>`, `<table>`...). v1 shows the
  article as its markdown text.
- Downloading non-photo article media (video, audio, files inside the article). They stay placeholders.
- Re-rendering articles in JSON files downloaded by older versions: they never had the body, the user
  re-downloads.

## Anti-goals

- One malformed or unknown article must never fail the download or the conversion of a chat.
- No change in output for chats without articles (existing tests stay green, byte-identical exports).
  "Byte-identical" applies to TXT/HTML; the JSON's `"rich_message": null` and `"guestchat_via_from": null` come from Telethon and are accepted (head, 2026-12-20).

## How Telegram delivers an article (Telethon 1.44, layer 227)

- `Message.message` is empty, `Message.media` is None; the body is `Message.rich_message`:
  `RichMessage(blocks, photos, documents, rtl, part)`. `blocks` is a `PageBlock*` tree, inline text a
  `RichText` tree (`TextPlain`, `TextBold`, `TextConcat`, `TextUrl`, ...).
- A long article arrives as a preview, `part=True`. The full body: `messages.getRichMessage(peer, id)`
  (`telethon.tl.functions.messages.GetRichMessageRequest`).
- Prior art to port: telegram-assistant (`~/projects/python/telegram-assistant`, PR #28):
  `src/telegram_assistant/messages/rich_render.py` (renderer, no Telethon imports, dispatch on class name,
  never raises, depth limit, `[photo: caption]` placeholders, drops U+00A0 spacer paragraphs) and
  `_fetch_full_rich_message` in `messages/telethon_backend.py`.

## Approaches considered

- A. Render at download into `message` only. Simple, but the block tree is lost: later HTML layout or
  inline images need a re-download.
- B. Store raw `rich_message` only and render at conversion. Keeps the source, but every reader of
  `message` (keyword filters `cli/commands.py`, MCP `mcp/server.py`, citations and topics in
  `core/render.py`) must learn about articles.
- **C (chosen, head's call on autopilot).** Both: the JSON keeps the raw `rich_message` (full body) and
  the empty `message` is filled with the article's markdown at download. All text readers work unchanged;
  HTML/PDF use the raw tree where they need structure (inline photos).

## Design

1. **Dependency.** `telethon>=1.44` in `pyproject.toml` and `requirements.txt` (and any lock/build list
   that pins it). Check the Windows/macOS builds do not pin an older Telethon.
2. **Renderer.** New `core/rich_render.py`, ported from telegram-assistant `rich_render.py`, working on the
   `to_dict()` form: the class name is the `"_"` key. Same dialect and placeholders, except the collage/slideshow wrappers (`<tg-collage>`, `<tg-slideshow>`, `<figcaption>`): the export has none, the photos and the caption stay in place. It must also be able to
   return the article as ordered segments (text chunk / photo ref by photo id) for HTML/PDF - one walk,
   two outputs, so text and segments never disagree.
3. **Download.** For a message with `rich_message`:
   - if `part` is true, fetch the full body with `GetRichMessageRequest`; on failure keep the preview, log a
     warning, mark the message `rich_partial: true` and end the rendered text with a visible
     "truncated: only the article preview could be read" marker (same idea as telegram-assistant);
   - the dict saved to JSON keeps `rich_message` (full body when fetched), gets `rich: true`, and an
     empty `message` is set to the rendered markdown. Mind the existing re-stamp logic around `to_dict()`
     in `core/messages.py` and `cli/commands.py` (attributes set on the object are dropped by `to_dict()`).
   - Applies to every download path that builds message dicts: main download, comments/threads,
     citations, unread, partial resume, fast/parallel download, MCP.
4. **TXT / filters / MCP / GUI.** No special code: they read `message`. Without `--media`, photos are
   `[photo: caption]` placeholders in the text.
5. **Media (Stas 2026-12-20).** With `--media`, download the article's photos (`rich_message.photos`,
   largest size) into the same attachments folder and naming scheme as other media, through the same
   downloader (progress, cache, fast download, failure accounting). Record them on the message, e.g.
   `rich_attachments: {"<photo_id>": "<relative path>"}`. Article documents (video, files) are not
   downloaded in v1.
6. **HTML / PDF.** If the message has `rich_message`: render its segments in order - text chunks as the
   message text is rendered today (line breaks preserved), each photo with a downloaded file as an image
   *at its placeholder's position* (consultant K3: images in place, the text is cut around them), a photo
   without a file stays its placeholder text. No `rich_message` - unchanged path. If cutting the text
   around images turns out costly in PDF (ReportLab), stop and ask head, do not silently fall back to a
   gallery under the text.
7. **Docs.** `docs/rules/` (export formats and download options), README feature list, CHANGELOG via the
   usual release flow, `docs/TODO.md` for the non-goals.

## Tests

- Renderer: synthetic `to_dict()` fixtures - headings, ordered/unordered/task lists, nested lists, table
  with alignment, quote, code, bold/italic/strike/spoiler/link, photo with and without caption, unknown
  block type, depth overflow, empty article. Do not use the real article from Saved Messages as a fixture:
  it contains business figures.
- Download: `part=True` -> full body fetched; fetch fails -> preview + `rich_partial` + marker; ordinary
  message unchanged.
- Media: photo ids mapped to files; HTML has `<img>` between the right text chunks; PDF builds with the
  image; without `--media` the placeholder stays.
- Regression: the existing suite green, exports of a chat without articles unchanged.

## Live check (head does it after the PR)

`telegram-download-chat me --limit 2 --html --pdf --media` on Stas's Saved Messages: article id 433744 must
come out with headings, list and tables as markdown text in TXT/HTML/PDF.

## Left to the builder

File and function names, the exact `rich_attachments` shape, how segments are passed to the Jinja
template and to ReportLab, where in the media pipeline article photos are queued.
