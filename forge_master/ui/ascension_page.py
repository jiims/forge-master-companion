"""When to ascend pets, mounts, skills and the forge."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from forge_master.domain.intake import Pace
from forge_master.domain.timers import duration
from forge_master.game.amounts import format_amount, parse_amount
from forge_master.game.ascension import KINDS, LIKELY, WORN, Account, Holding, Plan, levels, plan
from forge_master.game.forge import MAX_ASCENSION, max_level
from forge_master.ui import theme
from forge_master.ui.scan_pages import ScanBar
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import card, label, row, scrolled

UNKNOWN_LEVEL = 0
STATE_COLORS = {"ready": "good", "save": "fair", "climb": "muted", "unknown": "muted", "done": "muted"}
ORDER = ("ready", "save", "climb", "unknown", "done")


def _times(strength: float) -> str:
    return f"{strength:.0f}x" if strength >= 10 else f"{strength:.1f}x" if strength >= 2 else f"{100 * strength:.0f}%"


class _KindCard:
    """One of the four: the verdict, why, and what it was worked out from."""

    def __init__(self, page: AscensionPage, kind: str) -> None:
        self.kind = kind
        self._translate = page.translate
        self.holder, column = card(spacing=8)
        self._title, self._state = label("heading"), label("headline")
        self._verdict, self._why = label("headline", wrap=True), label("small", wrap=True)
        column.addLayout(row(self._title, None, self._state))
        column.addWidget(self._verdict)
        column.addWidget(self._why)
        column.addStretch(1)
        self._stars, self._level = QComboBox(), QSpinBox()
        for number in range(MAX_ASCENSION + 1):
            self._stars.addItem(str(number), number)
        self._level.setSpecialValueText("?")
        self._amount, self._per_day = QLineEdit(), QLineEdit()
        for field in (self._amount, self._per_day):
            field.setPlaceholderText("?")
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self._names = {}
        fields = {"stars": self._stars, "level": self._level, "amount": self._amount}
        if kind == "forge":
            fields["day"] = self._per_day  # what comes in of the others is mostly prizes, which nobody can foresee
        for place, (name, field) in enumerate(fields.items()):
            self._names[name] = label("small")
            field.setMinimumWidth(60)
            grid.addWidget(self._names[name], 0, place)
            grid.addWidget(field, 1, place)
            grid.setColumnStretch(place, 1)
        column.addLayout(grid)
        self._price: float | None = None
        self._worn: tuple[tuple[str, int], ...] = ()
        self.load(Holding())
        self._stars.currentIndexChanged.connect(self._on_stars)
        self._stars.currentIndexChanged.connect(page.on_typed)
        self._level.valueChanged.connect(page.on_typed)
        self._amount.textChanged.connect(page.on_typed)
        self._per_day.textChanged.connect(page.on_typed)

    def _top(self, stars: int) -> int:
        return max_level(stars) if self.kind == "forge" else len(levels(self.kind, stars))

    @Slot()
    def _on_stars(self) -> None:
        self._level.setRange(UNKNOWN_LEVEL, self._top(self._stars.currentData()))

    @property
    def holding(self) -> Holding:
        return Holding(
            self._stars.currentData(), self._level.value() or None, parse_amount(self._amount.text()),
            (parse_amount(self._per_day.text()) or 0.0) if self.kind == "forge" else 0.0, self._price, self._worn,
        )

    def load(self, holding: Holding) -> None:
        for field in (self._stars, self._level, self._amount, self._per_day):
            field.blockSignals(True)
        self._stars.setCurrentIndex(min(holding.ascension, MAX_ASCENSION))
        self._on_stars()
        self._level.setValue(holding.level or UNKNOWN_LEVEL)
        self._amount.setText("" if holding.amount is None else format_amount(holding.amount))
        self._per_day.setText(format_amount(holding.per_day) if holding.per_day else "")
        self._price, self._worn = holding.price, holding.worn
        for field in (self._stars, self._level, self._amount, self._per_day):
            field.blockSignals(False)

    def retranslate(self) -> None:
        translate = self._translate
        self._title.setText(translate(f"ascend_{self.kind}"))
        self._names["stars"].setText(translate("ascend_stars"))
        self._names["level"].setText(
            translate("ascend_forge_level" if self.kind == "forge" else "ascend_summon_level")
        )
        self._names["amount"].setText(translate(f"ascend_have_{self.kind}"))
        if "day" in self._names:
            self._names["day"].setText(translate("ascend_per_day"))
        self._level.setAccessibleName(self._names["level"].text())
        self._amount.setAccessibleName(self._names["amount"].text())
        self._per_day.setAccessibleName(translate("ascend_per_day"))

    def show(self, found: Plan, pace: Pace | None = None) -> None:
        translate, look = self._translate, theme.look()
        self._state.setText(translate(f"ascend_state_{found.state}"))
        self._state.setStyleSheet(f"color: {getattr(look, STATE_COLORS[found.state])};")
        self._verdict.setText(self.verdict(found))
        self._why.setText(self.reasons(found, pace))

    def _currency(self) -> str:
        return self._translate(f"ascend_currency_{self.kind}")

    def verdict(self, found: Plan) -> str:
        translate = self._translate
        if found.state in ("done", "ready"):
            return translate(f"ascend_verdict_{found.state}")
        if found.state == "unknown":
            missing = ", ".join(
                translate("ascend_need_card") if name == "card" else
                translate(f"ascend_need_{self.kind}") if name == "worn" else
                self._names[name].text().lower() for name in found.missing
            )
            return translate("ascend_verdict_unknown", missing=missing)
        what = {"amount": format_amount(found.short), "currency": self._currency()}
        if found.state == "climb":
            what |= {"level": self._level.value(), "top": found.top_level}
            return translate("ascend_verdict_climb" if found.short else "ascend_verdict_climb_enough", **what)
        return translate("ascend_verdict_save", **what)

    def reasons(self, found: Plan, pace: Pace | None = None) -> str:
        translate, said = self._translate, []
        if found.state in ("done", "unknown"):
            return "" if found.dip is None else translate("ascend_dip", percent=round(100 * found.dip))
        if found.short and found.days is not None:
            days = max(1, round(found.days))
            said.append(
                translate("ascend_days", days=days) if pace is None else
                translate("ascend_pace", days=days, amount=format_amount(pace.per_day), over=round(pace.days))
            )
        if found.dip is not None:
            said.append(translate("ascend_dip", percent=round(100 * found.dip)))
        if self.kind == "forge":
            said.append(translate("ascend_goal_forge", level=found.goal_level, age=found.goal))
            if found.seconds:
                said.append(translate("ascend_timers", time=duration(found.seconds)))
        else:
            said.append(
                translate(
                    f"ascend_goal_{self.kind}", count=WORN[self.kind], rarity=found.goal,
                    strength=_times(found.goal_strength),
                )
            )
            if found.seconds:
                said.append(translate("ascend_hatch", time=duration(found.seconds)))
            better = found.likely and found.likely != found.goal and found.chance >= LIKELY
            if found.state == "ready" and better:
                said.append(
                    translate("ascend_likely", rarity=found.likely, strength=_times(found.likely_strength))
                )
        return " ".join(said)


class AscensionPage(QWidget):
    changed = Signal()

    def __init__(self, translate: Translator) -> None:
        super().__init__()
        self.translate = translate
        self._account = Account()
        self._paces: dict[str, Pace] = {}
        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        hero, inside = card("hero", spacing=8)
        self._headline, self._hint = label("title", wrap=True), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self._headline)
        words.addWidget(self._hint)
        self.scan_bar = ScanBar(translate, ("scan_ascension", "ascend_scan"))
        line = QHBoxLayout()
        line.setSpacing(22)
        line.addLayout(words, stretch=1)
        line.addWidget(self.scan_bar)
        inside.addLayout(line)
        inside.addWidget(self.scan_bar.status)
        layout.addWidget(hero)
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        grid = QGridLayout()
        grid.setSpacing(16)
        self.cards = {kind: _KindCard(self, kind) for kind in KINDS}
        for place, made in enumerate(self.cards.values()):
            grid.addWidget(made.holder, place // 2, place % 2)
            grid.setColumnStretch(place % 2, 1)
        column.addLayout(grid)
        self._note = label("small", wrap=True)
        column.addWidget(self._note)
        column.addStretch(1)
        layout.addWidget(scrolled(content), stretch=1)

    @property
    def holdings(self) -> dict[str, Holding]:
        return {kind: made.holding for kind, made in self.cards.items()}

    def load(self, holdings: dict[str, Holding]) -> None:
        for kind, holding in holdings.items():
            self.cards[kind].load(holding)
        self.refresh()

    def clear(self) -> None:
        self._account = Account()
        for made in self.cards.values():
            made.load(Holding())

    def set_account(self, account: Account) -> None:
        self._account = account
        self.refresh()

    def set_paces(self, paces: dict[str, Pace]) -> None:
        """What came in of the kinds without a steady income."""
        self._paces = paces
        self.refresh()

    @Slot()
    def on_typed(self) -> None:
        self.refresh()
        self.changed.emit()

    def plans(self) -> dict[str, Plan]:
        return {
            kind: plan(
                kind, replace(made.holding, per_day=self._paces[kind].per_day) if kind in self._paces else made.holding,
                self._account,
            ) for kind, made in self.cards.items()
        }

    def refresh(self) -> None:
        plans = self.plans()
        for kind, found in plans.items():
            self.cards[kind].show(found, self._paces.get(kind))
        # The most to gain of those that are ready, or else the one that takes the fewest days.
        best = min(
            plans.values(),
            key=lambda found: (
                ORDER.index(found.state), -(found.likely_strength or found.goal_strength or 0.0)
                if found.state == "ready" else float("inf") if found.days is None else found.days,
            ),
        )
        name = self.translate(f"ascend_{best.kind}")
        if best.state in ("unknown", "done"):
            self._headline.setText(self.translate(f"ascend_headline_{best.state}"))
        elif best.state == "ready":
            self._headline.setText(self.translate("ascend_headline_ready", what=name))
        elif best.days is None:
            self._headline.setText(self.translate("ascend_headline_wait"))
        else:
            self._headline.setText(
                self.translate("ascend_headline_next", what=name, days=max(1, round(best.days)))
            )
        self._hint.setText(self.translate("ascend_warning"))

    def retranslate(self) -> None:
        self.scan_bar.retranslate("ascension")
        self._note.setText(self.translate("ascend_note"))
        for made in self.cards.values():
            made.retranslate()
        self.refresh()
