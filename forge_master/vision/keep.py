"""Reads which ages the Auto Forge window keeps. The game sells the others by itself, unseen."""

from __future__ import annotations

import re

import cv2
import numpy as np

from forge_master.game.items import AGES
from forge_master.vision.ocr import OcrEngine

READING_WIDTH = 765
ROWS = (0.12, 0.85)
"""Where the window lies on the screen, from top to bottom."""
_AGES = {re.sub(r"[^a-z]", "", age.name.casefold()): age.index for age in AGES}
DARK, GREEN = 60, 0.08
SIDES = 0.8, 1.25
SIZES = 0.036, 0.08
"""Of the box for a tick: how square it is, and its size in widths of the reading."""


class KeepReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def filtered(self, frame: np.ndarray) -> frozenset[int] | None:
        """The ages without a tick. None if a box could not be made out, or no age is there at all."""
        height = frame.shape[0]
        part = frame[int(ROWS[0] * height) : int(ROWS[1] * height)]
        scale = READING_WIDTH / frame.shape[1]
        return self.read(cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))

    def read(self, image: np.ndarray) -> frozenset[int] | None:
        """``image`` is a part of the screen, at the scale of ``READING_WIDTH``."""
        lines = self._ocr.read(image)
        missing, seen = set(), False
        for line in lines:
            age = _AGES.get(re.sub(r"[^a-z]", "", line.text.casefold()))
            if age is None or not any(
                "%" in other.text and other.left > line.right and abs(other.center[1] - line.center[1]) < line.height
                for other in lines
            ):
                continue
            ticked = _ticked(image, line.left, line.center[1])
            if ticked is None:
                return None
            seen = True
            if not ticked:
                missing.add(age)
        return frozenset(missing) if seen else None


def _ticked(image: np.ndarray, end: int, middle: int) -> bool | None:
    """The leftmost dark square before a name: with a green tick on it, or without one."""
    reach = int(0.06 * READING_WIDTH)
    top = max(0, middle - reach)
    row = image[top : middle + reach, max(0, end - 3 * reach) : max(0, end)]
    if not row.size:
        return None
    blue, green, red = (row[:, :, channel].astype(int) for channel in range(3))
    tick = (green > 140) & (green > red + 60) & (green > blue + 60)
    solid = ((row.max(axis=2) < DARK) | tick).astype(np.uint8)
    boxes = []
    for x, y, w, h, _ in cv2.connectedComponentsWithStats(solid, connectivity=4)[2][1:]:
        smallest, largest = (share * READING_WIDTH for share in SIZES)
        if (
            smallest <= w <= largest and SIDES[0] <= w / h <= SIDES[1]
            and solid[y : y + h, x : x + w].mean() > 0.8 and y <= reach <= y + h
        ):
            boxes.append((x, y, w, h))
    if not boxes:
        return None
    x, y, w, h = min(boxes)
    return bool(tick[y : y + h, x : x + w].mean() > GREEN)
