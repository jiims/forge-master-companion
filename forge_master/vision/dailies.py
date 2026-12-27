"""Reads the forge window, the dungeons and the league, as they are on a player's own screens."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

from forge_master.domain.dailies import DUNGEONS
from forge_master.game.amounts import parse_amount
from forge_master.game.arena import Opponent
from forge_master.vision.buttons import BLUE_RANGES, RED_RANGES
from forge_master.vision.card import find_close
from forge_master.vision.hatchery import letters, priced
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.rally import stands_on
from forge_master.vision.span import Span, read_span

READING_WIDTH = 765
# What may be pressed to go on after a fight. Nothing here costs anything.
GO_ON = frozenset({"continue", "ok", "okay", "claim", "claimall", "collect", "collectall", "done", "great", "finish"})
# In units of the game's canvas: from the middle of an icon in the bottom bar to its red dot.
DOT_PLACE, DOT_REACH, DOT_AREA = (86, -28), 26, 120
OWN_HALF = 0.15
# From the name of an opponent to the middle of their picture, in heights of the word on the button.
PICTURE_BESIDE = 1.6
ARROW_REACH, ARROW_AREA = (130, 420), 1200


@dataclass(frozen=True, slots=True)
class ForgeWindow:
    running: Span | None = None
    upgrade: tuple[int, int] | None = None
    """Finishes an upgrade that is complete, or starts one that is paid for."""
    tier_up: tuple[int, int] | None = None
    price: float | None = None
    coins: float | None = None


@dataclass(frozen=True, slots=True)
class Dungeon:
    name: str
    keys: int | None
    open: tuple[int, int]


@dataclass(frozen=True, slots=True)
class DungeonWindow:
    level: str
    keys: int | None
    easier: tuple[int, int] | None = None
    harder: tuple[int, int] | None = None
    sweep: tuple[int, int] | None = None
    enter: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class League:
    power: float
    stars: int | None
    challenge: tuple[int, int]


@dataclass(frozen=True, slots=True)
class Rivals:
    tickets: int | None
    opponents: tuple[Opponent, ...]


class DailyReader:
    def __init__(self, ocr: OcrEngine) -> None:
        self._ocr = ocr
        self._last: tuple[np.ndarray, list[TextLine]] | None = None
        """One picture is looked at for several things in turn, and reading it takes the longest."""

    def forge(self, frame: np.ndarray) -> ForgeWindow | None:
        lines = self._read(frame)
        title = _line(lines, "probabilityinformation")
        if title is None:
            return None
        inside = [line for line in lines if line.top > title.bottom]
        coins = [
            line for line in inside
            if line.top - title.bottom < 4 * title.height and _amount(line.text) is not None
        ]
        tier_up, upgrade = _button(frame, inside, {"tierup"}), _button(frame, inside, {"upgrade", "startupgrade"})
        price = _under(inside, tier_up) if tier_up is not None else None
        if tier_up is not None and not _coin_under(frame, inside, tier_up):
            tier_up = price = None  # the price is in something else than coins
        if upgrade is not None and priced(inside, upgrade):
            upgrade = None  # it costs something, and it is not known what
        progress = next((line for line in inside if "inprogress" in letters(line.text)), None)
        running = next(
            (
                span for line in inside
                if progress is not None and 0 < line.center[1] - progress.center[1] < 4 * progress.height
                and (span := read_span(line.text)) is not None
            ),
            None,
        )
        return ForgeWindow(
            running,
            upgrade.center if upgrade is not None else None,
            tier_up.center if tier_up is not None else None,
            price,
            _amount(min(coins, key=lambda line: line.left).text) if coins else None,
        )

    def dungeons(self, frame: np.ndarray) -> tuple[Dungeon, ...] | None:
        """The page with all of them; None if something else is open, or lies over it."""
        lines = self._read(frame)
        if _line(lines, "dungeons") is None:
            return None
        found = []
        for line in lines:
            if letters(line.text) not in DUNGEONS:
                continue
            below = [other for other in lines if 0 < other.center[1] - line.center[1] < 4 * line.height]
            opens = _button(frame, below, {"open"})
            if opens is None:
                continue
            keys = [other for other in below if other.center[0] > line.right or other.center[0] > opens.left]
            found.append(Dungeon(letters(line.text), _left(keys), opens.center))
        return tuple(found) or None

    def dungeon(self, frame: np.ndarray) -> DungeonWindow | None:
        lines = self._read(frame)
        title = _line(lines, "difficulty")
        if title is None or re.search(r"\d", title.text) or _line(lines, "leave") is not None:
            return None  # a fight has the level beside the word, and a button to leave
        below = [line for line in lines if 0 < line.center[1] - title.center[1] < 14 * title.height]
        level = next(
            (
                found[0].replace(" ", "") for line in below
                if abs(line.center[0] - title.center[0]) < 4 * title.height
                and (found := re.search(r"\d+\s*-\s*\d+", line.text))
            ),
            "",
        )
        sweep, enter = (
            None if (found := _button(frame, below, {word})) is None or priced(below, found) else found
            for word in ("sweeplast", "enter")
        )
        easier, harder = _arrows(frame, title)
        return DungeonWindow(
            level, _left(below), easier, harder,
            sweep.center if sweep is not None else None, enter.center if enter is not None else None,
        )

    def league(self, frame: np.ndarray) -> League | None:
        """The ranking. The player's own row stands right above the button."""
        lines = self._read(frame)
        challenge = _button(frame, [line for line in lines if line.center[1] > 0.7 * frame.shape[0]], {"challenge"})
        if challenge is None or not any("league" in letters(line.text) for line in lines):
            return None
        own = [line for line in lines if 0 < challenge.center[1] - line.center[1] < 4 * challenge.height]
        power = next((amount for line in own if (amount := _power(line.text)) is not None), None)
        if power is None:
            return None
        stars = [
            int(found[0]) for line in own
            if line.center[0] > 0.55 * frame.shape[1] and (found := re.search(r"\d+$", line.text.strip()))
        ]
        return League(power, stars[0] if stars else None, challenge.center)

    def rivals(self, frame: np.ndarray) -> Rivals | None:
        """The window to choose an opponent in."""
        lines = self._read(frame)
        title = _line(lines, "chooseanopponent")
        if title is None:
            return None
        found = []
        for line in lines:
            if letters(line.text) != "challenge" or not stands_on(frame, line, BLUE_RANGES):
                continue
            beside = [
                other for other in lines
                if abs(other.center[1] - line.center[1]) < 2.2 * line.height and other is not line
            ]
            power = next(
                (other for other in beside if other.right < line.left and _power(other.text) is not None), None
            )
            stars = next(
                (int(sign[1]) for other in beside if (sign := re.search(r"\+\s*(\d)$", other.text.strip()))), None
            )
            if power is None or stars is None:
                continue
            names = [other for other in beside if other.right < line.left and other.bottom <= power.center[1]]
            name = min(names, key=lambda other: power.top - other.bottom, default=None)
            # Their picture is beside the name and the power, a little lower than the name begins.
            left, top = (power.left, power.top) if name is None else (min(name.left, power.left), name.top)
            size = line.height
            found.append(Opponent(
                name.text if name is not None else "?", _power(power.text), stars, line.center,
                (max(0, round(left - PICTURE_BESIDE * size)), round((top + power.bottom) / 2)),
            ))
        above = [line for line in lines if line.top > title.bottom]
        return Rivals(_left(above), tuple(found))

    def go_on(self, frame: np.ndarray) -> tuple[int, int] | None:
        """What leads on from the result of a fight or a sweep."""
        lines = self._read(frame)
        known = _button(frame, [line for line in lines if not priced(lines, line)], GO_ON)
        if known is not None:
            return known.center
        return next((line.center for line in lines if letters(line.text).startswith(("tapto", "tapany"))), None)

    def outcome(self, frame: np.ndarray) -> bool | None:
        """Won or lost, by the window after a fight: "Complete" under a dungeon's name, "Defeat", or
        the "Result" of a challenge, where the player's own half is green or red."""
        lines = self._read(frame)
        result = _line(lines, "result")
        if result is not None:
            return _own_half(frame, result)
        if _line(lines, "defeat") is not None:
            return False
        done = _line(lines, "complete")
        named = done is not None and any(
            letters(line.text) in DUNGEONS and 0 < done.center[1] - line.center[1] < 4 * line.height for line in lines
        )
        return True if named else None

    def fight(self, frame: np.ndarray) -> bool:
        """Whether one is running: it can be left with a red button, which is never pressed."""
        leave = _line(self._read(frame), "leave")
        return leave is not None and stands_on(frame, leave, RED_RANGES)

    @staticmethod
    def is_blue(frame: np.ndarray, point: tuple[int, int]) -> bool:
        """Whether there is still an arrow, without reading anything."""
        reach = max(2, round(8 * min(frame.shape[1] / 1080, frame.shape[0] / 2331)))
        x, y = point
        hsv = cv2.cvtColor(frame[max(0, y - reach) : y + reach, max(0, x - reach) : x + reach], cv2.COLOR_BGR2HSV)
        return any((cv2.inRange(hsv, lower, upper) > 0).mean() > 0.5 for lower, upper in BLUE_RANGES)

    @staticmethod
    def close(frame: np.ndarray) -> tuple[int, int] | None:
        return find_close(frame, int(0.35 * frame.shape[0]))

    @staticmethod
    def has_dot(frame: np.ndarray, icon: tuple[int, int]) -> bool:
        """Whether an icon in the bottom bar has the red dot that says something is left to do."""
        unit = min(frame.shape[1] / 1080, frame.shape[0] / 2331)
        x, y, reach = (round(value) for value in (
            icon[0] + DOT_PLACE[0] * unit, icon[1] + DOT_PLACE[1] * unit, DOT_REACH * unit
        ))
        patch = frame[max(0, y - reach) : y + reach, max(0, x - reach) : x + reach]
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        red = np.zeros(hsv.shape[:2], np.uint8)
        for lower, upper in RED_RANGES:
            red |= cv2.inRange(hsv, lower, upper)
        return float((red > 0).sum()) > DOT_AREA * unit * unit

    def _read(self, frame: np.ndarray) -> list[TextLine]:
        if self._last is None or self._last[0] is not frame:
            self._last = frame, self._read_anew(frame)
        return self._last[1]

    def _read_anew(self, frame: np.ndarray) -> list[TextLine]:
        scale = min(1.0, READING_WIDTH / frame.shape[1])
        small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return [line.restore(scale, 0) for line in self._ocr.read(small)]


