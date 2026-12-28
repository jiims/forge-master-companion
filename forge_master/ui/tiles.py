"""A piece of gear, a pet or a mount as a tile. In the dark look the tile itself has the colour of the
tier; in the light one a tag has, and a bar shows how good the rolls are."""

from __future__ import annotations

from typing import Collection as Ids

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout

from forge_master.domain.card import Card, rate
from forge_master.domain.stats import StatCatalog
from forge_master.game.amounts import format_amount
from forge_master.ui import pictures, rolls, theme
from forge_master.ui.translations import Translator
from forge_master.ui.widgets import Bar


def _text(words: str, color: str, size: int, weight: int = 400) -> QLabel:
    made = QLabel(words)
    made.setStyleSheet(f"color: {color}; font-size: {theme.px(size)}px; font-weight: {weight};")
    return made


def _figure(words: str, value: float | None, size: int, weight: int) -> QLabel:
    """A number in the colour of how good it is. The tiles of the dark look are bright, so it has a dark
    ground there: neither red nor green can be read on pink."""
    look = theme.look()
    made = _text(words, look.muted if value is None else look.shade(value), size, weight)
    if look.dark:
        padding = "2px 10px" if size > 20 else "0px 7px"
        made.setStyleSheet(
            f"{made.styleSheet()} background: {theme.INK}; border-radius: {10 if size > 20 else 7}px; padding: {padding};"
        )
    return made


class CardTile(QFrame):
    def minimumSizeHint(self) -> QSize:
        """Never so low that its lines cover each other: the page scrolls then."""
        hint = super().minimumSizeHint()
        return QSize(hint.width(), max(theme.px(148), hint.height()))

    def __init__(
        self, place: str, card: Card | None, catalog: StatCatalog, wanted: Ids[str], translate: Translator,
        rated: bool = True, more: int = 0,
    ) -> None:
        """Without ``rated`` there is no build to judge by, so nothing is called good or bad. ``more`` makes everything that much larger."""
        super().__init__()
        look = theme.look()
        self.place, self.name, self.score = place, "", ""
        # A larger one is as high as its words, and the page keeps what is left over.
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum if more else QSizePolicy.Policy.Expanding
        )
        column = QVBoxLayout(self)
        column.setContentsMargins(16, 13, 16, 13)
        column.setSpacing(6)
        edge = f" border: 1px solid {look.line};" if look.strong else ""
        if card is None:
            self.setStyleSheet(f"CardTile {{ background: {look.card}; border-radius: 18px;{edge} }}")
            column.addWidget(_text(place, look.muted, 13 + more, 600))
            column.addWidget(_text(translate("not_scanned"), look.faint, 15 + more, 600))
            column.addStretch(1)
            return

        rating = rate(card, catalog, wanted)
        self.name = card.name
        value = None if not rated else rating.fit if wanted else rating.quality
        self.score = "-" if value is None else f"{value:.0f}%"
        self.quality = "-" if rating.quality is None else f"{rating.quality:.0f}%"
        ground, on_tier = look.tier(card.tier)
        text, muted = (theme.INK, "#3A3B42") if look.dark else (look.text, look.muted)
        self.setStyleSheet(
            f"CardTile {{ background: {ground if look.dark else look.card}; border-radius: 18px;{edge} }}"
        )
        main = ", ".join(
            f"{format_amount(amount)} {translate(f'main_{kind}')}"
            for kind, amount in (("damage", card.damage), ("health", card.health)) if amount
        )

        head = QHBoxLayout()
        head.setSpacing(10)
        # On a tile that has its tier's colour already, only a shade darker.
        drawn = pictures.shown(card.kind, card.name, 40 + 7 * more, ground="#30000000" if look.dark else None)
        if drawn is not None:
            drawn.setStyleSheet("background: transparent;")
        name = _text(card.name, text, (17 if look.dark else 16) + (more if more > 1 else 0), 800 if look.dark else 700)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if look.dark:
            left = QVBoxLayout()
            left.setSpacing(0)
            left.addWidget(_text(f"{place}, {card.tier}", text, 13 + more, 600))
            left.addWidget(name)
            head.addLayout(left, stretch=1)
            head.addWidget(_figure(self.score, value, 24 + more, 800))
            column.addLayout(head)
        else:
            head.addWidget(_text(place, look.muted, 13 + more, 600))
            head.addStretch(1)
            tag = QLabel(card.tier)
            tag.setStyleSheet(
                f"background: {ground}; color: {on_tier}; border-radius: 7px; padding: 3px 8px;"
                f"font-size: {theme.px(12 + more)}px; font-weight: 700;"
            )
            head.addWidget(tag)
            column.addLayout(head)
            about = QVBoxLayout()
            about.setSpacing(1)
            about.addWidget(name)
            if main:
                about.addWidget(_text(main, muted, 13 + more // 2))
            line = QHBoxLayout()
            line.setSpacing(10)
            if drawn is not None:
                line.addWidget(drawn)
            line.addLayout(about, stretch=1)
            column.addLayout(line)
        if look.dark and (main or drawn is not None):
            line = QHBoxLayout()
            line.setSpacing(10)
            if drawn is not None:
                line.addWidget(drawn)
            line.addWidget(_text(main, muted, 13 + more // 2), stretch=1)
            column.addLayout(line)
        column.addStretch(1)
        lines = QVBoxLayout()
        lines.setSpacing(4 if look.dark else 2)
        for substat, roll in zip(card.substats, rating.rolls):
            counts = not wanted or substat.stat_id in wanted
            line = QHBoxLayout()
            stat = catalog.get(substat.stat_id).display_name
            line.addWidget(_text(stat, text if counts else muted, 14 + more))
            line.addStretch(1)
            figure = _figure(
                f"{substat.magnitude:g}%", rolls.share(substat, catalog, wanted) if rated else None, 14 + more, 700
            )
            figure.setToolTip(translate("tile_roll", roll=roll))
            line.addWidget(figure)
            lines.addLayout(line)
        if not card.complete:
            lines.addWidget(_text(translate("partly_read"), muted, 13 + more))
        column.addLayout(lines)
        if not look.dark:
            foot, bar = QHBoxLayout(), Bar()
            foot.setSpacing(10)
            color = look.muted if value is None else look.shade(value)
            bar.show_share(value or 0.0, color)
            foot.addWidget(bar, stretch=1)
            foot.addWidget(_text(self.score, color, 14 + more, 700))
            column.addSpacing(4)
            column.addLayout(foot)
        self.setToolTip(translate("tile_tip", quality=self.quality, score=self.score) if wanted else "")
