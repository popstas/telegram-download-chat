# Rich messages (Telegram articles) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Download Telegram articles (`Message.rich_message`) with their full body and show them in JSON, TXT, HTML, PDF, keyword filters and MCP, with article photos inline in HTML/PDF under `--media`.

**Architecture:** A pure renderer (`core/rich_render.py`, no Telethon imports, works on Telethon objects and on their `to_dict()` form) turns the block tree into markdown and, in the same walk, into ordered segments (text / photo). A Telethon-side helper (`core/rich.py`) completes `part=True` previews with `GetRichMessageRequest` and fills the empty `Message.message` on the live object right after every fetch, so every later `to_dict()` and every text reader sees the article. A dict-side stamp in `save_messages` adds `rich`/`rich_partial` and repairs dicts that skipped the live step (old partial files). Article photos ride the existing `download_all_media` as synthetic photo messages; HTML/PDF render segments in order.

**Tech Stack:** Python 3, Telethon >= 1.44 (layer 227+), Jinja2, ReportLab, pytest.

**Spec:** `docs/superpowers/specs/2026-12-20-rich-message-design.md`

## Global Constraints

- `telethon>=1.44` in `pyproject.toml`, `requirements.txt`, `setup.py`. The `pip install -U 'telethon>=1.43.0'` hint in `core/auth.py` is about the session schema and stays valid (it installs the latest); do not touch it.
- One malformed or unknown article must never fail the download or the conversion: renderer never raises; full-body fetch failure keeps the preview.
- Chats without articles: TXT/HTML byte-identical, JSON unchanged by our code (Telethon itself adds `rich_message: null`, `guestchat_via_from: null`; accepted).
- Fixtures synthetic only; never the real article from Saved Messages.
- Partial marker text: `[…truncated: only the article preview could be read]`; photo placeholder `[photo: caption]` / `[photo]`.
- `rich_attachments` shape: `{"<photo_id>": "images/<msg_id>_<photo_id>.jpg"}` (relative to `attachments/`).

## Review Focus

1. A resumed run (dicts from `.part.jsonl` or an existing `messages.json`) keeps `rich_attachments` whose files exist and drops those that don't - test in Task 4.
2. An article whose `message` is non-empty (future server change) is left as is, only flagged `rich` - test in Task 2.
3. A photo segment whose `rich_attachments` path escapes `attachments/` (`..`, absolute) falls back to the placeholder text - test in Task 5.
4. Full-body fetch raises `FloodWaitError` (Telethon sleeps through waits <= 60 s itself, so only long ones surface): sleep and retry like `download_chat`, stop when `_stop_requested`; other errors -> preview - test in Task 2.
6. Hooks get mocks from the existing suite: every live access is gated on the `is_rich_message` shape and `isinstance(photo, Photo)`; nothing in a hook raises - tests in Tasks 2, 4.
7. Article text containing U+E000-E002 (our segment sentinels) or HTML (`<details>`, `&`) - stripped / escaped - tests in Tasks 1, 5.
5. Article with zero blocks renders `""`, gets `rich: true`, and TXT still prints the header line without crashing - test in Task 1/2.

---

### Task 1: Renderer `core/rich_render.py`

**Files:**
- Create: `src/telegram_download_chat/core/rich_render.py`
- Test: `tests/test_rich_render.py`

**Interfaces:**
- Produces:
  - `is_rich_message(rich: Any) -> bool` (object or dict with list `blocks`)
  - `render_rich_message(rich: Any) -> str` (markdown, never raises, `"[rich message]"` if the walk itself fails)
  - `rich_segments(rich: Any) -> list[dict]`: `{"type": "text", "text": str}` or `{"type": "photo", "photo_id": str, "text": "[photo: caption]"}`; `"".join(s["text"])` == `render_rich_message(rich)`
  - `RICH_PARTIAL_MARKER: str`

