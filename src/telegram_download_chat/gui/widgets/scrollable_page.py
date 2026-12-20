"""A tab page that scrolls its form when the window is too short for it."""

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QComboBox,
    QFrame,
    QScrollArea,
    QWidget,
)

# Fields whose value the mouse wheel changes.
_WHEEL_FIELDS = (QComboBox, QAbstractSpinBox)


class _WheelGuard(QObject):
    """Sends the wheel over an unfocused field to the page that scrolls.

    One guard lives as long as the module. A page cannot be the filter itself:
    while Qt destroys a page, its fields still get events, and a Python
    ``eventFilter`` on the half-destroyed page crashes the process.
    """

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Scroll the page with the wheel over a field that has no focus.

        Args:
            watched: The field the event is for
            event: The event

        Returns:
            True when the wheel scrolled the page instead of the field.
        """
        if event.type() != QEvent.Wheel or watched.hasFocus():
            return False
        page = watched.parent()
        while page is not None and not isinstance(page, ScrollablePage):
            page = page.parent()
        if page is None:
            return False
        page.wheelEvent(event)
        return True


_wheel_guard = None


def _guard() -> _WheelGuard:
    """The shared wheel guard, made on first use (it needs a QApplication)."""
    global _wheel_guard
    if _wheel_guard is None:
        _wheel_guard = _WheelGuard()
    return _wheel_guard


class ScrollablePage(QScrollArea):
    """Tab page whose form scrolls inside the tab instead of growing the window.

    A plain ``QWidget`` page makes the tab widget reserve the height of the
    tallest form, so the window could not be shorter than about 1000 px. With
    Windows display scaling on that is more than the screen has: a 3200x2000
    panel at 250% leaves 1280x752 logical pixels, and the bottom of the window
    (files, preview, status bar) was pushed off the screen. The page keeps a
    small minimum here, so the tab and the window can shrink, and scrolls when
    the form does not fit.

    Build the form on ``body``, which is what ``self`` was for a plain page.
    """

    def __init__(self, parent=None):
        """Initialize the page.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)

        self.body = QWidget()
        self.setWidget(self.body)

        # A plain page let the tab pane's own background show through. A scroll
        # area does not: setWidget() makes the body fill its background, and
        # the viewport fills its own, with the palette's Window color instead
        # of the one the style paints the pane with. Make both transparent.
        self.body.setAutoFillBackground(False)
        self.viewport().setAutoFillBackground(False)

    def sizeHint(self) -> QSize:
        """The form's size hint, so a roomy window lays out as before.

        QScrollArea asks for a fixed 256x192 regardless of its content, which
        would squeeze the form and hand the room to the file list.

        Returns:
            The size the form on ``body`` asks for.
        """
        layout = self.body.layout()
        return layout.sizeHint() if layout is not None else super().sizeHint()

    def showEvent(self, event):
        """Keep the wheel for scrolling the page while a field is not focused.

        Qt gives a wheel event to the widget under the cursor, focused or not.
        In a page that scrolls, wheeling past a combo box, spin box or date
        edit would change its value instead of scrolling. The form is built
        after ``__init__``, so the fields are collected here.

        Args:
            event: The show event
        """
        super().showEvent(event)
        for field in self.body.findChildren(QWidget):
            if isinstance(field, _WHEEL_FIELDS):
                # WheelFocus, their default, would focus the field on a wheel.
                field.setFocusPolicy(Qt.StrongFocus)
                # Installing the same filter again does not add a second one.
                field.installEventFilter(_guard())
