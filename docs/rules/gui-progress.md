# GUI progress and styles

### Structured GUI Progress
- The core emits machine-readable progress events (`core/progress.py`) as single JSON stdout lines prefixed with `@@TDCPROGRESS@@` (`PROGRESS_PREFIX`), gated by the `TDC_STRUCTURED_PROGRESS` env var (`PROGRESS_ENV_VAR`).
- The GUI worker sets that env var on the CLI subprocess and parses the lines (`parse_progress_line`) into Qt signals instead of scraping log text; normal CLI runs stay clean. Event types: `messages`, `media`, `media_summary`. In-process callers/tests can pass a `sink` callable to `emit_progress`.
- GUI stylesheet helpers live in `gui/utils/styles.py` (e.g. `style_checkboxes`) so unchecked checkboxes match the input background.
