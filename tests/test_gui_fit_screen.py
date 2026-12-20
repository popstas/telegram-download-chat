"""The GUI has to fit a display that Windows scaling made small in logical pixels.

A 3200x2000 panel at 250% leaves 1280x752 logical pixels. The window grew to
its minimum height of about 1000 px there, because the tab pages were plain
widgets and the tab widget reserved the tallest form: the bottom of the window
(files, preview, status bar) was pushed off the screen and could not be
reached. Sizes that hold text also have to follow the font: a larger Windows
text size is common on scaled displays, and it clipped the "Settings" row.
"""

import os
from unittest.mock import MagicMock, patch

import pytest

# Allow the Qt-based tests to run without a display (e.g. CI).
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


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
    _WINDOWS.append(window)
    return window


def _download_tab():
    from telegram_download_chat.gui.tabs.download_tab import DownloadTab

    with patch.object(DownloadTab, "_load_settings", lambda self: None):
        tab = DownloadTab()
    _WINDOWS.append(tab)
    return tab


def _scaled(font, factor=2.5):
    """A copy of ``font`` at ``factor`` times its size, in points or in pixels.

    The factor is generous on purpose: the offscreen platform's fonts are
    smaller than a real desktop's, and the test must be big enough to clip the
    old hard-coded sizes.
    """
    from PySide6.QtGui import QFont

    bigger = QFont(font)
    if font.pointSizeF() > 0:
        bigger.setPointSizeF(font.pointSizeF() * factor)
    else:
        bigger.setPixelSize(int(font.pixelSize() * factor))
    return bigger


def test_pages_ask_for_their_form_but_do_not_demand_it(qapp):
    """A roomy window lays out as before; a short one can shrink the page."""
    window = _window()
    pages = (window.download_tab, window.convert_tab, window.settings_tab)
    for page in pages:
        # The page asks for what its form needs...
        assert page.sizeHint() == page.body.layout().sizeHint()
        # ...but only demands the scroll area's small minimum.
        assert page.minimumSizeHint().height() < page.sizeHint().height()
    # So the tab widget still asks for the tallest form.
    tallest = max(page.sizeHint().height() for page in pages)
    assert window.tab_widget.sizeHint().height() >= tallest


def test_short_window_scrolls_the_form_instead_of_growing(qapp):
    window = _window()

    # The Settings form is no longer the window's minimum height.
    shortest = window.minimumSizeHint().height()
    assert shortest < window.settings_tab.sizeHint().height()

    window.resize(900, shortest)
    window.show()
    qapp.processEvents()
    assert window.height() == shortest

    # The form that does not fit scrolls inside the tab instead.
    settings = window.settings_tab
    window.tab_widget.setCurrentWidget(settings)
    qapp.processEvents()
    assert settings.verticalScrollBar().maximum() > 0


def test_default_size_is_fitted_to_the_screen(qapp):
    """The 900x700 default is wider than the offscreen platform's 800 px screen."""
    window = _window()
    window.show()
    qapp.processEvents()

    available = window.screen().availableGeometry()
    frame = window.frameGeometry()
    assert frame.width() <= available.width()
    assert frame.height() <= available.height()


def test_window_is_shrunk_to_a_small_work_area(qapp):
    """A 1280x752 work area at 250%: the frame may not stick out of it."""
    from PySide6.QtCore import QRect

    from telegram_download_chat.gui.windows.main_window import MainWindow

    window = _window()
    screen = MagicMock()
    screen.availableGeometry.return_value = QRect(0, 0, 1000, 600)
    with patch.object(MainWindow, "screen", lambda self: screen):
        window._fit_to_screen()
        assert window.width() == 900  # Fits, so it is left alone
        assert window.height() == 600  # The 700 px default was shrunk

        window.move(10, 300)  # Its bottom is below the work area now
        window._fit_to_screen()
        assert window.y() == 0


def test_window_is_moved_inside_on_every_side(qapp):
    """A restored position can be off the top, the left or the right edge."""
    from PySide6.QtCore import QRect

    from telegram_download_chat.gui.windows.main_window import MainWindow

    window = _window()
    screen = MagicMock()
    screen.availableGeometry.return_value = QRect(0, 0, 1000, 600)
    with patch.object(MainWindow, "screen", lambda self: screen):
        window.resize(800, 500)
        window.move(-40, -30)  # Off the top and the left
        window._fit_to_screen()
        assert (window.x(), window.y()) == (0, 0)

        window.move(400, 50)  # Off the right
        window._fit_to_screen()
        assert (window.x(), window.y()) == (200, 50)


