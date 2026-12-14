# GUI progress and styles

### Files after a download
- `gui/utils/file_utils.py: output_files()` is what `WorkerThread` and `MainWindow` list after a download: `.json`, `.txt`, `.html` and `.pdf` below the output folder, newest first, skipping `attachments/` (downloaded media can have the same extensions). The form's "Output file" names a file: its folder is searched.
- `MainWindow._warn_missing_exports()` runs when a download finished with messages saved. The CLI only logs `HTML export failed` and exits 0, so a requested `--html`/`--pdf` that left no file at least as new as the download's start is reported as a warning, not as "Download completed" (see Export formats). A PDF is not previewed as text.

### Structured GUI Progress
- The core emits machine-readable progress events (`core/progress.py`) as single JSON stdout lines prefixed with `@@TDCPROGRESS@@` (`PROGRESS_PREFIX`), gated by the `TDC_STRUCTURED_PROGRESS` env var (`PROGRESS_ENV_VAR`).
- The GUI worker sets that env var on the CLI subprocess and parses the lines (`parse_progress_line`) into Qt signals instead of scraping log text; normal CLI runs stay clean. Event types: `messages`, `media`, `media_summary`. In-process callers/tests can pass a `sink` callable to `emit_progress`.
- GUI stylesheet helpers live in `gui/utils/styles.py` (e.g. `style_checkboxes`) so unchecked checkboxes match the input background.
