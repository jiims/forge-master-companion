"""Reads the tech tree screens: the choice of trees, and the levels under the nodes of one tree."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from forge_master.game.amounts import parse_amount
from forge_master.vision.card import find_tab
from forge_master.vision.hatchery import READY
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.rally import find_back_arrow
from forge_master.vision.span import Span, read_span

TITLES = {"forge": "Forge", "power": "Power", "skillspetstech": "SkillsPetTech"}
SOME_TREE = "?"
"""A tree whose title could not be read, or the clan's."""
MAX = -1
"""The level of a node that says Max."""
READING_WIDTH = 765
TITLE_ROWS = 0.22
OFF_CENTER = 0.12
# In units of the game's canvas: how far left and right of the middle the pairs stand, how far that
# may be off, and from the name on a card to the picture on it.
COLUMN, COLUMN_SLACK, TO_PICTURE = 200, 60, 150
# The part of the screen that moves with the tree, sideways in units and down in screen heights.
STRIP, VIEW = 300, (0.15, 0.76)
# What is looked for again after a swipe, from the lower end of that part, in units.
BAND, BAND_FROM_END = 320, 60
SAME_BAND = 0.85


@dataclass(frozen=True, slots=True)
class Label:
    column: int
    """-1, 0 or 1."""
    y: int
    level: int
    out_of: int | None
    x: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class TechSight:
    tab: tuple[int, int] | None = None
    """Where Tech Tree is among the tabs at the bottom."""
    menu: dict[str, tuple[int, int]] | None = None
    """On the choice of trees, where to tap for each."""
    tree: str | None = None
    """The tree that is open."""
    percent: float | None = None
    labels: tuple[Label, ...] = ()
    back: tuple[int, int] | None = None
    percents: dict[str, float] = field(default_factory=dict)
    """On the choice of trees, how far each is."""
    running: dict[str, Span | None] = field(default_factory=dict)
    """On the choice of trees, those with something beside the percentage: the time left, or None if
    it is something else."""
    potions: float | None = None
    ready: tuple[int, int] | None = None
    """In a tree, the node that says it is done."""


class TechReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def look(self, frame: np.ndarray) -> TechSight:
        height, width = frame.shape[:2]
        unit = min(width / 1080, height / 2331)
        scale = min(1.0, READING_WIDTH / width)
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        lines = [line.restore(scale, 0) for line in self._ocr.read(small)]
        tab = find_tab(lines, height, "techtree")
        point, back = tab.center if tab is not None else None, find_back_arrow(frame)
        title = next(
            (
                line for line in lines
                if line.center[1] < height * TITLE_ROWS
                and abs(line.center[0] - width / 2) < width * OFF_CENTER
                and _letters(line.text) in (*TITLES, "techtree")
            ),
            None,
        )
        if title is not None and _letters(title.text) == "techtree":
            menu = {
                TITLES[_letters(line.text)]: (line.center[0], line.center[1] + int(TO_PICTURE * unit))
                for line in lines
                if _letters(line.text) in TITLES and line.top > title.bottom
            }
            percents, running = _progress(lines, menu)
            return TechSight(
                tab=point, menu=menu, back=back, percents=percents, running=running,
                potions=_potions(lines, title),
            )
        percent = next(
            (
                float(found[1]) for line in lines
                if line.center[1] < height * TITLE_ROWS
                and abs(line.center[0] - width / 2) < width * OFF_CENTER
                and (found := re.match(r"(\d+(?:\.\d+)?)\s*%", line.text))
            ),
            None,
        )
        if title is None and percent is None:
            return TechSight(tab=point, back=back)
        top, bottom = (int(ratio * height) for ratio in VIEW)
        labels = [
            label for line in lines
            if line.top >= top - 0.05 * height and line.bottom <= bottom + 0.05 * height
            and (label := _label(line, width, unit)) is not None
        ]
        tree = TITLES[_letters(title.text)] if title is not None else SOME_TREE
        ready = next(
            (
                line.center for line in lines
                if _letters(line.text) in READY and top < line.center[1] < bottom
                and abs(line.center[0] - width / 2) < (COLUMN + COLUMN_SLACK) * unit
            ),
            None,
        )
        return TechSight(point, None, tree, percent, tuple(labels), back, ready=ready)

    @staticmethod
    def moved(before: np.ndarray, after: np.ndarray) -> int | None:
        """How many pixels further down the tree the second picture is; None if unsure."""
        height, width = before.shape[:2]
        unit = min(width / 1080, height / 2331)
        top, bottom = (int(ratio * height) for ratio in VIEW)
        left, right = (int(width / 2 + side * STRIP * unit) for side in (-1, 1))
        strips = [picture[top:bottom, left:right] for picture in (before, after)]
        if (cv2.absdiff(*strips).max(axis=2) > 40).mean() < 0.002:
            return 0
        end = bottom - int(BAND_FROM_END * unit)
        band = before[end - int(BAND * unit) : end, left:right]
        # At half size, and the last pixel does not matter.
        found = cv2.matchTemplate(
            cv2.resize(after[top:bottom, left:right], None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
            cv2.resize(band, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA),
            cv2.TM_CCOEFF_NORMED,
        )
        _, score, _, (_, y) = cv2.minMaxLoc(found)
        return end - int(BAND * unit) - top - 2 * y if score >= SAME_BAND else None


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.casefold())


def _progress(
    lines: list[TextLine], menu: dict[str, tuple[int, int]]
) -> tuple[dict[str, float], dict[str, Span | None]]:
    """What stands under the picture of each tree, such as "40.9% (1d 5h)"."""
    percents: dict[str, float] = {}
    running: dict[str, Span | None] = {}
    for tree, (x, y) in menu.items():
        for line in lines:
            found = re.match(r"\s*(\d+(?:\.\d+)?)\s*%\s*(.*)", line.text)
            if found is None or abs(line.center[0] - x) > 3 * line.height:
                continue
            if not 0 < line.center[1] - y < 5 * line.height:
                continue
            percents[tree] = float(found[1])
            if re.search(r"\w", found[2]):
                running[tree] = read_span(found[2].strip(" ()[]"))
    return percents, running


def _potions(lines: list[TextLine], title: TextLine) -> float | None:
    """The upper left amount. The one below it belongs to the clan's tree."""
    beside = [
        (line.top, amount) for line in lines
        if line.right < title.left and abs(line.center[1] - title.center[1]) < title.height
        and (amount := parse_amount(line.text)) is not None
    ]
    return min(beside)[1] if beside else None


def _label(line: TextLine, width: int, unit: float) -> Label | None:
    offset = (line.center[0] - width / 2) / unit
    column = round(offset / COLUMN)
    if abs(column) > 1 or abs(offset - column * COLUMN) > COLUMN_SLACK:
        return None
    if line.text.strip().casefold() == "max":
        return Label(column, line.center[1], MAX, None, line.center[0])
    read = re.match(r"(\d)\s*/\s*(\d)(?!\d)", line.text.strip())
    return Label(column, line.center[1], int(read[1]), int(read[2]), line.center[0]) if read else None
