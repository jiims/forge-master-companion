"""What was scanned: the worn gear with its rolls, and all pets and mounts, best first."""

from __future__ import annotations

from html import escape
from typing import Callable, Collection as Ids, Sequence

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QComboBox, QGridLayout, QSpinBox, QVBoxLayout, QWidget

from forge_master.domain.card import ACTIVE_PETS, Card, Collection, average, best_first, rate
from forge_master.domain.profile import SLOTS
from forge_master.domain.progress import GEAR_VIEWS
from forge_master.domain.stats import StatCatalog
from forge_master.game.advisor import Advice
from forge_master.game.amounts import format_amount
from forge_master.game.items import AGES
from forge_master.game.units import RARITIES
from forge_master.ui import rolls, theme
from forge_master.ui.tiles import CardTile
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Switch, button, card, clear, label, row, scrolled, segment

WEAKEST_SHOWN = 3
TILES_IN_A_ROW = 4
ROOM = ((1300, 830, 3), (1050, 760, 1))
"""From which width and height of the page on its tiles are how much larger."""
AGE_RANKS = tuple(age.name for age in sorted(AGES, key=lambda age: age.index))


class ScanBar(QWidget):
    """A button for each way to scan, one that stops it, and a line that says how it is going."""

    scan_requested = Signal(str)
    """The name of the scanner's method to run."""
    stop_requested = Signal()

    def __init__(self, translate: Translator, *modes: tuple[str, str]) -> None:
        super().__init__()
        self._translate = translate
        self._message: Callable[[], str] = lambda: ""
        self._buttons = {}
        for mode, key in modes:
            made = button("second" if self._buttons else "")
            theme.make_room(made, icon=18)
            made.clicked.connect(lambda _=False, mode=mode: self.scan_requested.emit(mode))
            self._buttons[key] = made
        self.buttons = self._buttons
        self._stop = button("second")
        self._stop.clicked.connect(self.stop_requested)
        self._stop.setVisible(False)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addLayout(row(*self._buttons.values(), self._stop))
        # The page puts it where there is room for a sentence.
        self.status = label("warning", wrap=True)
        self.status.setVisible(False)

    def set_running(self, running: bool, blocked: bool = False) -> None:
        for made in self._buttons.values():
            made.setEnabled(not running and not blocked)
        self._stop.setVisible(running)

    def set_status(self, message: Callable[[], str]) -> None:
        """A function rather than a text, so that it is always the current one."""
        self._message = message
        self.status.setText(message())
        self.status.setVisible(bool(self.status.text()))

    def retranslate(self, page: str) -> None:
        look = theme.look()
        color = look.primary[1] if look.primary else look.accents[page][0]
        for number, (key, made) in enumerate(self._buttons.items()):
            made.setText(self._translate(key))
            if not number:
                made.setIcon(theme.icon("scan", color, 18))
        self._stop.setText(self._translate("scan_stop"))
        self.set_status(self._message)


