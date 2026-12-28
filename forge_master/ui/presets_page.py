from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from forge_master.domain.stats import StatCatalog
from forge_master.game.presets import PRESETS, TAG_KINDS, Preset, compare
from forge_master.game.amounts import format_amount
from forge_master.ui import pictures, theme
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import button, card, clear, label, table

COLUMNS = ("preset_column_stat", "preset_column_build", "preset_column_yours")
FACTS = ("attack", "pets", "mount", "skills", "fairy", "arena", "output", "quest")


def _joined(names: Iterable[str]) -> str:
    return ", ".join(f"{count}x {name}" if count > 1 else name for name, count in Counter(names).items())


class PresetsPage(QWidget):
    """The fan site's best builds, next to the substats the player has."""

    target_chosen = Signal(object)
    """frozenset of the substat ids the chosen build rolls."""

    def __init__(self, catalog: StatCatalog, translate: Translator) -> None:
        super().__init__()
        self._catalog = catalog
        self._translate = translate
        self._rolls: Mapping[str, int] | None = None

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        self._warning = label("muted", wrap=True)
        layout.addWidget(self._warning)
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_list(), stretch=2)
        columns.addWidget(self._build_details(), stretch=3)
        layout.addLayout(columns, stretch=1)

        self._fill_filter()
        self._filter.currentIndexChanged.connect(self._fill_list)
        self._list.currentItemChanged.connect(self._refresh)
        self._fill_list()

    def _build_list(self) -> QWidget:
        holder, column = card(margin=18)
        row = QHBoxLayout()
        self._filter_label = label("muted")
        row.addWidget(self._filter_label)
        self._filter = QComboBox()
        self._filter_label.setBuddy(self._filter)
        row.addWidget(self._filter, stretch=1)
        column.addLayout(row)
        self._list = QListWidget()
        self._list.setWordWrap(True)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        column.addWidget(self._list, stretch=1)
        return holder

    def _build_details(self) -> QWidget:
        holder, column = card(spacing=8)
        self._title = label("heading", wrap=True)
        column.addWidget(self._title)
        self._about = label("muted", wrap=True)
        column.addWidget(self._about)
        self._drawn = QHBoxLayout()
        self._drawn.setSpacing(8)
        column.addLayout(self._drawn)
        self._facts = {name: label(wrap=True) for name in FACTS}
        for fact in self._facts.values():
            column.addWidget(fact)

        self._table = table(len(COLUMNS))
        column.addWidget(self._table, stretch=1)

        self._not_scanned = label("muted", wrap=True)
        column.addWidget(self._not_scanned)
        self._target_button = button("primary")
        self._target_button.clicked.connect(self._choose_target)
        column.addWidget(self._target_button)
        return holder

    @property
    def preset(self) -> Preset | None:
        item = self._list.currentItem()
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def set_rolls(self, rolls: Mapping[str, int] | None) -> None:
        """The player's scanned rolls per substat; None while nothing has been scanned."""
        self._rolls = None if rolls is None else dict(rolls)
        self._refresh()

    def retranslate(self) -> None:
        translate = self._translate
        self._warning.setText(translate("preset_maxed_warning"))
        self._filter_label.setText(translate("preset_filter"))
        self._not_scanned.setText(translate("preset_not_scanned"))
        self._target_button.setText(translate("preset_use_target"))
        self._table.setHorizontalHeaderLabels([translate(column) for column in COLUMNS])
        self._fill_filter()
        for index in range(self._list.count()):
            item = self._list.item(index)
            item.setText(self._summary(item.data(Qt.ItemDataRole.UserRole)))
        self._refresh()

    def _fill_filter(self) -> None:
        chosen = self._filter.currentData()
        self._filter.blockSignals(True)
        self._filter.clear()
        self._filter.addItem(self._translate("preset_filter_all"), None)
        for kind in TAG_KINDS:
            self._filter.addItem(self._translate(f"preset_tag_{kind}"), kind)
        self._filter.setCurrentIndex(max(0, self._filter.findData(chosen)))
        self._filter.blockSignals(False)

    @Slot()
    def _fill_list(self) -> None:
        chosen, kind = self.preset, self._filter.currentData()
        self._list.blockSignals(True)
        self._list.clear()
        for preset in PRESETS:
            if kind is not None and all(tag.kind != kind for tag in preset.tags):
                continue
            item = QListWidgetItem(self._summary(preset))
            item.setData(Qt.ItemDataRole.UserRole, preset)
            self._list.addItem(item)
            if preset is chosen:
                self._list.setCurrentItem(item)
        if self._list.currentItem() is None:
            self._list.setCurrentRow(0)
        self._list.blockSignals(False)
        self._refresh()

    def _summary(self, preset: Preset) -> str:
        weapon = self._translate("preset_ranged" if preset.is_ranged else "preset_melee")
        tags = (f"{self._translate(f'preset_tag_{tag.kind}')} #{tag.rank}" for tag in preset.tags)
        stats, _, rest = preset.name.partition(", ")
        return f"{stats}\n{', '.join((weapon, *tags, *filter(None, (rest,))))}"

    @Slot()
    def _refresh(self) -> None:
        preset, translate = self.preset, self._translate
        if preset is None:
            return
        self._title.setText(preset.name)
        self._about.setText(" ".join(translate(f"preset_about_{tag.kind}") for tag in preset.tags))
        clear(self._drawn)
        # The website's accounts have ascended everything three times.
        for kind, names in (("pet", preset.pets), ("mount", (preset.mount,)), ("skill", preset.skills)):
            for name in names:
                if (drawn := pictures.shown(kind, name, 44, stars=3)) is not None:
                    self._drawn.addWidget(drawn)
            self._drawn.addSpacing(10)
        self._drawn.addStretch(1)
        facts = {
            "attack": {"attack": preset.attack},
            "pets": {"pets": _joined(preset.pets)},
            "mount": {"mount": preset.mount},
            "skills": {"skills": _joined(preset.skills)},
            "fairy": {"fairy": preset.fairy or "-"},
            "output": {"dps": format_amount(preset.dps), "hps": format_amount(preset.hps)},
            "quest": {"quest": preset.quest},
        }
        if preset.arena_rank is not None and preset.arena_win_rate is not None:
            facts["arena"] = {"rate": 100 * preset.arena_win_rate, "rank": preset.arena_rank}
        for name, fact in self._facts.items():
            fact.setVisible(name in facts)
            if name in facts:
                fact.setText(translate(f"preset_{name}", **facts[name]))

        self._not_scanned.setVisible(self._rolls is None)
        rows = compare(preset, self._rolls or {})
        self._table.setRowCount(len(rows))
        for row, (stat_id, wanted, owned) in enumerate(rows):
            name = self._catalog.get(stat_id).display_name
            values = (name, str(wanted), "-" if self._rolls is None else str(owned))
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if not wanted:
                    cell.setForeground(QColor(theme.look().faint))
                elif column == 2 and owned >= wanted:
                    cell.setForeground(QColor(theme.look().good))
                self._table.setItem(row, column, cell)

    @Slot()
    def _choose_target(self) -> None:
        if self.preset is not None:
            self.target_chosen.emit(frozenset(self.preset.rolls))
