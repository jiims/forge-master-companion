"""What the profile card of a player shows as pictures only: the weapon and the skills they wear.

Everything is found from the list of substats below, which is read as text: the card is always laid
out in the same way. ``reach`` is the distance from the left of that list to the right end of the
totals at the top.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

import cv2
import numpy as np

from forge_master.game.arena import SeenSkill
from forge_master.game.items import ITEMS, ItemInfo
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.skill_icons import COLORS, find_skill_icon

# From the middle of the first skill, in parts of the reach.
WEAPON_PLACE, WEAPON_HALF = (0.034, -0.207), 0.078
SKILL_HALF = 0.057
# The words of the level, and the stars at their lower edge.
LEVEL_BOX, STARS_BOX = (-0.075, -0.01, 0.075, 0.095), (-0.075, 0.03, 0.075, 0.12)
STAR, STAR_AREA = (0, 140, 255), 0.0004
RING = (0.72, 0.86)
READING_SIDE = 300
LEVEL = re.compile(r"(?:v\W*|^\W*)(\d{1,3})\W*$", re.IGNORECASE)
LEAST_SCORE, LEAST_LEAD = 0.5, 0.05
SCALES = (0.8, 0.88, 0.96, 1.04, 1.12, 1.2)
# The level covers the lower part of the drawing, and a skin may cover the upper right corner.
UNCOVERED = 0.62


@dataclass(frozen=True, slots=True)
class Loadout:
    weapon: ItemInfo | None
    skills: tuple[SeenSkill, ...]
    unsure: int = 0
    """How many skills are worn that could not be told."""


class LoadoutReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr

    def read(self, frame: np.ndarray, skills: tuple[tuple[int, int], ...]) -> Loadout | None:
        """``skills`` is where their icons are, as ``ProfileCard`` has it."""
        if len(skills) < 2:
            return None
        reach = (skills[1][0] - skills[0][0]) / 0.13
        x, y = skills[0]
        weapon = _cut(frame, x + WEAPON_PLACE[0] * reach, y + WEAPON_PLACE[1] * reach, WEAPON_HALF * reach)
        found, unsure = [], 0
        for place in skills:
            disc = _cut(frame, *place, SKILL_HALF * reach)
            rarity = _rarity(disc)
            if rarity is None:
                break  # an empty place, or the first pet
            seen = self._skill(frame, place, reach, disc, rarity)
            if seen is None:
                unsure += 1
            else:
                found.append(seen)
        return Loadout(find_weapon(weapon), tuple(found), unsure)

    def _skill(self, frame, place, reach, disc, rarity) -> SeenSkill | None:
        ascension = _stars(_box(frame, place, STARS_BOX, reach), reach)
        name = find_skill_icon(disc, rarity, ascension)
        level = self._level(_box(frame, place, LEVEL_BOX, reach))
        return SeenSkill(name, level, ascension) if name is not None and level else None

    def _level(self, patch: np.ndarray) -> int | None:
        """Only what is white is read: the drawing runs into the words."""
        if patch.size == 0:
            return None
        scale = READING_SIDE / patch.shape[1]
        patch = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        white = cv2.cvtColor(255 - cv2.inRange(patch, (200, 200, 200), (255, 255, 255)), cv2.COLOR_GRAY2BGR)
        for picture in (white, patch):
            for line in self._ocr.read(picture):
                if read := LEVEL.search(line.text):
                    return int(read[1])
        return None


def find_weapon(tile: np.ndarray) -> ItemInfo | None:
    """By its drawing, on whatever colour the tile has."""
    side = tile.shape[1]
    if min(tile.shape[:2]) < 24:
        return None
    ground = np.median(tile[int(0.1 * side) : int(0.16 * side), int(0.15 * side) : int(0.5 * side)].reshape(-1, 3), axis=0)
    upper = tile[: int(UNCOVERED * side)]
    scores = []
    for name, info in _weapons().items():
        best = 0.0
        for scale in SCALES:
            size = int(scale * side * 0.8)
            part = _drawn(name, size, tuple(int(v) for v in ground))[: int(0.55 * size)]
            if part.shape[0] < upper.shape[0] and part.shape[1] < upper.shape[1]:
                best = max(best, float(cv2.matchTemplate(upper, part, cv2.TM_CCOEFF_NORMED).max()))
        scores.append((best, name, info))
    scores.sort(key=lambda entry: entry[0], reverse=True)
    if scores[0][0] < LEAST_SCORE or scores[0][0] - scores[1][0] < LEAST_LEAD:
        return None
    return scores[0][2]


def _rarity(disc: np.ndarray) -> str | None:
    """By the colour of the ring around the drawing; None if it is not round."""
    side = disc.shape[1]
    if min(disc.shape[:2]) < 20:
        return None
    ys, xs = np.mgrid[: disc.shape[0], :side]
    away = np.hypot(xs - side / 2, ys - disc.shape[0] / 2) / (side / 2)
    ring = disc[(away > RING[0]) & (away < RING[1]) & (ys < 0.5 * side)].astype(int)
    shares = {name: float((np.abs(ring - color).max(axis=1) < 45).mean()) for name, color in COLORS.items()}
    best = max(shares, key=shares.get)
    # The corners of a pet's tile have its colour as well. Outside a disc is the white of the card.
    corner = disc[int(0.09 * side) : int(0.14 * side), int(0.09 * side) : int(0.14 * side)]
    square = corner.size and corner.reshape(-1, 3).min(axis=1).mean() < 200
    return None if shares[best] < 0.35 or square else best


def _stars(patch: np.ndarray, reach: float) -> int:
    if patch.size == 0:
        return 0
    near = (np.abs(patch.astype(int) - STAR).max(axis=2) < 40).astype(np.uint8)
    areas = cv2.connectedComponentsWithStats(near)[2][1:, cv2.CC_STAT_AREA]
    return min(3, int((areas > STAR_AREA * reach * reach).sum()))


def _cut(frame: np.ndarray, x: float, y: float, half: float) -> np.ndarray:
    return frame[max(0, round(y - half)) : max(0, round(y + half)), max(0, round(x - half)) : max(0, round(x + half))]


def _box(frame: np.ndarray, place, box, reach: float) -> np.ndarray:
    left, top, right, bottom = (max(0, round(place[n % 2] + part * reach)) for n, part in enumerate(box))
    return frame[top:bottom, left:right]


@lru_cache(maxsize=1)
def _pictures() -> tuple[np.ndarray, dict]:
    place = resources.files("forge_master.ui").joinpath("pictures")
    index = json.loads(place.joinpath("index.json").read_text(encoding="utf-8"))
    sheet = cv2.imdecode(np.frombuffer(place.joinpath("items.png").read_bytes(), np.uint8), cv2.IMREAD_UNCHANGED)
    return sheet, index


@lru_cache(maxsize=1)
def _weapons() -> dict[str, ItemInfo]:
    return {item.name: item for item in ITEMS if item.slot == "Weapon" and item.name in _pictures()[1]["item"]}


@lru_cache(maxsize=1024)
def _drawn(name: str, side: int, ground: tuple[int, int, int]) -> np.ndarray:
    sheet, index = _pictures()
    cell = index["cell"]
    row, column = divmod(index["item"][name], index["columns"])
    cut = sheet[row * cell : (row + 1) * cell, column * cell : (column + 1) * cell]
    alpha = cut[:, :, 3:] / 255
    whole = cut[:, :, :3] * alpha + np.array(ground) * (1 - alpha)
    return cv2.resize(whole.astype(np.uint8), (side, side), interpolation=cv2.INTER_AREA)
