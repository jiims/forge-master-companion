"""When to ascend pets, mounts, skills and the forge, and how long it takes until that pays off.

What an ascension does, from the game's files as published by https://github.com/1vcian/fm
-----------------------------------------------------------------------------------------
* Only what is ascended starts over: its things are gone and its level is 1 again. The currency stays.
* What is summoned or forged afterwards has x50 the main stats of the ascension before.
* Pets, mounts and skills ascend for free at the highest summon level. The forge needs its highest
  level and coins.
* Every summon draws a rarity by the summon level it is made at, and moves that level on.

How a plan is made
------------------
The worn things are replaced by as many new ones of one rarity at level 1. The lowest rarity with which
the account is at least as strong as today is the one to reach. Strength is the geometric mean of total
damage and total health. The currency to save is what gives that many with a chance of ``SURE``.

What is left out: the substats of the new things (taken to be as good as today's), set and skin
bonuses, merging duplicates, and what skills add beyond their own numbers. All of these are said on the
page, and the first is the largest: worse substats make the start weaker.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from statistics import fmean, median
from typing import Any

from .combat import BuildStats, _multipliers
from .forge import MAX_ASCENSION, age_chances, ascension_cost, max_level, upgrade
from .items import AGES
from .skills import BY_ID, HATCH_SECONDS, SKILLS, Skill
from .tech import Levels, bonuses
from .units import find_unit

# Written by tools/extract_ascension_data.py.
_DATA: dict[str, Any] = json.loads(
    resources.files("forge_master.game").joinpath("data", "ascension.json").read_text(encoding="utf-8")
)

KINDS = ("pet", "mount", "skill", "forge")
WORN = {"pet": 3, "mount": 1, "skill": 3}
RARITIES: tuple[str, ...] = tuple(_DATA["rarities"])
HATCH_SLOTS: int = _DATA["hatch_slots"]
SURE = 0.8
LIKELY = 0.5
_AGE_STEP = 4
"""Main stat of an item against that of the age before."""
_ITEM_BASE = (5, 40)
"""Damage or health of an item of the first age at level 1."""
_MOST_DROPS = 0.5
_PRICE_TECH = {"mount": "MountSummonCost", "skill": "SkillSummonCost"}
_EXTRA_TECH = {"pet": "ExtraEggChance", "mount": "ExtraMountChance"}
_STAT_TECH = {
    "pet": ("PetBonusDamage", "PetBonusHealth"), "mount": ("MountDamage", "MountHealth"),
}


@dataclass(frozen=True, slots=True)
class Holding:
    """What the player has of one kind."""

    ascension: int = 0
    level: int | None = None
    """Summon level or forge level; None while unknown."""
    amount: float | None = None
    """Eggshells, clock winders, skill tickets or coins."""
    per_day: float = 0.0
    price: float | None = None
    """What one summon costs, as the game shows it, with the player's discounts."""
    worn: tuple[tuple[str, int], ...] = ()
    """Rarity and level of the worn skills, from the list of them in the game."""


@dataclass(frozen=True, slots=True)
class Account:
    """Main stats as (damage, health), and the totals they are part of, before substats."""

    totals: tuple[float, float] | None = None
    parts: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    """By kind, all worn things of it together. "forge" stands for the items."""
    ages: Sequence[int] = ()
    """Age indices of the worn items."""
    skills: Sequence[Skill] = ()
    tech: Levels = field(default_factory=dict)
    worn: frozenset[str] = frozenset()
    """The kinds of which everything that is worn was read, of "pet" and "mount"."""


@dataclass(frozen=True, slots=True)
class Plan:
    kind: str
    state: str
    """"done" (nothing left to ascend), "unknown" (``missing`` says what), "climb" (not at the highest
    level yet), "save" (more currency first) or "ready"."""
    missing: tuple[str, ...] = ()
    """"level", "amount", "card" (the profile card) or "worn" (what is worn of this kind)."""
    top_level: int = 0
    needed: float = 0.0
    """Currency from today until ahead again, the way to the highest level included."""
    to_top: float = 0.0
    """The part of it that goes into reaching the highest level."""
    short: float = 0.0
    """``needed`` without what is there already."""
    days: float | None = None
    """Until ``short`` is saved; None without an income."""
    dip: float | None = None
    """Strength right after ascending, relative to today; None when it cannot be told."""
    goal: str = ""
    """The rarity, or for the forge the age, that makes up for what is gone."""
    goal_level: int = 0
    """Forge only: from which level most drops are of that age or higher."""
    goal_strength: float | None = None
    chance: float = 0.0
    """That today's currency is enough."""
    likely: str = ""
    """The highest rarity that all of the new ones are likely to have with today's currency."""
    likely_strength: float | None = None
    seconds: float = 0.0
    """Hatching, or the forge's timers, once the currency is there."""