Port telegram-assistant `rich_render.py`. Node access through `_name(node)` (`node["_"]` for dict, class name otherwise) and `_get(node, key)`. One walk: `PageBlockPhoto` emits `\ue000<photo_id>\ue001` + placeholder + `\ue002`; `render_rich_message` strips sentinels, `rich_segments` splits on them.

- [x] **Step 1: Tests** (`to_dict()`-shape fixtures built with `telethon.tl.types` and `.to_dict()`): headings `# H1`/`## H2`; unordered, ordered (`1. `), task list (`- [x] `/`- [ ] `), nested list (indent); table with `:---:` and `---:`; blockquote `> `; preformatted fenced block with language; bold/italic/strike/spoiler/link (`**b**`, `*i*`, `~~s~~`, `||sp||`, `[t](https://x)`); photo with caption `[photo: cap]` and without `[photo]`; unknown block `{"_": "PageBlockFuture", "text": TextPlain}` keeps its text; depth overflow (70 nested quotes) does not raise; empty `blocks=[]` -> `""`; NBSP-only paragraph dropped; `rich_segments` for `[para, photo(id=7), para]` -> text/photo/text with `photo_id == "7"` and joined text equal to render; same results for the live object and its `to_dict()`.
- [x] **Step 2:** `pytest tests/test_rich_render.py` -> FAIL (module missing).
- [x] **Step 3:** Implement.
- [x] **Step 4:** PASS. **Step 5:** commit `feat(rich): render Telegram articles to markdown`.

### Task 2: Live completion and dict stamp `core/rich.py`; dependency bump