class _ScanPage(QWidget):
    """What was scanned as tiles, below what it comes to and the buttons that scan."""

    PAGE = ""
    view_changed = Signal()
    """Between the rolls alone, whichever substats they are, and what the build has a use for."""

    def __init__(
        self, catalog: StatCatalog, translate: Translator, modes: Sequence[tuple[str, str]]
    ) -> None:
        super().__init__()
        self._catalog = catalog
        self._translate = translate
        self._collection = Collection()
        self._wanted: Ids[str] = frozenset()
        self._advice: Advice | None = None

        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(16)
        hero, inside = card("hero", spacing=8)
        self.scan_bar = ScanBar(translate, *modes)
        self.scan_requested, self.stop_requested = self.scan_bar.scan_requested, self.scan_bar.stop_requested
        self.set_running, self.set_status = self.scan_bar.set_running, self.scan_bar.set_status
        self._figure = label("figure")
        self._summary, self._detail = label("headline", wrap=True), label("small", wrap=True)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(self._summary)
        words.addWidget(self._detail)
        line = row(self._figure, spacing=22)
        line.addLayout(words, stretch=1)
        line.addWidget(self.scan_bar)
        inside.addLayout(line)
        self._status = self.scan_bar.status
        inside.addWidget(self._status)
        self._layout.addWidget(hero)

    def show_collection(self, collection: Collection, wanted: Ids[str]) -> None:
        self._collection, self._wanted = collection, wanted
        self._refresh()

    def retranslate(self) -> None:
        for view, made in self._views.items():
            made.setText(self._translate(f"gear_view_{view}"))
        self.scan_bar.retranslate(self.PAGE)
        self._refresh()

    def _refresh(self) -> None:
        raise NotImplementedError

    def _add_views(self, chosen: str) -> QWidget:
        """The switch between the rolls alone and the build."""
        self._views = {view: button() for view in GEAR_VIEWS}
        choice, self._view_group = segment(self._views.values(), self)
        self._views[chosen].setChecked(True)
        for made in self._views.values():
            made.clicked.connect(self._on_view)
        return choice

    @property
    def view(self) -> str:
        return next(view for view, made in self._views.items() if made.isChecked())

    @view.setter
    def view(self, view: str) -> None:
        self._views[view].setChecked(True)
        self._refresh()

    def _on_view(self) -> None:
        self._refresh()
        self.view_changed.emit()

    def show_advice(self, advice: Advice | None) -> None:
        """What the page of the best build recommends."""
        self._advice = advice
        self._refresh()

    def _useful(self) -> Ids[str]:
        """The substats that count in the chosen view. None of them when it goes by the rolls alone, or when
        there is no build to judge by."""
        if self.view != "build":
            return frozenset()
        return self._advice.uses() if self._advice else self._wanted

    def _judge(self) -> str:
        """Which build this is about."""
        advice, translate = self._advice, self._translate
        if advice is None:
            return translate(f"{self.PAGE}_by_ticks", names=self._names(self._wanted)) if self._wanted else ""
        name = translate("preset_ranged" if advice.go_ranged else "preset_melee")
        if advice.preset is not None:
            tag = advice.preset.tags[0]
            name = f"{name}, {translate(f'preset_tag_{tag.kind}')} #{tag.rank}"
        said = translate("gear_by_advice", name=name, names=self._names(advice.uses()))
        changed = dict(advice.rolls) != (self._collection.rolls or {})
        return f"{said} {translate('gear_advice_old')}" if changed else said

    def _name(self, stat_id: str) -> str:
        return self._catalog.get(stat_id).display_name

    def _names(self, stat_ids: Ids[str]) -> str:
        return ", ".join(self._name(stat.id) for stat in self._catalog if stat.id in stat_ids)

    def _fill(
        self, grid: QGridLayout, cards: Sequence[tuple[str, Card | None]], wanted: Ids[str], rated: bool = True,
        more: int = 0,
    ) -> list[CardTile]:
        clear(grid)
        tiles = [CardTile(place, owned, self._catalog, wanted, self._translate, rated, more) for place, owned in cards]
        for index, tile in enumerate(tiles):
            grid.addWidget(tile, *divmod(index, TILES_IN_A_ROW))
        return tiles


def _grid() -> QGridLayout:
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(14)
    for column in range(TILES_IN_A_ROW):
        grid.setColumnStretch(column, 1)
    return grid


