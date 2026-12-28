from __future__ import annotations

import math
from typing import Mapping

from PySide6.QtCore import Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QSpinBox, QStackedWidget, QTableWidgetItem, QVBoxLayout, QWidget

from forge_master.game.forge import (
    MAX_ASCENSION, age_chances, climb, expected_hammers, first_level, max_level, upgrade,
)
from forge_master.game.items import AGES, expected_substats
from forge_master.game.amounts import format_amount
from forge_master.domain.timers import duration
from forge_master.ui import theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, label, row, segment, table

COLUMNS = (
    "column_age", "column_chance", "column_next_level", "column_first_level", "column_hammers",
    "column_from_hammers", "column_rolls",
)
LEVEL_COLUMNS = (
    "column_level", "column_coins", "column_payments", "column_time", "column_total_time", "column_gems", "column_drops",
)
DEFAULT_HAMMERS = 1000


class ForgePage(QWidget):
    """What a forge level drops, and what the next one costs."""

    level_changed = Signal(int)

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self._translate = translate
        self._per_hour: dict[str, float] = {}
        self._bonuses: Mapping[str, float] | None = None
        """Of the tech tree, or None if it is not known."""
        self._top = max_level(MAX_ASCENSION)
        self._levels_drawn: tuple | None = None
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
        self._level_label.setBuddy(self._level)
        self._hammers_label.setBuddy(self._hammers)
        column.addLayout(
            row(self._level_label, self._level, self._hammers_label, self._hammers, None, self._ascended, spacing=12)
        )
        self._goal_label, self._goal, self._goal_words = label("muted"), QSpinBox(), label(wrap=True)
        self._goal.setRange(2, max_level(MAX_ASCENSION))
        self._goal.setValue(max_level(0))
        self._goal.valueChanged.connect(self._show_goal)
        line = row(self._goal_label, self._goal, self._goal_words, spacing=12)
        line.setStretch(2, 1)
        column.addLayout(line)
        column.addWidget(self._earnings)
        self._views = button(), button()
        choice, self._view_group = segment(self._views, self)
        self._views[0].setChecked(True)
        column.addLayout(row(choice, None))
        self._table = table(len(COLUMNS))
        self._table.setRowCount(len(AGES))
        self._levels = table(len(LEVEL_COLUMNS), wide=(len(LEVEL_COLUMNS) - 1,))
        self._levels.setRowCount(max_level(MAX_ASCENSION))
        self._tables = QStackedWidget()
        for index, made in enumerate((self._table, self._levels)):
            self._tables.addWidget(made)
            self._views[index].clicked.connect(lambda _=False, index=index: self._show_view(index))
        column.addWidget(self._tables, stretch=1)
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

    def set_bonuses(self, bonuses: Mapping[str, float] | None, ascension: int = 0) -> None:
        """What the tech tree takes off, and how often the forge has ascended."""
        top = max_level(ascension)
        if (bonuses, top) == (self._bonuses, self._top):
            return
        self._bonuses, self._top = bonuses, top
        self._refresh()

    def _show_view(self, index: int) -> None:
        self._tables.setCurrentIndex(index)
        if index:
            self._levels.scrollToItem(self._levels.item(self.level - 1, 0), self._levels.ScrollHint.PositionAtCenter)

    @Slot()
    def _show_goal(self) -> None:
        goal = self._goal.value()
        if goal <= self.level:
            self._goal_words.setText(self._translate("forge_goal_reached"))
            return
        way = climb(self.level, goal, self._bonuses)
        words = [self._translate(
            "forge_goal_words", coins=format_amount(way.coins), duration=duration(way.seconds),
            gems=f"{way.gems:,.0f}",
        )]
        earned = self._per_hour.get("coins", 0.0)
        if earned:
            words.append(self._translate("forge_goal_earning", duration=duration(3600 * way.coins / earned)))
        if goal > self._top:
            words.append(self._translate("forge_goal_locked", top=self._top))
        self._goal_words.setText(" ".join(words))

    def _draw_levels(self) -> None:
        """What each level costs and drops, with the one that the player has marked."""
        look = theme.look()
        drawn = self.level, look.dark, tuple(sorted((self._bonuses or {}).items()))
        if drawn == self._levels_drawn:
            return
        self._levels_drawn = drawn
        waited = 0.0
        for line in range(self._levels.rowCount()):
            level = line + 1
            drops = ", ".join(
                f"{age.name} {100 * chance:.4g}" for age, chance in zip(AGES, age_chances(level)) if chance
            )
            if level == 1:
                values = ("1", "-", "-", "-", "-", "-", drops)
            else:
                step, way = upgrade(level - 1), climb(level - 1, level, self._bonuses)
                waited += way.seconds
                values = (
                    str(level), format_amount(way.coins), str(step.steps), duration(way.seconds), duration(waited),
                    f"{way.gems:,.0f}", drops,
                )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if level == self.level:
                    font = cell.font()
                    font.setBold(True)
                    cell.setFont(font)
                    cell.setForeground(QColor(look.good))
                if column == len(values) - 1:
                    cell.setToolTip(value)
                self._levels.setItem(line, column, cell)

    def retranslate(self) -> None:
        self.scan_bar.retranslate("forge")
        self._level_label.setText(self._translate("forge_level"))
        self._hammers_label.setText(self._translate("forge_hammers"))
        self._upgrade_note.setText(self._translate("forge_level_note"))
        self._ascended.setText(self._translate("forge_ascended"))
        self._goal_label.setText(self._translate("forge_goal"))
        self._goal.setAccessibleName(self._translate("forge_goal"))
        for made, key in zip(self._views, ("forge_view_level", "forge_view_all")):
            made.setText(self._translate(key))
        self._levels.setHorizontalHeaderLabels([self._translate(column) for column in LEVEL_COLUMNS])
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
        self._note.setText(" ".join(self._translate(key) for key in (
            "forge_note" if self._bonuses is None else "forge_note_tech", "forge_note_gems",
        )))
        self._show_goal()
        self._draw_levels()
        following = age_chances(level + 1) if upgrade(level) is not None else None
        for line, (age, chance) in enumerate(zip(AGES, age_chances(level))):
            hammers = expected_hammers(level, age.index)
            values = (
                age.name,
                f"{100 * chance:.4g}%" if chance else "-",
                f"{100 * following[line]:.4g}%" if following and following[line] else "-",
                str(first_level(age.index)),
                "-" if math.isinf(hammers) else format_amount(hammers),
                format_amount(chance * spent) if chance else "-",
                str(expected_substats(age.index, self._ascended.isChecked())),
            )
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setForeground(QColor(look.tier(age.name)[0 if look.dark else 1]))
                elif column == 2 and following and following[line] != chance:
                    cell.setForeground(QColor(look.good if following[line] > chance else look.poor))
                elif not chance:
                    cell.setForeground(QColor(look.faint))
                self._table.setItem(line, column, cell)

        cost = upgrade(level)
        if cost is None:
            self._upgrade.setText(self._translate("forge_top_level"))
            return
        way = climb(level, level + 1, self._bonuses)
        self._upgrade.setText(
            self._translate(
                "forge_upgrade", level=level + 1, coins=format_amount(way.coins),
                duration=duration(way.seconds),
            )
        )
        self._upgrade_note.setText(" ".join((
            self._translate(
                "forge_upgrade_more", steps=cost.steps, coins=format_amount(way.coins / cost.steps),
                gems=f"{way.gems:,.0f}",
            ) if cost.steps > 1 else self._translate("forge_upgrade_gems", gems=f"{way.gems:,.0f}"),
            self._translate("forge_level_note"),
        )))
