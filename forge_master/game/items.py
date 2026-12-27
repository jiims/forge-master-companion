"""Ages and forgeable items, with the English names the game shows.

Item names come from the game's localization table as published by the fan site
(Localization.json joined to AutoItemMapping.json by LocalizationId), so only English headers
are recognised.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from ._data import GAME


@dataclass(frozen=True, slots=True)
class Age:
    index: int
    name: str
    color: str


@dataclass(frozen=True, slots=True)
class ItemInfo:
    age_index: int
    slot: str
    name: str
    is_ranged: bool = False
    windup: float | None = None
    """Seconds from the start of an attack to its hit; weapons only."""
    has_shield: bool = False
    """The weapon gives health as well as damage."""


AGES: tuple[Age, ...] = tuple(Age(index, name, color) for index, (name, color) in enumerate(GAME["ages"]))
ITEMS: tuple[ItemInfo, ...] = tuple(ItemInfo(*row) for row in GAME["items"])

# Characters OCR swaps for one another, folded together on both sides of a comparison.
_CONFUSABLE = str.maketrans("01i|58", "olllsb")


def _fold(text: str) -> str:
    return "".join(ch for ch in text.lower().translate(_CONFUSABLE) if ch.isalnum())


def _tolerance(name: str) -> int:
    return min(len(name) // 4, 3)


def _distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        previous, row[0] = row[0], i
        for j, right in enumerate(b, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (left != right))
    return row[-1]


_AGE_KEYS = tuple(_fold(age.name) for age in AGES)
_ITEM_KEYS = tuple((_fold(item.name), item) for item in ITEMS)


def _readings(line: str) -> list[tuple[int | None, str]]:
    """Every plausible (age index, folded item name) split of a header line."""
    bracket, closer, rest = re.sub(r"[)}]", "]", line).partition("]")
    if closer and _fold(rest):
        tag = _fold(bracket)
        distance, age = min((_distance(tag, key), index) for index, key in enumerate(_AGE_KEYS))
        return [(age if distance <= _tolerance(_AGE_KEYS[age]) else None, _fold(rest))]

    # No closing bracket: the line may be the bare name, or start with an age. The bracket
    # itself may have been read as a letter, hence the slack in where the age ends.
    text = _fold(line)
    readings: list[tuple[int | None, str]] = [(None, text)]
    for age, key in enumerate(_AGE_KEYS):
        for end in range(len(key) - 1, len(key) + 3):
            if end < len(text) and _distance(text[:end], key) <= _tolerance(key):
                readings.append((age, text[end:]))
    return readings


@lru_cache(maxsize=512)
def find_item(name_line: str) -> ItemInfo | None:
    """Item named by an OCR'd popup header such as "[Interstellar] Rarium Ring".

    Item names are unique, so the name decides and the age in brackets only separates
    candidates that fit equally well: a wrong or missing bracket is tolerated, and the returned
    ``age_index`` is that of the item. About one misread character in four is accepted; None
    means nothing is close enough or two items are equally close.
    """
    costs: dict[ItemInfo, int] = {}
    for age, text in _readings(name_line):
        for key, item in _ITEM_KEYS:
            limit = _tolerance(key)
            if abs(len(key) - len(text)) > limit:
                continue
            distance = _distance(text, key)
            if distance > limit:
                continue
            cost = distance + (age is not None and age != item.age_index)
            costs[item] = min(cost, costs.get(item, cost))
    if not costs:
        return None
    best = min(costs.values())
    winners = [item for item, cost in costs.items() if cost == best]
    return winners[0] if len(winners) == 1 else None


def expected_substats(age_index: int, ascended: bool) -> int:
    """Number of substats an item of this age rolls.

    ``ascended``: the forge has been ascended at least once (the item tile carries a star).
    Every age then rolls the maximum.
    """
    counts = GAME["substats_by_age"]
    if not 0 <= age_index < len(counts):
        raise ValueError(f"unknown age index {age_index}")
    return max(counts) if ascended else counts[age_index]
