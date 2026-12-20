# Export formats

### Export Formats
- `--html`: Render a Telegram Web-style HTML page (uses Jinja2 templates). Channel comments render in a collapsible per-post `<details>` block (collapsed shows the comment count); the redundant parent-post citation inside each comment is suppressed. When comments are present, a sticky "top N%" reaction filter bar lets the reader hide low-reaction comments live (see Reactions).
- `--pdf`: Render a PDF document (uses ReportLab). Comments render inline (interleaved by timestamp) since the PDF path cannot collapse them.
- Both flags work alongside existing JSON/TXT output and can be combined with `--media` for inline images
- HTML needs `jinja2` and PDF `reportlab` (the `export` extra). A missing one is only logged (`HTML export failed: jinja2 is required ...`) and the exit code stays 0, so the GUI checks for the file itself (`MainWindow._warn_missing_exports`). Every install that carries the GUI's export checkboxes must carry the libraries too: the `gui` extra lists both, and each Windows build installs them before bundling (see Windows build).
