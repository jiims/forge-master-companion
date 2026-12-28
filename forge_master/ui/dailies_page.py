from __future__ import annotations

from collections import Counter
from typing import Callable

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from forge_master.bot.dailies import RivalsSeen
from forge_master.bot.everything import PARTS, PartDone
from forge_master.bot.runner import BotEvent
from forge_master.domain.dailies import ACTIONS, DUNGEON_NAMES, MOST_BELOW, MOST_CHAPTER, SKIP, STAGES, Choice, DailyPlan
from forge_master.domain.stats import StatCatalog
from forge_master.game.amounts import format_amount
from forge_master.ui import theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, clear, label, row, scrolled, segment

LEVEL_MODES = ("highest", "below", "exact")
LEVEL_WIDTH = 400
STATE_TAGS = {"done": "good", "nothing": "plain", "failed": "bad", "running": "mission"}
"""The look of the word in front of a part, as in theme.py; anything else is plain."""
STATE_WIDTH, PART_WIDTH = 120, 150
PARTS_IN_A_ROW = 3
# Said while something goes on, so not worth a line in the summary.
UNSAID = frozenset({"chores_looking", "dungeon_sweeping", "dungeon_entering", "daily_done"})


def event_words(translate: Translator, event: BotEvent) -> str:
    params = dict(event.params)
    for name, key in (("slot", "slot_"), ("tree", "tree_"), ("part", "everything_part_")):
        if name in params:
            params[name] = translate(key + str(params[name]).lower())
    return translate(event.key, **params)