def plan(kind: str, holding: Holding, account: Account) -> Plan:
    if holding.ascension >= MAX_ASCENSION:
        return Plan(kind, "done")
    missing = tuple(
        name for name, value in (("level", holding.level), ("amount", holding.amount)) if value is None
    )
    if kind in ("pet", "mount") and account.totals is None:
        missing += ("card",)
    if not (account.ages if kind == "forge" else _known(account) or holding.worn if kind == "skill" else kind in account.worn):
        missing += ("worn",)
    top = max_level(holding.ascension) if kind == "forge" else len(levels(kind, holding.ascension))
    if missing:
        return Plan(kind, "unknown", missing, top, dip=dip(kind, account))
    return (_forge if kind == "forge" else _summons)(kind, holding, account, top)


def _summons(kind: str, holding: Holding, account: Account, top: int) -> Plan:
    grant = bonuses(account.tech)
    units = 1 + grant.get(_EXTRA_TECH.get(kind, ""), 0.0)
    price = holding.price or _DATA["summons"][kind]["price"] * (1 - grant.get(_PRICE_TECH.get(kind, ""), 0.0))
    each = price / units
    rows = levels(kind, holding.ascension)
    to_top = each * sum(row[0] for row in rows[holding.level :])

    strengths = {r: _with(kind, r, holding, account, grant) for r in RARITIES}
    chances = _chances(kind, holding.ascension + 1)
    reachable = [r for r in RARITIES if chances[r][-1] >= SURE]
    goal = next((r for r in reachable if strengths[r] >= 1), reachable[-1])
    count = next(n for n, chance in enumerate(chances[goal]) if chance >= SURE)
    needed = to_top + count * each

    drawn = int(max(0.0, holding.amount - to_top) / each)
    now = {r: chances[r][min(drawn, len(chances[r]) - 1)] for r in RARITIES}
    likely = next((r for r in reversed(RARITIES) if now[r] >= LIKELY), "")
    seconds = 0.0
    if kind == "pet":
        # Two hatch at a time, or more where the player bought room for them.
        speed = 1 + grant.get(f"{goal}EggTimer", 0.0)
        seconds = math.ceil(WORN[kind] / HATCH_SLOTS) * HATCH_SECONDS[goal] / speed
    return _finish(
        kind, holding, account, top, needed, to_top, goal=goal, goal_strength=strengths[goal],
        chance=now[goal], likely=likely, likely_strength=strengths[likely] if likely else None,
        seconds=seconds,
    )


def _forge(kind: str, holding: Holding, account: Account, top: int) -> Plan:
    grant = bonuses(account.tech)
    discount, speed = 1 - grant.get("ForgeUpgradeCost", 0.0), 1 + grant.get("ForgeTimerSpeed", 0.0)
    # Items of this many ages earlier are as strong after the ascension.
    step = _DATA["multipliers"][kind][holding.ascension + 1] / _DATA["multipliers"][kind][holding.ascension]
    age = max(0, math.ceil(fmean(account.ages) - math.log(step, _AGE_STEP)))
    level = next(
        n for n in range(1, max_level(holding.ascension + 1) + 1) if sum(age_chances(n)[age:]) >= _MOST_DROPS
    )
    climb = [upgrade(n) for n in range(holding.level, top)]
    again = [upgrade(n) for n in range(1, level)]
    to_top = discount * sum(entry.coins for entry in climb)
    needed = to_top + ascension_cost(holding.ascension) + discount * sum(entry.coins for entry in again)
    return _finish(
        kind, holding, account, top, needed, to_top, goal=AGES[age].name, goal_level=level,
        chance=float(holding.amount >= needed),
        seconds=sum(entry.seconds for entry in (*climb, *again)) / speed,
    )


def _finish(
    kind: str, holding: Holding, account: Account, top: int, needed: float, to_top: float, **found: Any
) -> Plan:
    short = max(0.0, needed - holding.amount)
    state = "climb" if holding.level < top else "save" if short else "ready"
    days = 0.0 if not short else short / holding.per_day if holding.per_day > 0 else None
    return Plan(
        kind, state, (), top, needed, to_top, short, days, dip(kind, account), **found
    )


def dip(kind: str, account: Account) -> float | None:
    """Strength without anything of this kind, relative to today."""
    if account.totals is None or kind not in account.parts:
        return None
    return _strength(kind, (0.0, 0.0), account)


def _strength(kind: str, main: tuple[float, float], account: Account) -> float:
    factors = [
        max(0.0, total - worn + new) / total
        for total, worn, new in zip(account.totals, account.parts[kind], main)
    ]
    return math.sqrt(factors[0] * factors[1])


def _known(account: Account) -> list[float]:
    """What the worn skills are worth. One without numbers was not filled in yet, and tells nothing."""
    worth = [_worth(skill.damage or skill.health, skill.id) for skill in account.skills]
    return [value for value in worth if value > 0]


