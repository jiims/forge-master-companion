"""Finds a drawn icon of the game by its picture, at whatever size the screen has."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path

import cv2
import numpy as np

# The pictures were cut from a screen on which one unit of the game's canvas was this many pixels.
PICTURE_UNIT = 0.583
# The search runs on a small copy; these icons are big and bold enough for it.
SEARCH_UNIT = 0.35
SCALES = (0.92, 0.96, 1.0, 1.04, 1.08)
# Nearly always it is not there. A copy of half that size tells so in a fraction of the time: what is
# there scores about as well on it, and what is not stays far below.
GLANCE, GLANCE_LENIENCE, GLANCE_SCALES = 0.5, 0.2, (0.94, 1.0, 1.06)


class Icon:
    def __init__(self, name: str, rows: tuple[float, float], score: float, bright: int = 200) -> None:
        """`rows` is the part of the screen it can be in, in screen heights, and `bright` what its
        brightest parts reach when nothing dims it."""
        self._path = Path(__file__).with_name(name)
        self._rows = rows
        self._score = score
        self._bright = bright

    @cached_property
    def _picture(self) -> np.ndarray:
        # Not cv2.imread, which cannot open a path with letters outside the system's code page.
        picture = cv2.imdecode(np.fromfile(self._path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if picture is None:
            raise FileNotFoundError(self._path)
        return picture

    def find(self, frame: np.ndarray) -> tuple[int, int] | None:
        """Its middle, if it is there and not dimmed by something that lies over the screen."""
        height, width = frame.shape[:2]
        unit = min(width / 1080, height / 2331)
        shrink = min(1.0, SEARCH_UNIT / unit)
        top, bottom = (int(ratio * height) for ratio in self._rows)
        region = cv2.resize(frame[top:bottom], None, fx=shrink, fy=shrink, interpolation=cv2.INTER_AREA)
        small = cv2.resize(region, None, fx=GLANCE, fy=GLANCE, interpolation=cv2.INTER_AREA)
        if self._best(small, unit * shrink * GLANCE, GLANCE_SCALES)[0] < self._score - GLANCE_LENIENCE:
            return None
        best, point, patch = self._best(region, unit * shrink, SCALES)
        # The match ignores brightness. Behind a popup the icon is dark, and out of reach.
        if point is None or best < self._score or np.percentile(patch, 95) < self._bright:
            return None
        return int(point[0] / shrink), top + int(point[1] / shrink)

    def _best(
        self, region: np.ndarray, unit: float, scales: tuple[float, ...]
    ) -> tuple[float, tuple[int, int] | None, np.ndarray | None]:
        """How much it looks like the icon where it does the most, the middle of that place, and its pixels."""
        best, point, patch = 0.0, None, None
        for scale in scales:
            factor = unit / PICTURE_UNIT * scale
            icon = cv2.resize(self._picture, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
            if icon.shape[0] > region.shape[0] or icon.shape[1] > region.shape[1]:
                continue
            mask = (icon[:, :, 3] > 200).astype(np.float32)
            scores = cv2.matchTemplate(region, icon[:, :, :3], cv2.TM_CCOEFF_NORMED, mask=mask)
            scores[~np.isfinite(scores)] = 0
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score > best:
                best = score
                point = (x + icon.shape[1] // 2, y + icon.shape[0] // 2)
                patch = region[y : y + icon.shape[0], x : x + icon.shape[1]][mask > 0]
        return best, point, patch
