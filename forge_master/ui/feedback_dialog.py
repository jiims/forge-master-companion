"""Asks what the player wants to tell, and opens GitHub with it."""

from __future__ import annotations

from PySide6.QtCore import QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QDialog, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from forge_master import feedback
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, label, row, segment

LONGEST_TITLE = 120


class FeedbackDialog(QDialog):
    """Keeps what was typed when it is closed, until it has been sent."""

    file_asked = Signal(str)
    """A report file is wanted as well. With what the player wrote."""

    def __init__(self, translate: Translator, parent: QWidget) -> None:
        super().__init__(parent)
        self._translate = translate
        self.setModal(True)
        self.setMinimumWidth(560)
        self.setProperty("page", "dailies")  # for the colour of the button
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(14)
        self._heading = label("heading")
        self.kinds = {kind: button() for kind in feedback.KINDS}
        choice, self._group = segment(self.kinds.values(), self)
        self.kinds["bug"].setChecked(True)
        for made in self.kinds.values():
            made.setAutoDefault(False)
            made.clicked.connect(self._show_kind)
        self.title, self.words = QLineEdit(), QPlainTextEdit()
        self.title.setMaxLength(LONGEST_TITLE)
        self.title.textChanged.connect(self._show_ready)
        self.words.setProperty("role", "typed")
        self.words.setTabChangesFocus(True)
        self.words.setMinimumHeight(150)
        self.with_file = Switch()
        self._file_hint, self._hint = label("small", wrap=True), label("small", wrap=True)
        self.problem = label("warning", wrap=True)
        self.problem.hide()
        self.send, self._cancel = button("primary"), button()
        self.send.setDefault(True)
        self.send.clicked.connect(self._send)
        self._cancel.setAutoDefault(False)
        self._cancel.clicked.connect(self.reject)
        layout.addWidget(self._heading)
        layout.addLayout(row(choice, None))
        for made in (self.title, self.words, self.with_file, self._file_hint, self._hint, self.problem):
            layout.addWidget(made)
        layout.addLayout(row(None, self._cancel, self.send))
        self.retranslate()
        self._show_ready()

    @property
    def kind(self) -> str:
        return next(kind for kind, made in self.kinds.items() if made.isChecked())

    def ask(self) -> None:
        self.problem.hide()
        self.open()
        self.title.setFocus()

    @Slot()
    def _show_kind(self) -> None:
        self.words.setPlaceholderText(self._translate(f"feedback_words_{self.kind}"))
        self.with_file.setVisible(self.kind != "idea")
        self._file_hint.setVisible(self.kind != "idea")

    @Slot()
    def _show_ready(self) -> None:
        self.send.setEnabled(bool(self.title.text().strip()))

    @Slot()
    def _send(self) -> None:
        kind, title, words = self.kind, self.title.text(), feedback.text(self.words.toPlainText())
        address = feedback.page(kind, title, words)
        if len(address) > feedback.LONGEST:
            QGuiApplication.clipboard().setText(words)
            address = feedback.page(kind, title, self._translate("feedback_paste"))
        if not QDesktopServices.openUrl(QUrl.fromEncoded(address.encode("ascii"))):
            QGuiApplication.clipboard().setText(f"{title.strip()}\n\n{words}")
            self.problem.setText(self._translate("feedback_no_browser", page=feedback.LIST))
            self.problem.show()
            return
        if kind != "idea" and self.with_file.isChecked():
            self.file_asked.emit(f"{title.strip()}\n{self.words.toPlainText().strip()}".strip())
        self.title.clear()
        self.words.clear()
        self.with_file.setChecked(False)
        self.accept()

    def retranslate(self) -> None:
        translate = self._translate
        self.setWindowTitle(translate("feedback"))
        self._heading.setText(translate("feedback_heading"))
        for kind, made in self.kinds.items():
            made.setText(translate(f"feedback_{kind}"))
        self.title.setPlaceholderText(translate("feedback_title"))
        self.title.setAccessibleName(translate("feedback_title"))
        self.words.setAccessibleName(translate("feedback_details"))
        self.with_file.setText(translate("feedback_file"))
        self._file_hint.setText(translate("feedback_file_hint"))
        self._hint.setText(translate("feedback_hint"))
        self._cancel.setText(translate("feedback_cancel"))
        self.send.setText(translate("feedback_send"))
        self._show_kind()
