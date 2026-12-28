from __future__ import annotations

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from forge_master.game.tech import (
    GOALS,
    NODES,
    ROMAN,
    TREES,
    BuildContext,
    Upgrade,
    levels_from_completed_tiers,
    other_available,
    recommend,
)
from forge_master.game.amounts import format_amount
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import WrappedText, button, card, label, row, table

NODE_COLUMNS = ("column_node", "column_level")
RANK_COLUMNS = ("column_upgrade", "column_potions", "column_duration", "column_gain", "column_why")
OTHER_COLUMNS = ("column_upgrade", "column_potions", "column_duration", "column_why")
RANKED_SHOWN = 12


class TechPage(QWidget):
    """What to research next, from what has been researched already."""

    changed = Signal()
    """What is being researched, and for how many seconds."""

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self._translate = translate
        self._levels: dict[str, dict[int, int]] = {tree: {} for tree in TREES}
        self._context: BuildContext | None = None
        self._wanted = GOALS[0], None, "potions"
        """Goal, build and price of the ranking, for a worker thread, which must not ask a widget."""
        self._upgrades: list[Upgrade] = []
        self._loading = True

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, inside = card("hero", spacing=8)
        self._best, self._best_why = label("headline", wrap=True), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._best)
        words.addWidget(self._best_why)
        self.scan_bar = ScanBar(translate, ("scan_tech", "scan_tech_button"))
        line = QHBoxLayout()
        line.setSpacing(22)
        line.addLayout(words, stretch=1)
        line.addWidget(self.scan_bar)
        inside.addLayout(line)
        inside.addWidget(self.scan_bar.status)
        layout.addWidget(hero)
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addWidget(self._build_levels(), stretch=7)
        columns.addWidget(self._build_ranking(), stretch=15)
        layout.addLayout(columns, stretch=1)
        self._show_nodes()
        self._loading = False

    def _build_levels(self) -> QWidget:
        holder, column = card(margin=18, spacing=10)
        self._tree, self._tier = QComboBox(), QComboBox()
        for tree in TREES:
            self._tree.addItem("", tree)
        for tier in range(1, max(node.tier for node in NODES[TREES[0]].values()) + 1):
            self._tier.addItem("", tier)
        for box in (self._tree, self._tier):
            box.currentIndexChanged.connect(self._show_nodes)
            column.addWidget(box)
        self._nodes = table(len(NODE_COLUMNS), wide=[0])
        column.addWidget(self._nodes, stretch=1)
        self._done, self._clear = button(), button("link")
        self._done.clicked.connect(lambda: self._set_tree(self._tier.currentData()))
        self._clear.clicked.connect(lambda: self._set_tree(0))
        column.addWidget(self._done)
        column.addWidget(self._clear)
        return holder

    def _build_ranking(self) -> QWidget:
        holder, column = card(margin=18, spacing=10)
        self._goal_label = label("muted")
        self._goal, self._by = QComboBox(), QComboBox()
        self._goal_label.setBuddy(self._goal)
        for goal in GOALS:
            self._goal.addItem("", goal)
        for by in ("potions", "hours"):
            self._by.addItem("", by)
        for box in (self._goal, self._by):
            box.currentIndexChanged.connect(self._on_change)
        self._researched = button()
        self._researched.clicked.connect(self._take_selected)
        column.addLayout(row(self._goal_label, self._goal, self._by, None, self._researched))
        self._ranking = table(len(RANK_COLUMNS), wide=[len(RANK_COLUMNS) - 1], selectable=True)
        # The reasons wrap, and how often depends on the width of the window.
        self._ranking.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self._ranking.setItemDelegateForColumn(len(RANK_COLUMNS) - 1, WrappedText(self._ranking))
        self._ranking.itemSelectionChanged.connect(self._enable_researched)
        column.addWidget(self._ranking, stretch=5)
        self._other_title = label("headline")
        column.addWidget(self._other_title)
        self._other = table(len(OTHER_COLUMNS), wide=[len(OTHER_COLUMNS) - 1])
        self._other.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        column.addWidget(self._other, stretch=2)
        self._note = label("small", wrap=True)
        column.addWidget(self._note)
        return holder

    @property
    def levels(self) -> dict[str, dict[int, int]]:
        return self._levels

    @property
    def goal(self) -> str:
        return self._goal.currentData()

    @property
    def by(self) -> str:
        return self._by.currentData()

    def load(self, levels: dict[str, dict[int, int]], goal: str, by: str) -> None:
        self._loading = True
        try:
            self._levels = levels
            self._goal.setCurrentIndex(self._goal.findData(goal))
            self._by.setCurrentIndex(self._by.findData(by))
        finally:
            self._loading = False
        self._show_nodes()
        self._rank()

    def take_scan(self, tree: str, levels: dict[int, int]) -> None:
        """Levels read in the game. Nodes that are missing keep what was entered."""
        self._levels[tree].update(levels)
        self._show_nodes()
        self._on_change()

    def set_context(self, context: BuildContext) -> None:
        self._context = context
        self._rank()

    def retranslate(self) -> None:
        translate = self._translate
        self.scan_bar.retranslate("tech")
        self._note.setText(translate("tech_note"))
        self._goal_label.setText(translate("tech_goal"))
        self._clear.setText(translate("tech_clear"))
        self._researched.setText(translate("tech_researched"))
        self._other_title.setText(translate("tech_other"))
        for box, key in ((self._tree, "tech_which_tree"), (self._tier, "tech_which_tier"), (self._by, "tech_by")):
            box.setAccessibleName(translate(key))
        for index, tree in enumerate(TREES):
            self._tree.setItemText(index, translate(f"tree_{tree.lower()}"))
        for index in range(self._tier.count()):
            self._tier.setItemText(index, translate("tech_tier", tier=ROMAN[index]))
        for index, goal in enumerate(GOALS):
            self._goal.setItemText(index, translate(f"goal_{goal}"))
        for index, by in enumerate(("potions", "hours")):
            self._by.setItemText(index, translate(f"tech_by_{by}"))
        for rows, columns in (
            (self._nodes, NODE_COLUMNS), (self._ranking, RANK_COLUMNS), (self._other, OTHER_COLUMNS)
        ):
            rows.setHorizontalHeaderLabels([translate(key) for key in columns])
        self._name_done_button()
        self._rank()

    def _name_done_button(self) -> None:
        tier = ROMAN[self._tier.currentData() - 1]
        self._done.setText(self._translate("tech_tier_done", tier=tier))

    @Slot()
    def _show_nodes(self) -> None:
        tree, tier = self._tree.currentData(), self._tier.currentData()
        nodes = [node for node in NODES[tree].values() if node.tier == tier]
        for row in range(self._nodes.rowCount()):
            self._nodes.cellWidget(row, 1).hide()  # it is drawn until it is deleted
        self._nodes.setRowCount(len(nodes))
        for row, node in enumerate(nodes):
            name = QTableWidgetItem(node.name)
            name.setToolTip(f"{node.name}: {node.effect}")
            self._nodes.setItem(row, 0, name)
            box = QSpinBox()
            box.setRange(0, node.max_level)
            box.setSuffix(f" / {node.max_level}")
            box.setAccessibleName(node.name)
            box.setValue(self._levels[tree].get(node.id, 0))
            box.valueChanged.connect(
                lambda level, tree=tree, node=node: self._set_level(tree, node.id, level)
            )
            self._nodes.setCellWidget(row, 1, box)
        self._name_done_button()

    def _set_level(self, tree: str, node: int, level: int) -> None:
        self._levels[tree][node] = level
        self._on_change()

    def _set_tree(self, tiers: int) -> None:
        tree = self._tree.currentData()
        if tiers:
            # Whatever was entered for later tiers stays.
            self._levels[tree].update(levels_from_completed_tiers(tree, tiers))
        else:
            self._levels[tree].clear()
        self._show_nodes()
        self._on_change()

    @Slot()
    def _take_selected(self) -> None:
        row = self._ranking.currentRow()
        if 0 <= row < len(self._upgrades):
            upgrade = self._upgrades[row]
            self._levels[upgrade.node.tree][upgrade.node.id] = upgrade.to_level
            self._show_nodes()
            self._on_change()

    @Slot()
    def _enable_researched(self) -> None:
        self._researched.setEnabled(bool(self._ranking.selectedItems()))

    @Slot()
    def _on_change(self) -> None:
        if not self._loading:
            self._rank()
            self.changed.emit()

    def choose(self, levels: dict[str, dict[int, int]]) -> list[Upgrade]:
        """What to research with these levels, best first, then what only helps in other ways."""
        goal, context, by = self._wanted
        ranked = recommend(levels, goal, context, by=by)
        listed = {(entry.node.tree, entry.node.id) for entry in ranked}
        rest = [e for e in other_available(levels, goal, context) if (e.node.tree, e.node.id) not in listed]
        return [*ranked, *rest]

    def _rank(self) -> None:
        self._wanted = self.goal, self._context, self.by
        ranked = recommend(self._levels, self.goal, self._context, by=self.by)[:RANKED_SHOWN]
        self._upgrades = list(ranked)
        best = ranked[0] if ranked else None
        self._best.setText(
            self._translate("tech_best", name=best.node.name, level=best.to_level) if best
            else self._translate("tech_all_done")
        )
        nothing = not any(any(levels.values()) for levels in self._levels.values())
        self._best_why.setText(self._translate("tech_hint") if nothing or not best else best.reason)
        self._ranking.clearSelection()
        self._ranking.setRowCount(len(ranked))
        for row, entry in enumerate(ranked):
            gain = f"{'~' if entry.rough else ''}{entry.gain_percent:.2f}%" if entry.gain_percent else "-"
            _write(self._ranking, row, (*_facts(entry), gain, entry.reason))
        listed = {(entry.node.tree, entry.node.id) for entry in ranked}
        others = [
            entry
            for entry in other_available(self._levels, self.goal, self._context)
            if (entry.node.tree, entry.node.id) not in listed
        ]
        self._other.setRowCount(len(others))
        for row, entry in enumerate(others):
            _write(self._other, row, (*_facts(entry), entry.note))
        self._enable_researched()


def _facts(upgrade: Upgrade) -> tuple[str, str, str]:
    minutes = round(upgrade.seconds / 60)
    days, hours = minutes // 1440, minutes % 1440 // 60
    duration = f"{days}d {hours}h" if days else f"{hours}h {minutes % 60}m"
    return (
        f"{upgrade.node.name}   {upgrade.from_level} → {upgrade.to_level}",
        format_amount(upgrade.potions), duration,
    )


def _write(rows: QTableWidget, row: int, values: tuple[str, ...]) -> None:
    for column, value in enumerate(values):
        cell = QTableWidgetItem(value)
        cell.setToolTip(value)
        rows.setItem(row, column, cell)

