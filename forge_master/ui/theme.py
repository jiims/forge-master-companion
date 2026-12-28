"""The two looks of the app: light, with a colour for every page, and dark, with tiles in the colours
that the game gives its tiers. Everything that has a colour asks the current look for it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Mapping

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QScrollArea, QWidget

from forge_master.game.items import AGES

HERE = Path(__file__).resolve().parent
ICONS = (HERE / "icons").as_posix()
GOOD, FAIR = 70.0, 45.0
"""From which percentage a roll is good, and fair."""

PATHS = {
    "equip": '<path d="M12 3l8 3v6c0 4.5-3.2 7.5-8 9-4.8-1.5-8-4.5-8-9V6z"/><path d="M9 12l2.2 2.2L15.5 10"/>',
    "advice": '<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H4.5c0 3 1.5 4.5 3.8 4.8M16 6h3.5c0 3-1.5 4.5-3.8 4.8M12 13v4M8.5 20h7M10 17h4"/>',
    "ascension": '<path d="M6 12l6-6 6 6M6 18l6-6 6 6"/>',
    "history": '<path d="M4 4v16h16M8 15l3.5-4 3 2.5L20 7"/>',
    "build": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "gear": '<circle cx="12" cy="8" r="4"/><path d="M4 20c1-4 4-6 8-6s7 2 8 6"/>',
    "units": '<circle cx="7" cy="9" r="1.8"/><circle cx="12" cy="6.5" r="1.8"/><circle cx="17" cy="9" r="1.8"/>'
             '<path d="M12 11.5c-3 0-5 3-5 5 0 3 3 2.5 5 2.5s5 .5 5-2.5c0-2-2-5-5-5z"/>',
    "presets": '<path d="M12 4l2.4 5 5.6.7-4.1 3.8 1.1 5.5-5-2.8-5 2.8 1.1-5.5L4 9.7 9.6 9z"/>',
    "tech": '<circle cx="12" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="19" r="2"/>'
            '<path d="M12 7v5M6 17v-5h12v5"/>',
    "forge": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h.01M15 15h.01M15 9h.01M9 15h.01"/>',
    "dailies": '<path d="M5 4l9 9M4 9V4h5M19 4l-9 9M20 9V4h-5M8 14l-4 4 2 2 4-4M16 14l4 4-2 2-4-4"/>',
    "report": '<path d="M5 20V11M12 20V4M19 20v-6"/>',
    "timers": '<circle cx="12" cy="13" r="7"/><path d="M12 9v4l2.5 2M9 3h6"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1'
                'M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
    "play": '<path d="M8 5l11 7-11 7z"/>',
    "stop": '<rect x="7" y="7" width="10" height="10" rx="1.5"/>',
    "scan": '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M4 12h16"/>',
    "feedback": '<path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM12 8v3.5M12 14h.01"/>',
    "refresh": '<path d="M19 12a7 7 0 1 1-2-5M19 4v4h-4"/>',
    "more": '<circle cx="5" cy="12" r="0.9"/><circle cx="12" cy="12" r="0.9"/><circle cx="19" cy="12" r="0.9"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4'
           'M5.6 18.4L7 17M17 7l1.4-1.4"/>',
    "moon": '<path d="M20 14A8 8 0 0 1 10 4a8 8 0 1 0 10 10z"/>',
}


@dataclass(frozen=True)
class Look:
    name: str
    font: str
    ground: str
    side: str
    card: str
    field: str
    """What can be typed in or pressed, on a card."""
    hover: str
    line: str
    text: str
    muted: str
    faint: str
    slider: str | None
    """None where it takes the colour of the page."""
    good: str
    fair: str
    poor: str
    accents: Mapping[str, tuple[str, str]]
    """By page: the colour, and a tint of it that text in the colour can stand on."""
    tags: Mapping[str, tuple[str, str]]
    missions: tuple[str, str, str]
    """Ground, title and text of the card with the switch."""
    tiers: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    """Ground and text."""
    primary: tuple[str, str] | None = None
    """None where it takes the colour of the page."""
    chosen: tuple[str, str] | None = None
    """A pressed chip. None where it takes the colour of the page."""
    stats: Mapping[str, str] = field(default_factory=dict)
    warning: str = ""
    """Of words that warn. Empty where it is the colour of what is fair."""
    strong: bool = False

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    def score(self, value: float) -> str:
        return self.good if value >= GOOD else self.fair if value >= FAIR else self.poor

    def shade(self, value: float) -> str:
        """From red at 0 over yellow to green at 100."""
        share = min(max(value, 0.0), 100.0) / 50
        return _mix(self.poor, self.fair, share) if share < 1 else _mix(self.fair, self.good, share - 1)

    @property
    def away(self) -> tuple[str, str]:
        """Ground and text of a button that waves something away: light red in both looks."""
        pale, deep = self.tags["bad"]
        if self.dark:
            return deep, INK
        ground = _mix(pale, deep, 0.12)
        return ground, _reach(deep, ground, False, 7.0 if self.strong else 4.5)

    def tier(self, name: str) -> tuple[str, str]:
        return self.tiers.get(name, (self.field, self.text))


def _mix(color: str, other: str, share: float) -> str:
    a, b = QColor(color), QColor(other)
    return QColor(*(round(x + (y - x) * share) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))).name()


def contrast(one: str, two: str) -> float:
    def light(color: str) -> float:
        parts = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                 for v in QColor(color).getRgbF()[:3]]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    high, low = sorted((light(one), light(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


# The ages in the colours of the game; the rarities of pets and mounts as their names are drawn.
TIER_COLORS = {age.name: age.color for age in AGES} | {
    "Common": "#D7DAE0", "Rare": "#5DA8FF", "Epic": "#5DE07A", "Legendary": "#FFE14D",
    "Ultimate": "#FF5D5D", "Mythic": "#C46BFF",
}
INK = "#121316"
FONT = "Figtree"
"""Of both looks. With one each, every word had another width, and the page jumped when the look changed."""


def _tier(color: str, dark: bool) -> tuple[str, str]:
    """A solid tile with dark text, or a light tag with text of the same hue."""
    if dark:
        while contrast(color, INK) < 7.5:
            color = _mix(color, "#ffffff", 0.08)
        return color, INK
    ground, text = _mix(color, "#ffffff", 0.74), color
    while contrast(text, ground) < 5:
        text = _mix(text, "#000000", 0.08)
    return ground, text


LIGHT = Look(
    "light", FONT, "#F1F4FA", "#FFFFFF", "#FFFFFF", "#EEF1F7", "#E1E6F1", "#E3E8F2",
    "#161B2B", "#5B6377", "#8A91A3", None, "#15803D", "#A16207", "#C2361F",
    {
        "equip": ("#2F5BEA", "#E4EAFF"), "advice": ("#BE123C", "#FFE4E8"),
        "ascension": ("#9333EA", "#F3E8FF"), "history": ("#1D6FB8", "#DCEEFC"),
        "build": ("#C2410C", "#FFE9DC"), "gear": ("#7C3AED", "#EFE6FF"),
        "units": ("#C0267E", "#FFE3F2"), "presets": ("#0F766E", "#D5F5EF"), "tech": ("#15803D", "#DDF6E3"),
        "dailies": ("#B4234B", "#FFE3EA"), "forge": ("#A16207", "#FFF0C2"), "report": ("#4F46E5", "#E6E4FF"), "timers": ("#0E7490", "#D6F2F9"),
        "settings": ("#475569", "#E6EAF0"),
    },
    {"good": ("#DDF6E3", "#166534"), "plain": ("#EEF1F7", "#4A5268"), "mission": ("#FFF0C2", "#854D0E"),
     "bad": ("#FFE1DC", "#9F2612")},
    ("#DDF6E3", "#14532D", "#166534"),
    {name: _tier(color, False) for name, color in TIER_COLORS.items()},
)
DARK = Look(
    "dark", FONT, "#121316", "#1A1C21", "#1A1C21", "#272A32", "#32363F", "#2B2E36",
    "#F4F4F6", "#A9ACB8", "#757986", "#FFD84D", "#5BE49B", "#FFD84D", "#FF8A8A",
    {
        "equip": ("#8FB8FF", "#24304A"), "advice": ("#FF8FA3", "#45232B"),
        "ascension": ("#CFA3FF", "#372A48"), "history": ("#7CC4FF", "#20384B"),
        "build": ("#FFAA4D", "#40301F"), "gear": ("#D98BFF", "#3A2A45"),
        "units": ("#FF8FC8", "#432B39"), "presets": ("#74FFEE", "#1F3D3A"), "tech": ("#5BE49B", "#1F3A2C"),
        "dailies": ("#FF9B71", "#45291F"), "forge": ("#FFD84D", "#403920"), "report": ("#A797FF", "#302D47"), "timers": ("#7FD8FF", "#223944"),
        "settings": ("#C9CCD6", "#33363E"),
    },
    {"good": ("#1F3A2C", "#5BE49B"), "plain": ("#272A32", "#B4B6C0"), "mission": ("#403920", "#FFD84D"),
     "bad": ("#472A2C", "#FF9C9C")},
    ("#1F3A2C", "#D9FBE8", "#9BE8BF"),
    {name: _tier(color, True) for name, color in TIER_COLORS.items()},
    ("#5BE49B", "#0E2A1B"), ("#F4F4F6", INK),
    {
        "critical_chance": "#FFD84D", "critical_damage": "#FFAA4D", "block_chance": "#C9CCD6",
        "health_regen": "#5BE49B", "lifesteal": "#FF8A8A", "double_chance": "#74FFEE", "damage": "#FF9B71",
        "melee_damage": "#FFB3A1", "ranged_damage": "#7FD8FF", "attack_speed": "#8FB8FF",
        "skill_damage": "#D98BFF", "skill_cooldown": "#A797FF", "health": "#B7E36B",
    },
)
LOOKS = {look.name: look for look in (LIGHT, DARK)}
_current = LIGHT
_text = 100


def look() -> Look:
    return _current


def _safe(look: Look) -> Look:
    """Blue and orange for good and poor, for eyes that do not tell green from red."""
    good, fair, poor = ("#7CB8FF", "#F1E7A8", "#FF9A4D") if look.dark else ("#1D4ED8", "#5B6377", "#B34700")
    tags = {"good": ("#1E3350", good), "bad": ("#46301F", poor)} if look.dark else {
        "good": ("#DFE8FF", "#1E40AF"), "bad": ("#FFE8D6", "#8F3900"),
    }
    return replace(look, good=good, fair=fair, poor=poor, warning=poor, tags={**look.tags, **tags})


def _reach(color: str, ground: str, dark: bool, goal: float = 7.0) -> str:
    """The colour, as much lighter or darker as it takes to stand out from the ground."""
    while contrast(color, ground) < goal:
        color = _mix(color, "#ffffff" if dark else "#000000", 0.08)
    return color


def _strong(look: Look) -> Look:
    dark = look.dark
    if dark:
        look = replace(look, ground="#000000", side="#0E0F12", card="#0E0F12", field="#23262D", hover="#3A3F4A",
                       line="#8A8F9C", text="#FFFFFF", muted="#DADCE4", faint="#B4B8C4")
    else:
        look = replace(look, ground="#FFFFFF", field="#E6EAF2", hover="#CDD4E2", line="#5B6377", text="#000000",
                       muted="#2F3546", faint="#454C5F")
    return replace(
        look, strong=True, **{name: _reach(getattr(look, name), look.card, dark) for name in ("good", "fair", "poor")},
        warning=_reach(look.warning, look.card, dark) if look.warning else "",
        accents={page: (_reach(color, tint, dark), tint) for page, (color, tint) in look.accents.items()},
        tags={name: (ground, _reach(color, ground, dark)) for name, (ground, color) in look.tags.items()},
    )


def px(size: float) -> int:
    """How large that is at the text size the player chose. For everything that has to hold words."""
    return round(size * _text / 100)


def use(name: str, text: int = 100, strong: bool = False, safe: bool = False) -> Look:
    """From now on. ``dress`` then puts it on what is there, part by part."""
    global _current, _text
    made = _safe(LOOKS[name]) if safe else LOOKS[name]
    _current, _text = _strong(made) if strong else made, text
    if not QFontDatabase.families() or _current.font not in QFontDatabase.families():
        for file in sorted((HERE / "fonts").glob("*.ttf")):
            QFontDatabase.addApplicationFont(str(file))
    return _current


def dress(widget: QWidget, *pages: str) -> None:
    """The current look for a part of the window, with the colours of the pages that it is or has.

    Never for the whole window: Qt goes through every rule for every widget below at once, also for the
    pages that do not show, and that takes long enough to notice.
    """
    widget.setStyleSheet(stylesheet(_current, pages))
    sideways = Qt.ScrollBarPolicy.ScrollBarAsNeeded if _text > 100 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    for area in widget.findChildren(QScrollArea):
        area.setHorizontalScrollBarPolicy(sideways)
    for part in (widget, *widget.findChildren(QWidget)):
        if part.property(ROOM) is not None:
            _give_room(part)


ROOM = "room"


def make_room(widget: QWidget, **sizes: int) -> None:
    """Sizes that hold words, as they are at the normal text size: ``width`` and ``height`` for exact ones,
    ``least`` for a width that may grow, and ``rows`` for the lines of a table; ``icon`` for the one beside the words. ``dress`` keeps them right."""
    widget.setProperty(ROOM, sizes)
    _give_room(widget)


def _give_room(widget: QWidget) -> None:
    ways = {"width": "setFixedWidth", "height": "setFixedHeight", "least": "setMinimumWidth"}
    for name, size in widget.property(ROOM).items():
        if name == "rows":
            widget.verticalHeader().setDefaultSectionSize(px(size))
        elif name == "icon":
            widget.setIconSize(QSize(px(size), px(size)))
        else:
            getattr(widget, ways[name])(px(size))


@lru_cache(maxsize=256)
def pixmap(name: str, color: str, size: int = 20, weight: float = 2.0) -> QPixmap:
    """Drawn at twice its size, for screens that are scaled."""
    source = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{weight}" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    )
    made = QPixmap(QSize(2 * size, 2 * size))
    made.fill(Qt.GlobalColor.transparent)
    painter = QPainter(made)
    QSvgRenderer(QByteArray(source.encode())).render(painter)
    painter.end()
    made.setDevicePixelRatio(2)
    return made


def icon(name: str, color: str, size: int = 20) -> QIcon:
    return QIcon(pixmap(name, color, size))


def app_icon() -> QIcon:
    return QIcon(app_picture(128))


def app_picture(size: int) -> QPixmap:
    """The shield of the first page, on its colour."""
    made = QPixmap(size, size)
    made.fill(Qt.GlobalColor.transparent)
    painter = QPainter(made)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    painter.scale(size / 128, size / 128)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(LIGHT.accents["equip"][0]))
    painter.drawRoundedRect(0, 0, 128, 128, 32, 32)
    painter.drawPixmap(20, 20, 88, 88, pixmap("equip", "#ffffff", 44, 2.2))
    painter.end()
    return made


BASE = """
* { outline: none; }
QWidget { color: $text; font-family: '$font', 'Segoe UI', sans-serif; font-size: 14px; }
QDialog, QMessageBox { background: $ground; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 28px; font-weight: 800; }
QLabel[role="heading"] { font-size: 17px; font-weight: 700; }
QLabel[role="headline"] { font-size: 15px; font-weight: 600; }
QLabel[role="muted"] { color: $muted; }
QLabel[role="small"] { color: $muted; font-size: 13px; }
QLabel[role="warning"] { color: $fair; }
QLabel[role="figure"] { font-size: 30px; font-weight: 800; }
QLabel[role="brand"] { font-size: 19px; font-weight: 800; }

