from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from forge_master.discord import is_address
from forge_master.domain.progress import ALERTS, DISCORD, THEMES
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, chip, flow, label, row, scrolled, segment


class SettingsPage(QWidget):
    """How the app looks, when it calls, and where it keeps things."""

    look_chosen = Signal(str)
    alerts_changed = Signal()
    alert_tried = Signal()
    webhook_changed = Signal(str)
    """An address that Discord could have given, or an empty text."""
    webhook_tried = Signal()
    report_asked = Signal(str)
    """With what the player wrote about it."""

    def __init__(
        self, translate: Translator, storage: Path, reports: Path, explorer: Path, planner: str, bugs: Path
    ) -> None:
        super().__init__()
        self._translate = translate
        self._storage = storage
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        QVBoxLayout(self).addWidget(scrolled(content))

        self._titles = {name: label("heading") for name in ("look", "alerts", "discord", "bugs", "explorer", "files")}
        holder, column = card()
        self._looks = {name: button() for name in THEMES}
        choice, self._look_group = segment(self._looks.values(), self)
        for name, made in self._looks.items():
            made.clicked.connect(lambda _=False, name=name: self.look_chosen.emit(name))
        column.addWidget(self._titles["look"])
        column.addLayout(row(choice, None))
        layout.addWidget(holder)

        holder, column = card()
        column.addWidget(self._titles["alerts"])
        self._alerts = {name: Switch() for name in ALERTS}
        for made in self._alerts.values():
            made.toggled.connect(self.alerts_changed)
            column.addWidget(made)
        self._alerts_hint, self._try = label("small", wrap=True), button()
        self._try.clicked.connect(self.alert_tried)
        line = row(self._alerts_hint, self._try, spacing=14)
        line.setStretch(0, 1)
        column.addLayout(line)
        layout.addWidget(holder)

        holder, column = card()
        column.addWidget(self._titles["discord"])
        self._discord_hint, self._discord_state = label("small", wrap=True), label("small", wrap=True)
        self._discord_problem = ""
        self._webhook, self._webhook_try = QLineEdit(), button()
        # It is as good as a password.
        self._webhook.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self._webhook.textChanged.connect(self._on_webhook)
        self._webhook_try.clicked.connect(self.webhook_tried)
        line = row(self._webhook, self._webhook_try, spacing=14)
        line.setStretch(0, 1)
        column.addWidget(self._discord_hint)
        column.addLayout(line)
        column.addWidget(self._discord_state)
        self._discord_which = label("muted")
        column.addWidget(self._discord_which)
        self._events = {name: chip() for name in DISCORD}
        for made in self._events.values():
            made.toggled.connect(self.alerts_changed)
        column.addWidget(flow(self._events.values()))
        layout.addWidget(holder)

        holder, column = card()
        self._bugs_hint, self._bugs_state = label("small", wrap=True), label("small", wrap=True)
        self._bugs_said: tuple[str, dict[str, str]] | None = None
        self._bugs_note, self._bugs_make, self._bugs_open = QLineEdit(), button(), button()
        self._bugs_note.setMaxLength(1000)
        self._bugs_note.returnPressed.connect(self._ask_report)
        self._bugs_make.clicked.connect(self._ask_report)
        self._bugs_open.clicked.connect(lambda: self._open_folder(bugs))
        line = row(self._bugs_note, self._bugs_make, self._bugs_open, spacing=14)
        line.setStretch(0, 1)
        column.addWidget(self._titles["bugs"])
        column.addWidget(self._bugs_hint)
        column.addLayout(line)
        column.addWidget(self._bugs_state)
        self._bugs_state.hide()
        layout.addWidget(holder)

        holder, column = card()
        self._explorer_hint = label("small", wrap=True)
        self.scan_bar = ScanBar(translate, ("explore", "explore_start"))
        self._explorer = explorer
        self._explorer_open = button()
        self._explorer_open.clicked.connect(lambda: self._open_folder(self._explorer))
        column.addWidget(self._titles["explorer"])
        column.addWidget(self._explorer_hint)
        column.addLayout(row(self.scan_bar, self._explorer_open, None))
        column.addWidget(self.scan_bar.status)
        layout.addWidget(holder)

        holder, column = card()
        self._files_hint = label("small", wrap=True)
        self._links = {
            "open_storage": QUrl.fromLocalFile(str(storage)),
            "open_reports": QUrl.fromLocalFile(str(reports)),
            "open_planner": QUrl(planner),
        }
        self._buttons = {key: button() for key in self._links}
        for key, made in self._buttons.items():
            made.clicked.connect(lambda _=False, key=key: QDesktopServices.openUrl(self._links[key]))
        column.addWidget(self._titles["files"])
        column.addWidget(self._files_hint)
        column.addLayout(row(*self._buttons.values(), None))
        layout.addWidget(holder)
        layout.addStretch(1)

    @staticmethod
    def _open_folder(folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @Slot()
    def _ask_report(self) -> None:
        self.report_asked.emit(self._bugs_note.text().strip())
        self._bugs_note.clear()

    def show_report(self, key: str, **params: str) -> None:
        self._bugs_said = key, params
        self._bugs_state.setText(self._translate(key, **params))
        self._bugs_state.show()

    @property
    def alerts(self) -> frozenset[str]:
        return frozenset(name for name, made in self._alerts.items() if made.isChecked())

    @property
    def discord(self) -> frozenset[str]:
        return frozenset(name for name, made in self._events.items() if made.isChecked())

    @Slot()
    def _on_webhook(self) -> None:
        text = self._webhook.text().strip()
        fits = is_address(text)
        self._webhook_try.setEnabled(fits)
        self.show_discord("discord_bad_address" if text and not fits else "")
        self.webhook_changed.emit(text if fits else "")

    def show_discord(self, key: str) -> None:
        """How the last message went, or what is wrong with the address."""
        self._discord_problem = key
        self._discord_state.setText(self._translate(key) if key else "")
        self._discord_state.setVisible(bool(key))

    def show_look(self, look: str) -> None:
        self._looks[look].setChecked(True)

    def load(
        self, look: str, alerts: frozenset[str], webhook: str = "", discord: frozenset[str] = frozenset(DISCORD)
    ) -> None:
        self._webhook.setText(webhook)
        self._on_webhook()
        self._looks[look].setChecked(True)
        for switches, on in ((self._alerts, alerts), (self._events, discord)):
            for name, made in switches.items():
                made.blockSignals(True)
                made.setChecked(name in on)
                made.blockSignals(False)

    def retranslate(self) -> None:
        translate = self._translate
        for name, made in self._titles.items():
            made.setText(translate(f"settings_{name}"))
        for name, made in self._looks.items():
            made.setText(translate(f"look_{name}"))
        for name, made in self._alerts.items():
            made.setText(translate(f"alert_{name}"))
        for name, made in self._events.items():
            made.setText(translate(f"discord_event_{name}"))
        self._discord_which.setText(translate("discord_which"))
        self._alerts_hint.setText(translate("alerts_hint"))
        self._try.setText(translate("alert_try"))
        self._discord_hint.setText(translate("discord_hint"))
        self._webhook.setPlaceholderText(translate("discord_label"))
        self._webhook.setAccessibleName(translate("discord_label"))
        self._webhook_try.setText(translate("discord_try"))
        self.show_discord(self._discord_problem)
        self._bugs_hint.setText(translate("bugs_hint"))
        self._bugs_note.setPlaceholderText(translate("bugs_note"))
        self._bugs_note.setAccessibleName(translate("bugs_note"))
        self._bugs_make.setText(translate("bugs_make"))
        self._bugs_open.setText(translate("bugs_open"))
        if self._bugs_said is not None:
            self.show_report(self._bugs_said[0], **self._bugs_said[1])
        self._explorer_hint.setText(translate("explorer_hint"))
        self._explorer_open.setText(translate("explore_open"))
        self.scan_bar.retranslate("settings")
        self._files_hint.setText(translate("files_hint", path=self._storage))
        for key, made in self._buttons.items():
            made.setText(translate(key))
