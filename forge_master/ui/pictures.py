"""The game's own pictures of items, pets, mounts and skills. What has none is shown without."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel

from forge_master.game.items import AGES, find_item
from forge_master.game.skills import SKILLS
from forge_master.game.units import UNITS, find_unit
from forge_master.ui import theme

_RARITIES = {skill.name: skill.rarity for skill in SKILLS}
_UNITS = {(unit.kind, unit.name): unit for unit in UNITS}
STARS: dict[str, int] = {}
"""How often pets, mounts and skills have been ascended: the game draws them differently then."""


@lru_cache(maxsize=None)
def _index() -> dict[str, Any]:
    # Written by tools/extract_pictures.py.
    return json.loads(_file("index.json").read_text(encoding="utf-8"))


def _file(name: str):
    return resources.files("forge_master.ui").joinpath("pictures", name)


@lru_cache(maxsize=None)
def _sheet(name: str) -> QPixmap:
    sheet = QPixmap()
    sheet.loadFromData(_file(name).read_bytes())
    return sheet


def has(kind: str, name: str) -> bool:
    return name in _index()[kind]


def picture(kind: str, name: str, size: int, ground: str | None = None, stars: int | None = None) -> QPixmap | None:
    """``kind`` is "item", "pet", "mount" or "skill". ``ground`` is the colour of the tile under it."""
    if not has(kind, name):
        return None
    place = _index()[kind][name]
    if kind != "item":
        place = place[max(0, min(STARS.get(kind, 0) if stars is None else stars, len(place) - 1))]
    app = QGuiApplication.instance()
    return _drawn(kind == "item", place, size, ground, app.devicePixelRatio() if app is not None else 1.0)


@lru_cache(maxsize=512)
def _drawn(item: bool, place: int, size: int, ground: str | None, ratio: float) -> QPixmap:
    cell, columns = _index()["cell"], _index()["columns"]
    row, column = divmod(place, columns)
    made = QPixmap(round(size * ratio), round(size * ratio))
    made.setDevicePixelRatio(ratio)
    made.fill(Qt.GlobalColor.transparent)
    painter = QPainter(made)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    inside = 0.0
    if ground is not None:
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(0, 0, size, size), 0.22 * size, 0.22 * size)
        painter.fillPath(shape, QColor(ground))
        inside = 0.07 * size
    cut = _sheet("items.png" if item else "units.png").copy(column * cell, row * cell, cell, cell)
    wanted = round((size - 2 * inside) * ratio)
    cut = cut.scaled(wanted, wanted, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    painter.drawPixmap(QRectF(inside, inside, size - 2 * inside, size - 2 * inside), cut, QRectF(cut.rect()))
    painter.end()
    return made


def of(kind: str, name: str, size: int, stars: int | None = None, ground: str | None = None) -> QPixmap | None:
    """On a tile in the colour of its age or rarity, the way the game shows it, unless ``ground`` is given."""
    if kind == "item":
        info = find_item(name)
        if info is None:
            return None
        return picture(kind, info.name, size, ground or theme.TIER_COLORS[AGES[info.age_index].name])
    unit = (_UNITS.get((kind, name)) or find_unit(name)) if kind != "skill" else None  # a pet and a mount share a name
    if unit is not None and unit.kind == kind:
        name = unit.name
    rarity = unit.rarity if unit is not None else _RARITIES.get(name) if kind == "skill" else None
    return picture(kind, name, size, ground or theme.TIER_COLORS.get(rarity, theme.look().field), stars)


def shown(
    kind: str, name: str, size: int, stars: int | None = None, ground: str | None = None,
) -> QLabel | None:
    """A label with it, or None."""
    drawn = of(kind, name, size, stars, ground)
    if drawn is None:
        return None
    made = QLabel()
    made.setPixmap(drawn)
    made.setFixedSize(size, size)
    made.setToolTip(name)
    return made


def icon(kind: str, name: str, size: int, stars: int | None = None) -> QIcon:
    drawn = of(kind, name, size, stars)
    return QIcon() if drawn is None else QIcon(drawn)
