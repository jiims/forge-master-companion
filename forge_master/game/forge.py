"""Forge odds and upgrade prices.

Levels are the ones the game displays, starting at 1. The odds depend on the level alone. An
ascension resets the forge to level 1 and changes how high it can go: levels above
``max_level(0)`` only exist after enough ascensions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ._data import GAME

_FORGE = GAME["forge"]

MAX_ASCENSION: int = len(_FORGE["ascension_costs"])


@dataclass(frozen=True, slots=True)
class ForgeUpgrade:
    level: int
    """Level being left; the upgrade leads to ``level + 1``."""
    coins: int
    """Price of all steps together."""
    steps: int
    """Number of equal payments before the timer can start."""
    seconds: int


def max_level(ascension: int) -> int:
    """Highest forge level available after ``ascension`` forge ascensions (0 to MAX_ASCENSION)."""
    if not 0 <= ascension <= MAX_ASCENSION:
        raise ValueError(f"ascension must be between 0 and {MAX_ASCENSION}")
    return _FORGE["top_level_by_ascension"][ascension]


def ascension_cost(ascension: int) -> int:
    """Coins for going from ``ascension`` to ``ascension + 1``."""
    if not 0 <= ascension < MAX_ASCENSION:
        raise ValueError(f"ascension must be between 0 and {MAX_ASCENSION - 1}")
    return _FORGE["ascension_costs"][ascension]


def age_chances(level: int) -> tuple[float, ...]:
    """Chance (0 to 1) of each age, by age index, for one forged item."""
    if not 1 <= level <= len(_FORGE["chances"]):
        raise ValueError(f"forge level must be between 1 and {len(_FORGE['chances'])}")
    return tuple(_FORGE["chances"][level - 1])


def expected_hammers(level: int, age_index: int) -> float:
    """Average hammers until one item of exactly this age drops; infinite when it cannot.

    One forge costs one hammer. The Free Forge Chance tech is not included: with a chance ``p``
    multiply the result by ``1 - p``.
    """
    chances = age_chances(level)
    if not 0 <= age_index < len(chances):
        raise ValueError(f"unknown age index {age_index}")
    chance = chances[age_index]
    return 1 / chance if chance else math.inf


def upgrade(level: int) -> ForgeUpgrade | None:
    """Price and timer for leaving ``level``, without tech discounts; None at the last level.

    Whether the next level is unlocked depends on the ascension, see ``max_level``.
    """
    age_chances(level)  # rejects unknown levels
    if level > len(_FORGE["upgrades"]):
        return None
    cost, steps, seconds = _FORGE["upgrades"][level - 1]
    # The game divides first and drops the remainder, so 100000 in 3 steps costs 99999.
    return ForgeUpgrade(level, cost // steps * steps, steps, seconds)
