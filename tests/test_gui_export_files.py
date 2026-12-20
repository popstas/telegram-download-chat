"""The HTML/PDF export checkboxes have to end in a file the user can see.

The one-file Windows build never installed the ``export`` extra, so its exe
carried neither jinja2 nor reportlab. The download's CLI subprocess then logged
"HTML export failed: jinja2 is required" and exited 0, the window said
"Download completed", and its file list only knew ``*.json``/``*.txt`` anyway:
the checkbox looked like it did nothing.
"""

import os
import re
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Allow the Qt-based tests to run without a display (e.g. CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def qapp():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
    # Deleting windows here crashes Qt under the offscreen platform; the
    # process is about to exit anyway, so just drain pending events.
    app.processEvents()


# Keep windows alive for the whole module: a garbage-collected parent takes its
# Qt children with it and the next access segfaults.
_WINDOWS = []


def _window():
    from telegram_download_chat.gui.windows.main_window import MainWindow

    with patch.object(MainWindow, "_load_settings", lambda self: None):
        window = MainWindow()
    window.status_bar = MagicMock()
    window.log_viewer = MagicMock()
    window.file_list = MagicMock()
    _WINDOWS.append(window)
    return window


def _finish(window, files, code=0):
    """Report a finished download with the dialogs mocked.

    Returns:
        The ``QMessageBox`` mock.
    """
    with patch("telegram_download_chat.gui.windows.main_window.QMessageBox") as box:
        window._on_worker_finished(files, False, code)
    return box


def _status(window):
    return [call.args[0] for call in window.status_bar.showMessage.call_args_list]


class _FakeProc:
    """Minimal Popen stand-in that ends with the given exit code."""

    def __init__(self, returncode):
        self._lines = ["Saved 3 messages to messages.txt\n", ""]
        self.stdout = self
        self.returncode = returncode

    def readline(self):
        return self._lines.pop(0) if self._lines else ""

    def poll(self):
        return None if self._lines else self.returncode

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return self.returncode


def _run_worker(monkeypatch, output_dir, args=("chat",)):
    """Run a worker to completion without a real subprocess; returns its files."""
    from telegram_download_chat.gui import worker as worker_mod
    from telegram_download_chat.gui.worker import WorkerThread

    monkeypatch.setattr(worker_mod.subprocess, "Popen", lambda *a, **k: _FakeProc(0))
    worker = WorkerThread(list(args), str(output_dir))
    results = []
    worker.finished.connect(lambda files, stopped, code: results.append(files))
    worker.run()
    return results[0]


def test_output_files_list_the_exports_but_not_attachments(tmp_path):
    from telegram_download_chat.gui.utils.file_utils import output_files

    chat = tmp_path / "Chat"
    (chat / "attachments").mkdir(parents=True)
    (chat / "General" / "attachments").mkdir(parents=True)
    exports = [
        chat / "messages.json",
        chat / "messages.txt",
        chat / "messages.html",
        chat / "messages.pdf",
        chat / "General" / "messages.html",  # --split topics
    ]
    # Downloaded media can have the very same extensions.
    media = [
        chat / "attachments" / "doc.pdf",
        chat / "General" / "attachments" / "data.json",
    ]
    for i, path in enumerate(exports + media + [chat / "debug.log"]):
        path.write_text("x", encoding="utf-8")
        os.utime(path, (1000 + i, 1000 + i))

    listed = output_files(tmp_path)

    assert [Path(path) for path in listed] == list(reversed(exports))  # newest first


def test_worker_lists_the_exports_too(qapp, monkeypatch, tmp_path):
    for name in ("messages.json", "messages.txt", "messages.html", "messages.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "attachments").mkdir()
    (tmp_path / "attachments" / "doc.pdf").write_text("x", encoding="utf-8")

    files = _run_worker(monkeypatch, tmp_path)

    assert sorted(Path(path).name for path in files) == [
        "messages.html",
        "messages.json",
        "messages.pdf",
        "messages.txt",
    ]


def test_output_file_means_its_folder(qapp, monkeypatch, tmp_path):
    """The form's "Output file" names a file; the exports land beside it."""
    for name in ("out.json", "out.html"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    files = _run_worker(monkeypatch, tmp_path / "out.json")

    assert sorted(Path(path).name for path in files) == ["out.html", "out.json"]


def test_output_file_lists_only_its_own_files(qapp, monkeypatch, tmp_path):
    """An output file in a big folder must not make the whole folder searched."""
    names = ("out.json", "out.txt", "out.html", "out_2026-01.json", "other.json")
    for name in names:
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "Chat").mkdir()
    (tmp_path / "Chat" / "out.json").write_text("x", encoding="utf-8")

    files = _run_worker(monkeypatch, tmp_path / "out.json")

    assert sorted(Path(path).name for path in files) == [
        "out.html",
        "out.json",
        "out.txt",
        "out_2026-01.json",
    ]
    assert all(Path(path).parent == tmp_path for path in files)


def test_output_file_without_extension(qapp, monkeypatch, tmp_path):
    """The CLI adds .json to a bare name and writes the exports beside it."""
    for name in ("mychat.json", "mychat.html"):
        (tmp_path / name).write_text("x", encoding="utf-8")

    files = _run_worker(monkeypatch, tmp_path / "mychat")

    assert sorted(Path(path).name for path in files) == ["mychat.html", "mychat.json"]


def _saved_messages(tmp_path):
    """A messages file written by the current download."""
    path = tmp_path / "messages.json"
    path.write_text("x", encoding="utf-8")
    return str(path)


def test_requested_export_without_a_file_is_a_warning(qapp, tmp_path):
    window = _window()
    window._last_cmd_args = ["chat", "--html"]
    window._download_started_at = time.time() - 60

    box = _finish(window, [_saved_messages(tmp_path)])

    box.warning.assert_called_once()
    text = box.warning.call_args.args[2]
    assert "HTML" in text
    assert "telegram-download-chat[export]" in text  # Says what to install
    assert any("export" in message.lower() for message in _status(window))


def test_written_export_is_not_reported(qapp, tmp_path):
    window = _window()
    window._last_cmd_args = ["chat", "--html", "--pdf"]
    window._download_started_at = time.time() - 60
    files = []
    for name in ("messages.json", "messages.html", "messages.pdf"):
        (tmp_path / name).write_text("x", encoding="utf-8")
        files.append(str(tmp_path / name))

    box = _finish(window, files)

    box.warning.assert_not_called()
    assert _status(window)[-1] == "Download completed"


def test_an_older_export_does_not_hide_a_failed_one(qapp, tmp_path):
    """The previous run's messages.html must not vouch for this run's export."""
    window = _window()
    window._last_cmd_args = ["chat", "--html"]
    old = tmp_path / "messages.html"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (1000, 1000))  # Written long before the download
    window._download_started_at = time.time() - 60

    box = _finish(window, [_saved_messages(tmp_path), str(old)])

    box.warning.assert_called_once()


def test_no_messages_does_not_blame_the_export(qapp, tmp_path):
    """ "No messages to save" exits 0 without an export: no library is missing."""
    window = _window()
    window._last_cmd_args = ["chat", "--html"]
    old = tmp_path / "messages.json"
    old.write_text("x", encoding="utf-8")
    os.utime(old, (1000, 1000))  # A previous run's messages
    window._download_started_at = time.time() - 60

    box = _finish(window, [str(old)])

    box.warning.assert_not_called()
    assert _status(window)[-1] == "Download completed"


def test_nothing_is_reported_unless_an_export_was_asked_for(qapp):
    window = _window()

    box = _finish(window, [])

    box.warning.assert_not_called()
    assert _status(window)[-1] == "Download completed"


def test_stopped_download_does_not_blame_the_export(qapp):
    """Stopping skips the export on purpose: partial results are not a failure."""
    window = _window()
    window._last_cmd_args = ["chat", "--html"]

    with patch("telegram_download_chat.gui.windows.main_window.QMessageBox") as box:
        window._on_worker_finished([], True, 0)

    box.warning.assert_not_called()


def test_pdf_is_not_previewed_as_text(qapp, tmp_path):
    window = _window()
    pdf = tmp_path / "messages.pdf"
    pdf.write_bytes(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")

    window._show_file_preview(str(pdf))

    window.file_list.preview.setPlainText.assert_called_once()
    assert "not available" in window.file_list.preview.setPlainText.call_args.args[0]
    window.file_list.preview.append.assert_not_called()


def test_text_files_are_still_previewed(qapp, tmp_path):
    window = _window()
    txt = tmp_path / "messages.txt"
    txt.write_text("first\nsecond\n", encoding="utf-8")

    window._show_file_preview(str(txt))

    window.file_list.preview.setPlainText.assert_not_called()
    appended = [call.args[0] for call in window.file_list.preview.append.call_args_list]
    assert appended == ["first", "second"]


def test_one_file_build_installs_the_export_extra():
    """PyInstaller bundles only what is installed, and the exe is what users run."""
    script = (_ROOT / "build_windows.ps1").read_text(encoding="utf-8")
    installs = re.findall(r"pip install[^\n]*", script)

    assert any(re.search(r'-e\s+"?\.\[export\]', line) for line in installs)


def test_gui_extra_ships_the_export_libraries():
    """pip install "telegram-download-chat[gui]" must make the GUI's boxes work."""
    pyproject = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    gui = re.search(r"^gui\s*=\s*\[(.*?)^\]", pyproject, re.S | re.M).group(1)

    assert '"jinja2' in gui and '"reportlab' in gui