QWidget#sidebar { background: $side; }
QWidget#sidebar QListWidget { background: transparent; }
QFrame[role="card"] { background: $card; border-radius: 20px; }
QFrame[role="missions"] { background: $missions0; border-radius: 16px; }
QFrame[role="missions"] QLabel { color: $missions2; font-size: 13px; }
QFrame[role="missions"] QLabel[role="heading"] { color: $missions1; font-size: 14px; }
QFrame[role="pill"] { background: $card; border-radius: 12px; }
QFrame[role="pill"] QComboBox { background: transparent; font-weight: 600; }
QFrame[role="segment"] { background: $field; border-radius: 12px; }
QFrame[role="segment"] QPushButton { background: transparent; color: $muted; padding: 7px 14px; border-radius: 9px; }
QFrame[role="segment"] QPushButton:checked { background: $segment; color: $segmenttext; }
QScrollArea, QScrollArea > QWidget > QWidget#scrolled { background: transparent; border: none; }

QPushButton, QToolButton {
    background: $field; color: $text; border: none; border-radius: 12px; padding: 9px 16px; font-weight: 600;
}
QPushButton:hover:enabled, QToolButton:hover:enabled { background: $hover; }
QPushButton:disabled { color: $faint; }
QPushButton:focus, QToolButton:focus { border: 2px solid $faint; padding: 7px 14px; }
QToolButton { padding: 9px 11px; }
QToolButton:focus { padding: 7px 9px; }
QToolButton::menu-indicator { image: none; }
QFrame[role="pill"] QToolButton, QToolButton[role="bare"] { background: $card; }
QFrame[role="pill"] QToolButton:hover:enabled, QToolButton[role="bare"]:hover:enabled { background: $hover; }
QPushButton[role="away"] { background: $away; color: $awaytext; }
QPushButton[role="away"]:hover:enabled { background: $awayhover; }
QPushButton[role="link"] { background: transparent; color: $muted; padding: 8px 4px; text-align: left; }
QPushButton[role="link"]:hover { color: $text; background: transparent; }
QPushButton[role="chip"] { background: $field; color: $chip; padding: 9px 14px; }
QPushButton[role="chip"]:hover:enabled { background: $hover; }
QPushButton[role="stat"] { background: $stat; color: $chip; padding: 9px 12px; text-align: left; }
QPushButton[role="stat"]:hover:enabled { background: $hover; }