class GearPage(_ScanPage):
    """The worn equipment, seen in one of two ways: how high its substats rolled, whichever they are, or
    how much of them the build has a use for."""

    PAGE = "gear"

    def __init__(self, catalog: StatCatalog, translate: Translator) -> None:
        super().__init__(
            catalog, translate,
            # The second also works out the recommendation anew, so that it is about what is worn now.
            (("scan_profile", "gear_scan_perfection"), ("scan_all", "gear_scan_build")),
        )
        self._more = 0
        choice = self._add_views("perfection")
        for view in self._views:
            self.scan_bar.buttons[f"gear_scan_{view}"].clicked.connect(lambda _=False, view=view: self._scan_for(view))
        self._judged = label("small", wrap=True)
        line = row(choice, self._judged, spacing=16)
        line.setStretch(1, 1)
        self._layout.addLayout(line)
        self._grid = _grid()
        content = QWidget()
        content.setMinimumWidth(1)  # it is only scrolled up and down: long words are cut instead
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.addLayout(self._grid, stretch=100)
        column.addStretch(1)
        self._layout.addWidget(scrolled(content), stretch=1)
        self.tiles: list[CardTile] = []

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        size = event.size()
        more = next((more for w, h, more in ROOM if size.width() >= theme.px(w) and size.height() >= theme.px(h)), 0)
        if more != self._more:
            self._more = more
            self._refresh()

    def _scan_for(self, view: str) -> None:
        self.view = view
        self.view_changed.emit()

    def _places(self) -> list[tuple[str, Card | None]]:
        translate, owned = self._translate, self._collection
        pets = owned.active_pets + [None] * (ACTIVE_PETS - len(owned.active_pets))
        return [
            *((translate(f"slot_{slot.lower()}"), owned.items.get(slot)) for slot in SLOTS),
            *((f"{translate('kind_pet')} {n}", pet) for n, pet in enumerate(pets, 1)),
            (translate("kind_mount"), owned.active_mount),
        ]

    def _refresh(self) -> None:
        places, by_build = self._places(), self.view == "build"
        useful = self._useful()
        self.tiles = self._fill(self._grid, places, useful, rated=not by_build or bool(useful), more=self._more)
        self._judged.setText(self._judge() if by_build else self._translate("gear_by_rolls"))
        self._advise(places, useful)

    def _advise(self, places: Sequence[tuple[str, Card | None]], useful: Ids[str]) -> None:
        by_build = self.view == "build"
        rated = [(place, rate(card, self._catalog, useful)) for place, card in places if card]
        overall = average(rating for _, rating in rated)
        blind = by_build and not useful
        self._figure.setVisible(overall is not None and not blind)
        if overall is None or blind:
            self._summary.setText(self._translate("gear_empty" if overall is None else "gear_no_build"))
            self._detail.setText(self._translate("gear_hint" if overall is None else "gear_no_build_hint"))
            return
        shown = overall[1] if by_build else overall[0]
        self._figure.setStyleSheet(f"color: {theme.look().shade(shown)};" if theme.look().dark else "")
        self._figure.setText(f"{shown:.0f}%")
        first = self._changes(useful) if by_build else []
        named = {place for place, _ in first}
        first += [found for found in self._weakest(places, useful) if found[0] not in named]
        weakest = ", ".join(f"{place} ({why})" for place, why in first[:WEAKEST_SHOWN])
        said = [self._translate("gear_fit" if by_build else "gear_perfect")]
        if weakest:
            said.append(self._translate("gear_weakest", places=weakest))
        self._summary.setText(" ".join(said))
        self._detail.setText(self._translate("gear_read", count=len(rated), total=len(places)))

    def _changes(self, useful: Ids[str]) -> list[tuple[str, str]]:
        """The steps of the page of the best build that have not been taken yet, one line for each piece."""
        found: dict[str, list[str]] = {}
        for step in self._advice.plan.steps if self._advice else ():
            card = self._collection.items.get(step.piece)
            if card is None:
                continue
            stats = {substat.stat_id for substat in card.substats}
            if step.old in stats and step.new not in stats:
                found.setdefault(self._translate(f"slot_{step.piece.lower()}"), []).append(
                    self._translate("gear_change", old=self._name(step.old), new=self._name(step.new))
                )
        return [(place, ", ".join(whys)) for place, whys in found.items()]

    def _weakest(self, places: Sequence[tuple[str, Card | None]], useful: Ids[str]) -> list[tuple[str, str]]:
        """What is furthest behind, and why. For the build that is rarity first and then the rolls that
        count for it, otherwise the rolls alone."""
        by_build = self.view == "build"
        ranks = {
            place: (AGE_RANKS if card.kind == "item" else RARITIES).index(card.tier)
            for place, card in places if card
        }
        best: dict[str, int] = {}
        for place, card in places:
            if card:
                best[card.kind] = max(best.get(card.kind, 0), ranks[place])
        found = []
        for place, card in places:
            if card is None:
                continue
            rating = rate(card, self._catalog, useful)
            value = rating.fit if by_build else rating.quality
            behind = best[card.kind] - ranks[place] if by_build else 0
            if behind or value is not None:
                found.append((-behind, value or 0.0, place, card.tier if behind else f"{value:.0f}%"))
        return [(place, why) for _, _, place, why in sorted(found)[:WEAKEST_SHOWN]]


