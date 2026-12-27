"""Notifications of Windows and messages to Discord, for when nobody is looking at the app."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

from forge_master import discord
from forge_master.ui import theme

SHOWN_MS = 10_000


class Alerts(QObject):
    discord_answered = Signal(str)
    """The key of what went wrong with a message to Discord, or an empty text."""

    def __init__(self, window: QWidget, bring_up: Callable[[], None]) -> None:
        super().__init__(window)
        self._window = window
        self.webhook = ""
        self._tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            # Windows shows a notification only for an icon that is in the tray.
            self._tray = QSystemTrayIcon(theme.app_icon(), self)
            self._tray.messageClicked.connect(bring_up)
            self._tray.activated.connect(lambda reason: bring_up())
            self._tray.show()

    def name(self, text: str) -> None:
        if self._tray is not None:
            self._tray.setToolTip(text)

    def show(self, title: str, text: str, trouble: bool = False) -> None:
        """On this PC."""
        QApplication.alert(self._window)
        if self._tray is not None and QSystemTrayIcon.supportsMessages():
            kinds = QSystemTrayIcon.MessageIcon
            self._tray.showMessage(title, text, kinds.Warning if trouble else kinds.Information, SHOWN_MS)

    def send(self, *notes: discord.Note) -> None:
        """To Discord, as one message."""
        if self.webhook:
            discord.post_later(self.webhook, notes, self._answered)

    def _answered(self, problem: str) -> None:
        try:
            self.discord_answered.emit(problem)
        except RuntimeError:
            pass  # the app was closed in the meantime

    def close(self) -> None:
        if self._tray is not None:
            self._tray.hide()