QMenu { background: $card; border: 1px solid $line; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 8px 18px; border-radius: 7px; background: transparent; }
QMenu::item:selected { background: $field; }
QToolTip { background: $card; color: $text; border: 1px solid $line; padding: 6px; }

QListWidget { background: transparent; border: none; }
QListWidget::item { padding: 10px 12px; border-radius: 12px; }
QListWidget::item:hover { background: $field; }

QTableWidget { background: transparent; border: none; selection-background-color: $field; selection-color: $text; }
QTableWidget::item { padding: 4px 10px; border-bottom: 1px solid $line; }
QTableWidget::item:selected { background: $field; color: $text; }
QHeaderView { background: transparent; }
QHeaderView::section {
    background: transparent; border: none; border-bottom: 1px solid $line; padding: 8px 10px;
    color: $muted; font-size: 13px; font-weight: 600;
}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background: $field; border: 2px solid $field; border-radius: 10px; padding: 6px 10px;
    selection-background-color: $faint;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: $faint; }
QFrame[role="pill"] QComboBox { border-color: transparent; }
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled { color: $faint; }
QPlainTextEdit { background: transparent; border: none; color: $muted; }
QPlainTextEdit[role="typed"] {
    background: $field; color: $text; border: 2px solid $field; border-radius: 10px; padding: 6px;
}
QPlainTextEdit[role="typed"]:focus { border-color: $faint; }
QTableWidget QSpinBox { margin: 2px 4px; padding: 1px 8px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url("ICONS/down.svg"); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background: $card; border: 1px solid $line; selection-background-color: $field; selection-color: $text;
}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {
    border: none; background: transparent; width: 20px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url("ICONS/up.svg"); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url("ICONS/down.svg"); width: 10px; height: 10px; }

