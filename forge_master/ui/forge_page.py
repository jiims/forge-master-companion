from __future__ import annotations

import math

from PySide6.QtCore import Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QSpinBox, QTableWidgetItem, QVBoxLayout, QWidget

from forge_master.game.forge import MAX_ASCENSION, age_chances, expected_hammers, max_level, upgrade
from forge_master.game.items import AGES, expected_substats
from forge_master.game.amounts import format_amount
from forge_master.domain.timers import duration
from forge_master.ui import theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, card, label, row, table

COLUMNS = ("column_age", "column_chance", "column_hammers", "column_from_hammers", "column_rolls")
DEFAULT_HAMMERS = 1000


class ForgePage(QWidget):
    """What a forge level drops, and what the next one costs."""

    level_changed = Signal(int)

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self._translate = translate
        self._per_hour: dict[str, float] = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, column = card("hero", spacing=2)
        self._upgrade, self._upgrade_note = label("headline"), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._upgrade)
        words.addWidget(self._upgrade_note)
        self.scan_bar = ScanBar(translate, ("scan_forge", "forge_read_button"))
        line = row(self.scan_bar, spacing=22)
        line.insertLayout(0, words, stretch=1)
        column.addLayout(line)
        column.addWidget(self.scan_bar.status)
        layout.addWidget(hero)

        holder, column = card()
        self._level_label, self._hammers_label = label("muted"), label("muted")
        self._level, self._hammers = QSpinBox(), QSpinBox()
        self._level.setRange(1, max_level(MAX_ASCENSION))
        self._level.valueChanged.connect(self._refresh)
        self._level.valueChanged.connect(self.level_changed)
        self._hammers.setRange(0, 100_000_000)
        self._hammers.setSingleStep(100)
        self._hammers.setGroupSeparatorShown(True)
        self._hammers.setValue(DEFAULT_HAMMERS)
        self._hammers.valueChanged.connect(self._refresh)
        self._earnings = label("small", wrap=True)
        self._ascended = Switch()
        self._ascended.toggled.connect(self._refresh)
        column.addLayout(
            row(self._level_label, self._level, self._hammers_label, self._hammers, None, self._ascended, spacing=12)
        )
        column.addWidget(self._earnings)
        self._table = table(len(COLUMNS))
        self._table.setRowCount(len(AGES))
        column.addWidget(self._table, stretch=1)
        self._note = label("small", wrap=True)
        column.addWidget(self._note)
        layout.addWidget(holder, stretch=1)

    @property
    def level(self) -> int:
        return self._level.value()

    def set_level(self, level: int) -> None:
        self._level.blockSignals(True)
        self._level.setValue(level)
        self._level.blockSignals(False)
        self._refresh()

    def set_hammers(self, hammers: int) -> None:
        self._hammers.setValue(hammers)

    def set_earnings(self, per_hour: dict[str, float]) -> None:
        self._per_hour = per_hour
        self._refresh()

    def retranslate(self) -> None:
        self.scan_bar.retranslate("forge")
        self._level_label.setText(self._translate("forge_level"))
        self._hammers_label.setText(self._translate("forge_hammers"))
        self._upgrade_note.setText(self._translate("forge_level_note"))
        self._ascended.setText(self._translate("forge_ascended"))
        self._note.setText(self._translate("forge_note"))
        self._table.setHorizontalHeaderLabels([self._translate(column) for column in COLUMNS])
        self._refresh()

    @Slot()
    def _refresh(self) -> None:
        level, spent, look = self._level.value(), self._hammers.value(), theme.look()
        earned = {name: format_amount(value) for name, value in self._per_hour.items()}
        self._earnings.setVisible(bool(earned))
        self._earnings.setText(self._translate(
            "forge_earnings", coins=earned.get("coins", "?"), hammers=earned.get("hammers", "?")
        ) if earned else "")
        for line, (age, chance) in enumerate(zip(AGES, age_chances(level))):
            hammers = expected_hammers(level, age.index)
            values = (
                age.name,
                f"{100 * chance:.4g}%" if chance else "-",
                "-" if math.isinf(hammers) else format_amount(hammers),
                format_amount(chance * spent) if chance else "-",
                str(expected_substats(age.index, self._ascended.isChecked())),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setForeground(QColor(look.tier(age.name)[0 if look.dark else 1]))
                elif not chance:
                    cell.setForeground(QColor(look.faint))
                self._table.setItem(line, column, cell)

        cost = upgrade(level)
        if cost is None:
            self._upgrade.setText(self._translate("forge_top_level"))
            return
        self._upgrade.setText(
            self._translate(
                "forge_upgrade", level=level + 1, coins=format_amount(cost.coins),
                duration=duration(cost.seconds),
            )
        )
