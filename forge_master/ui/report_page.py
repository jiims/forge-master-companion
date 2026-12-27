from __future__ import annotations

from PySide6.QtCore import QSize, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QPlainTextEdit,
    QStackedWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from forge_master.domain.session import COUNTED, Tally
from forge_master.domain.timers import duration
from forge_master.game.items import AGES
from forge_master.ui import theme
from forge_master.ui.rolls import RichDelegate
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import button, card, label, row, segment, table

DROP_COLUMNS = ("column_age", "column_dropped", "column_real_rate", "column_forge_odds", "column_expected")
EQUIPPED_COLUMNS = ("column_time", "column_item", "column_substats",
                    "column_replaced", "column_replaced_substats")
SOLD_COLUMNS = ("column_time", "column_item", "column_substats")
PICTURE = 24
TABS = ("tab_drops", "tab_equipped", "tab_sold", "tab_log")


class ReportPage(QWidget):
    """What came out of the forge, next to what the odds promise, and what happened to it."""

    def __init__(self, translate: Translator, log_limit: int) -> None:
        super().__init__()
        self._translate = translate
        self._tallies: tuple[Tally, Tally] = (Tally(), Tally())

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, column = card("hero", spacing=8)
        line = row(spacing=36)
        self._figures, self._names = {}, {}
        for name in (*COUNTED, "time"):
            self._figures[name], self._names[name] = label("figure"), label("small")
            pair = QVBoxLayout()
            pair.setSpacing(0)
            pair.addWidget(self._figures[name])
            pair.addWidget(self._names[name])
            line.addLayout(pair)
        line.addStretch(1)
        column.addLayout(line)
        layout.addWidget(hero)

        holder, column = card()
        self._tabs = [button() for _ in TABS]
        choice, self._tab_group = segment(self._tabs, self)
        self._spans = [button() for _ in range(2)]
        spans, self._span_group = segment(self._spans, self)
        self._tabs[0].setChecked(True)
        self._spans[0].setChecked(True)
        self._spans[0].toggled.connect(self._refresh)
        column.addLayout(row(choice, None, spans))

        self._drops = table(len(DROP_COLUMNS))
        self.equipped = table(len(EQUIPPED_COLUMNS), wide=range(1, len(EQUIPPED_COLUMNS)))
        self.sold = table(len(SOLD_COLUMNS), wide=range(1, len(SOLD_COLUMNS)))
        for made in (self.equipped, self.sold):
            made.setItemDelegate(RichDelegate(made))
            made.setIconSize(QSize(PICTURE, PICTURE))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(log_limit)
        drops = QWidget()
        inside = QVBoxLayout(drops)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addWidget(self._drops, stretch=1)
        self._note = label("small", wrap=True)
        inside.addWidget(self._note)
        stack = QStackedWidget()
        for index, (tab, page) in enumerate(zip(self._tabs, (drops, self.equipped, self.sold, self.log))):
            stack.addWidget(page)
            tab.clicked.connect(lambda _=False, index=index: stack.setCurrentIndex(index))
        column.addWidget(stack, stretch=1)
        layout.addWidget(holder, stretch=1)

    def show_tallies(self, session: Tally, total: Tally) -> None:
        self._tallies = session, total
        self._refresh()

    def retranslate(self) -> None:
        translate = self._translate
        for name, made in self._names.items():
            made.setText(translate(f"report_{name}"))
        for key, tab in zip(TABS, self._tabs):
            tab.setText(translate(key))
        for key, span in zip(("report_session", "report_total"), self._spans):
            span.setText(translate(key))
        for rows, columns in (
            (self._drops, DROP_COLUMNS), (self.equipped, EQUIPPED_COLUMNS), (self.sold, SOLD_COLUMNS)
        ):
            rows.setHorizontalHeaderLabels([translate(column) for column in columns])
        self._refresh()

    @Slot()
    def _refresh(self) -> None:
        tally, look = self._tallies[not self._spans[0].isChecked()], theme.look()
        for name in COUNTED:
            self._figures[name].setText(f"{tally.counts[name]:,}")
        self._figures["time"].setText(duration(tally.seconds))

        seen, compared = tally.by_age(), tally.compared()
        # Next to the odds only what can be compared with them, otherwise the numbers would not fit.
        dropped = compared.dropped or seen
        ages = [age for age in AGES if dropped[age.index] or compared.odds.get(age.index)]
        self._drops.setRowCount(len(ages))
        for line, age in enumerate(ages):
            count, promised = dropped[age.index], compared.promised.get(age.index)
            odds = compared.odds.get(age.index)
            if odds is None:
                shown = f"{count:,}", "-", "-", "-"
            elif promised is None:
                shown = self._translate("report_filtered"), "-", f"{100 * odds:.3g}%", "-"
            else:
                rate = f"{100 * compared.rates[age.index]:.3g}%" if count else "-"
                shown = f"{count:,}", rate, f"{100 * odds:.3g}%", f"{promised:.3g}" if promised < 100 else f"{promised:,.0f}"
            values = age.name, *shown
            for column, value in enumerate(values):
                cell = QTableWidgetItem(value)
                if column == 0:
                    cell.setForeground(QColor(look.tier(age.name)[0 if look.dark else 1]))
                elif value in ("-", "0") or column == 1 and odds is not None and promised is None:
                    cell.setForeground(QColor(look.faint))
                self._drops.setItem(line, column, cell)
        if not ages:
            note = "report_empty"
        elif not compared.dropped:
            note = "report_no_level" if all(level == 0 for level, _ in tally.drops) else "report_no_filter"
        elif compared.left_out:
            note = "report_some_without"
        else:
            note = "report_note"
        self._note.setText(self._translate(note, count=f"{compared.left_out:,}"))