class UnitsPage(_ScanPage):
    """Pets and mounts, ranked in one of two ways: by how high their substats rolled, whichever they are, or
    by what those do for the build."""

    PAGE = "units"
    forget_requested = Signal()
    locking_changed = Signal()
    """The switch, or while it is on, what counts as good."""

    def __init__(self, catalog: StatCatalog, translate: Translator) -> None:
        super().__init__(
            catalog, translate, (
                ("scan_mounts", "scan_mounts_button"), ("scan_pets", "scan_pets_button"),
                ("watch", "scan_watch_button"),
            )
        )
        self._figure.setVisible(False)
        self._summary.setTextFormat(Qt.TextFormat.RichText)
        self._layout.addWidget(self._build_lock_card())
        self._kinds = {"pet": button(), "mount": button()}
        choice, self._kind_group = segment(self._kinds.values(), self)
        self._kinds["pet"].setChecked(True)
        self._note = label("small", wrap=True)
        self._forget = button("link")
        self._forget.clicked.connect(self.forget_requested)
        line = row(choice, self._add_views("build"), self._note, self._forget, spacing=16)
        line.setStretch(2, 1)
        self._layout.addLayout(line)
        self._grids, self._areas = {}, {}
        self.tiles: dict[str, list[CardTile]] = {}
        for kind, made in self._kinds.items():
            content = QWidget()
            content.setMinimumWidth(1)
            column = QVBoxLayout(content)
            column.setContentsMargins(0, 0, 0, 0)
            self._grids[kind] = _grid()
            column.addLayout(self._grids[kind])
            column.addStretch(1)
            self._areas[kind] = scrolled(content)
            self._areas[kind].setVisible(kind == "pet")
            made.toggled.connect(self._areas[kind].setVisible)
            self._layout.addWidget(self._areas[kind], stretch=1)
        self.set_running = self._set_running

    def _set_running(self, running: bool, blocked: bool = False) -> None:
        self.scan_bar.set_running(running, blocked)
        self._forget.setEnabled(not running)
        self._lock.setEnabled(not blocked)

    def _build_lock_card(self) -> QWidget:
        holder, column = card(margin=16)
        self._lock = Switch()
        self._lock.toggled.connect(self.locking_changed)
        self._every = QComboBox()
        for every in (True, False):
            self._every.addItem("", every)
        self._roll_label = label("muted")
        self._roll = QSpinBox()
        self._roll.setRange(0, 100)
        self._roll.setSingleStep(5)
        self._roll.setSuffix("%")
        self._roll_label.setBuddy(self._roll)
        column.addLayout(row(self._lock, None, self._every, self._roll_label, self._roll, spacing=12))
        self._every.currentIndexChanged.connect(self.locking_changed)
        # Not at every keystroke of a number.
        self._roll.setKeyboardTracking(False)
        self._roll.valueChanged.connect(self.locking_changed)
        return holder

    def load_locking(self, minimum_roll: int, every: bool) -> None:
        for widget in (self._roll, self._every):
            widget.blockSignals(True)
        self._roll.setValue(minimum_roll)
        self._every.setCurrentIndex(self._every.findData(every))
        for widget in (self._roll, self._every):
            widget.blockSignals(False)

    @property
    def locking(self) -> bool:
        return self._lock.isChecked()

    @locking.setter
    def locking(self, on: bool) -> None:
        self._lock.blockSignals(True)
        self._lock.setChecked(on)
        self._lock.blockSignals(False)

    @property
    def minimum_roll(self) -> int:
        return self._roll.value()

    @property
    def every(self) -> bool:
        return self._every.currentData()

    def retranslate(self) -> None:
        self._lock.setText(self._translate("lock_switch"))
        self._lock.setToolTip(self._translate("lock_tip"))
        self._every.setAccessibleName(self._translate("lock_switch"))
        self._every.setItemText(0, self._translate("lock_every"))
        self._every.setItemText(1, self._translate("lock_one"))
        self._roll_label.setText(self._translate("lock_roll"))
        self._forget.setText(self._translate("units_forget"))
        super().retranslate()

    @Slot()
    def _refresh(self) -> None:
        advice, useful, by_build = [], self._useful(), self.view == "build"
        blind = by_build and not useful
        self._note.setText(self._translate(f"units_note_{'perfection' if blind else self.view}"))
        kinds = (("pet", self._collection.pets, ACTIVE_PETS), ("mount", self._collection.mounts, 1))
        for kind, owned, active in kinds:
            ranked = best_first(owned, self._catalog, useful)
            chosen, others = ranked[:active], ranked[active:]
            worn = [card for card in owned if card.equipped]
            places = []
            for number, card in enumerate([*chosen, *others], 1):
                note = "worn" if card.equipped else "worth_wearing" if card in chosen else ""
                if card in worn and card not in chosen and len(worn) >= active:
                    note = "take_off"
                places.append((f"{number}  {self._translate(note)}" if note else str(number), card))
            self.tiles[kind] = self._fill(self._grids[kind], places, useful)
            self._kinds[kind].setText(f"{self._translate(f'kind_{kind}s')} ({len(owned)})")
            if chosen:
                advice.append(self._advise(kind, chosen, worn, len(owned)))
        self._summary.setText("<br>".join(advice) or self._translate("units_empty"))
        if not advice:
            self._detail.setText(self._translate("units_hint"))
        elif blind:
            self._detail.setText(self._translate("units_tick_first"))
        else:
            self._detail.setText(self._judge() if by_build else self._translate("gear_by_rolls"))

    def _advise(self, kind: str, chosen: Sequence[Card], worn: Sequence[Card], count: int) -> str:
        """Which to put on, and in place of which."""
        translate = self._translate
        on, off = [c for c in chosen if c not in worn], [c for c in worn if c not in chosen]
        if not worn:
            return translate(f"best_{kind}s", names=self._described(chosen))
        if not on:
            return translate(f"keep_{kind}s" if count > len(worn) else f"only_{kind}s", count=count)
        if not off:
            return translate(f"add_{kind}s", new=self._described(on))
        text = translate(f"swap_{kind}s", new=self._described(on), old=self._described(off))
        # Levels are not compared, so what the swap does right now has to be said.
        lower = False
        for stat in ("damage", "health"):
            new, old = (sum(getattr(card, stat) for card in cards) for cards in (on, off))
            if new and old and format_amount(new) != format_amount(old):
                lower = lower or new < old
                text += " " + translate(f"swap_{stat}", old=format_amount(old), new=format_amount(new))
        return f"{text} {translate('swap_level_first')}" if lower else text

    def _described(self, cards: Sequence[Card]) -> str:
        """With the rolls: several can have the same name."""
        def told(card: Card) -> str:
            return rolls.rich(card.substats, self._catalog, self._useful(), colored=theme.look().dark)
        return ", ".join(
            f"{escape(card.name)} ({told(card)})" if card.substats else escape(card.name) for card in cards
        )
