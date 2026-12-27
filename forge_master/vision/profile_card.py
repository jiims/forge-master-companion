"""Reads the player's own profile card: total damage, total health and the list of substats."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from statistics import median
from typing import Sequence

import cv2
import numpy as np

from forge_master.domain.matching import StatMatcher, parse_main_stat
from forge_master.domain.stats import StatCatalog, normalize_text
from forge_master.game.amounts import parse_amount
from forge_master.game.skills import SLOTS, Skill, SkillInfo, find_skill, read_skill
from forge_master.vision.card import find_close
from forge_master.vision.ocr import OcrEngine, TextLine

READING_WIDTH = 765
LINE = re.compile(r"^\s*[+\-−]?\s*(\d{1,4}(?:[.,]\d{1,3})?)\s*%\s*(.+?)\s*$")
EXTRAS = {
    "move_speed": re.compile(r"move(?:ment)?\s*speed", re.IGNORECASE),
    "nth_attack": re.compile(r"every\s*\d", re.IGNORECASE),
}
SAME_NAME = 0.88
# A line that is partly scrolled out of the list is not as high as the others.
WHOLE_LINE = 0.8
POWER = re.compile(r"\d+(?:[.,]\d+)?(?:qi|qa|[kmbt])$", re.IGNORECASE)
FORGE_LEVEL = re.compile(r"Lv\W*(\d{1,2})\s*Forge", re.IGNORECASE)
LEVEL = re.compile(r"^\W*Lv\W*(\d{1,3})\W*$", re.IGNORECASE)
# The skill icons, from the left of the list and its first line, in parts of the distance between
# there and the right end of the totals.
SKILL_LEFT, SKILL_STEP, SKILL_ABOVE = 0.011, 0.13, 0.146
# Where the icon in the popup of a skill is, from its name, in widths of the screen.
ICON_BESIDE, ICON_BELOW, ICON_READING = 0.19, 0.12, 400
# The black disc with the "i", in units of the game's canvas.
DISC = (26, 44)
BLACK = 60


@dataclass(frozen=True, slots=True)
class ProfileCard:
    damage: float | None
    health: float | None
    stats: tuple[tuple[str, float], ...]
    """The lines that are fully in view, without those that are not substats."""
    rows: tuple[str, ...]
    """Every line of the list as it reads, to tell whether it has moved."""
    first: tuple[int, int]
    last: tuple[int, int]
    close: tuple[int, int] | None
    skills: tuple[tuple[int, int], ...] = ()
    """Where the icons of the equipped skills are while the list is not scrolled."""
    forge_level: int | None = None
    power: float | None = None

    @property
    def extras(self) -> dict[str, float]:
        """What the list has besides the substats of items: move speed, and the hits a fairy raises."""
        found = {}
        for row in self.rows:
            read = LINE.match(row)
            for name, words in EXTRAS.items():
                if read is not None and words.search(read[2]):
                    found[name] = float(read[1].replace(",", "."))
        return found


@dataclass(frozen=True, slots=True)
class SkillPopup:
    info: SkillInfo
    skill: Skill | None
    """None when the numbers do not add up."""


class ProfileCardReader:
    def __init__(self, ocr: OcrEngine, catalog: StatCatalog) -> None:
        self._ocr = ocr
        self._matcher = StatMatcher(catalog)
        self._names = catalog.aliases()

    def look(self, frame: np.ndarray) -> ProfileCard | None:
        scale = min(1.0, READING_WIDTH / frame.shape[1])
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        lines = [line.restore(scale, 0) for line in self._ocr.read(small)]
        totals: dict[str, float] = {}
        forge_level, right = None, 0
        for line in lines:
            if level := FORGE_LEVEL.search(line.text):
                forge_level = int(level[1])
            parted = re.match(r"^(\S+?)\s*Total\s*(\S+)", line.text)
            if parted and (main := parse_main_stat(f"{parted[1]} {parted[2]}", self._matcher)):
                totals.setdefault(*main)
                right = max(right, line.right)
        rows = sorted((line for line in lines if LINE.match(line.text)), key=lambda line: line.top)
        if not totals or not rows:
            return None
        usual = median(line.height for line in rows)
        stats = []
        for line in rows:
            read = LINE.match(line.text)
            stat = self._name(read[2])
            if stat is not None and line.height >= WHOLE_LINE * usual:
                stats.append((stat, float(read[1].replace(",", "."))))
        left = min(line.left for line in rows)
        reach = right - left
        icons = tuple(
            (int(left + (SKILL_LEFT + n * SKILL_STEP) * reach),
             int(rows[0].center[1] - SKILL_ABOVE * reach))
            for n in range(SLOTS)
        )
        return ProfileCard(
            totals.get("damage"), totals.get("health"), tuple(stats),
            tuple(line.text for line in rows), rows[0].center, rows[-1].center,
            find_close(frame, rows[-1].bottom), icons if reach > 0 else (), forge_level,
            _power(lines, frame.shape[1]),
        )

    def skill(self, frame: np.ndarray) -> SkillPopup | None:
        """The popup that a tap on a skill icon opens."""
        scale = min(1.0, READING_WIDTH / frame.shape[1])
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        lines = sorted(self._ocr.read(small), key=lambda line: line.top)
        for index, header in enumerate(lines):
            info = find_skill(header.text) if "]" in header.text or "[" in header.text else None
            if info is None:
                continue
            level, words = self._level_beside(frame, header.restore(scale, 0)), []
            for line in lines[index + 1 :]:
                if "Base" in line.text:  # what it gives without being equipped
                    break
                if read := LEVEL.match(line.text):
                    level = level or int(read[1])
                else:
                    words.append(line.text)
            return SkillPopup(info, read_skill(info, level, " ".join(words)))
        return None

    def _level_beside(self, frame: np.ndarray, header: TextLine) -> int | None:
        """On the icon to the left of the name. Its drawing runs into the words, so only what is white is
        read. Behind the window there may be more levels, of other skills, but those are dimmed."""
        wide = frame.shape[1]
        left, right = max(0, header.left - int(ICON_BESIDE * wide)), max(0, header.left - int(0.01 * wide))
        patch = frame[header.top : header.top + int(ICON_BELOW * wide), left:right]
        if patch.size == 0:
            return None
        scale = ICON_READING / patch.shape[1]
        patch = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        words = 255 - cv2.inRange(patch, (200, 200, 200), (255, 255, 255))
        for line in self._ocr.read(cv2.cvtColor(words, cv2.COLOR_GRAY2BGR)):
            if read := LEVEL.match(line.text):
                return int(read[1])
        return None

    def _name(self, text: str) -> str | None:
        """All of the words have to fit: "Damage on every 5th Attack" is not Damage."""
        needle = normalize_text(text)
        best = max(self._names, key=lambda name: SequenceMatcher(None, needle, name).ratio())
        return self._names[best] if SequenceMatcher(None, needle, best).ratio() >= SAME_NAME else None


def _power(lines: Sequence[TextLine], width: int) -> float | None:
    """The number under the name, level with the totals that are on the other side."""
    totals = [line for line in lines if "Total" in line.text]
    size = max(line.height for line in totals)
    top, bottom = min(line.top for line in totals) - size, max(line.bottom for line in totals) + 2 * size
    for line in lines:
        # The crossed swords before it may come along as a letter.
        read = POWER.search(line.text)
        if read and top < line.center[1] < bottom and line.right < width / 2:
            return parse_amount(read[0])
    return None


def find_info(frame: np.ndarray, near: tuple[int, int], within: int, unit: float) -> tuple[int, int] | None:
    """The black disc closest to where the "i" should be."""
    top, left = max(0, near[1] - within), max(0, near[0] - within)
    region = frame[top : near[1] + within, left : near[0] + within]
    if region.size == 0:
        return None
    dark = (region.max(axis=2) < BLACK).astype(np.uint8)
    found = []
    for contour in cv2.findContours(dark, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if DISC[0] * unit <= min(w, h) and max(w, h) <= DISC[1] * unit and 0.8 <= w / h <= 1.25:
            point = left + x + w // 2, top + y + h // 2
            found.append((abs(point[0] - near[0]) + abs(point[1] - near[1]), point))
    return min(found)[1] if found else None
