"""Damage and survival estimate for a build, after the formulas of https://github.com/1vcian/fm.

Where the numbers come from
---------------------------
* Total damage, total health and the substat totals: the player profile card, which prints
  "X Total Damage" and "Y Total Health" at the top and a scrolling list of "+N% ..." lines. A
  stat without a line is 0. The list is the sum over equipped items, pets and mount; the game
  floors each line to three significant digits. Enter the lines exactly as printed: Critical
  Damage excludes the 20% every player has, which is added here, and the minus sign in front of
  Skill Cooldown does not matter.
* Skills: their popups, see ``skills.py``.
* Main stats for ``swap``: the damage or health line of the item popup. That number already
  contains the item's level, slot tech, forge ascension and, for melee weapons, the x1.6 base.

What is left out
----------------
* Skills that were not entered. Of those that were, see ``skills.py`` for what is left out; without
  any, ``skill_damage`` and ``skill_cooldown`` have no effect on the result.
* Fairies, reflect and battle-specific bonuses (clan war, dungeons, league, missions).
* Walking, target changes and overkill: ``dps`` is the long-run average of weapon hits on one
  target that never dies and does not block.
* ``hps`` counts healing that would be lost at full health.
* ``effective_health`` is not a figure of the site. A block cancels a whole hit there, so health
  is divided by the share of hits that get through. Healing is not part of it.
* A weapon skin replaces the weapon's windup; only double hits depend on the windup.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from ._data import GAME
from .skills import Effect, Skill, effect

STAT_IDS: tuple[str, ...] = (
    "critical_chance",
    "critical_damage",
    "block_chance",
    "health_regen",
    "lifesteal",
    "double_chance",
    "damage",
    "melee_damage",
    "ranged_damage",
    "attack_speed",
    "skill_damage",
    "skill_cooldown",
    "health",
)

TICKS_PER_SECOND = 10
ATTACK_DURATION: float = GAME["combat"]["attack_duration"]
BASE_CRITICAL_DAMAGE: float = GAME["combat"]["base_critical_damage"]
DEFAULT_WINDUP = 0.8333333
"""The most common weapon windup, for when the weapon is unknown."""

# The game counts attack time in millionths, advancing by floor(2^32 / 10) / 2^32 s per tick.
_TICK = 2**32 // TICKS_PER_SECOND


@dataclass(frozen=True, slots=True)
class BuildStats:
    total_damage: float
    total_health: float
    is_ranged: bool
    substats: Mapping[str, float] = field(default_factory=dict)
    """Totals in percent by stat id (12.5 means 12.5%); missing ids count as 0."""
    windup: float = DEFAULT_WINDUP
    """Windup of the weapon in seconds, ``ItemInfo.windup``."""
    skills: tuple[Skill, ...] = ()

    def __post_init__(self) -> None:
        _check_ids(self.substats)

    def fraction(self, stat_id: str) -> float:
        return abs(self.substats.get(stat_id, 0.0)) / 100


@dataclass(frozen=True, slots=True)
class Estimate:
    dps: float
    """Weapon and skills together."""
    hps: float
    effective_health: float
    skill_dps: float = 0.0
    """The part of ``dps`` that would be gone without the skills."""


def _check_ids(substats: Mapping[str, float]) -> None:
    unknown = set(substats) - set(STAT_IDS)
    if unknown:
        raise ValueError(f"unknown stat ids: {', '.join(sorted(unknown))}")


def _micros(seconds: float) -> int:
    return (math.floor(seconds * 2**32 + 0.5) * 1_000_000) >> 32


def _ticks(micros: int, speed: float) -> int:
    advance = (_TICK * math.floor(speed * 1_000_000 + 0.5)) >> 32
    return max(1, -(-micros // max(1, advance)))


def hits_per_second(speed: float, double_chance: float, windup: float) -> float:
    """Average weapon hits per second.

    ``speed`` is the attack speed multiplier (1.4 for +40%), ``double_chance`` a fraction.
    A full attack takes a whole number of 0.1 s ticks plus one tick to pick the target again,
    which is why attack speed only helps in steps. After a double the timer restarts at three
    quarters of the windup.
    """
    duration, hit = _micros(ATTACK_DURATION), _micros(windup)
    single = _ticks(duration, speed) + 1
    double = _ticks(hit, speed) + _ticks(duration - hit * 3 // 4, speed) + 1
    chance = min(max(double_chance, 0.0), 1.0)
    return (1 + chance) * TICKS_PER_SECOND / ((1 - chance) * single + chance * double)


def estimate(stats: BuildStats) -> Estimate:
    """Damage and healing per second, and health corrected for blocking.

    Approximations are listed in the module docstring.
    Total damage and health already contain the damage, melee/ranged and health substats, so
    those are not applied again.
    """
    critical = 1 + min(stats.fraction("critical_chance"), 1.0) * (
        BASE_CRITICAL_DAMAGE + stats.fraction("critical_damage")
    )
    rate = hits_per_second(1 + stats.fraction("attack_speed"), stats.fraction("double_chance"), stats.windup)
    skills = skill_effect(stats)
    # Skills neither crit nor steal life, but a raised damage does both.
    weapon = (stats.total_damage + skills.extra_attack) * rate * critical
    health = stats.total_health + skills.extra_health
    hps = (
        health * stats.fraction("health_regen") + weapon * stats.fraction("lifesteal") + skills.healing
    )
    hits_taken = 1 - min(stats.fraction("block_chance"), 1.0)
    return Estimate(
        weapon + skills.damage,
        hps,
        health / hits_taken if hits_taken else math.inf,
        skills.damage + skills.extra_attack * rate * critical,
    )


def skill_effect(stats: BuildStats) -> Effect:
    """All equipped skills together, with the substats of the build."""
    parts = [
        effect(
            skill, stats.fraction("skill_damage"), stats.fraction("damage"), stats.fraction("health"),
            stats.fraction("skill_cooldown"), stats.is_ranged,
        )
        for skill in stats.skills
    ]
    return Effect(
        sum(part.damage for part in parts), sum(part.healing for part in parts),
        sum(part.extra_attack for part in parts), sum(part.extra_health for part in parts),
    )


def _multipliers(stats: BuildStats) -> tuple[float, float]:
    kind = "ranged_damage" if stats.is_ranged else "melee_damage"
    return (1 + stats.fraction("damage")) * (1 + stats.fraction(kind)), 1 + stats.fraction("health")


def swap(
    stats: BuildStats,
    remove_main: tuple[float, float],
    remove_substats: Mapping[str, float],
    add_main: tuple[float, float],
    add_substats: Mapping[str, float],
    *,
    is_ranged: bool | None = None,
    windup: float | None = None,
) -> BuildStats:
    """The build after replacing one equipped item.

    ``remove_main`` and ``add_main`` are (damage, health) as printed in the item popup, with 0
    for the one the item does not have. For a weapon also pass ``is_ranged`` and ``windup`` of
    the new one: they decide whether the melee or the ranged substat total applies.

    The totals are taken apart with the substat percentages, the main stat is exchanged, and the
    new percentages are applied. The change in *substats* is exact this way. The change in *main
    stat* is understated by the bonus from skins and skin sets, which multiplies the totals
    and which no screen read here shows; without skins it is exact too, up to the rounding of the
    printed numbers.
    """
    _check_ids(remove_substats)
    _check_ids(add_substats)
    old_damage, old_health = _multipliers(stats)
    base_damage = stats.total_damage / old_damage - remove_main[0]
    base_health = stats.total_health / old_health - remove_main[1]
    if base_damage < 0 or base_health < 0:
        raise ValueError("the removed item has a larger main stat than the whole build")

    # Never below zero: printed totals are rounded down, so a removal can overshoot slightly.
    substats = {
        stat_id: max(
            0.0,
            abs(stats.substats.get(stat_id, 0.0))
            - abs(remove_substats.get(stat_id, 0.0))
            + abs(add_substats.get(stat_id, 0.0)),
        )
        for stat_id in STAT_IDS
    }
    result = BuildStats(
        0.0,
        0.0,
        stats.is_ranged if is_ranged is None else is_ranged,
        substats,
        stats.windup if windup is None else windup,
        stats.skills,
    )
    new_damage, new_health = _multipliers(result)
    return BuildStats(
        (base_damage + add_main[0]) * new_damage,
        (base_health + add_main[1]) * new_health,
        result.is_ranged,
        substats,
        result.windup,
        stats.skills,
    )
