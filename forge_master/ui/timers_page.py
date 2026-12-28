from __future__ import annotations

import time

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from forge_master.domain.progress import CHORES, ONLY_EGGS, REWARD_SOONEST
from forge_master.domain.timers import UNKNOWN, Timer, duration, merge
from forge_master.ui import theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, clear, label, row, scrolled

ICONS = {"egg": "units", "research": "tech", "forge": "equip"}


class TimersPage(QWidget):
    """What is left of eggs, research and the forge upgrade, as the game shows it."""

    changed = Signal()
    chores_changed = Signal()
    reward_changed = Signal()
    """How often the offline reward is collected."""
    eggs_changed = Signal()
    """Which eggs are hatched."""

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self._translate = translate
        self.timers: list[Timer] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, column = card("hero", spacing=2)
        self._next, self._hint = label("headline", wrap=True), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._next)
        words.addWidget(self._hint)
        self.scan_bar = ScanBar(translate, ("scan_timers", "timers_read"))
        line = QHBoxLayout()
        line.setSpacing(22)
        line.addLayout(words, stretch=1)
        line.addWidget(self.scan_bar)
        column.addLayout(line)
        column.addWidget(self.scan_bar.status)
        layout.addWidget(hero)
        holder, column = card()
        self._chores_title, self._chores_hint = label("heading"), label("small", wrap=True)
        self._chores = {name: Switch() for name in CHORES}
        for made in self._chores.values():
            made.toggled.connect(self.chores_changed)
        self._chores["reward"].toggled.connect(lambda: self.show_reward())
        column.addWidget(self._chores_title)
        column.addLayout(row(*(self._chores[name] for name in CHORES if name != "reward"), None, spacing=26))
        self._eggs_title, self._eggs = label("muted"), QComboBox()
        for rarity in ONLY_EGGS:
            self._eggs.addItem("", rarity)
        self._eggs_title.setBuddy(self._eggs)
        self._eggs.currentIndexChanged.connect(self.eggs_changed)
        column.addLayout(row(self._eggs_title, self._eggs, None, spacing=12))
        self._every, self._reward_next = label("muted"), label("muted")
        self._hours, self._minutes = QSpinBox(), QSpinBox()
        self._hours.setRange(0, 99)
        self._minutes.setRange(0, 59)
        self._minutes.setSingleStep(5)
        for box in (self._hours, self._minutes):
            # Not at every keystroke of a number.
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self._on_every)
        self._full = 0.0
        self._reward_full = label("small", wrap=True)
        self.reward_at = 0.0
        """When it was last collected."""
        column.addLayout(row(
            self._chores["reward"], self._every, self._hours, self._minutes, self._reward_next, None, spacing=12,
        ))
        column.addWidget(self._reward_full)
        column.addWidget(self._chores_hint)
        layout.addWidget(holder)
        content = QWidget()
        self._list = QVBoxLayout(content)
        self._list.setContentsMargins(0, 0, 0, 0)
        self._list.setSpacing(12)
        layout.addWidget(scrolled(content), stretch=1)

    def load(self, timers: list[Timer], chores: frozenset[str] = frozenset()) -> None:
        self.timers = timers
        for name, made in self._chores.items():
            made.blockSignals(True)
            made.setChecked(name in chores)
            made.blockSignals(False)
        self.refresh()

    def load_reward(self, every: int, collected_at: float) -> None:
        """``every`` is in minutes."""
        for box, value in zip((self._hours, self._minutes), divmod(every, 60)):
            box.blockSignals(True)
            box.setMinimum(0)
            box.setValue(value)
            box.blockSignals(False)
        self._limit()
        self.reward_at = collected_at
        self.show_reward()

    def load_eggs(self, only: str) -> None:
        self._eggs.blockSignals(True)
        self._eggs.setCurrentIndex(ONLY_EGGS.index(only))
        self._eggs.blockSignals(False)

    @property
    def only_eggs(self) -> str:
        return self._eggs.currentData()

    @property
    def reward_every(self) -> int:
        return 60 * self._hours.value() + self._minutes.value()

    def reward_left(self) -> float:
        """Seconds until it is collected again. A clock that was set back does not make it longer."""
        every = 60 * self.reward_every
        return max(0.0, min(every, self.reward_at + every - time.time()))

    def _limit(self) -> None:
        self._minutes.setMinimum(0 if self._hours.value() else REWARD_SOONEST)

    @Slot()
    def _on_every(self) -> None:
        self._minutes.blockSignals(True)
        self._limit()
        self._minutes.blockSignals(False)
        self.show_reward()
        self.reward_changed.emit()

    def set_full(self, seconds: float) -> None:
        """After how long nothing is added to the offline reward any more, going by the Tech tree page."""
        if seconds != self._full:
            self._full = seconds
            self.show_reward()

    def show_reward(self) -> None:
        on, left = self._chores["reward"].isChecked(), self.reward_left()
        self._reward_next.setText(
            "" if not on else self._translate("reward_next", left=duration(left)) if left
            else self._translate("reward_now")
        )
        self._reward_full.setText(self._translate("reward_full", time=duration(self._full)))
        self._reward_full.setVisible(0 < self._full < 60 * self.reward_every)

    @property
    def chores(self) -> frozenset[str]:
        return frozenset(name for name, made in self._chores.items() if made.isChecked())

    def take(self, kind: str, shown: tuple[tuple[str, object], ...]) -> None:
        """What the game shows."""
        self.timers = merge(self.timers, kind, shown, time.time())
        self.refresh()
        self.changed.emit()

    def due(self) -> list[Timer]:
        """Those that ran out since the last time this was asked."""
        now = time.time()
        found = [timer for timer in self.timers if not timer.told and not timer.left(now)]
        for timer in found:
            timer.told = True
        if found:
            self.changed.emit()
        return found

    def describe(self, timer: Timer) -> str:
        if timer.name == UNKNOWN:
            return self._translate(f"timer_kind_{timer.kind}")
        return self._translate(f"timer_{timer.kind}", name=timer.name)

    def _remove(self, timer: Timer) -> None:
        self.timers.remove(timer)
        self.refresh()
        self.changed.emit()

    def retranslate(self) -> None:
        translate = self._translate
        self._hint.setText(translate("timer_hint"))
        self.scan_bar.retranslate("timers")
        self._chores_title.setText(translate("chores_title"))
        self._chores_hint.setText(translate("chores_hint"))
        for name, made in self._chores.items():
            made.setText(translate(f"chores_{name}"))
            made.updateGeometry()
        self._eggs_title.setText(translate("eggs_which"))
        for index, rarity in enumerate(ONLY_EGGS):
            self._eggs.setItemText(index, translate(f"eggs_only_{rarity.casefold()}" if rarity else "eggs_highest"))
        self._every.setText(translate("reward_every"))
        for box in (self._hours, self._minutes):
            box.setAccessibleName(f"{translate('chores_reward')} {translate('reward_every')}")
        self._hours.setSuffix(translate("reward_hours"))
        self._minutes.setSuffix(translate("reward_minutes"))
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        self.show_reward()
        now, look = time.time(), theme.look()
        running = sorted(self.timers, key=lambda timer: timer.ends)
        waiting = [timer for timer in running if timer.left(now)]
        if waiting:
            first = waiting[0]
            self._next.setText(
                self._translate("timer_next", what=self.describe(first), left=duration(first.left(now)))
            )
        else:
            self._next.setText(self._translate("timer_none"))
        clear(self._list)
        for timer in running:
            self._list.addWidget(self._tile(timer, now, look))
        self._list.addStretch(1)

    def _tile(self, timer: Timer, now: float, look: theme.Look) -> QWidget:
        holder = QFrame()
        holder.setProperty("role", "card")
        line = QHBoxLayout(holder)
        line.setContentsMargins(18, 12, 14, 12)
        line.setSpacing(14)
        mark = QLabel()
        mark.setPixmap(theme.pixmap(ICONS[timer.kind], look.accents[ICONS[timer.kind]][0], 22))
        line.addWidget(mark)
        name = label("headline")
        name.setText(self.describe(timer))
        line.addWidget(name)
        line.addStretch(1)
        left = label("heading")
        done = not timer.left(now)
        left.setText(self._translate("timer_done") if done else duration(timer.left(now)))
        if done:
            left.setStyleSheet(f"color: {look.good};")
        line.addWidget(left)
        remove = button()
        remove.setText(self._translate("timer_remove"))
        remove.clicked.connect(lambda: self._remove(timer))
        line.addWidget(remove)
        return holder
