# TODO

## E2E verification (applies to comments/citations/media/reactions tasks)

- Target channel: `@seeallochnaya` (channel-with-comments).
- Method: **live CLI run + inspect output** — run the real CLI with `--comments --media --html`, then inspect `messages.json` and the rendered HTML to confirm citations are populated, comment media is downloaded/rendered, channel-post citations are suppressed in comments, and reaction pills appear.
- Copy results to `./data` (gitignored, kept via `data/.gitkeep`).

## Rich messages (articles): left out of v1

See `docs/superpowers/specs/2026-12-20-rich-message-design.md`.

- Real HTML/PDF layout of an article from its block tree (true `<h2>`, `<table>`, lists); v1 shows the article as its markdown text.
- Downloading non-photo article media (video, audio, files inside the article); they stay placeholders.
- Re-rendering articles in JSON files downloaded by older versions: they never had the body, the user re-downloads.
- Spoiler article photos (`PageBlockPhoto.spoiler`): HTML/PDF show them unblurred; reuse the `spoiler-media` classes.
- An expired file reference on an article photo is not recovered: `_refetch_message` needs `media`, articles have none.
