"""The active skills: what one of them adds to a fight, after https://github.com/1vcian/fm.

A skill is described by the numbers its popup prints, "increase your Damage by 10.1m and Health by
81.1m". Those already contain its level, the skill ascension and the Skill Damage tech, but, as with
items, not the substats, which are applied here. Checked on one screenshot: Morale at level 13, one
ascension, prints its table value x 50 x 1.2.

What is left out: the four seconds a fight starts with, more than one enemy, and dodging.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from importlib import resources

from .amounts import parse_amount
from .items import _distance, _fold, _tolerance

_DATA = json.loads(
    resources.files("forge_master.game").joinpath("data", "skills.json").read_text(encoding="utf-8")
)
SLOTS = 3
HATCH_SECONDS: dict[str, int] = _DATA["eggs"]
"""By egg rarity, without the egg timer techs."""
# One phase of a skill counts down in steps of a hair under 0.1 s, so it takes a tick more.
_TICK_MICROS = 99_999
# What the Skill Damage techs can add at most: 6 tiers of 10%, with room for rounding.
MOST_TECH = 1.75
_AMOUNT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(qi|qa|[kmbt])?(?![\w%])", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class SkillInfo:
    id: str
    name: str
    rarity: str
    cooldown: float
    active: float
    buff: bool
    """It raises damage or health for a while instead of hitting."""
    pieces: int
    """Hits the damage is split into."""
    lands: tuple[float, float]
    """Multiple of its damage that one enemy takes, with a melee and with a ranged weapon."""
    damage: tuple[float, ...]
    health: tuple[float, ...]
    """By level, from level 1."""


@dataclass(frozen=True, slots=True)
class Skill:
    """An equipped skill, with the damage and the health its popup prints."""

    id: str
    damage: float
    health: float = 0.0

    @property
    def info(self) -> SkillInfo:
        return BY_ID[self.id]


@dataclass(frozen=True, slots=True)
class Effect:
    """What a skill does per second."""

    damage: float = 0.0
    """Of its own."""
    healing: float = 0.0
    extra_attack: float = 0.0
    """Added to the damage of every weapon hit, averaged over time."""
    extra_health: float = 0.0


SKILLS: tuple[SkillInfo, ...] = tuple(
    SkillInfo(**{k: tuple(v) if isinstance(v, list) else v for k, v in row.items()})
    for row in _DATA["skills"]
)
BY_ID = {skill.id: skill for skill in SKILLS}


def _ticks(seconds: float) -> int:
    return max(1, math.ceil(round(seconds * 1e6) / _TICK_MICROS))


def effect(skill: Skill, bonus: float, damage: float, health: float, cooldown: float, ranged: bool) -> Effect:
    """``bonus``, ``damage`` and ``health`` are the substats of those names and ``cooldown`` the
    Skill Cooldown one, all as fractions."""
    info = skill.info
    active = _ticks(info.active)
    period = active + _ticks(info.cooldown * max(0.0, 1 - cooldown))
    hit = skill.damage * (1 + bonus) * (1 + damage)
    grant = skill.health * (1 + bonus) * (1 + health)
    if info.buff:
        share = (active - 1) / period
        return Effect(healing=grant * 10 / period, extra_attack=hit * share, extra_health=grant * share)
    return Effect(damage=hit * info.lands[ranged] * 10 / period)


def find_skill(header: str) -> SkillInfo | None:
    """Skill named by a popup header such as "[Legendary] Morale", as OCR read it."""
    text = _fold(re.sub(r"^.*[\])}]", "", header))
    costs = sorted((_distance(text, _fold(skill.name)), skill.id) for skill in SKILLS)
    (best, winner), (second, _) = costs[:2]
    if best > _tolerance(_fold(BY_ID[winner].name)) or best == second:
        return None
    return BY_ID[winner]


def skill_at(skill_id: str, level: int, ascension: int, tech: float) -> Skill:
    """What its popup would print. ``tech`` is the Skill Damage bonus of the tech tree, as a fraction."""
    info, factor = BY_ID[skill_id], _DATA["ascensions"][min(ascension, len(_DATA["ascensions"]) - 1)] * (1 + tech)
    return Skill(info.id, *(table[min(level, len(table)) - 1] * factor if table else 0.0
                            for table in (info.damage, info.health)))


def is_at(skill: Skill, level: int, ascension: int) -> bool:
    """Whether numbers that are known already may well be those of this level."""
    base = skill_at(skill.id, level, ascension, 0.0)
    return all(
        0.98 * low <= value <= MOST_TECH * low
        for value, low in ((skill.damage, base.damage), (skill.health, base.health))
    )


def read_skill(info: SkillInfo, level: int | None, text: str) -> Skill | None:
    """The skill from its description, or from its level where that does not add up.

    A description may print the damage of one hit or of all of them. The level tells which: what is
    printed is the table value times an ascension, times at most ``MOST_TECH``.
    """
    amounts = [parse_amount("".join(found.groups(""))) for found in _AMOUNT.finditer(text)]
    known = level is not None and 1 <= level <= 100
    values = []
    for table in (info.damage, info.health):
        if not table:
            values.append(0.0)
            continue
        base = table[level - 1] if known else table[0]
        most = MOST_TECH if known else MOST_TECH * table[-1] / table[0]
        fits = [
            amount * pieces
            for ascended in _DATA["ascensions"]
            for amount in amounts
            for pieces in ((1, info.pieces) if known else (1,))
            if 0.98 <= amount * pieces / (base * ascended) <= most
        ]
        if not fits:
            return None
        values.append(fits[0])
    return Skill(info.id, *values)
