from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit, QSpinBox, QVBoxLayout, QWidget

from forge_master import __version__
from forge_master.discord import is_address
from forge_master.domain.progress import (
    ALERTS, DISCORD, MEMORY_LEFT_RANGE, MEMORY_USED_RANGE, TEXT_SIZES, THEMES, WATCH_EVERY, Progress,
)
from forge_master.memory import GIGABYTE, Use
from forge_master.news import NEWS
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.updates import Updater
from forge_master.update import KEY_PAGE, is_key
from forge_master.ui.widgets import Switch, button, card, chip, flow, label, row, scrolled, segment

KEY_PROBLEMS = ("update_need_key", "update_bad_key")


class SettingsPage(QWidget):
    """How the app looks, when it calls, and where it keeps things."""

    look_chosen = Signal(str)
    ease_changed = Signal()
    """The text size, the contrast or the colours."""
    alerts_changed = Signal()
    alert_tried = Signal()
    webhook_changed = Signal(str)
    """An address that Discord could have given, or an empty text."""
    webhook_tried = Signal()
    report_asked = Signal(str)
    """With what the player wrote about it."""
    watching_changed = Signal()
    """How often to look at the game while there is only waiting to do."""
    memory_changed = Signal()
    key_changed = Signal(str)
    """One that GitHub could have given, or an empty text."""
    updates_changed = Signal()
    """Whether to look for new versions without being asked."""

    def __init__(
        self, translate: Translator, storage: Path, reports: Path, explorer: Path, planner: str, bugs: Path,
        updater: Updater,
    ) -> None:
        super().__init__()
        self._translate = translate
        self._storage = storage
        self._updater = updater
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        self._area = scrolled(content)
        QVBoxLayout(self).addWidget(self._area)

        self._titles = {name: label("heading") for name in (
            "look", "ease", "updates", "news", "waiting", "memory", "alerts", "discord", "bugs", "explorer", "files",
        )}
        holder, column = card()
        self._looks = {name: button() for name in THEMES}
        choice, self._look_group = segment(self._looks.values(), self)
        for name, made in self._looks.items():
            made.clicked.connect(lambda _=False, name=name: self.look_chosen.emit(name))
        column.addWidget(self._titles["look"])
        column.addLayout(row(choice, None))
        layout.addWidget(holder)

        layout.addWidget(self._build_ease())
        layout.addWidget(self._build_updates())
        self._news = self._build_news()
        layout.addWidget(self._news)
        layout.addWidget(self._build_waiting())
        layout.addWidget(self._build_memory())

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

    def _build_ease(self) -> QWidget:
        holder, column = card()
        self._text_title, self._ease_keys = label("headline"), label("small", wrap=True)
        self._text_sizes = {size: button() for size in TEXT_SIZES}
        choice, self._text_group = segment(self._text_sizes.values(), self)
        self._strong, self._safe = Switch(), Switch()
        for made in (*self._text_sizes.values(), self._strong, self._safe):
            made.clicked.connect(self.ease_changed)
        column.addWidget(self._titles["ease"])
        column.addLayout(row(self._text_title, choice, None, spacing=16))
        column.addWidget(self._ease_keys)
        column.addWidget(self._strong)
        column.addWidget(self._safe)
        return holder

    @property
    def text_size(self) -> int:
        return next((size for size, made in self._text_sizes.items() if made.isChecked()), TEXT_SIZES[0])

    @text_size.setter
    def text_size(self, size: int) -> None:
        self._text_sizes[size].setChecked(True)

    @property
    def strong_contrast(self) -> bool:
        return self._strong.isChecked()

    @property
    def safe_colors(self) -> bool:
        return self._safe.isChecked()

    def _build_updates(self) -> QWidget:
        holder, column = card()
        self._update_state, self._update_look = label(wrap=True), button()
        self._update_look.clicked.connect(self._updater.look)
        self._find_updates = Switch()
        self._find_updates.toggled.connect(self.updates_changed)
        self._key_hint, self._key, self._key_make = label("small", wrap=True), QLineEdit(), button()
        self._key.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self._key.textChanged.connect(self._on_key)
        self._key_make.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(KEY_PAGE)))
        state = row(self._update_state, self._update_look, spacing=14)
        state.setStretch(0, 1)
        line = row(self._key, self._key_make, spacing=14)
        line.setStretch(0, 1)
        column.addWidget(self._titles["updates"])
        column.addLayout(state)
        column.addWidget(self._find_updates)
        column.addWidget(self._key_hint)
        column.addLayout(line)
        self._updater.changed.connect(self.show_update)
        return holder

    def _build_news(self) -> QWidget:
        """What changed in this version, and in the ones before it when asked."""
        holder, column = card()
        column.addWidget(self._titles["news"])
        self._older, older = QWidget(), QVBoxLayout()
        older.setContentsMargins(0, 0, 0, 0)
        older.setSpacing(14)
        self._older.setLayout(older)
        for news in NEWS:
            words = QVBoxLayout()
            words.setSpacing(4)
            title = label("headline")
            title.setText(f"{news.version}  ({news.date})")
            words.addWidget(title)
            for about, change in news.changes:
                line = label(wrap=True)
                line.setTextFormat(Qt.TextFormat.RichText)
                line.setText(f"<b>{escape(about)}:</b> {escape(change)}")
                words.addWidget(line)
            (column if news is NEWS[0] else older).addLayout(words)
        self._older.hide()
        self._older_switch = button()
        self._older_switch.clicked.connect(self._on_older)
        column.addWidget(self._older)
        column.addLayout(row(self._older_switch, None))
        return holder

    @Slot()
    def _on_older(self) -> None:
        self._older.setVisible(self._older.isHidden())
        self._name_older()

    def _name_older(self) -> None:
        self._older_switch.setText(self._translate("news_older" if self._older.isHidden() else "news_less"))

    def show_news(self) -> None:
        """Scrolls to the update log."""
        self._area.widget().layout().activate()
        self._area.verticalScrollBar().setValue(self._news.y())

    def _build_waiting(self) -> QWidget:
        holder, column = card()
        self._paces = {seconds: button() for seconds in WATCH_EVERY}
        choice, self._pace_group = segment(self._paces.values(), self)
        for made in self._paces.values():
            made.clicked.connect(self.watching_changed)
        self._waiting_hint = label("small", wrap=True)
        column.addWidget(self._titles["waiting"])
        column.addLayout(row(choice, None))
        column.addWidget(self._waiting_hint)
        return holder

    def _build_memory(self) -> QWidget:
        holder, column = card()
        self._limits = {"left": QSpinBox(), "emulator": QSpinBox()}
        self._limits["left"].setRange(*MEMORY_LEFT_RANGE)
        self._limits["emulator"].setRange(*MEMORY_USED_RANGE)
        self._warns = {name: Switch() for name in self._limits}
        self._memory_now, self._memory_hint = label("muted", wrap=True), label("small", wrap=True)
        self._used: Use | None = None
        column.addWidget(self._titles["memory"])
        for name, box in self._limits.items():
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self.memory_changed)
            self._warns[name].toggled.connect(self.memory_changed)
            self._warns[name].toggled.connect(box.setEnabled)
            column.addLayout(row(self._warns[name], box, None, spacing=14))
        column.addWidget(self._memory_now)
        column.addWidget(self._memory_hint)
        return holder

    @property
    def watch_every(self) -> int:
        return next((seconds for seconds, made in self._paces.items() if made.isChecked()), WATCH_EVERY[0])

    @property
    def memory_alerts(self) -> frozenset[str]:
        return frozenset(name for name, made in self._warns.items() if made.isChecked())

    @property
    def memory_left(self) -> int:
        return self._limits["left"].value()

    @property
    def memory_used(self) -> int:
        return self._limits["emulator"].value()

    @property
    def find_updates(self) -> bool:
        return self._find_updates.isChecked()

    def load_choices(self, progress: Progress, key: str) -> None:
        """What came with version 1.2 and later."""
        self.text_size = progress.text_size
        self._strong.setChecked(progress.strong_contrast)
        self._safe.setChecked(progress.safe_colors)
        self._paces[progress.watch_every].setChecked(True)
        made = (*self._limits.values(), *self._warns.values(), self._find_updates, self._key)
        for widget in made:
            widget.blockSignals(True)
        self._limits["left"].setValue(progress.memory_left)
        self._limits["emulator"].setValue(progress.memory_used)
        for name, switch in self._warns.items():
            switch.setChecked(name in progress.memory_alerts)
            self._limits[name].setEnabled(name in progress.memory_alerts)
        self._find_updates.setChecked(progress.find_updates)
        self._key.setText(key)
        for widget in made:
            widget.blockSignals(False)
        self.show_update()

    def show_memory(self, used: Use | None) -> None:
        """What is in use now, to choose the limits by."""
        self._used = used
        if used is None:
            self._memory_now.setText("")
        else:
            words = {
                "left": f"{used.left / GIGABYTE:.1f}", "most": f"{used.most / GIGABYTE:.0f}",
                "percent": round(100 * used.share_left), "emulator": f"{used.emulator / GIGABYTE:.1f}",
            }
            self._memory_now.setText(self._translate("memory_now" if used.emulator else "memory_now_alone", **words))
        self._memory_now.setVisible(used is not None)

    @Slot()
    def _on_key(self) -> None:
        text = self._key.text().strip()
        if not text or is_key(text):
            self.key_changed.emit(text)

    @Slot()
    def show_update(self) -> None:
        updater, words = self._updater, {"mine": __version__}
        if updater.release is not None:
            words["version"] = updater.release.version
        self._update_state.setText(self._translate(updater.words, **updater.figures, **words))
        self._update_look.setEnabled(not updater.busy)
        # In a public repository nobody needs a key.
        needed = bool(self._key.text()) or updater.problem in KEY_PROBLEMS and updater.state in ("failed", "checking")
        for made in (self._key_hint, self._key, self._key_make):
            made.setVisible(needed or made is self._key and self._key.hasFocus())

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
        self._text_title.setText(translate("ease_text"))
        for size, made in self._text_sizes.items():
            made.setText(translate(f"ease_text_{size}"))
            made.setAccessibleName(f"{translate('ease_text')}: {made.text()}")
        self._ease_keys.setText(translate("ease_keys"))
        self._strong.setText(translate("ease_strong"))
        self._safe.setText(translate("ease_safe"))
        for name, made in self._alerts.items():
            made.setText(translate(f"alert_{name}"))
        for name, made in self._events.items():
            made.setText(translate(f"discord_event_{name}"))
        self.show_update()
        self._update_look.setText(translate("update_look"))
        self._name_older()
        self._find_updates.setText(translate("update_by_itself"))
        self._key_hint.setText(translate("update_key_hint"))
        self._key.setPlaceholderText(translate("update_key"))
        self._key.setAccessibleName(translate("update_key"))
        self._key_make.setText(translate("update_key_make"))
        for seconds, made in self._paces.items():
            made.setText(translate(f"waiting_{seconds}"))
        self._waiting_hint.setText(translate("waiting_hint"))
        for name, made in self._warns.items():
            made.setText(translate(f"memory_warn_{name}"))
            self._limits[name].setSuffix(translate(f"memory_unit_{name}"))
            self._limits[name].setAccessibleName(translate(f"memory_warn_{name}"))
        self._memory_hint.setText(translate("memory_hint"))
        self.show_memory(self._used)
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
