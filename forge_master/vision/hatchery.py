"""Reads what runs by itself in the game: the eggs under the lamps, and how long anything takes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

import cv2
import numpy as np

from forge_master.vision.buttons import BLUE_RANGES
from forge_master.vision.card import find_close, find_tab
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.rally import stands_on
from forge_master.vision.span import Span, read_span

READING_WIDTH = 765
READY = frozenset({
    "hatch", "hatched", "finished", "ready", "claim", "collect", "done", "complete", "completed", "open",
})
"""What stands in place of the time once it is over. Players say it is one of the first three."""
EMPTY = "empty"
"""Under a lamp without an egg, which shows the dashed outline of one."""
BAR = frozenset({"complete", "completed", "done", "finished"})
"""On the bar of what is over, under "Hatching in progress...". It is as blue as a button.
Finished research says Complete on both, one under the other."""
# The only buttons that are pressed in the windows of eggs and research. A word that is not among
# them, such as one that offers to finish at once for gems, is left alone.
START = {
    "egg": frozenset({"hatch", "start", "starthatching", "hatchegg", "incubate", "place"}),
    # The window of a pet has a button that says Upgrade, too, so eggs do without that word.
    "research": frozenset({"research", "startresearch", "start", "upgrade", "learn", "unlock"}),
}
# The button that starts research has no word on it, only how long it takes and, under that, the potions.
# One of these words in the window means that it is not that button: a bar with a time, or one for gems.
NOT_FOR_SALE = ("inprogress", "alreadybeing", "skip", "cancel")
RARITIES = ("Common", "Rare", "Epic", "Legendary", "Ultimate", "Mythic")
"""The eggs that are told by their colour, lowest first."""
# All in units of the game's canvas.
EGG_CORE, EGG_WIDTHS, EGG_HEIGHTS = 60, (75, 112), (92, 120)
LAMP_WIDTHS, LAMP_HEIGHTS, LAMP_COLOR = (55, 100), (16, 75), (82, 68, 49)
LAMP_TO_TEXT, TEXT_ASIDE, LAMP_TO_EGG = (150, 330), 90, 118
BACKGROUND_TOLERANCE = 25


@dataclass(frozen=True, slots=True)
class Egg:
    point: tuple[int, int]
    rarity: str | None
    """None for a colour that has not been seen yet."""


@dataclass(frozen=True, slots=True)
class Lamp:
    """A place where an egg can hatch."""

    x: int
    rarity: str | None = None
    left: Span | None = None
    ready: tuple[int, int] | None = None
    """Where it says that the egg can be opened."""
    egg: tuple[int, int] = field(default=(0, 0), compare=False)
    """Where the egg lies."""

    @property
    def empty(self) -> bool:
        return self.left is None and self.ready is None and self.rarity is None


@dataclass(frozen=True, slots=True)
class Hatchery:
    lamps: tuple[Lamp, ...]
    eggs: tuple[Egg, ...]
    """In the order of the list, which has the highest rarity first."""


@dataclass(frozen=True, slots=True)
class Window:
    """Something that lies over the screen."""

    start: tuple[int, int] | None = None
    collect: tuple[int, int] | None = None
    close: tuple[int, int] | None = None
    go_on: tuple[int, int] | None = None
    """On a line such as "Tap to continue"."""
    price: tuple[int, int] | None = None
    """The button that starts research, which shows the time and the potions it takes."""
    rarity: str | None = None
    """Of the egg that the window is about."""
    full: bool = False
    """It says that no place to hatch is free. Its button is grey then."""


def is_covered(frame: np.ndarray) -> bool:
    """Whether a window lies over a page. The pages are white up to the edge, and turn dark then."""
    height, width = frame.shape[:2]
    edge = frame[int(0.3 * height) : int(0.5 * height), : max(4, width // 50)]
    return float(np.median(edge)) < 200


def shows_catch(frame: np.ndarray) -> bool:
    """Whether what came out of an egg is shown: a small picture on a dark screen with nothing else."""
    small = cv2.resize(frame, (108, 192), interpolation=cv2.INTER_AREA).astype(np.int16)
    ground = np.median(small.reshape(-1, 3), axis=0)
    return ground.max() < 60 and float((np.abs(small - ground).max(axis=2) < 12).mean()) > 0.95


def letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.casefold())


def priced(lines: Sequence[TextLine], button: TextLine) -> bool:
    """Whether a number stands on a button or right under its word: it costs something, maybe gems."""
    reach = button.height
    return any(
        re.search(r"\d", line.text)
        and abs(line.center[0] - button.center[0]) < 4 * reach
        and -0.8 * reach < line.center[1] - button.center[1] < 2.5 * reach
        for line in lines
    )


class HatcheryReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def look(self, frame: np.ndarray) -> Hatchery | None:
        """The lower part of the Pets page and its eggs; None if something else is open."""
        height, width = frame.shape[:2]
        lines = self._read(frame)
        tab = find_tab(lines, height, "pets")
        summon = next((line for line in lines if "summon" in line.text.casefold()), None)
        title = next(
            (
                line for line in lines
                if letters(line.text) == "pets" and line.center[1] < height * 0.3
            ),
            None,
        )
        if tab is None or summon is None or title is None or is_covered(frame):
            return None
        unit = min(width / 1080, height / 2331)
        lamps = tuple(
            _lamp(frame, x, y, unit, lines) for x, y in _find_lamps(frame, summon.bottom, tab.top, unit)
        )
        return Hatchery(lamps, _find_eggs(frame, title, summon.top, unit))

    def window(self, frame: np.ndarray, kind: str) -> Window:
        """The buttons of whatever has opened. Only blue ones count, and only known words."""
        lines = self._read(frame)

        if any("inprogress" in letters(line.text) for line in lines):
            # The first is the bar. The button under it may say the same.
            bar = min((line for line in lines if letters(line.text) in BAR), key=lambda line: line.top, default=None)
            lines = [line for line in lines if line is not bar]

        def button(words: frozenset[str]) -> tuple[int, int] | None:
            found = [
                line for line in lines
                if letters(line.text) in words and stands_on(frame, line, BLUE_RANGES) and not priced(lines, line)
            ]
            return found[-1].center if found else None

        go_on = next(
            (line.center for line in lines if letters(line.text).startswith(("tapto", "tapany"))), None
        )
        return Window(
            button(START[kind]), button(READY - START[kind]), find_close(frame, int(frame.shape[0] * 0.35)), go_on,
            _find_price(frame, lines) if kind == "research" else None,
            _named(lines) if kind == "egg" else None,
            kind == "egg" and any("slotsfull" in letters(line.text) for line in lines),
        )

    def _read(self, frame: np.ndarray) -> list[TextLine]:
        scale = min(1.0, READING_WIDTH / frame.shape[1])
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return [line.restore(scale, 0) for line in self._ocr.read(small)]


def _named(lines: Sequence[TextLine]) -> str | None:
    """"[Rare] Egg" is the title. The names of the eggs behind the window say only "Egg"."""
    said = {letters(line.text) for line in lines}
    return next((rarity for rarity in RARITIES if f"{rarity.casefold()}egg" in said), None)


def _find_price(frame: np.ndarray, lines: Sequence[TextLine]) -> tuple[int, int] | None:
    if any(word in letters(line.text) for line in lines for word in NOT_FOR_SALE):
        return None
    for time in lines:
        if read_span(time.text) is None or not stands_on(frame, time, BLUE_RANGES):
            continue
        for price in lines:
            if (
                re.fullmatch(r"[\d.,]+[km]?", price.text.strip().casefold())
                and 0 < price.center[1] - time.center[1] < 2.5 * time.height
                and abs(price.center[0] - time.center[0]) < 3 * time.height
                and stands_on(frame, price, BLUE_RANGES)
            ):
                return time.center[0], (time.center[1] + price.center[1]) // 2
    return None


def _find_lamps(frame: np.ndarray, top: int, bottom: int, unit: float) -> list[tuple[int, int]]:
    """The dark shades that hang above each place, lit or not."""
    region = frame[top:bottom]
    shade = cv2.inRange(
        region, np.array([value - 10 for value in LAMP_COLOR]), np.array([value + 10 for value in LAMP_COLOR])
    )
    found = []
    for contour in cv2.findContours(shade, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = (value / unit for value in cv2.boundingRect(contour))
        if LAMP_WIDTHS[0] <= w <= LAMP_WIDTHS[1] and LAMP_HEIGHTS[0] <= h <= LAMP_HEIGHTS[1]:
            found.append((round((x + w / 2) * unit), top + round((y + h) * unit)))
    return sorted(found)


def _lamp(frame: np.ndarray, x: int, y: int, unit: float, lines: Sequence[TextLine]) -> Lamp:
    left = ready = None
    empty = False
    for line in lines:
        if abs(line.center[0] - x) > TEXT_ASIDE * unit:
            continue
        if not LAMP_TO_TEXT[0] * unit < line.center[1] - y < LAMP_TO_TEXT[1] * unit:
            continue
        if letters(line.text) == EMPTY:
            empty = True
            continue
        left = left or read_span(line.text)
        # Whatever word stands there instead of a time, the egg does not need any longer.
        if letters(line.text) in READY or re.fullmatch(r"[A-Za-z]{4,}[!.]*", line.text.strip()):
            ready = line.center
    a, b = int(24 * unit), int(34 * unit)
    middle = y + int(LAMP_TO_EGG * unit)
    # An egg has a black outline and a drawing on it, and a bare pillow has neither.
    patch = frame[middle - b : middle + b, x - a : x + a]
    drawn = not empty and patch.size and float((patch.max(axis=2) < 40).mean()) > 0.04
    return Lamp(x, _rarity(patch) or "?" if drawn else None, left, None if left else ready, (x, middle))


def _find_eggs(frame: np.ndarray, title: TextLine, end: int, unit: float) -> tuple[Egg, ...]:
    """Whole eggs of the list, in reading order."""
    beside = frame[title.top : title.bottom, title.right + title.height // 2 :][:, : title.height]
    if beside.size == 0:
        return ()
    background = np.median(beside.reshape(-1, 3), axis=0).astype(np.uint8)
    region = frame[title.bottom : end]
    mask = cv2.absdiff(region, np.full_like(region, background)).max(axis=2) > BACKGROUND_TOLERANCE
    # The gloss on a Mythic egg is as white as the page, and would leave holes.
    filled = np.zeros(mask.shape, np.uint8)
    outlines = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
    cv2.drawContours(filled, outlines, -1, 1, cv2.FILLED)
    core = max(3, int(EGG_CORE * unit))
    solid = cv2.morphologyEx(
        filled, cv2.MORPH_OPEN, np.ones((core, core), np.uint8),
        borderType=cv2.BORDER_CONSTANT, borderValue=0,
    )
    eggs = []
    for contour in cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not (
            EGG_WIDTHS[0] <= w / unit <= EGG_WIDTHS[1] and EGG_HEIGHTS[0] <= h / unit <= EGG_HEIGHTS[1]
        ):
            continue
        patch = region[y + h // 4 : y + 3 * h // 4, x + w // 4 : x + 3 * w // 4]
        eggs.append(Egg((x + w // 2, title.bottom + y + h // 2), _rarity(patch)))
    row = 120 * unit
    return tuple(sorted(eggs, key=lambda egg: (round(egg.point[1] / row), egg.point[0])))


def _rarity(patch: np.ndarray) -> str | None:
    """By the colour of the shell. The highest three have not been seen, so they get no name."""
    colors = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    colors = colors[colors[:, 2] > 70]
    if not len(colors):
        return None
    if ((colors[:, 0] > 90) & (colors[:, 0] < 112) & (colors[:, 1] > 110)).mean() > 0.2:
        return "Rare"
    hue, saturation, _ = np.median(colors, axis=0)
    if 130 <= hue <= 155 and saturation < 160:
        return "Mythic"
    if saturation > 160 and (hue < 5 or hue > 172):
        return "Ultimate"
    if saturation > 180 and 5 <= hue < 16:
        return "Legendary"
    if 12 <= hue < 24 and saturation < 160:
        return "Common"
    if 45 <= hue <= 80:
        return "Epic"
    return None
