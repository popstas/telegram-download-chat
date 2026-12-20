# Export formats

### Export Formats
- `--html`: Render a Telegram Web-style HTML page (uses Jinja2 templates). Channel comments render in a collapsible per-post `<details>` block (collapsed shows the comment count); the redundant parent-post citation inside each comment is suppressed. When comments are present, a sticky "top N%" reaction filter bar lets the reader hide low-reaction comments live (see Reactions).
- `--pdf`: Render a PDF document (uses ReportLab). Comments render inline (interleaved by timestamp) since the PDF path cannot collapse them.
- Both flags work alongside existing JSON/TXT output and can be combined with `--media` for inline images
- HTML needs `jinja2` and PDF `reportlab` (the `export` extra). A missing one is only logged (`HTML export failed: jinja2 is required ...`) and the exit code stays 0, so the GUI checks for the file itself (`MainWindow._warn_missing_exports`). Every install that carries the GUI's export checkboxes must carry the libraries too: the `gui` extra lists both, and each Windows build installs them before bundling (see Windows build).

### Rich messages (Telegram articles)
- An article has an empty `message` and no `media`; its body is `Message.rich_message` (Telethon >= 1.44, layer 227). `core/rich_render.py` renders the block tree to markdown (headings, lists, task lists, tables, quotes, code, `[photo: caption]` placeholders; collages and slideshows as their items and caption line, without the `<tg-collage>`/`<tg-slideshow>`/`<figcaption>` wrappers), on the live object or its `to_dict()` form, and never raises.
- The JSON keeps `rich_message` (full body) and gets `rich: true`; `message` holds the markdown, so TXT, keyword filters, MCP and citations need no special code.
- HTML/PDF: when at least one article photo has a file (`rich_attachments`), the article renders as text chunks with each photo at its place (`_rich_render_segments`); a photo without a file stays its placeholder. Otherwise the plain `message` text path is used. TXT and HTML of chats without articles are byte-identical to before; the JSON gains Telethon's own null fields (`rich_message`, `guestchat_via_from`), which is accepted.
