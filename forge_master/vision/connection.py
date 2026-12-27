"""Finds the page of a lost connection, and the offline reward that greets the player after it.

Both are looked for on every screen, so a glance at the colours comes before any reading.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from forge_master.domain.stats import normalize_text
from forge_master.game.amounts import parse_amount
from forge_master.vision.buttons import BLUE_RANGES
from forge_master.vision.card import find_close
from forge_master.vision.hatchery import priced
from forge_master.vision.icon import Icon
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.rally import stands_on

READING_WIDTH = 640
DARK = 40
DARK_SHARE = 0.85
EDGE_RATIO = 0.04
# Where "Tap to reconnect" stands, for when only the title could be read.
TAP_FALLBACK = (0.5, 0.57)
# The red X of the window is in the lower part of the screen.
CLOSE_MIN_Y_RATIO = 0.5
AMOUNT = re.compile(r"\d+(?:[.,]\d+)?\s*[a-z]{0,2}", re.IGNORECASE)

RATE = re.compile(r"^(\d+(?:[.,]\d+)?[kmb]?)/([s5mh])$", re.IGNORECASE)
PER_HOUR = {"s": 3600, "5": 3600, "m": 60, "h": 1}
"""An s may be read as a 5."""
IDLE_ICON = Icon("idle_icon.png", (0.3, 0.7), 0.85, bright=150)
"""The sleeping hammer on the main screen, which leads to the reward."""


@dataclass(frozen=True, slots=True)
class Lost:
    """The black page that says "Connection Lost"."""

    tap: tuple[int, int]
    """On the words "Tap to reconnect", far from the Support button."""


@dataclass(frozen=True, slots=True)
class OfflineReward:
    collect: tuple[int, int] | None
    """None once it is grey: everything has been collected, and the window stays open all the same."""
    close: tuple[int, int]
    amount: float | None = None
    """The first number on offer. It drops once it has been collected."""
    coins: float | None = None
    """An hour, while the player is away."""
    hammers: float | None = None


class ConnectionReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def read(self, frame: np.ndarray) -> Lost | OfflineReward | None:
        height, width = frame.shape[:2]
        scale = min(1.0, READING_WIDTH / width)
        if _is_dark(frame):
            lines = self._lines(frame, scale)
            said = {_squeeze(line.text): line for line in lines}
            tap = next((line for words, line in said.items() if "taptoreconnect" in words), None)
            if tap is not None:
                return Lost(tap.center)
            if any("connectionlost" in words for words in said):
                return Lost((int(width * TAP_FALLBACK[0]), int(height * TAP_FALLBACK[1])))
        if not _is_dark(_edges(frame)):
            return None
        close = find_close(frame, int(height * CLOSE_MIN_Y_RATIO))
        if close is None:
            return None
        lines = self._lines(frame, scale)
        title = next((line for line in lines if "offlinereward" in _squeeze(line.text)), None)
        collect = next((line for line in lines if _squeeze(line.text) == "collect"), None)
        if title is None or collect is None or not title.bottom < collect.top:
            return None
        blue = stands_on(frame, collect, BLUE_RANGES) and not priced(lines, collect)
        return OfflineReward(collect.center if blue else None, close, _amount(lines, title, collect),
                             *_rates(lines, title, collect, width))

    def _lines(self, frame: np.ndarray, scale: float) -> list[TextLine]:
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return [line.restore(scale, 0) for line in self._ocr.read(small)]


def _amount(lines: list[TextLine], title: TextLine, collect: TextLine) -> float | None:
    """The leftmost number in the lower half between the title and the button."""
    middle = (title.center[1] + collect.center[1]) // 2
    offered = [line for line in lines if middle < line.center[1] < collect.top]
    for line in sorted(offered, key=lambda line: line.left):
        found = AMOUNT.search(line.text)
        if found is not None:
            return parse_amount(found.group().replace(" ", ""))
    return None


def _rates(
    lines: list[TextLine], title: TextLine, collect: TextLine, width: int
) -> tuple[float | None, float | None]:
    """The coins on the left and the hammers on the right, such as 1.08/s and 1.09/m, by the hour."""
    found: dict[bool, float] = {}
    for line in lines:
        rate = RATE.match(line.text.replace(" ", ""))
        if rate is not None and title.bottom < line.top and line.bottom < collect.top:
            found.setdefault(line.center[0] < width / 2, parse_amount(rate[1]) * PER_HOUR[rate[2].lower()])
    return found.get(True), found.get(False)


def _edges(frame: np.ndarray) -> np.ndarray:
    """The strips left and right of a window, where the game blacks out what is behind it."""
    strip = max(8, int(frame.shape[1] * EDGE_RATIO))
    return np.hstack((frame[:, :strip], frame[:, -strip:]))


def _is_dark(frame: np.ndarray) -> bool:
    return float((frame[::8, ::8].max(axis=2) < DARK).mean()) > DARK_SHARE


def _squeeze(text: str) -> str:
    return normalize_text(text).replace(" ", "")