class DailiesPage(QWidget):
    """The dungeon keys and the challenge tickets of the day: whether, and how, they are used up.

    And "Do everything", which does this and the other chores in one press.
    """

    changed = Signal()
    parts_changed = Signal()
    """Which parts "Do everything" does."""

    def __init__(self, translate: Translator, next_lines: Callable[[], list[str]] = lambda: []) -> None:
        super().__init__()
        self._translate = translate
        self._seen: RivalsSeen | None = None
        self._catalog = StatCatalog.load()
        self._next_lines = next_lines
        self._run_parts: dict[str, PartDone | str] = {}
        """The last run: how each part went, or "waiting", "running" or "skipped"."""
        self._running_all = False
        self._may_start = True
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        QVBoxLayout(self).addWidget(scrolled(content))

        hero, column = card("hero", spacing=6)
        self._title, self._hint = label("headline", wrap=True), label("small", wrap=True)
        self.scan_bar = ScanBar(
            translate, ("run_everything", "everything_now"), ("run_dungeons", "dungeons_now"),
            ("run_challenges", "challenges_now"),
        )
        column.addWidget(self._title)
        column.addWidget(self._hint)
        column.addLayout(row(self.scan_bar, None))
        column.addWidget(self.scan_bar.status)
        layout.addWidget(hero)

        self._switches = {name: Switch() for name in ("dungeons", "challenges")}
        self._headings = {name: label("heading") for name in self._switches}
        self._hints = {name: label("small", wrap=True) for name in self._switches}
        for made in self._switches.values():
            made.toggled.connect(self.changed)

        layout.addWidget(self._build_everything())
        layout.addWidget(self._build_summary())
        layout.addWidget(self._build_dungeons())
        holder, column = card()
        self._head(column, "challenges")
        self._ours = label("muted")
        column.addWidget(self._ours)
        self._rivals = QVBoxLayout()
        self._rivals.setSpacing(8)
        column.addLayout(self._rivals)
        layout.addWidget(holder)
        layout.addStretch(1)

    def _build_everything(self) -> QWidget:
        holder, column = card()
        self._all_title, self._all_hint = label("heading"), label("small", wrap=True)
        column.addWidget(self._all_title)
        column.addWidget(self._all_hint)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(10)
        self._ticks = {part: Switch() for part in PARTS}
        for index, made in enumerate(self._ticks.values()):
            made.setChecked(True)
            made.toggled.connect(self._on_tick)
            grid.addWidget(made, index // PARTS_IN_A_ROW, index % PARTS_IN_A_ROW, Qt.AlignmentFlag.AlignLeft)
        for place in range(PARTS_IN_A_ROW):
            grid.setColumnStretch(place, 1)
        column.addLayout(grid)
        return holder

    def _build_summary(self) -> QWidget:
        holder, column = card()
        self._summary = holder
        self._summary_title = label("heading")
        column.addWidget(self._summary_title)
        self._lines = QVBoxLayout()
        self._lines.setSpacing(10)
        column.addLayout(self._lines)
        self._next_title = label("headline")
        column.addSpacing(4)
        column.addWidget(self._next_title)
        self._next = QVBoxLayout()
        self._next.setSpacing(4)
        column.addLayout(self._next)
        holder.setVisible(False)
        return holder

    @property
    def parts(self) -> frozenset[str]:
        return frozenset(part for part, made in self._ticks.items() if made.isChecked())

    def load_parts(self, parts: frozenset[str]) -> None:
        for part, made in self._ticks.items():
            made.blockSignals(True)
            made.setChecked(part in parts)
            made.blockSignals(False)
        self._allow_start()

    @Slot()
    def _on_tick(self) -> None:
        self._allow_start()
        self.parts_changed.emit()

    def set_running(self, running: bool, blocked: bool = False) -> None:
        self.scan_bar.set_running(running, blocked)
        self._may_start = not running and not blocked
        for made in self._ticks.values():
            made.setEnabled(self._may_start)
        self._allow_start()

    def _allow_start(self) -> None:
        self.scan_bar.buttons["everything_now"].setEnabled(self._may_start and bool(self.parts))

    def begin_run(self) -> None:
        self._run_parts = {part: "waiting" for part in PARTS if part in self.parts}
        self._running_all = True
        self.show_summary()

    def part_begun(self, part: str) -> None:
        self._run_parts[part] = "running"
        self.show_summary()

    def part_done(self, done: PartDone) -> None:
        self._run_parts[done.part] = done
        self.show_summary()

    def finish_run(self) -> None:
        self._running_all = False
        self._run_parts = {
            part: how if isinstance(how, PartDone) else "skipped" for part, how in self._run_parts.items()
        }
        # Nothing to sum up if it never got going.
        if all(how == "skipped" for how in self._run_parts.values()):
            self._run_parts = {}
        self.show_summary()

    def show_summary(self) -> None:
        clear(self._lines)
        clear(self._next)
        self._summary.setVisible(bool(self._run_parts))
        for part, how in self._run_parts.items():
            state = how.state if isinstance(how, PartDone) else how
            notes = how.notes if isinstance(how, PartDone) else ()
            self._lines.addWidget(self._line(part, state, notes))
        ahead = self._next_lines()[:3] if self._run_parts and not self._running_all else []
        self._next_title.setVisible(bool(ahead))
        for words in ahead:
            line = label("muted", wrap=True)
            line.setText(words)
            self._next.addWidget(line)

    def _line(self, part: str, state: str, notes: tuple[BotEvent, ...]) -> QWidget:
        line = QFrame()
        across = QHBoxLayout(line)
        across.setContentsMargins(0, 0, 0, 0)
        across.setSpacing(14)
        ground, color = theme.look().tags[STATE_TAGS.get(state, "plain")]
        mark = QLabel(self._translate(f"everything_state_{state}"))
        theme.make_room(mark, width=STATE_WIDTH)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"background: {ground}; color: {color}; border-radius: 8px; padding: 4px 0;"
            f"font-size: {theme.px(12)}px; font-weight: 700;"
        )
        name = label("headline", wrap=True)
        name.setText(self._translate(f"everything_part_{part}"))
        theme.make_room(name, width=PART_WIDTH)
        said = Counter(event_words(self._translate, note) for note in notes if note.key not in UNSAID)
        words = label("small", wrap=True)
        words.setText("\n".join(text if times == 1 else f"{text} (×{times})" for text, times in said.items()))
        for widget in (mark, name):
            across.addWidget(widget, alignment=Qt.AlignmentFlag.AlignTop)
        across.addWidget(words, stretch=1, alignment=Qt.AlignmentFlag.AlignTop)
        return line

    def _head(self, column: QVBoxLayout, name: str) -> None:
        column.addLayout(row(self._headings[name], None, self._switches[name]))
        column.addWidget(self._hints[name])

    def _build_dungeons(self) -> QWidget:
        holder, column = card()
        self._head(column, "dungeons")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(10)
        grid.setColumnStretch(2, 1)
        self._level_title = label("muted")
        grid.addWidget(self._level_title, 0, 3)
        self._actions, self._modes, self._below, self._levels = {}, {}, {}, {}
        for line, (dungeon, shown) in enumerate(DUNGEON_NAMES.items(), start=1):
            name = label("headline")
            name.setText(shown)
            self._actions[dungeon] = {action: button() for action in ACTIONS}
            choice, _ = segment(self._actions[dungeon].values(), self)
            below = self._below[dungeon] = QSpinBox()
            below.setRange(1, MOST_BELOW)
            mode = self._modes[dungeon] = QComboBox()
            for name_of in LEVEL_MODES:
                mode.addItem("", name_of)
            mode.setAccessibleName(shown)
            mode.currentIndexChanged.connect(self._on_choice)
            chapter, stage = self._levels[dungeon] = QSpinBox(), QSpinBox()
            chapter.setRange(1, MOST_CHAPTER)
            stage.setRange(1, STAGES)
            for box in (below, chapter, stage):
                box.setKeyboardTracking(False)
                theme.make_room(box, width=84)
                box.setAccessibleName(shown)
                box.valueChanged.connect(self.changed)
            level = QWidget()
            inside = row(mode, below, chapter, stage, None)
            inside.setContentsMargins(0, 0, 0, 0)
            level.setLayout(inside)
            theme.make_room(level, width=LEVEL_WIDTH)
            for made in self._actions[dungeon].values():
                made.clicked.connect(self._on_choice)
            for place, widget in ((0, name), (1, choice), (3, level)):
                grid.addWidget(widget, line, place)
        column.addLayout(grid)
        return holder

    @Slot()
    def _on_choice(self) -> None:
        self._show_choices()
        self.changed.emit()

    def _show_choices(self) -> None:
        for dungeon, mode in self._modes.items():
            on, chosen = not self._actions[dungeon][SKIP].isChecked(), mode.currentData()
            self._below[dungeon].setVisible(chosen == "below")
            for box in self._levels[dungeon]:
                box.setVisible(chosen == "exact")
            for widget in (mode, self._below[dungeon], *self._levels[dungeon]):
                widget.setEnabled(on)

    def _choice(self, dungeon: str) -> Choice:
        action = next(action for action, made in self._actions[dungeon].items() if made.isChecked())
        mode = self._modes[dungeon].currentData()
        if mode == "exact":
            chapter, stage = self._levels[dungeon]
            return Choice(action, level=(chapter.value(), stage.value()))
        return Choice(action, self._below[dungeon].value() if mode == "below" else 0)

    @property
    def plan(self) -> DailyPlan:
        return DailyPlan(
            **{name: made.isChecked() for name, made in self._switches.items()},
            choices={dungeon: self._choice(dungeon) for dungeon in self._actions},
        )

    def load(self, plan: DailyPlan) -> None:
        self.blockSignals(True)
        self._switches["dungeons"].setChecked(plan.dungeons)
        self._switches["challenges"].setChecked(plan.challenges)
        for dungeon, actions in self._actions.items():
            choice = plan.choices.get(dungeon, Choice())
            actions[choice.action].setChecked(True)
            self._below[dungeon].setValue(max(1, choice.below))
            mode = "exact" if choice.level else "below" if choice.below else "highest"
            self._modes[dungeon].setCurrentIndex(LEVEL_MODES.index(mode))
            if choice.level:
                for box, value in zip(self._levels[dungeon], choice.level):
                    box.setValue(value)
        self.blockSignals(False)
        self._show_choices()

    def show_rivals(self, seen: RivalsSeen | None) -> None:
        self._seen = seen
        clear(self._rivals)
        self._ours.setVisible(seen is not None)
        if seen is None:
            return
        self._ours.setText(self._translate("rivals_ours", power=format_amount(seen.ours)))
        look = theme.look()
        for index, (name, power, stars, chance) in enumerate(seen.rivals):
            line = QFrame()
            across = QHBoxLayout(line)
            across.setContentsMargins(0, 0, 0, 0)
            across.setSpacing(16)
            who, strength, prize, odds = label("headline"), label("muted"), label("muted"), label("heading")
            who.setText(name)
            strength.setText(format_amount(power))
            prize.setText("★" * stars)
            odds.setText(self._translate("rival_chance", chance=round(100 * chance)))
            odds.setStyleSheet(f"color: {look.score(100 * chance)};")
            for widget, width in ((prize, 90), (strength, 90), (odds, 130)):
                theme.make_room(widget, least=width)
            across.addWidget(prize)
            across.addWidget(who)
            about = label("small")
            fighter = seen.profiles[index] if index < len(seen.profiles) else None
            if fighter is None:
                about.setText(self._translate("rival_by_power"))
            else:
                about.setText(self._translate(
                    "rival_ranged" if fighter.ranged else "rival_melee",
                    damage=format_amount(fighter.damage), health=format_amount(fighter.health),
                ))
                line.setToolTip("\n".join(
                    f"{self._catalog.get(stat).display_name} {value:g}%"
                    for stat, value in fighter.substats.items()
                ))
            across.addWidget(about)
            across.addStretch(1)
            if index == seen.chosen:
                picked = label("small")
                picked.setText(self._translate("rival_chosen"))
                across.addWidget(picked)
            across.addWidget(strength)
            across.addWidget(odds)
            self._rivals.addWidget(line)

    def retranslate(self) -> None:
        translate = self._translate
        self._title.setText(translate("dailies_title"))
        self._hint.setText(translate("dailies_hint"))
        self.scan_bar.retranslate("dailies")
        self._all_title.setText(translate("everything_title"))
        self._all_hint.setText(translate("everything_hint"))
        for part, made in self._ticks.items():
            made.setText(translate(f"everything_part_{part}"))
            made.setAccessibleName(made.text())
            made.updateGeometry()
        self._summary_title.setText(translate("everything_summary"))
        self._next_title.setText(translate("everything_next"))
        self.show_summary()
        for name in self._switches:
            self._headings[name].setText(translate(f"dailies_{name}"))
            self._hints[name].setText(translate(f"dailies_{name}_hint"))
            self._switches[name].setText(translate("dailies_auto"))
            self._switches[name].setAccessibleName(translate(f"dailies_{name}"))
            self._switches[name].updateGeometry()
        self._level_title.setText(translate("dungeon_level"))
        for dungeon, mode in self._modes.items():
            for index, name in enumerate(LEVEL_MODES):
                mode.setItemText(index, translate(f"dungeon_level_{name}"))
            for box, name in zip(self._levels[dungeon], ("chapter", "stage")):
                box.setToolTip(translate(f"dungeon_{name}"))
        for actions in self._actions.values():
            for action, made in actions.items():
                made.setText(translate(f"dungeon_{action}"))
        self.show_rivals(self._seen)
