"""Whom to challenge in the league: the stars at stake against the chance to win them.

With both profiles read, the league fight is fought many times by the battle engine of
https://github.com/1vcian/fm (``data/engine.js``, see ``tools/engine/advisor.ts``). Without, only the
power is known, and the chance is a guess from that.

What the fights leave out or assume
-----------------------------------
* The profile prints three digits, and does not show how far the Skill Damage techs of an opponent go.
  So the opponent is taken a little weaker, as read, and a little stronger, and the three are averaged.
* A weapon skin has a swing of its own, which is not looked at. A weapon that cannot be told is the
  usual one of its kind.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .engine import engine
from .skills import skill_at

# How quickly the chance changes with the power. Not from the game: an even fight at the same
# power, one in three against 20% more, and next to none against three times as much.
STEEPNESS = 4.0
# The opponent's strength against what was read, with the bonus of their Skill Damage techs.
VARIANTS = ((0.92, 0.0), (1.0, 0.3), (1.08, 0.6))
USUAL_TECH = 0.3
FIGHTS = 60
"""For each of the variants."""
LEAST, MOST = 0.01, 0.99
"""No fight is certain: the engine is not the game."""


@dataclass(frozen=True, slots=True)
class Opponent:
    name: str
    power: float
    stars: int
    point: tuple[int, int] = (0, 0)
    """The button that challenges them."""
    profile: tuple[int, int] | None = None
    """Their picture, which opens their profile."""


@dataclass(frozen=True, slots=True)
class SeenSkill:
    id: str
    level: int
    ascension: int


@dataclass(frozen=True, slots=True)
class Fighter:
    """What the profile of a player says."""

    damage: float
    health: float
    ranged: bool
    substats: Mapping[str, float]
    weapon: str | None = None
    skills: tuple[SeenSkill, ...] = ()
    extras: Mapping[str, float] = field(default_factory=dict)
    power: float | None = None


def chance(ours: float, theirs: float) -> float:
    """From the power alone."""
    if ours <= 0:
        return 0.0
    return 1 / (1 + (theirs / ours) ** STEEPNESS)


def odds(me: Fighter, others: Sequence[Fighter], tech: float | None = None) -> list[float]:
    """The chance to win against each. ``tech`` is the player's own Skill Damage bonus, as a fraction."""
    own = json.dumps(_account(me, 1.0, USUAL_TECH if tech is None else tech))
    found = []
    with engine() as fights:
        for other in others:
            wins = sum(
                json.loads(fights.call("duel", own, json.dumps(_account(other, strength, bonus)), FIGHTS))["wins"]
                for strength, bonus in VARIANTS
            )
            found.append(min(MOST, max(LEAST, wins / (FIGHTS * len(VARIANTS)))))
    return found


def best(opponents: Sequence[Opponent], chances: Sequence[float]) -> Opponent | None:
    """The one who brings the most stars on average, and of equals the one with more stars."""
    return max(
        zip(opponents, chances), key=lambda pair: (pair[1] * pair[0].stars, pair[0].stars), default=(None, 0.0)
    )[0]


def _account(fighter: Fighter, strength: float, tech: float) -> dict[str, Any]:
    """The way the engine takes it."""
    skills = [skill_at(skill.id, skill.level, skill.ascension, tech) for skill in fighter.skills]
    return {
        "damage": strength * fighter.damage, "health": strength * fighter.health, "ranged": fighter.ranged,
        "stats": {stat: abs(value) for stat, value in fighter.substats.items()},
        "weapon": fighter.weapon, "weaponDamage": 0.0, "mount": None,
        "skills": [{"id": s.id, "damage": s.damage, "health": s.health} for s in skills],
        "moveSpeed": fighter.extras.get("move_speed", 0.0), "nthAttack": fighter.extras.get("nth_attack", 0.0),
        "rolls": [], "most": {}, "quality": 1.0,
    }
