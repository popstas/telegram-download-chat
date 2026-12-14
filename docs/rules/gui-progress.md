# GUI progress and styles

### Structured GUI Progress
- The core emits machine-readable progress events (`core/progress.py`) as single JSON stdout lines prefixed with `@@TDCPROGRESS@@` (`PROGRESS_PREFIX`), gated by the `TDC_STRUCTURED_PROGRESS` env var (`PROGRESS_ENV_VAR`).
- The GUI worker sets that env var on the CLI subprocess and parses the lines (`parse_progress_line`) into Qt signals instead of scraping log text; normal CLI runs stay clean. Event types: `messages`, `media`, `media_summary`. In-process callers/tests can pass a `sink` callable to `emit_progress`.
- GUI stylesheet helpers live in `gui/utils/styles.py` (e.g. `style_checkboxes`) so unchecked checkboxes match the input background.

### GUI layout on a scaled display
- Tab pages inherit `gui/widgets/scrollable_page.py` (`ScrollablePage`, a frameless `QScrollArea`); the form is built on `page.body`. Its `sizeHint()` is the form's own, so a roomy window lays out as before, while its minimum stays the scroll area's small one. A plain page made the tab widget reserve the tallest form, and the window's minimum height (about 1000 px) exceeded the logical work area under Windows display scaling (1280x752 at 250% on a 3200x2000 panel): the bottom of the window was pushed off the screen and the window could not be made smaller.
- The viewport and the body stay non-autofilling: a scroll area fills them with the palette's Window color, and a plain page showed the color the style paints the pane with instead.
- `MainWindow.showEvent` calls `_fit_to_screen()` once, which shrinks the frame to the screen's work area. `restoreGeometry()` already does that for a saved size; the default 900x700 needed it too.
- A size that holds text follows the font metrics and is never a fixed pixel count or an explicit minimum (`setFixedHeight()`, `setMinimumHeight()`, QSS `min-height`). Qt lets an explicit minimum override the one the layout computes, so under a larger Windows text size a compressed layout clipped the text. The Settings row is sized from `sizeHintForRow(0)`, the Start/Stop buttons get their height from their padding, and the progress track from `progress_bar_height()`.
