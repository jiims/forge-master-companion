"""How the account grew."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QStackedLayout, QVBoxLayout, QWidget

from forge_master.domain.history import FIGURES, History, stage_name
from forge_master.game.amounts import format_amount
from forge_master.ui import pictures, theme
from forge_master.ui.chart import LineChart
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import card, clear, label, row, scrolled

UPGRADES_SHOWN = 60


def _written(name: str, value: float) -> str:
    return stage_name(round(value)) if name == "stage" else format_amount(value)


class HistoryPage(QWidget):
    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self._translate = translate
        self._history = History()
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, column = card("hero", spacing=4)
        self._headline, self._hint = label("title", wrap=True), label("small", wrap=True)
        column.addWidget(self._headline)
        column.addWidget(self._hint)
        layout.addWidget(hero)

        self._titles, self._figures, self._charts, self._waits, self._places = {}, {}, {}, {}, {}
        grid = QGridLayout()
        grid.setSpacing(16)
        for place, name in enumerate(FIGURES):
            holder, column = card(spacing=6)
            self._titles[name], self._figures[name] = label("heading"), label("headline")
            column.addLayout(row(self._titles[name], None, self._figures[name]))
            self._charts[name] = LineChart(lambda value, name=name: _written(name, value))
            self._waits[name] = label("small", wrap=True)
            holding = QWidget()
            self._places[name] = QStackedLayout(holding)
            self._places[name].addWidget(self._charts[name])
            self._places[name].addWidget(self._waits[name])
            column.addWidget(holding, stretch=1)
            grid.addWidget(holder, place // 2, place % 2)
        holder, column = card(spacing=10)
        self._upgrades_title = label("heading")
        column.addWidget(self._upgrades_title)
        content = QWidget()
        self._upgrades = QVBoxLayout(content)
        self._upgrades.setContentsMargins(0, 0, 0, 0)
        self._upgrades.setSpacing(10)
        column.addWidget(scrolled(content), stretch=1)
        across = QHBoxLayout()
        across.setSpacing(16)
        across.addLayout(grid, stretch=7)
        across.addWidget(holder, stretch=3)
        layout.addLayout(across, stretch=1)

    def show_history(self, history: History) -> None:
        self._history = history
        self.refresh()

    def refresh(self) -> None:
        translate, color = self._translate, theme.look().accents["history"][0]
        lines = {name: self._history.line(name) for name in FIGURES}
        for name, points in lines.items():
            self._figures[name].setText(_written(name, points[-1][1]) if points else "")
            self._charts[name].show_points(points, color)
            self._waits[name].setText(translate("history_one" if points else "history_none"))
            self._places[name].setCurrentIndex(0 if len(points) > 1 else 1)
        said = []
        if len(lines["power"]) > 1:
            first, last = lines["power"][0][1], lines["power"][-1][1]
            change = round(100 * (last / first - 1)) if first else 0
            said.append(translate("history_power", change=f"{change:+d}"))
        if len(lines["stage"]) > 1:
            said.append(
                translate("history_stage", count=f"{round(lines['stage'][-1][1] - lines['stage'][0][1]):+d}")
            )
        self._headline.setText(", ".join(said) if said else translate("history_start"))
        since = self._history.moments[0].when if self._history.moments else None
        self._hint.setText(
            translate("history_hint") if since is None else
            translate("history_since", date=f"{datetime.fromisoformat(since):%d.%m.%Y}")
        )
        clear(self._upgrades)
        for upgrade in self._history.upgrades[: -UPGRADES_SHOWN - 1 : -1]:
            what, when = label("headline", wrap=True), label("small")
            name = translate(f"ascend_{upgrade.what}") if upgrade.kind == "ascended" else upgrade.what
            what.setText(translate(f"history_{upgrade.kind}", what=name))
            when.setText(f"{datetime.fromisoformat(upgrade.when):%d.%m.%Y %H:%M}")
            pair = QVBoxLayout()
            pair.setSpacing(0)
            pair.addWidget(what)
            pair.addWidget(when)
            holder = QWidget()
            pair.setContentsMargins(0, 0, 0, 0)
            drawn = pictures.shown("item", upgrade.what, 32) if upgrade.kind == "equipped" else None
            across = QHBoxLayout(holder)
            across.setContentsMargins(0, 0, 0, 0)
            across.setSpacing(10)
            if drawn is not None:
                across.addWidget(drawn)
            across.addLayout(pair, stretch=1)
            self._upgrades.addWidget(holder)
        if not self._history.upgrades:
            nothing = label("small", wrap=True)
            nothing.setText(translate("history_no_upgrades"))
            self._upgrades.addWidget(nothing)
        self._upgrades.addStretch(1)

    def retranslate(self) -> None:
        for name, made in self._titles.items():
            made.setText(self._translate(f"history_title_{name}"))
        self._upgrades_title.setText(self._translate("history_upgrades"))
        self.refresh()