def _with(kind: str, rarity: str, holding: Holding, account: Account, grant: Mapping[str, float]) -> float:
    """Strength with nothing but new things of this rarity. For skills, that of the skills alone."""
    now, factor = _DATA["multipliers"][kind][holding.ascension : holding.ascension + 2]
    if kind == "skill":
        worn = _known(account) or [now * _skill_power(worn_rarity, level) for worn_rarity, level in holding.worn]
        return factor * _skill_power(rarity) / median(worn)
    main = tuple(
        WORN[kind] * factor * base * (1 + grant.get(tech, 0.0))
        for base, tech in zip(_DATA["units"][kind][rarity], _STAT_TECH[kind])
    )
    return _strength(kind, main, account)


def _worth(amount: float, skill_id: str) -> float:
    """Per second of cooldown, health counted at the 8 for 1 that the game's own tables use."""
    info = BY_ID[skill_id]
    return amount / (1 if info.damage else 8) / info.cooldown


@lru_cache(maxsize=None)
def _skill_power(rarity: str, level: int = 1) -> float:
    found = [
        _worth(table[min(max(level, 1), len(table)) - 1], info.id)
        for info in SKILLS if info.rarity == rarity and (table := info.damage or info.health)
    ]
    return median(found) if found else 0.0


@lru_cache(maxsize=None)
def levels(kind: str, ascension: int) -> tuple[tuple[float, ...], ...]:
    """Per summon level: how many summons lead to it, then the chance of each rarity on it."""
    added = _DATA["summons"][kind]["added_levels"][: ascension + 1]
    return tuple(tuple(row) for rows in added for row in rows)


@lru_cache(maxsize=None)
def _chances(kind: str, ascension: int) -> dict[str, list[float]]:
    """Rarity -> number of summons since level 1 -> chance of enough of that rarity or higher."""
    rows, enough = levels(kind, ascension), WORN[kind]
    result = {}
    for index, rarity in enumerate(RARITIES):
        have, found = [1.0] + [0.0] * enough, [0.0]
        for number, row in enumerate(rows):
            chance = sum(row[1 + index :])
            following = rows[number + 1][0] if number + 1 < len(rows) else rows[-1][0]
            for _ in range(int(following)):
                have = [
                    have[n] * (1 - chance * (n < enough)) + (have[n - 1] * chance if n else 0.0)
                    for n in range(enough + 1)
                ]
                found.append(have[enough])
            if have[enough] > 0.9999:
                break
        result[rarity] = found
    return result


def account_of(
    build: BuildStats | None, items: Sequence[Any], pets: Sequence[Any], mount: Any | None, tech: Levels
) -> Account:
    """From what was scanned. The things are ``domain.card.Card``."""
    read = frozenset(
        kind for kind, there in (("pet", len(pets) == WORN["pet"]), ("mount", mount is not None)) if there
    )
    if build is None:
        return Account(tech=tech, ages=_ages(items), worn=read)
    parts = {}
    for kind, worn, enough in (
        ("pet", pets, "pet" in read), ("mount", [mount], "mount" in read), ("forge", items, items)
    ):
        if enough:
            parts[kind] = (sum(card.damage for card in worn), sum(card.health for card in worn))
    # Printed numbers are rounded, and a scan may be older than the totals.
    totals = tuple(
        max(total / factor, sum(part[index] for part in parts.values()), 1.0)
        for index, (total, factor) in enumerate(
            zip((build.total_damage, build.total_health), _multipliers(build))
        )
    )
    return Account(totals, parts, _ages(items), build.skills, tech, read)


def _ages(items: Sequence[Any]) -> list[int]:
    indices = {age.name: age.index for age in AGES}
    return [indices[card.tier] for card in items]


def guess(kind: str, things: Sequence[Any]) -> int | None:
    """How often this kind has been ascended, from main stats: nothing else makes up for x50.

    ``things`` are cards, or for skills ``Skill``.
    """
    ratios = []
    for thing in things:
        if kind == "skill":
            table = BY_ID[thing.id].damage or BY_ID[thing.id].health
            ratios.append((thing.damage or thing.health) / table[0])
        elif kind == "forge":
            age = _ages([thing])[0]
            base = _ITEM_BASE[not _is_damage(thing.slot)] * _AGE_STEP**age
            ratios.append((thing.damage if _is_damage(thing.slot) else thing.health) / base)
        else:
            info = find_unit(f"[{thing.tier}] {thing.name}")
            kind_of = _DATA["pet_types"].get(getattr(info, "pet_type", None) or "Balanced")
            ratios.append(thing.damage / _DATA["units"][kind][thing.tier][0] / kind_of[0])
    ratios = [ratio for ratio in ratios if ratio > 0]
    if not ratios:
        return None
    steps = math.floor(math.log(median(ratios) * 1.05, _DATA["multipliers"][kind][1]))
    return max(0, min(MAX_ASCENSION, steps))


def _is_damage(slot: str) -> bool:
    return slot in ("Weapon", "Gloves", "Necklace", "Ring")
