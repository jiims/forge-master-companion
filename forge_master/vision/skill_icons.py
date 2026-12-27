"""Tells which skill a round icon is, by its drawing."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from forge_master.game.skills import BY_ID

# A row for each ascension, which changes some of the drawings, and in it the skills in this order.
PICTURE, SIDE = Path(__file__).with_name("skill_icons.png"), 64
ORDER = (
    "Meat", "Arrows", "Shout", "Berserk", "Thorns", "Worm", "Buff", "RainOfArrows", "CannonBarrage", "Morale",
    "Shuriken", "Meteorite", "Stampede", "Bomb", "Lightning", "HigherMorale", "StrafeRun", "Drone",
)
COLORS = {
    "Common": (224, 224, 224), "Rare": (255, 174, 29), "Epic": (65, 255, 30), "Legendary": (28, 255, 248),
    "Ultimate": (32, 32, 255), "Mythic": (255, 25, 170),
}
"""Behind the drawing, by rarity."""
SCALES = (0.8, 0.88, 0.96)
# The level covers the lower part of the drawing.
UNCOVERED = 0.5
LEAST_SCORE, LEAST_LEAD = 0.4, 0.12


def find_skill_icon(disc: np.ndarray, rarity: str, ascension: int) -> str | None:
    """``disc`` is the whole icon and as high as it is wide. Only skills of its rarity are compared."""
    side = disc.shape[1]
    if min(disc.shape[:2]) < 20:
        return None
    upper = disc[: int(1.3 * UNCOVERED * side)]
    scores = {}
    for index, skill in enumerate(ORDER):
        if BY_ID[skill].rarity != rarity:
            continue
        scores[skill] = max(
            float(cv2.matchTemplate(upper, part, cv2.TM_CCOEFF_NORMED).max())
            for row in {0, min(ascension, 3)} for scale in SCALES
            if (part := _drawn(row, index, rarity, int(scale * side))[: int(UNCOVERED * side)]).size
        )
    ranked = sorted(scores, key=scores.get, reverse=True)
    if not ranked or scores[ranked[0]] < LEAST_SCORE:
        return None
    if len(ranked) > 1 and scores[ranked[0]] - scores[ranked[1]] < LEAST_LEAD:
        return None
    return ranked[0]


@lru_cache(maxsize=256)
def _drawn(row: int, index: int, rarity: str, side: int) -> np.ndarray:
    cell = _sheet()[row * SIDE : (row + 1) * SIDE, index * SIDE : (index + 1) * SIDE]
    alpha = cell[:, :, 3:] / 255
    whole = cell[:, :, :3] * alpha + np.array(COLORS[rarity]) * (1 - alpha)
    return cv2.resize(whole.astype(np.uint8), (side, side), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def _sheet() -> np.ndarray:
    # Not cv2.imread, which cannot open a path with letters outside the system's code page.
    picture = cv2.imdecode(np.fromfile(PICTURE, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if picture is None:
        raise FileNotFoundError(PICTURE)
    return picture
