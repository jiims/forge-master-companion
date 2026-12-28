"""The latest of what happened, newest first, with a coloured word for the kind of thing it was."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from forge_master.ui import pictures, theme
from forge_master.ui.widgets import clear, label, scrolled

SHOWN = 40
TAG_WIDTH = 78
PICTURE = 36


class ActivityList(QWidget):
    def __init__(self) -> None:
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        self._column = QVBoxLayout(content)
        self._column.setContentsMargins(0, 0, 6, 0)
        self._column.setSpacing(15)
        self._column.addStretch(1)
        outer.addWidget(scrolled(content))

    def clear(self) -> None:
        clear(self._column)
        self._column.addStretch(1)

    def add(self, tag: str, words: str, title: str, detail: str = "", rolls: str = "", item: str = "") -> None:
        """tag: "good", "plain", "mission" or "bad", as in theme.py. ``rolls`` is rich text.
        ``item`` is the name of the one to show a picture of."""
        ground, color = theme.look().tags[tag]
        line = QFrame()
        across = QHBoxLayout(line)
        across.setContentsMargins(0, 0, 0, 0)
        across.setSpacing(12)
        mark = QLabel(words)
        theme.make_room(mark, width=TAG_WIDTH)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"background: {ground}; color: {color}; border-radius: 8px; padding: 4px 0;"
            f"font-size: {theme.px(12)}px; font-weight: 700;"
        )
        across.addWidget(mark, alignment=Qt.AlignmentFlag.AlignTop)
        drawn = pictures.shown("item", item, PICTURE) if item else None
        if drawn is not None:
            across.addWidget(drawn, alignment=Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(1)
        name = label("headline" if detail else "", wrap=True)
        name.setText(title)
        text.addWidget(name)
        if rolls:
            found = label("small", wrap=True)
            found.setTextFormat(Qt.TextFormat.RichText)
            found.setText(rolls)
            text.addWidget(found)
        if detail:
            more = label("small", wrap=True)
            more.setText(detail)
            text.addWidget(more)
        across.addLayout(text, stretch=1)
        self._column.insertWidget(0, line)
        while self._column.count() > SHOWN + 1:
            gone = self._column.takeAt(self._column.count() - 2)
            gone.widget().hide()
            gone.widget().deleteLater()
