"""Pets and mounts, with the English names the game shows.

Names come from the game's localization table as published by the fan site (Localization.json),
so only English headers are recognised.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

from .items import _ITEM_KEYS, AGES, ItemInfo, _distance, _fold, _tolerance

# Written by tools/extract_presets_units.py.
_DATA: dict[str, Any] = json.loads(
    resources.files("forge_master.game").joinpath("data", "units.json").read_text(encoding="utf-8")
)


@dataclass(frozen=True, slots=True)
class UnitInfo:
    kind: str
    """Either "pet" or "mount"."""
    rarity: str
    name: str
    pet_type: str | None = None
    """Either "Balanced", "Damage" or "Health"; pets only."""


RARITIES: tuple[str, ...] = tuple(_DATA["substats_by_rarity"])
"""Lowest first."""
UNITS: tuple[UnitInfo, ...] = tuple(UnitInfo(*row) for row in _DATA["units"])

# Items take part in the search so that "[Primitive] Beard" is not taken for the pet Bear.
_Entry = UnitInfo | ItemInfo
_ENTRIES: tuple[tuple[str, str, _Entry], ...] = (
    *((_fold(unit.name), _fold(unit.rarity), unit) for unit in UNITS),
    *((key, _fold(AGES[item.age_index].name), item) for key, item in _ITEM_KEYS),
)
# Heroic, Infinite and Eternal are both an age and a rarity, hence one shared set.
_TAGS = tuple(dict.fromkeys(tag for _, tag, _ in _ENTRIES))


def _readings(line: str) -> list[tuple[str | None, str]]:
    """Every plausible (rarity or age, name) split of a header line, folded."""
    bracket, closer, rest = re.sub(r"[)}]", "]", line).partition("]")
    if closer and _fold(rest):
        distance, tag = min((_distance(_fold(bracket), tag), tag) for tag in _TAGS)
        return [(tag if distance <= _tolerance(tag) else None, _fold(rest))]

    # As in items.py: no closing bracket, so the tag may be missing or run into the name.
    text = _fold(line)
    readings: list[tuple[str | None, str]] = [(None, text)]
    for tag in _TAGS:
        for end in range(len(tag) - 1, len(tag) + 3):
            if end < len(text) and _distance(text[:end], tag) <= _tolerance(tag):
                readings.append((tag, text[end:]))
    return readings


@lru_cache(maxsize=512)
def find_unit(header: str) -> UnitInfo | None:
    """Pet or mount named by an OCR'd popup header such as "[Mythic] Genie".

    The name decides and the rarity in brackets separates candidates that fit equally well,
    such as the pet and the mount both called Turtle. About one misread character in four is
    accepted; None means nothing is close enough, the text fits two units equally, or it names
    an item at least as well.
    """
    costs: dict[_Entry, int] = {}
    for tag, text in _readings(header):
        for key, own_tag, entry in _ENTRIES:
            limit = _tolerance(key)
            if abs(len(key) - len(text)) > limit:
                continue
            distance = _distance(text, key)
            if distance > limit:
                continue
            cost = distance + (tag is not None and tag != own_tag)
            costs[entry] = min(cost, costs.get(entry, cost))
    if not costs:
        return None
    best = min(costs.values())
    winners = [entry for entry, cost in costs.items() if cost == best]
    return winners[0] if len(winners) == 1 and isinstance(winners[0], UnitInfo) else None


def expected_unit_substats(rarity: str, ascended: bool) -> int:
    """Number of substats a pet or mount of this rarity rolls.

    ``ascended``: pets (for a pet) or mounts (for a mount) have been ascended at least once.
    Every rarity then rolls as many as the highest one.
    """
    counts = _DATA["substats_by_rarity"]
    if rarity not in counts:
        raise ValueError(f"unknown rarity {rarity!r}")
    return counts[RARITIES[-1]] if ascended else counts[rarity]
