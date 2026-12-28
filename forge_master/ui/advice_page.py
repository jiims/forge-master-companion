"""Which build to go for: the verdict, what to replace first, and melee against ranged."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from forge_master.domain.stats import StatCatalog
from forge_master.game.advisor import TIE, Advice, Plan, Site
from forge_master.game.presets import PRESETS
from forge_master.ui import pictures, theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Bar, button, card, clear, flow, label, row, scrolled


def _percent(strength: float) -> int:
    return round(100 * strength)


class AdvicePage(QWidget):
    target_chosen = Signal(object)
    """frozenset of the substat ids to look for."""
    asked_again = Signal()

    def __init__(self, catalog: StatCatalog, translate: Translator) -> None:
        super().__init__()
        self._catalog = catalog
        self._translate = translate
        self._advice: Advice | None = None
        self._rarity_first = True
        self._items: dict[str, str] = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, inside = card("hero", spacing=8)
        self._verdict, self._why = label("title", wrap=True), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self._verdict)
        words.addWidget(self._why)
        self.scan_bar = ScanBar(translate, ("scan_all", "advice_scan"))
        self._again = button("second")
        self._again.clicked.connect(self.asked_again)
        line = QHBoxLayout()
        line.setSpacing(22)
        line.addLayout(words, stretch=1)
        line.addWidget(self._again)
        line.addWidget(self.scan_bar)
        inside.addLayout(line)
        inside.addWidget(self.scan_bar.status)
        layout.addWidget(hero)

        self._results = QWidget()
        results = QHBoxLayout(self._results)
        results.setContentsMargins(0, 0, 0, 0)
        results.setSpacing(16)
        holder, column = card(spacing=14)
        self._steps_title = label("heading")
        column.addWidget(self._steps_title)
        self._steps = QVBoxLayout()
        self._steps.setSpacing(12)
        column.addLayout(self._steps)
        self._use = button("primary")
        self._use.clicked.connect(self._choose)
        self._rarity, self._exact = label("small", wrap=True), label("small", wrap=True)
        column.addWidget(self._exact)
        column.addWidget(self._rarity)
        column.addWidget(self._use)
        self._later_title = label("heading", wrap=True)
        self._later = QVBoxLayout()
        self._later.setSpacing(12)
        column.addSpacing(8)
        column.addWidget(self._later_title)
        column.addLayout(self._later)
        column.addStretch(1)
        results.addWidget(holder, stretch=1, alignment=Qt.AlignmentFlag.AlignTop)
        self._kinds = QVBoxLayout()
        self._kinds.setSpacing(16)
        side = QVBoxLayout()
        side.setSpacing(16)
        side.addLayout(self._kinds)
        self._note = label("small", wrap=True)
        side.addWidget(self._note)
        side.addStretch(1)
        results.addLayout(side, stretch=1)
        self._area = scrolled(self._results)
        layout.addWidget(self._area, stretch=1)
        self._empty = QWidget()
        layout.addWidget(self._empty, stretch=1)

    def show_advice(self, advice: Advice | None) -> None:
        self._advice = advice
        self._refresh()

    def set_items(self, items: dict[str, str]) -> None:
        """Slot -> name of what is worn there."""
        if items != self._items:
            self._items = dict(items)
            self._refresh()

    def set_rarity_first(self, on: bool) -> None:
        self._rarity_first = on
        self._rarity.setVisible(on)

    def set_status(self, message: Callable[[], str]) -> None:
        self.scan_bar.set_status(message)

    def set_running(self, running: bool, blocked: bool = False) -> None:
        self.scan_bar.set_running(running, blocked)
        self._again.setEnabled(not running and not blocked)
        self._use.setEnabled(not running and not blocked)

    def retranslate(self) -> None:
        self.scan_bar.retranslate("advice")
        self._again.setText(self._translate("advice_again"))
        self._steps_title.setText(self._translate("advice_steps"))
        self._use.setText(self._translate("advice_use"))
        self._note.setText(self._translate("advice_note"))
        self._rarity.setText(self._translate("advice_rarity"))
        self._exact.setText(self._translate("advice_exact"))
        self._refresh()

    def _choose(self) -> None:
        if self._advice is not None:
            self.target_chosen.emit(self._advice.wanted())

    def _refresh(self) -> None:
        advice, translate = self._advice, self._translate
        for part in (self._area, self._again):
            part.setVisible(advice is not None)
        self._empty.setVisible(advice is None)
        if advice is None:
            self._verdict.setText(translate("advice_empty"))
            self._why.setText(translate("advice_empty_why"))
            return
        self._verdict.setText(translate(self.verdict_key(advice)))
        reasons = [self._reason(advice)]
        if advice.stage is not None:
            reasons.append(translate("advice_stage", stage=advice.stage))
        self._why.setText(" ".join(reasons))
        clear(self._steps)
        self._show_steps(self._steps, advice.plan, len(advice.plan.steps))
        after = advice.switch_after
        self._later_title.setVisible(bool(after))
        clear(self._later)
        if after:
            kind = "melee" if advice.is_ranged else "ranged"
            self._later_title.setText(translate(f"advice_collect_{kind}"))
            self._show_steps(self._later, advice.other, after)
        clear(self._kinds)
        for ranged in (advice.go_ranged, not advice.go_ranged):
            self._kinds.addWidget(self._kind(advice, ranged))
        self._rarity.setVisible(self._rarity_first)
        self._exact.setVisible(bool(advice.plan.steps))

    @staticmethod
    def verdict_key(advice: Advice) -> str:
        mine, others = ("ranged", "melee") if advice.is_ranged else ("melee", "ranged")
        if advice.switch_after is None:
            return f"advice_stay_{mine}"
        return f"advice_go_{others}" if advice.switch_after == 0 else f"advice_later_{others}"

    def _reason(self, advice: Advice) -> str:
        after = advice.switch_after
        if after is None:
            tied = advice.other.peak * TIE >= advice.own.best
            return self._translate("advice_tie" if tied else "advice_ahead")
        if after == 0:
            gain = _percent(advice.other.start / advice.own.start) - 100
            return self._translate("advice_now_better", percent=max(0, gain))
        kind = "melee" if advice.is_ranged else "ranged"
        return self._translate(f"advice_when_{kind}", count=after)

    def _source(self, plan: Plan, site: Site, ranged: bool) -> str:
        """Which build of the website this comes from, or why it does not."""
        translate = self._translate
        tag = next(preset for preset in PRESETS if preset.key == site.key).tags[0]
        name = f"{translate('preset_ranged' if ranged else 'preset_melee')}, {translate(f'preset_tag_{tag.kind}')} #{tag.rank}"
        if plan.follows_site:
            said = [translate("advice_from_site", name=name)]
            if site.whole > plan.best:
                said.append(translate("advice_site_whole", whole=_percent(site.whole), count=site.missing))
            return " ".join(said)
        return translate("advice_not_site", name=name, site=_percent(site.reached), mine=_percent(site.tried))

    def _stat(self, stat_id: str) -> str:
        return self._catalog.get(stat_id).display_name

    def _show_steps(self, place: QVBoxLayout, plan: Plan, most: int) -> None:
        if not plan.steps:
            nothing = label("muted", wrap=True)
            nothing.setText(self._translate("advice_steps_none"))
            place.addWidget(nothing)
        before = plan.start
        for number, step in enumerate(plan.steps[:most], 1):
            line = QWidget()
            across = QHBoxLayout(line)
            across.setContentsMargins(0, 0, 0, 0)
            across.setSpacing(14)
            count, words = label("figure"), QVBoxLayout()
            count.setText(str(number))
            theme.make_room(count, width=28)
            words.setSpacing(1)
            piece, change, gain = label("headline"), label("small", wrap=True), label("headline")
            piece.setText(self._translate(f"slot_{step.piece.lower()}"))
            change.setText(self._translate("advice_step", old=self._stat(step.old), new=self._stat(step.new)))
            gain.setText(self._translate("advice_step_gain", percent=max(1, _percent(step.strength / before) - 100)))
            gain.setStyleSheet(f"color: {theme.look().good};")
            words.addWidget(piece)
            words.addWidget(change)
            across.addWidget(count)
            drawn = pictures.shown("item", self._items.get(step.piece, ""), 38)
            if drawn is not None:
                across.addWidget(drawn)
            across.addLayout(words, stretch=1)
            across.addWidget(gain)
            place.addWidget(line)
            before = step.strength

    def _kind(self, advice: Advice, ranged: bool) -> QWidget:
        translate = self._translate
        plan = advice.ranged if ranged else advice.melee
        holder, column = card(spacing=10)
        title, mark = label("heading"), label("muted")
        title.setText(translate("advice_ranged" if ranged else "advice_melee"))
        mark.setText(translate("advice_current") if ranged == advice.is_ranged else "")
        column.addLayout(row(title, None, mark))
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        most = max(advice.ranged.best, advice.melee.best, advice.ranged.start, advice.melee.start)
        lines = [("advice_today", plan.start)]
        if plan.steps:
            lines.append(("advice_after", plan.best))
        for index, (key, strength) in enumerate(lines):
            name, figure, bar = label("muted"), label("headline"), Bar()
            name.setText(translate(key, count=len(plan.steps)))
            figure.setText(f"{_percent(strength)}%")
            bar.show_share(100 * strength / most, theme.look().accents["advice"][0])
            grid.addWidget(name, index, 0)
            grid.addWidget(bar, index, 1)
            grid.addWidget(figure, index, 2)
        column.addLayout(grid)
        if plan.site is not None:
            source = label("small", wrap=True)
            source.setText(self._source(plan, plan.site, ranged))
            column.addWidget(source)
        wanted = label("muted")
        wanted.setText(translate("advice_target"))
        column.addWidget(wanted)
        chips = []
        for stat, count in advice.target(ranged).items():
            made = label("headline")
            made.setText(translate("advice_target_line", count=count, name=self._stat(stat)))
            made.setStyleSheet(
                f"background: {theme.look().field}; border-radius: 9px; padding: 5px 10px; font-size: {theme.px(13)}px;"
            )
            chips.append(made)
        column.addWidget(flow(chips))
        return holder