def _line(lines: Sequence[TextLine], words: str) -> TextLine | None:
    return next((line for line in lines if letters(line.text) == words), None)


def _button(frame: np.ndarray, lines: Sequence[TextLine], words: set[str] | frozenset[str]) -> TextLine | None:
    found = [line for line in lines if letters(line.text) in words and stands_on(frame, line, BLUE_RANGES)]
    return found[-1] if found else None


def _own_half(frame: np.ndarray, title: TextLine) -> bool | None:
    top, bottom = title.bottom + title.height, title.bottom + 8 * title.height
    hsv = cv2.cvtColor(frame[top:bottom, : title.center[0]], cv2.COLOR_BGR2HSV)
    if hsv.size == 0:
        return None
    green = float((cv2.inRange(hsv, (45, 120, 90), (75, 255, 255)) > 0).mean())
    red = max(float((cv2.inRange(hsv, lower, upper) > 0).mean()) for lower, upper in RED_RANGES)
    return None if max(green, red) < OWN_HALF or min(green, red) > OWN_HALF / 2 else green > red


def _amount(text: str) -> float | None:
    return parse_amount(text.strip())


def _power(text: str) -> float | None:
    """The crossed swords in front may be read as some letter."""
    found = re.search(r"(\d+(?:[.,]\d+)?\s*(?:[kmbt]|q[ai]))$", text.strip(), re.IGNORECASE)
    return parse_amount(found[1]) if found else None