QProgressBar { background: $field; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }
QProgressBar::chunk { background: $good; border-radius: 4px; }

QSlider { background: transparent; min-height: 26px; }
QSlider::groove:horizontal { height: 10px; background: $line; border-radius: 5px; }
QSlider::handle:horizontal { width: 24px; margin: -7px 0; border-radius: 12px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: $hover; border-radius: 4px; min-height: 30px; margin: 0 1px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: $hover; border-radius: 4px; min-width: 30px; margin: 1px 0; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
"""

STRONG = """
QFrame[role="card"], QFrame[role="missions"], QFrame[role="pill"], QFrame[role="segment"], QProgressBar {
    border: 1px solid $line;
}
QPushButton[role="chip"], QPushButton[role="stat"] { border: 1px solid $line; }
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QPlainTextEdit[role="typed"] { border-color: $line; }
QPushButton:focus, QToolButton:focus, QPushButton[role="chip"]:focus, QPushButton[role="stat"]:focus {
    border: 2px solid $text;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit[role="typed"]:focus {
    border-color: $text;
}
"""

PAGE = """
$at QPushButton[role="chip"]:checked, $at QPushButton[role="stat"]:checked { background: $on; color: $ontext; }
$at QPushButton[role="primary"] { background: $primary; color: $primarytext; font-weight: 700; }
$at QPushButton[role="primary"]:hover:enabled { background: $primaryhover; }
$at QPushButton[role="primary"]:disabled { background: $field; color: $faint; }
$at QListWidget::item:selected { background: $tint; color: $tinttext; }
$at QSlider::sub-page:horizontal, $at QSlider::handle:horizontal { background: $slide; }
$at QSlider::sub-page:horizontal { border-radius: 5px; }
$at QLabel[role="slider"] { color: $slide; font-size: 22px; font-weight: 800; }
$at QFrame[role="hero"] { background: $hero; border-radius: 20px; }
$at QFrame[role="hero"] QLabel { color: $herotext; }
$at QFrame[role="hero"] QLabel[role="small"], $at QFrame[role="hero"] QLabel[role="muted"],
$at QFrame[role="hero"] QLabel[role="warning"] { color: $herosoft; }
$at QFrame[role="hero"] QPushButton { background: $herobutton; color: $herobuttontext; border-radius: 14px;
    padding: 12px 20px; font-weight: 700; }
$at QFrame[role="hero"] QPushButton:hover:enabled { background: $herohover; }
$at QFrame[role="hero"] QPushButton:disabled { background: $herooff; color: $herosoft; }
$at QFrame[role="hero"] QPushButton[role="second"] { background: $herooff; color: $herotext; }
$at QFrame[role="hero"] QPushButton[role="second"]:disabled { color: $herosoft; }
$at QFrame[role="hero"] QComboBox { background: $herooff; border-color: $herooff; color: $herotext; }
"""


def _fill(template: str, values: Mapping[str, str]) -> str:
    # Longest first, so that $text does not eat the start of $texture.
    for name in sorted(values, key=len, reverse=True):
        template = template.replace(f"${name}", values[name])
    return template


def stylesheet(look: Look, pages: Iterable[str]) -> str:
    shared = {
        "font": look.font, "ground": look.ground, "side": look.side, "card": look.card, "field": look.field,
        "hover": look.hover, "line": look.line, "text": look.text, "muted": look.muted, "faint": look.faint,
        "fair": look.warning or look.fair, "good": look.good, "chip": look.muted if look.dark else "#3B4256",
        "stat": look.field if not look.dark else "#24272E",
        "segment": look.text if look.dark else look.card, "segmenttext": INK if look.dark else look.text,
        "away": look.away[0], "awaytext": look.away[1], "awayhover": _mix(*look.away, 0.12),
        **{f"missions{n}": color for n, color in enumerate(look.missions)},
    }
    parts = [_fill(BASE + STRONG if look.strong else BASE, shared)]
    for page in pages:
        accent, tint = look.accents[page]
        primary, on = look.primary or (accent, "#ffffff"), look.chosen or (accent, "#ffffff")
        own = {
            "at": f'QWidget[page="{page}"]', "on": on[0], "ontext": on[1], "tint": tint, "tinttext": accent,
            "primary": primary[0], "primarytext": primary[1], "primaryhover": _mix(primary[0], "#ffffff", 0.14),
            "slide": look.slider or accent,
        }
        if look.dark:
            own |= {"hero": look.card, "herotext": look.text, "herosoft": look.muted, "herobutton": primary[0],
                    "herobuttontext": primary[1], "herohover": own["primaryhover"], "herooff": look.field}
        else:
            own |= {"hero": accent, "herotext": "#ffffff", "herosoft": tint, "herobutton": "#ffffff",
                    "herobuttontext": accent, "herohover": tint, "herooff": _mix(accent, "#ffffff", 0.2)}
        parts.append(_fill(PAGE, shared | own))
    for stat, color in look.stats.items() if "equip" in pages else ():
        parts.append(
            f'QWidget[page="equip"] QPushButton[stat="{stat}"]:checked {{ background: {color}; color: {INK}; }}'
        )
    sheet = "\n".join(parts).replace("ICONS", ICONS)
    return re.sub(r"font-size: (\d+)px", lambda found: f"font-size: {px(int(found[1]))}px", sheet)