def test_maximized_window_is_left_alone(qapp):
    """On Windows a maximized frame reaches past the work area by its border."""
    from PySide6.QtCore import QRect

    from telegram_download_chat.gui.windows.main_window import MainWindow

    window = _window()
    window.resize(800, 500)
    window.move(-8, -8)
    screen = MagicMock()
    screen.availableGeometry.return_value = QRect(0, 0, 1000, 600)
    with patch.object(MainWindow, "screen", lambda self: screen), patch.object(
        MainWindow, "isMaximized", lambda self: True
    ):
        window._fit_to_screen()
    assert (window.x(), window.y()) == (-8, -8)


def test_window_is_fitted_again_once_it_is_framed(qapp):
    """On Linux the title bar comes after the first fit and must be counted."""
    from telegram_download_chat.gui.windows.main_window import MainWindow

    window = _window()
    window.show()  # A hidden window gets its move events only when shown
    qapp.processEvents()
    window._refit_when_framed = True
    with patch.object(MainWindow, "_fit_to_screen") as fit:
        with patch.object(MainWindow, "_has_frame", lambda self: False):
            window.move(window.x() + 1, window.y())
            qapp.processEvents()
        fit.assert_not_called()  # Still no frame: nothing to count yet

        with patch.object(MainWindow, "_has_frame", lambda self: True):
            window.move(window.x() + 1, window.y())
            qapp.processEvents()
            window.move(window.x() + 1, window.y())
            qapp.processEvents()
        fit.assert_called_once()  # Once the frame is there, and only once


def test_wheel_over_an_unfocused_field_scrolls_the_page(qapp):
    """Wheeling down a short page must not change a combo box on the way."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    window = _window()
    window.resize(900, window.minimumSizeHint().height())
    window.show()
    qapp.processEvents()
    page = window.download_tab
    window.tab_widget.setCurrentWidget(page)
    qapp.processEvents()
    assert page.verticalScrollBar().maximum() > 0

    combo = page.sort_combo
    assert combo.focusPolicy() == Qt.StrongFocus
    combo.setCurrentIndex(0)
    window.setFocus()
    assert not combo.hasFocus()

    def wheel_down():
        center = QPointF(combo.rect().center())
        event = QWheelEvent(
            center,
            QPointF(combo.mapToGlobal(combo.rect().center())),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        qapp.sendEvent(combo, event)

    before = page.verticalScrollBar().value()
    wheel_down()
    assert combo.currentIndex() == 0
    assert page.verticalScrollBar().value() > before

    # A focused field still takes the wheel, as the user means it to.
    combo.setFocus()
    qapp.processEvents()
    assert combo.hasFocus()
    wheel_down()
    assert combo.currentIndex() == 1


def test_text_sized_widgets_follow_the_font(qapp):
    """A larger text size must not clip the "Settings" row, the buttons, the bar."""
    from PySide6.QtGui import QFontMetrics

    old = qapp.font()
    big = _scaled(old)
    qapp.setFont(big)
    try:
        # The app font really is bigger now (so the sizes below are tested).
        assert QFontMetrics(qapp.font()).height() > QFontMetrics(old).height()
        tab = _download_tab()

        tree = tab.settings_tree
        assert tree.viewport().height() >= tree.sizeHintForRow(0)

        # Squeeze the form to its minimum: the buttons and the bar keep the
        # height their text needs.
        tab.settings_widget.setVisible(True)
        tab.progress.setVisible(True)
        tab.resize(900, tab.minimumSizeHint().height())
        tab.show()
        qapp.processEvents()
        for button in (tab.start_btn, tab.stop_btn):
            assert button.height() >= button.minimumSizeHint().height()
        assert tab.progress.height() >= tab.progress.fontMetrics().height() + 8
    finally:
        qapp.setFont(old)


def test_progress_track_grows_with_the_font(qapp):
    from PySide6.QtWidgets import QProgressBar

    from telegram_download_chat.gui.utils.styles import (
        progress_bar_height,
        progress_bar_stylesheet,
    )

    bar = QProgressBar()
    default = progress_bar_height(bar)

    bar.setFont(_scaled(bar.font()))
    assert progress_bar_height(bar) > default
    assert f"height: {progress_bar_height(bar)}px" in progress_bar_stylesheet(
        height=progress_bar_height(bar)
    )