def _under(lines: Sequence[TextLine], button: TextLine) -> float | None:
    """The amount on the second line of a button."""
    for line in lines:
        if 0 < line.center[1] - button.center[1] < 2 * button.height and abs(
            line.center[0] - button.center[0]
        ) < 3 * button.height:
            found = re.search(r"\d+(?:[.,]\d+)?\s*[kmbt]?$", line.text.strip(), re.IGNORECASE)
            if found:
                return parse_amount(found[0])
    return None


def _coin_under(frame: np.ndarray, lines: Sequence[TextLine], button: TextLine) -> bool:
    """Whether the orange coin stands beside the price on a button. A gem is red."""
    reach = button.height
    for line in lines:
        if 0 < line.center[1] - button.center[1] < 2 * reach and abs(line.center[0] - button.center[0]) < 3 * reach:
            patch = frame[line.top : line.bottom, max(0, line.left - 2 * reach) : line.right]
            orange = cv2.inRange(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV), (10, 180, 180), (25, 255, 255))
            if (orange > 0).sum() > 0.1 * line.height * line.height:
                return True
    return False


def _left(lines: Sequence[TextLine]) -> int | None:
    """Of keys or tickets: "2/2". The stroke may be read as a 1."""
    for line in lines:
        found = re.search(r"(\d)\s*[/|Il1]\s*\d$", line.text.strip())
        if found:
            return int(found[1])
    return None


def _arrows(frame: np.ndarray, title: TextLine) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    """The blue triangles left and right of the difficulty."""
    unit = min(frame.shape[1] / 1080, frame.shape[0] / 2331)
    top, bottom = title.top - title.height, title.bottom + 2 * title.height
    found = []
    for side in (-1, 1):
        near, far = (title.center[0] + side * int(reach * unit) for reach in ARROW_REACH)
        left = max(0, min(near, far))
        patch = frame[max(0, top) : bottom, left : max(near, far)]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        blue = np.zeros(hsv.shape[:2], np.uint8)
        for lower, upper in BLUE_RANGES:
            blue |= cv2.inRange(hsv, lower, upper)
        shapes = cv2.findContours(blue, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        biggest = max(shapes, key=cv2.contourArea, default=None)
        if biggest is None or cv2.contourArea(biggest) < ARROW_AREA * unit * unit:
            found.append(None)
            continue
        x, y, w, h = cv2.boundingRect(biggest)
        found.append((left + x + w // 2, max(0, top) + y + h // 2))
    return found[0], found[1]
