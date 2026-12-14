"""A tab page that scrolls its form when the window is too short for it."""

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QFrame, QScrollArea, QWidget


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
