"""Reads the game's detail cards: a worn item, a pet or a mount, whichever is open."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Sequence

import cv2
import numpy as np

from forge_master.domain.card import Card
from forge_master.domain.item import Substat
from forge_master.domain.matching import StatMatcher, parse_main_stat
from forge_master.game.amounts import parse_amount
from forge_master.game.items import AGES, find_item
from forge_master.game.units import find_unit
from forge_master.vision.buttons import BLUE_RANGES, RED_RANGES
from forge_master.vision.lexicon import is_term
from forge_master.vision.icon import Icon
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.skill_icons import COLORS, find_skill_icon
from forge_master.vision.span import Span, read_span

READING_WIDTH = 540
DETAIL_WIDTH = 1080
TITLE_MAX_Y_RATIO = 0.35
AUTO_MIN_X_RATIO = 0.70
TABS_MIN_Y_RATIO = 0.70
TABS = ("skills", "pets", "techtree")
HUB_ICON = Icon("hub_icon.png", (0.80, 1.0), 0.75)
# Around the header, in heights of its text.
MAX_LINE_GAP = 2.0
MAX_INDENT = 0.8
EQUIPPED_ABOVE, EQUIPPED_BELOW = 3.0, 4.0
# Where cards open, in screen heights.
COMPARED_ROWS = (0.40, 0.95)
# The round close button, in screen widths.
CLOSE_SIZE_RATIOS = (0.05, 0.17)
CLOSE_OFFSET_RATIO = 0.08
DISC_CORNER_RATIO = 0.44
# On the main screen, in parts of it.
COINS_MAX_Y_RATIO, COINS_X_RATIOS, STAGE_MAX_Y_RATIO = 0.12, (0.55, 0.76), 0.25
STAGE = re.compile(r"^\W*([A-Za-z]{4,9})\s*(\d{1,2})\s*-\s*(\d{1,2})\W*$")
FORGE_LEVEL = re.compile(r"^Level\s*(\d{1,2})$", re.IGNORECASE)
# Left, right, top and bottom of the Forge button and the time under it, from the word Auto in units
# of the canvas, and how tall that is made for reading.
FORGE_BOX, FORGE_HEIGHT = (-290, -80, -50, 165), 320
# The same for the number of hammers on the anvil. The hammer beside it is not white.
HAMMER_BOX, HAMMER_HEIGHT = (-563, -308, 67, 128), 96
HAMMERS = re.compile(r"\d[\d.,]*[kmb]?", re.IGNORECASE)
PRICES = {"pet": 100, "mount": 50}
"""Of one summon, before the discounts that tech gives."""
SKILLS = re.compile(r"^\W*Skills\s*\d+\s*/\s*\d+", re.IGNORECASE)
MAXED = re.compile(r"^\W*Max(?:ed)?\W*$", re.IGNORECASE)
SUMMON_LEVEL = re.compile(r"^\W*(?:Lv|Level)\W*(\d{1,3})\W*$", re.IGNORECASE)
# The star of an ascension, and where it is around the summon level, in heights of the summon button's text.
STAR_COLOR, STAR_SIZE, STARS_BESIDE, STARS_BELOW = (0, 136, 255), 0.03, 1.7, 1.8
# The strip with the equipped skills, from the word Equipped in widths of it, and how tall it is made.
WORN_BOX, WORN_HEIGHT = (0.2, 4.2, -0.45, 0.5), 330
# A skill's disc lies above its level. In heights of the strip.
DISC_ABOVE, DISC_BESIDE = 0.6, 0.3
# How wide a disc is, and how far its middle is above that of its level.
DISC_SIDE, DISC_MIDDLE = 0.56, 0.17
SKILL_COLOR_SHARE = 0.12
# The tiles of a list, in units of the 1080 x 2331 canvas the game draws on.
TILE_SIZES = (105, 150)
TILE_PITCH = 200
LARGEST_THING = 600
LABELLED_ASPECT = 1.28
TILE_ASPECTS = (0.86, 1.16)
# Labels and tags that touch a tile are thinner than this, and tiles are not.
TILE_CORE = 90
# How far from the middle a square still has its corners, and an egg has none left.
TILE_CORNER_RATIO = 0.42
BACKGROUND_TOLERANCE = 25
# The lock button in the corner of a card, in the same units.
LOCK_SIZES = (38, 75)
WHITE = 200
# On a 40 x 32 picture of its face, as (rows, columns).
BODY = np.s_[17:26, 13:27]
LEFT_LEG = np.s_[8:12, 7:12]
RIGHT_LEG = np.s_[8:12, 24:30]


@dataclass(frozen=True, slots=True)
class Tile:
    """A pet or mount in the list."""

    point: tuple[int, int]
    color: tuple[int, int, int] = (0, 0, 0)
    """Its background, which is that of the rarity, or a paler one under a tag."""
    tag: str | None = None
    """"equipped" or "locked", when it says so."""


@dataclass(frozen=True, slots=True)
class WornSkill:
    rarity: str
    level: int
    id: str | None = None
    """None if its drawing is not known."""


@dataclass(frozen=True, slots=True)
class Stock:
    """What a screen says about something that can be ascended."""

    kind: str
    """"pet", "mount" and "skill" for the lists of those, "forge" for the main screen."""
    amount: float | None = None
    """Eggshells, clock winders, skill tickets or coins."""
    price: float | None = None
    """Of one summon."""
    level: int | None = None
    maxed: bool = False
    """The summon level is the highest there is."""
    stage: str | None = None
    """The main quest battle, such as "Hard 3-17". Main screen only."""
    upgrade: Span | None = None
    """What is left of the forge upgrade. Main screen only."""
    hammers: float | None = None
    """On the anvil. Main screen only."""
    stars: int = 0
    """Under the summon level, one for each ascension. 0 also if none could be seen."""
    worn: tuple[WornSkill, ...] = ()
    """Skills page only."""


@dataclass(frozen=True, slots=True)
class Sight:
    """What a frame shows, as far as scanning is concerned."""

    card: Card | None = None
    close: tuple[int, int] | None = None
    """The red X under a pet or mount card, or under the list of mounts."""
    grid: str | None = None
    """"pet" or "mount" when the list of those is open and nothing covers it."""
    tiles: tuple[Tile, ...] = ()
    unlocked: tuple[int, int] | None = None
    """The button that locks what the card shows. None unless its padlock is surely open."""
    auto: tuple[int, int] | None = None
    """The Auto button: the main screen, uncovered."""
    hub: tuple[int, int] | None = None
    """On the main screen, the icon at the bottom that leads to skills, pets and tech."""
    pets_tab: tuple[int, int] | None = None
    """Where to tap for the pets once that is open, whichever tab shows."""
    skills_tab: tuple[int, int] | None = field(default=None, compare=False)
    stock: Stock | None = field(default=None, compare=False)


class CardReader:
    def __init__(self, ocr: OcrEngine, matcher: StatMatcher) -> None:
        self._ocr = ocr
        self._matcher = matcher

    def look(self, frame: np.ndarray, detail: bool = False) -> Sight:
        height, width = frame.shape[:2]
        lines = self._read(frame, DETAIL_WIDTH if detail else READING_WIDTH)
        headers = [(line, known) for line in lines if (known := _identify(line.text)) is not None]
        if headers:
            # Two headers are the popup of a forged item, which is not this reader's business.
            if len(headers) > 1:
                return Sight()
            header, known = headers[0]
            card = self._read_card(header, known, lines)
            if not card.complete and not detail:
                return self.look(frame, detail=True)
            return Sight(
                card, find_close(frame, header.bottom), unlocked=_find_open_lock(frame, header)
            )

        title = next(
            (
                (line, kind)
                for line in lines
                for kind in ("pet", "mount")
                if line.center[1] < height * TITLE_MAX_Y_RATIO and is_term(line.text, f"{kind}s")
            ),
            None,
        )
        tab = find_tab(lines, height, "pets")
        # An egg in the middle of the list is as round and red as the X. That one is further
        # down, where the tabs are or the summon button is.
        above = tab or next((line for line in lines if "summon" in line.text.lower()), None)
        if above is None and title is not None and title[1] == "mount":
            above = title[0]  # there are no eggs among the mounts
        close = find_close(frame, above.bottom) if above is not None else None
        pets_tab = tab.center if tab is not None else None
        skills = find_tab(lines, height, "skills")
        skills_tab = skills.center if skills is not None else None
        if title is not None:
            line, kind = title
            tiles = _find_tiles(frame, line, lines)
            stock = replace(_read_list_stock(kind, line, lines, width), stars=_count_stars(frame, lines))
            return Sight(close=close, grid=kind, tiles=tiles, pets_tab=pets_tab, stock=stock, skills_tab=skills_tab)
        if tab is not None:
            stock = _read_skill_stock(lines, height)
            if stock is not None:
                stars = _count_stars(frame, lines)
                stock = replace(stock, stars=stars, worn=self._read_worn_skills(frame, lines, stars))
            return Sight(close=close, pets_tab=pets_tab, stock=stock, skills_tab=skills_tab)
        auto = next(
            (
                line.center
                for line in lines
                if line.center[0] > width * AUTO_MIN_X_RATIO
                and line.center[1] > height / 2
                and is_term(line.text, "auto")
            ),
            None,
        )
        if auto is None:
            return Sight()
        stock = replace(_read_main_stock(lines, width, height), **self._read_forge(frame, auto))
        return Sight(auto=auto, hub=HUB_ICON.find(frame), stock=stock)

    def _read_forge(self, frame: np.ndarray, auto: tuple[int, int]) -> dict[str, object]:
        """The level on the Forge button and the time under it, which are too small for the first look."""
        patch = _around(frame, auto, FORGE_BOX)
        if patch.size == 0:
            return {}
        scale = FORGE_HEIGHT / patch.shape[0]
        lines = self._ocr.read(cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        level = next((int(read[1]) for line in lines if (read := FORGE_LEVEL.match(line.text))), None)
        upgrade = next((span for line in lines if (span := read_span(line.text)) is not None), None)
        return {"level": level, "upgrade": upgrade, "hammers": self._read_hammers(_around(frame, auto, HAMMER_BOX))}

    def _read_hammers(self, patch: np.ndarray) -> float | None:
        if patch.size == 0:
            return None
        scale = HAMMER_HEIGHT / patch.shape[0]
        patch = cv2.resize(patch, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        words = 255 - cv2.inRange(patch, (190, 190, 190), (255, 255, 255))
        words = cv2.copyMakeBorder(words, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
        found = [
            part for line in self._ocr.read(cv2.cvtColor(words, cv2.COLOR_GRAY2BGR))
            for part in HAMMERS.findall(line.text)
        ]
        if not found:
            return None
        number = max(found, key=len)
        # Without a letter it is a whole number, and what is in it can only separate thousands.
        return parse_amount(re.sub(r"[.,]", "", number) if number[-1].isdigit() else number)

    def _read_worn_skills(self, frame: np.ndarray, lines: Sequence[TextLine], stars: int) -> tuple[WornSkill, ...]:
        """The strip above the buttons. The worn ones in the list have that word on them, too, but higher up."""
        button = next((line for line in lines if "summon" in line.text.casefold()), None)
        words = [
            line for line in lines
            if is_term(line.text, "equipped") and button is not None and line.bottom < button.top
        ]
        if not words:
            return ()
        word = max(words, key=lambda line: line.top)
        wide = word.right - word.left
        left, right = (max(0, int(word.right + part * wide)) for part in WORN_BOX[:2])
        top, bottom = (max(0, int(word.center[1] + part * wide)) for part in WORN_BOX[2:])
        strip = frame[top:bottom, left:right]
        if strip.size == 0:
            return ()
        scale = WORN_HEIGHT / strip.shape[0]
        strip = cv2.resize(strip, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        found = []
        # Only the white of the words: the drawings run into them.
        words = cv2.cvtColor(255 - cv2.inRange(strip, (200, 200, 200), (255, 255, 255)), cv2.COLOR_GRAY2BGR)
        for line in sorted(self._ocr.read(words), key=lambda line: line.left):
            level = SUMMON_LEVEL.match(line.text)
            if level is None:
                continue
            x, beside = line.center[0], int(DISC_BESIDE * WORN_HEIGHT)
            disc = strip[max(0, line.top - int(DISC_ABOVE * WORN_HEIGHT)) : line.top, max(0, x - beside) : x + beside]
            rarity = _skill_rarity(disc)
            if rarity is None:
                return ()
            half, middle = int(DISC_SIDE * WORN_HEIGHT / 2), line.center[1] - int(DISC_MIDDLE * WORN_HEIGHT)
            whole = strip[max(0, middle - half) : middle + half, max(0, x - half) : x + half]
            found.append(WornSkill(rarity, int(level[1]), find_skill_icon(whole, rarity, stars)))
        return tuple(found)

    @staticmethod
    def same_picture(mine: np.ndarray, theirs: np.ndarray) -> bool:
        """Whether two screens show the same thing where cards open, without reading either."""
        if mine.shape != theirs.shape:
            return False
        rows = slice(*(int(ratio * mine.shape[0]) for ratio in COMPARED_ROWS))
        small = [
            cv2.resize(picture[rows], (90, 90), interpolation=cv2.INTER_AREA)
            for picture in (mine, theirs)
        ]
        return float((cv2.absdiff(*small).max(axis=2) > 24).mean()) < 0.02

    def _read(self, frame: np.ndarray, target_width: int) -> list[TextLine]:
        scale = min(1.0, target_width / frame.shape[1])
        if scale < 1.0:
            frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return [line.restore(scale, 0) for line in self._ocr.read(frame)]

    def _read_card(self, header: TextLine, known: Card, lines: Sequence[TextLine]) -> Card:
        """The lines under the name, down to the first gap: the buttons are further away."""
        size = header.height
        last, main, substats, complete = header, {}, [], True
        for line in lines:
            if line.top <= header.top or abs(line.left - header.left) > size * MAX_INDENT:
                continue
            if line.top - last.bottom > size * MAX_LINE_GAP:
                break
            if "%" in line.text:
                substat = self._matcher.parse_substat(line.text)
                if substat is None:
                    complete = False
                else:
                    substats.append(substat)
            elif (parsed := parse_main_stat(line.text, self._matcher)) is not None:
                main.setdefault(*parsed)
            last = line
        equipped = any(
            is_term(line.text, "equipped")
            and line.left < header.left
            and -EQUIPPED_ABOVE * size < line.top - header.top < EQUIPPED_BELOW * size
            for line in lines
        )
        card = replace(
            known, substats=tuple(substats), equipped=equipped,
            damage=main.get("damage", 0.0), health=main.get("health", 0.0),
        )
        # Pets, mounts and weapons with a shield print both main stats, other items one.
        info = find_item(header.text) if card.kind == "item" else None
        mains = len(main) == (1 if info is not None and not info.has_shield else 2)
        full = len(substats) == card.expected_substats == len(_distinct(substats)) <= 2
        return replace(card, complete=complete and mains and full)


def _read_list_stock(kind: str, title: TextLine, lines: Sequence[TextLine], width: int) -> Stock:
    """The currency beside the title of the pets or under that of the mounts, and the summon button."""
    size, amounts = title.height, [(line, parse_amount(line.text)) for line in lines]
    amount = next(
        (
            value for line, value in amounts
            if value is not None and (
                line.right < title.left and abs(line.center[1] - title.center[1]) < 2 * size
                if kind != "mount" else
                0 < line.top - title.top < 4 * size and abs(line.center[0] - title.center[0]) < 0.2 * width
            )
        ),
        None,
    )
    button = next((line for line in lines if "summon" in line.text.casefold()), None)
    if button is None:
        return Stock(kind, amount)
    price = next(
        (
            value for line, value in amounts
            # The coin beside it is sometimes read as a digit.
            if value and 0.5 <= value / PRICES.get(kind, value) <= 1
            and 0 < line.top - button.top < 3.5 * button.height
            and button.left < line.center[0] < button.right
        ),
        None,
    )
    beside = [
        line.text for line in lines
        if line.left > button.right and 0 < line.bottom - button.top < 5 * button.height
    ]
    level = next((int(read[1]) for text in beside if (read := SUMMON_LEVEL.match(text))), None)
    maxed = any(MAXED.match(text) for text in beside)
    return Stock(kind, amount, price, None if maxed else level, maxed)


def _read_skill_stock(lines: Sequence[TextLine], height: int) -> Stock | None:
    title = next(
        (line for line in lines if line.center[1] < height * TITLE_MAX_Y_RATIO and SKILLS.match(line.text)), None
    )
    if title is None:
        return None
    # The button may be set to several summons at once, so its price says little.
    return replace(_read_list_stock("skill", title, lines, 0), price=None)


def _near(patch: np.ndarray, color: tuple[int, int, int], tolerance: int) -> np.ndarray:
    return cv2.inRange(
        patch, np.array([max(0, part - tolerance) for part in color]),
        np.array([min(255, part + tolerance) for part in color]),
    )


def _skill_rarity(disc: np.ndarray) -> str | None:
    """By the colour behind the drawing."""
    if disc.size == 0:
        return None
    shares = {rarity: float((_near(disc, color, 20) > 0).mean()) for rarity, color in COLORS.items()}
    best = max(shares, key=shares.get)
    return best if shares[best] >= SKILL_COLOR_SHARE else None


def _around(frame: np.ndarray, auto: tuple[int, int], box: tuple[int, int, int, int]) -> np.ndarray:
    """What is left, right, above and below by so many units of the canvas from the word Auto."""
    unit = _unit(frame)
    left, right, top, bottom = (
        max(0, int(origin + offset * unit)) for origin, offset in zip((auto[0], auto[0], auto[1], auto[1]), box)
    )
    return frame[top:bottom, left:right]


def _count_stars(frame: np.ndarray, lines: Sequence[TextLine]) -> int:
    button = next((line for line in lines if "summon" in line.text.casefold()), None)
    if button is None:
        return 0
    size = button.height
    level = next(
        (
            line for line in lines
            if line.left > button.right and 0 < line.bottom - button.top < 5 * size
            and (SUMMON_LEVEL.match(line.text) or MAXED.match(line.text))
        ),
        None,
    )
    if level is None:
        return 0
    x = level.center[0]
    patch = frame[
        level.bottom : level.bottom + int(STARS_BELOW * size),
        max(0, x - int(STARS_BESIDE * size)) : x + int(STARS_BESIDE * size),
    ]
    if patch.size == 0:
        return 0
    areas = cv2.connectedComponentsWithStats(_near(patch, STAR_COLOR, 40))[2][1:, cv2.CC_STAT_AREA]
    return int((areas > STAR_SIZE * size * size).sum())


def _read_main_stock(lines: Sequence[TextLine], width: int, height: int) -> Stock:
    """The coins and the battle, at the top."""
    coins = next(
        (
            value for line in lines
            if line.center[1] < COINS_MAX_Y_RATIO * height
            and COINS_X_RATIOS[0] * width < line.center[0] < COINS_X_RATIOS[1] * width
            and (value := parse_amount(line.text)) is not None
        ),
        None,
    )
    stage = next(
        (
            f"{read[1].capitalize()} {read[2]}-{read[3]}" for line in lines
            if line.center[1] < STAGE_MAX_Y_RATIO * height and (read := STAGE.match(line.text))
        ),
        None,
    )
    return Stock("forge", coins, stage=stage)


def _distinct(substats: Sequence[Substat]) -> set[str]:
    return {substat.stat_id for substat in substats}


def _identify(text: str) -> Card | None:
    """The thing a header such as "[Mythic] Genie" names, as a card without its numbers."""
    if not re.search(r"[\[\](){}]", text) or "%" in text:
        return None
    unit = find_unit(text)
    if unit is not None:
        return Card(unit.kind, unit.name, unit.rarity)
    item = find_item(text)
    if item is None:
        return None
    return Card("item", item.name, AGES[item.age_index].name, slot=item.slot)


def find_close(frame: np.ndarray, below: int, anywhere: bool = False) -> tuple[int, int] | None:
    """The topmost red disc on the centre line, or anywhere, under the given height."""
    height, width = frame.shape[:2]
    left = 0 if anywhere else int(width * (0.5 - CLOSE_OFFSET_RATIO - CLOSE_SIZE_RATIOS[1] / 2))
    region = frame[below:, left : width - left]
    if region.size == 0:
        return None
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
    for lower, upper in RED_RANGES:
        mask |= cv2.inRange(hsv, lower, upper)
    found = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not width * CLOSE_SIZE_RATIOS[0] <= w <= width * CLOSE_SIZE_RATIOS[1]:
            continue
        center = left + x + w // 2, below + y + h // 2
        # Red tiles are in the middle of the list as well, and they have corners.
        middle, reach = (x + w / 2, y + h / 2), DISC_CORNER_RATIO * min(w, h)
        if any(cv2.pointPolygonTest(contour, corner, False) >= 0 for corner in _corners(middle, reach)):
            continue
        if 0.8 <= w / h <= 1.35 and (anywhere or abs(center[0] - width / 2) <= width * CLOSE_OFFSET_RATIO):
            found.append(center)
    return min(found, key=lambda point: point[1], default=None)


def _corners(middle: tuple[float, float], reach: float) -> list[tuple[float, float]]:
    return [(middle[0] + a * reach, middle[1] + b * reach) for a in (-1, 1) for b in (-1, 1)]


def _unit(frame: np.ndarray) -> float:
    """Pixels per unit of the canvas the game draws on and fits inside the screen."""
    return min(frame.shape[1] / 1080, frame.shape[0] / 2331)


def find_tab(lines: Sequence[TextLine], height: int, wanted: str) -> TextLine | None:
    """One of the three tabs at the bottom: "skills", "pets" or "techtree"."""
    low = [line for line in lines if line.center[1] > height * TABS_MIN_Y_RATIO]
    names = [(line, line.text.casefold().replace(" ", "")) for line in low]
    for line, name in names:
        if name == wanted and any(
            other in TABS and other != name and abs(beside.center[1] - line.center[1]) < line.height
            for beside, other in names
        ):
            return line
    return None


def _find_tiles(frame: np.ndarray, title: TextLine, lines: Sequence[TextLine]) -> tuple[Tile, ...]:
    """The square tiles of the list, in reading order. Eggs and buttons are not square, and
    neither is a tile that is only partly scrolled into view.

    What is certain is that tiles stand on the plain colour the title is written on.
    """
    unit = _unit(frame)
    beside = frame[title.top : title.bottom, title.right + title.height // 2 :][:, : title.height]
    if beside.size == 0:
        return ()
    background = np.median(beside.reshape(-1, 3), axis=0).astype(np.uint8)
    region = frame[title.bottom :]
    differs = cv2.absdiff(region, np.full_like(region, background)).max(axis=2)
    mask = (differs > BACKGROUND_TOLERANCE).astype(np.uint8)
    # White in a picture or in the text of a button is not a gap between two things.
    outlines, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for outline in outlines:
        if cv2.boundingRect(outline)[2] < LARGEST_THING * unit:
            cv2.drawContours(mask, [outline], -1, 1, cv2.FILLED)
    # The level is written across the lower edge, and a tag sticks out at both sides.
    core = max(3, int(TILE_CORE * unit))
    # Without a border, OpenCV takes what lies outside the picture for part of every shape.
    solid = cv2.morphologyEx(
        mask, cv2.MORPH_OPEN, np.ones((core, core), np.uint8),
        borderType=cv2.BORDER_CONSTANT, borderValue=0,
    )
    smallest, largest = (size * unit for size in TILE_SIZES)
    # Never anything at the height of the summon button or below it.
    end = min((line.top for line in lines if "summon" in line.text.lower()), default=len(frame))
    tiles = []
    for contour in cv2.findContours(solid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if w < h <= w * LABELLED_ASPECT:
            h = w  # a level of three digits is wide enough to count as part of the tile
        if not (smallest <= w <= largest and smallest <= h <= largest):
            continue
        if not TILE_ASPECTS[0] <= w / h <= TILE_ASPECTS[1]:
            continue
        middle = x + w / 2, y + h / 2
        if title.bottom + y + h > end:
            continue
        corners = _corners(middle, TILE_CORNER_RATIO * min(w, h))
        if not all(mask[int(b), int(a)] for a, b in corners):
            continue
        point = int(middle[0]), int(title.bottom + middle[1])
        patches = [
            region[int(b) - 1 : int(b) + 2, int(a) - 1 : int(a) + 2].reshape(-1, 3)
            for a, b in _corners(middle, 0.36 * min(w, h))
        ]
        color = tuple(int(value) for value in np.median(np.concatenate(patches), axis=0))
        tag = next(
            (
                term
                for line in lines
                for term in ("equipped", "locked")
                if max(abs(line.center[0] - point[0]), abs(line.center[1] - point[1])) < w / 2
                and is_term(line.text, term)
            ),
            None,
        )
        tiles.append(Tile(point, color, tag))
    return tuple(
        sorted(tiles, key=lambda t: (round(t.point[1] / (TILE_PITCH * unit * 0.5)), t.point[0]))
    )


def _find_open_lock(frame: np.ndarray, header: TextLine) -> tuple[int, int] | None:
    """The lock button of a card, if the padlock on it hangs open.

    Pressing it again would unlock, so anything that does not clearly look like the open one
    counts as locked: the closed padlock, a button half way through its animation, or none.
    """
    unit = _unit(frame)
    top = max(0, header.top - int(120 * unit))
    region = frame[top : header.bottom + int(40 * unit), header.left + header.height * 4 :]
    if region.size == 0:
        return None
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    lower, upper = BLUE_RANGES[0]
    blue = cv2.inRange(hsv, lower, upper)
    smallest, largest = (size * unit for size in LOCK_SIZES)
    for contour in cv2.findContours(blue, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if not (smallest <= w <= largest and 0.65 <= h / w <= 1.1):
            continue
        button = cv2.resize(region[y : y + h, x : x + w], (40, 32), interpolation=cv2.INTER_AREA)
        if _hangs_open(button):
            return header.left + header.height * 4 + x + w // 2, top + y + h // 2
    return None


def _hangs_open(button: np.ndarray) -> bool:
    """On a 40 x 32 picture of the button's face: a white body, and a shackle that is joined to
    it on the left and has nothing but blue under its right end."""
    white = button.min(axis=2) > WHITE
    lower, upper = BLUE_RANGES[0]
    blue = cv2.inRange(cv2.cvtColor(button, cv2.COLOR_BGR2HSV), lower, upper) > 0
    return bool(
        white[BODY].mean() > 0.8 and white[LEFT_LEG].mean() > 0.35 and blue[RIGHT_LEG].mean() > 0.6
    )
