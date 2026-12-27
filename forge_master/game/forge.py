"""Forge odds and upgrade prices.

Levels are the ones the game displays, starting at 1. The odds depend on the level alone. An
ascension resets the forge to level 1 and changes how high it can go: levels above
``max_level(0)`` only exist after enough ascensions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from ._data import GAME

_FORGE = GAME["forge"]

# From a table that a player sent, not from the game's files as the rest is: its prices and times are the
# same as those, so these are taken to be right as well. By the level that is left.
_GEMS = (
    1, 2, 4, 8, 17, 63, 109, 155, 201, 247, 293, 339, 385, 431, 477, 523, 569, 638, 707, 776, 845,
    914, 983, 1056, 1125, 1194, 1264, 1333, 1402, 1472, 1541, 1610, 1679, 1749, 4058, 4197, 4335,
    4474, 4612, 4751, 4890, 5028, 5167, 5305, 5444, 5582, 5721, 5860, 5998,
)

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


@dataclass(frozen=True, slots=True)
class Climb:
    """Everything that is to be paid and waited for on the way from one level to another."""

    coins: float
    seconds: float
    gems: float
    """For skipping all of the waiting."""


def climb(level: int, goal: int, bonuses: Mapping[str, float] | None = None) -> Climb:
    """With what the tech tree takes off, by its node types. None of it if ``goal`` is not higher."""
    bonuses = bonuses or {}
    discount, speed = 1 - bonuses.get("ForgeUpgradeCost", 0.0), 1 + bonuses.get("ForgeTimerSpeed", 0.0)
    steps = [upgrade(left) for left in range(level, goal)]
    if None in steps:
        raise ValueError(f"there is no forge level {goal}")
    return Climb(
        discount * sum(step.coins for step in steps), sum(step.seconds for step in steps) / speed,
        # What is skipped is the time, so less of it is taken to cost less.
        sum(_GEMS[left - 1] for left in range(level, goal)) / speed,
    )


def first_level(age_index: int) -> int:
    """The lowest level at which this age drops."""
    return next(level for level in range(1, max_level(MAX_ASCENSION) + 1) if age_chances(level)[age_index])