**Files:**
- Create: `src/telegram_download_chat/core/rich.py`
- Modify: `pyproject.toml`, `requirements.txt`, `setup.py` (`telethon>=1.44`)
- Test: `tests/test_rich_download.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `async complete_rich_messages(client, peer, messages, logger=None, should_stop=None) -> None`: for each live message (not dict) with a rich body: if `part`, `GetRichMessageRequest(peer=peer, id=msg.id)` and take `rich_message` of the reply message with the same id; on failure keep preview and log a warning. `FloodWaitError` with `seconds <= 60`: sleep `seconds+1`, retry once. If `msg.message` is empty set it to the render, plus `"\n\n" + RICH_PARTIAL_MARKER` when the body is still `part`. Idempotent.
  - `stamp_rich_dict(d: dict) -> dict`: when `d["rich_message"]` is a rich body: `rich: True`, `rich_partial: True` only when `part`, empty `message` filled the same way. Otherwise untouched (no keys added).
  - `rich_photo_messages(msg) -> list[tuple[str, Message]]`: for a live message, `(photo_id, Message(id=msg.id, peer_id=msg.peer_id, date=msg.date, message="", media=MessageMediaPhoto(photo=photo)))` per `types.Photo` in `rich_message.photos`.

- [x] **Step 1: Tests:** `part=True` + fake client returning full body -> `msg.rich_message.part` false, `msg.message` has the full text, request built with that peer/id; fetch raises `RPCError` -> preview text + marker, warning logged; `stamp_rich_dict` on that `to_dict()` -> `rich_partial: True`; ordinary message -> untouched and no client call; non-empty `message` article -> message kept, `rich: True`; dict with `message: ""` and rich body -> filled; FloodWait(5) then success -> one sleep, full body; `should_stop` true during a flood wait -> preview; a `MagicMock` message is ignored without a client call; `rich_photo_messages` ids and filenames (`MediaMixin.get_filename` -> `<photo_id>.jpg`).
- [x] **Step 2-4:** fail, implement, pass. **Step 5:** commit `feat(rich): fetch full article body and fill message text`.

### Task 3: Hook every fetch path

**Files:**
- Modify: `core/download.py` (after each `all_messages.extend(new_messages)` and for the `reply_to` root, before any partial save)
- Modify: `core/citations.py` `fetch_cited_messages` (on `fetched` before return)
- Modify: `core/comments.py` `download_post_comments` (on `discussion_messages` before `map_discussion_to_comments`)
- Modify: `core/messages.py` `save_messages` (call `stamp_rich_dict` on each `msg_dict` before `make_serializable`)
- Test: `tests/test_rich_download.py`

Paths covered: main, `--unread`, `--subchat`, MCP (`mcp/server.py` uses `download_chat`), partial resume (live step runs before partial save; old partials repaired by the stamp), citations, comments. Fast/parallel download is media only (Task 4).

- [x] **Step 1: Tests:** `download_chat` with a fake client whose `GetHistoryRequest` returns an article (`part=True`) and an ordinary message -> returned article has text; partial file written in the run contains the article text; `fetch_cited_messages` returns completed article; `download_post_comments` comment dict has the article text; `save_messages` JSON has `rich: true`, TXT contains the heading line; MCP `_fetch_messages` returns the article text; resume dict with empty `message` gets text in `messages.json`; chat without articles -> JSON/TXT identical to a run without the hook (compare against expected strings of existing fixtures: existing suite).
- [x] **Step 2-4.** **Step 5:** commit `feat(rich): complete articles on every download path`.

### Task 4: Article photos under `--media`

**Files:**
- Modify: `core/media.py` `download_all_media` (queue `rich_photo_messages` of each live message as extra jobs in the same semaphore/progress; results go to `self._rich_downloads: dict[str, dict[str, str]]`, msg id -> photo id -> relative path, reset per call)
- Modify: `core/comments.py` (`map_discussion_to_comments`: a comment with article photos joins `raw_media_messages`; `_download_comment_media`: stamp `rich_attachments` from `downloader._rich_downloads`)
- Modify: `core/messages.py` `save_messages` (predict `rich_attachments` before the first JSON write for live messages; for dicts keep entries whose files exist; after download keep only downloaded entries, rewrite JSON when changed)
- Test: `tests/test_rich_media.py`

- [x] **Step 1: Tests:** live article with 2 photos, fake downloader -> files `images/<id>_<pid>.jpg`, `rich_attachments` in JSON, media progress total counts them; one photo fails -> only the other kept, failure recorded; resume dict with an existing file keeps it, missing file dropped; without `--media` no `rich_attachments` key; comment article photo -> comment dict gets `rich_attachments`.
- [x] **Step 2-4.** **Step 5:** commit `feat(rich): download article photos with --media`.

### Task 5: HTML and PDF inline photos

**Files:**
- Modify: `core/render.py` (`_preprocess_messages`: `rich_segments` on the item only when `rich_message` present AND at least one photo resolves to an existing file (otherwise the plain `txt` path, which already carries the marker); segments: text segments merged, photo segment with a safe `rich_attachments` path -> `{"type": "image", "src": path}`, else its placeholder text; blank lines around a cut trimmed; `RICH_PARTIAL_MARKER` appended as a last text segment when `rich_partial`; text segments go through `fmt_entities` with no entities (escaped); template: when `msg.rich_segments`, render them in order instead of the `txt` block; PDF: same order with `RLImage` as for images)
- Test: `tests/test_rich_render_export.py`

- [x] **Step 1: Tests:** HTML of `[text A, photo 7 (file exists), text B]` has `A` before `<img ... images/1_7.jpg` before `B`; photo without file shows `[photo: cap]`; traversal path -> placeholder; `rich_partial` with an image keeps the marker; text `<details>&` escaped; PDF with a multi-page article and 3 images builds; PDF builds (non-empty) with the image; message without `rich_message` -> HTML identical to before (existing tests).
- [x] **Step 2-4.** **Step 5:** commit `feat(rich): render article photos inline in HTML and PDF`.

### Task 6: Docs, TODO, live check

- [x] `docs/rules/export-formats.md`, `docs/rules/download-options.md`: rich message section; README feature list; `docs/TODO.md`: spec non-goals.
- [x] Full `pytest`; synthetic run; live: article has no `rich_partial`, no marker, no warning; live read-only run `python -m telegram_download_chat me --limit 2 --html --pdf --media -o <scratchpad>`.
- [x] Commit `docs: rich messages`, push, PR.
