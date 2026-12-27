"""Finds missions: the icon on the main screen, and the buttons of the Rallies screen behind it."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from forge_master.domain.stats import normalize_text
from forge_master.vision.buttons import BLUE_RANGES, RED_RANGES, Range
from forge_master.vision.card import find_close
from forge_master.vision.icon import Icon
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.span import read_span

ICON = Icon("mission_icon.png", (0.05, 0.72), 0.84)
READING_WIDTH = 640
TITLE_MAX_Y_RATIO = 0.3
BUTTON_FILL = 0.12
ARROW_SIZES = (55, 120)
HEADER = re.compile(r"^\W*level\s*\d+\W+(.+)$", re.IGNORECASE)
RALLYING = re.compile(r"rallying\W*(\d.*)$", re.IGNORECASE)
# An empty place is a grey square, this wide as a share of the screen.
PLACE_GREY, PLACE_SIZES = (140, 168), (0.06, 0.12)


@dataclass(frozen=True, slots=True)
class Rally:
    """One mission in the list."""

    name: str
    leader: str
    left: int | None = None
    """Seconds until it starts."""
    join: tuple[int, int] | None = None
    leave: tuple[int, int] | None = None
    free: bool = False
    """Somebody can still get in, whatever its button looks like."""

    @property
    def key(self) -> tuple[str, str]:
        return self.name, self.leader


@dataclass(frozen=True, slots=True)
class Rallies:
    """The Rallies screen. A button that is greyed out is left out."""

    title: tuple[int, int]
    """The word itself, where a tap does nothing."""
    collect: tuple[int, int] | None = None
    join: tuple[int, int] | None = None
    dismiss: tuple[int, int] | None = None
    rewards: bool = False
    """A finished mission still has its own Collect button."""
    joined: bool = False
    """A Leave button shows: the player is in."""
    close: tuple[int, int] | None = None
    rallies: tuple[Rally, ...] = ()
    """From top to bottom."""


class RallyReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def find_icon(self, frame: np.ndarray) -> tuple[int, int] | None:
        """Where the three figures with the lightning bolt are, undimmed."""
        return ICON.find(frame)

    def read(self, frame: np.ndarray) -> Rallies | None:
        """The Rallies screen, or None if that is not what is open."""
        height, width = frame.shape[:2]
        scale = min(1.0, READING_WIDTH / width)
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        lines = [line.restore(scale, 0) for line in self._ocr.read(small)]
        title = next(
            (
                line for line in lines
                if normalize_text(line.text) == "rallies" and line.center[1] < height * TITLE_MAX_Y_RATIO
            ),
            None,
        )
        if title is None:
            return None

        def button(words: str, color: tuple[Range, ...]) -> tuple[int, int] | None:
            for line in lines:
                if _squeeze(line.text) == words and stands_on(frame, line, color):
                    return line.center
            return None

        return Rallies(
            title.center,
            collect=button("collectall", BLUE_RANGES),
            rewards=button("collect", BLUE_RANGES) is not None,
            join=button("join", BLUE_RANGES),
            dismiss=button("dismiss", BLUE_RANGES),
            joined=button("leave", RED_RANGES) is not None,
            close=find_close(frame, title.bottom) or find_back_arrow(frame),
            rallies=_rallies(frame, lines),
        )


def _rallies(frame: np.ndarray, lines: Sequence[TextLine]) -> tuple[Rally, ...]:
    height, width = frame.shape[:2]
    heads = sorted(
        ((line, found[1]) for line in lines if (found := HEADER.match(line.text.strip()))),
        key=lambda head: head[0].top,
    )
    ends = [line.top for line, _ in heads[1:]] + [height]
    made = []
    for (head, name), end in zip(heads, ends):
        inside = [line for line in lines if head.bottom <= line.center[1] < end]

        def button(word: str, color: tuple[Range, ...]) -> tuple[int, int] | None:
            return next(
                (line.center for line in inside if _squeeze(line.text) == word and stands_on(frame, line, color)), None
            )

        spans = [span for line in inside if (found := RALLYING.search(line.text)) and (span := read_span(found[1]))]
        # Under the picture of whoever called it.
        leader = next(
            (
                line.text for line in inside
                if 3 * head.height < line.top - head.bottom < 8 * head.height and line.center[0] < 0.3 * width
            ),
            "",
        )
        made.append(Rally(
            _squeeze(name), _squeeze(leader), spans[0].seconds if spans else None,
            button("join", BLUE_RANGES), button("leave", RED_RANGES),
            _has_place(frame[head.bottom : min(end, head.bottom + 9 * head.height)]),
        ))
    return tuple(made)


def _has_place(card: np.ndarray) -> bool:
    if card.size == 0:
        return False
    low, high = card.min(axis=2), card.max(axis=2)
    grey = ((low >= PLACE_GREY[0]) & (high <= PLACE_GREY[1])).astype(np.uint8)
    smallest, biggest = (share * card.shape[1] for share in PLACE_SIZES)
    for contour in cv2.findContours(grey, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        _, _, w, h = cv2.boundingRect(contour)
        if smallest <= w <= biggest and 0.8 < w / h < 1.25 and cv2.contourArea(contour) > 0.8 * w * h:
            return True
    return False


def _squeeze(text: str) -> str:
    return normalize_text(text).replace(" ", "")


def stands_on(frame: np.ndarray, line: TextLine, ranges: tuple[Range, ...]) -> bool:
    """Whether the button around a word has this colour: one that is greyed out has not."""
    margin = line.height // 2
    patch = frame[
        max(0, line.top - margin) : line.bottom + margin, max(0, line.left - margin) : line.right + margin
    ]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for lower, upper in ranges:
        mask |= cv2.inRange(hsv, lower, upper)
    return float((mask > 0).mean()) > BUTTON_FILL


def find_back_arrow(frame: np.ndarray) -> tuple[int, int] | None:
    """The small red button with an arrow that the game's other screens have at the lower left."""
    height, width = frame.shape[:2]
    unit = min(width / 1080, height / 2331)
    top = int(height * 0.6)
    hsv = cv2.cvtColor(frame[top:, : width // 5], cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for lower, upper in RED_RANGES:
        mask |= cv2.inRange(hsv, lower, upper)
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if ARROW_SIZES[0] * unit <= w <= ARROW_SIZES[1] * unit and 1.0 <= w / h <= 1.9:
            return x + w // 2, top + y + h // 2
    return None
