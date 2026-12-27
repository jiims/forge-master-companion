"""Which build to go for: ranged or melee, and which rolls to replace first.

The battles are fought by the engine of https://github.com/1vcian/fm, in ``data/engine.js``, which is
made by ``tools/build_engine.py``. Its source, ``tools/engine/advisor.ts``, says how a build is measured.

For both kinds of weapon the plan starts from what the player wears now and replaces one roll of an
item at a time, at the quality the player's own rolls have on average: once towards the build of the
website that does best on this account (``scaled``), once by trying what helps most. Pets and the mount are left as they are: they are chosen by rarity, and cannot be forged.

What is left out or assumed
---------------------------
* A weapon of the other kind is the usual one of the same age, with the same main stat apart from the
  higher base damage of melee weapons.
* Fairies count with what the profile card shows of them now.
* Strengths closer than ``TIE`` are the same: that is the noise of the battles.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, replace
from typing import Any, Callable, Protocol, Sequence

from .combat import BuildStats
from .engine import engine as battles
from .presets import PRESETS, Preset

MOST_STEPS = 6
TIE = 1.05
FILLERS = 2
QUALITY = (0.4, 0.8)
"""How good new rolls are taken to be, at the least and at the most."""


class Worn(Protocol):
    """A ``domain.card.Card``."""

    kind: str
    name: str
    slot: str | None
    damage: float
    substats: Sequence[Any]


class NotScanned(ValueError):
    """The profile card or the items are missing."""


class Stopped(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Step:
    piece: str
    """Slot of the item."""
    old: str
    new: str
    """Stat ids."""
    value: float
    """What the new roll is taken to be, in percent."""
    strength: float
    """Of the build after this step, relative to the build now."""


@dataclass(frozen=True, slots=True)
class Site:
    """The build of the website that does best on this account, scaled down to it."""

    key: str
    """Of the ``Preset``."""
    whole: float
    """Strength with all of it."""
    missing: int
    """How many substats of forged items have to change for that."""
    reached: float
    """Strength at the best point of the first ``MOST_STEPS`` steps towards it."""
    tried: float
    """The same for the mix that was found by trying."""


@dataclass(frozen=True, slots=True)
class Plan:
    start: float
    """Strength with a weapon of this kind and today's rolls."""
    steps: tuple[Step, ...]
    site: Site | None = None
    """What the best builds of the website come to on this account; None in advice from before version 29."""
    follows_site: bool = False
    """The steps lead to the build of ``site``, not to a mix that was found by trying."""

    def after(self, steps: int) -> float:
        reached = [self.start, *(step.strength for step in self.steps)]
        return reached[min(steps, len(reached) - 1)]

    @property
    def best(self) -> float:
        return self.after(len(self.steps))

    @property
    def peak(self) -> float:
        """What this kind can reach, also where the website's build was picked over a mix that is a bit ahead."""
        return max(self.best, self.site.tried if self.site else 0.0)


@dataclass(frozen=True, slots=True)
class Advice:
    is_ranged: bool
    """What the player has now."""
    stage: str | None
    """The furthest main quest battle that the engine lets the account win, such as "Hard 2-14"."""
    ranged: Plan
    melee: Plan
    rolls: Mapping[str, int]
    """Stat id -> how many are worn now, on items, pets and mount."""

    @property
    def own(self) -> Plan:
        return self.ranged if self.is_ranged else self.melee

    @property
    def other(self) -> Plan:
        return self.melee if self.is_ranged else self.ranged

    @property
    def switch_after(self) -> int | None:
        """How many replaced rolls it takes until the other kind is ahead; None if it never clearly is."""
        most = max(len(self.own.steps), len(self.other.steps))
        if self.other.after(most) < self.own.peak * TIE:
            return None
        ahead = [self.other.after(n) >= self.own.after(n) for n in range(most + 1)]
        # From there on for good, not by a lucky battle.
        return next(n for n in range(most + 1) if all(ahead[n:]))

    @property
    def go_ranged(self) -> bool:
        """The kind to use now."""
        return self.is_ranged != (self.switch_after == 0)

    @property
    def plan(self) -> Plan:
        return self.ranged if self.go_ranged else self.melee

    def target(self, ranged: bool) -> dict[str, int]:
        """Stat id -> rolls after the plan, most first."""
        counts = Counter(self.rolls)
        for step in (self.ranged if ranged else self.melee).steps:
            counts[step.old] -= 1
            counts[step.new] += 1
        return {stat: count for stat, count in counts.most_common() if count > 0}

    def wanted(self) -> frozenset[str]:
        """The substats to look for with the kind to use now."""
        old, new = ({getattr(step, side) for step in self.plan.steps} for side in ("old", "new"))
        # One of a kind that was not worth a step is no sign that it is any good.
        kept = {stat for stat, count in self.target(self.go_ranged).items() if count > 1}
        return frozenset(kept - old - {"melee_damage" if self.go_ranged else "ranged_damage"} | new)

    @property
    def preset(self) -> Preset | None:
        """The build of the website that the plan leads to; None if it leads to a mix found by trying."""
        if not self.plan.follows_site or self.plan.site is None:
            return None
        return next((preset for preset in PRESETS if preset.key == self.plan.site.key), None)

    def uses(self) -> frozenset[str]:
        """The substats that make up the build, also those that there are enough of already.

        One or two of something only fill what is left over in a build of the website.
        """
        rolls = self.preset.rolls if self.preset else {}
        return self.wanted() | {stat for stat, count in rolls.items() if count > FILLERS}

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Advice:
        def plan(entry: Mapping[str, Any]) -> Plan:
            site = entry.get("site")
            return Plan(
                float(entry["start"]), tuple(Step(**step) for step in entry["steps"]),
                Site(**site) if site else None, bool(entry.get("follows_site", False)),
            )

        return cls(
            bool(raw["is_ranged"]), raw["stage"], plan(raw["ranged"]), plan(raw["melee"]), dict(raw["rolls"])
        )


def scaled(preset: Preset, rolls: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Stat id -> how many of the forged substats the build puts on it, on an account with these rolls.

    A build of the website has two substats everywhere. Here it gets as many as the account has. What
    the pets and the mount bring stays, and the items make up for it. An item has a substat once at most.
    """
    fixed = Counter(roll["stat"] for roll in rolls if roll["fixed"])
    pieces = len({roll["piece"] for roll in rolls if not roll["fixed"]})
    places = len(rolls) - sum(fixed.values())
    share = len(rolls) / sum(preset.rolls.values())
    lacking = {stat: max(0.0, count * share - fixed[stat]) for stat, count in preset.rolls.items()}
    counts = dict.fromkeys(preset.rolls, 0)
    for _ in range(places):
        open_ = [stat for stat in counts if counts[stat] < pieces]
        if not open_:
            break
        best = max(open_, key=lambda stat: (lacking[stat] - counts[stat], preset.rolls[stat]))
        counts[best] += 1
    return {stat: count for stat, count in counts.items() if count}


def changes(aim: Mapping[str, int], rolls: Sequence[Mapping[str, Any]]) -> int:
    own = Counter(roll["stat"] for roll in rolls if not roll["fixed"])
    return sum(max(0, count - own[stat]) for stat, count in aim.items())


def describe(
    build: BuildStats | None, worn: Sequence[Worn], most: Mapping[str, float], extras: Mapping[str, float]
) -> dict[str, Any]:
    """The account the way the engine takes it. ``most`` is the highest roll of each substat."""
    items = [card for card in worn if card.kind == "item" and card.substats]
    if build is None or not items:
        raise NotScanned
    weapon = next((card for card in worn if card.slot == "Weapon"), None)
    mount = next((card for card in worn if card.kind == "mount"), None)
    rolls = [
        {"piece": card.slot or f"{card.kind} {number}", "stat": substat.stat_id, "value": abs(substat.value),
         "fixed": card.kind != "item"}
        for number, card in enumerate(worn) for substat in card.substats
    ]
    shares = [min(1.0, roll["value"] / most[roll["stat"]]) for roll in rolls if not roll["fixed"]]
    return {
        "damage": build.total_damage, "health": build.total_health, "ranged": build.is_ranged,
        "stats": {stat: abs(value) for stat, value in build.substats.items()},
        "weapon": weapon.name if weapon is not None else None,
        "weaponDamage": weapon.damage if weapon is not None else 0.0,
        "skills": [{"id": s.id, "damage": s.damage, "health": s.health} for s in build.skills],
        "moveSpeed": extras.get("move_speed", 0.0), "nthAttack": extras.get("nth_attack", 0.0),
        "mount": mount.name if mount is not None else None,
        "rolls": rolls, "most": dict(most),
        "quality": min(max(sum(shares) / len(shares), QUALITY[0]), QUALITY[1]),
    }


def advise(
    account: Mapping[str, Any], progress: Callable[[int, int], None] = lambda done, total: None,
    stopped: Callable[[], bool] = lambda: False,
) -> Advice:
    """Takes about a minute. Raises ``Stopped`` once ``stopped`` says so.

    Each kind of weapon is looked at in two ways: step by step towards the build of the website that
    does best on this account, and by trying every swap. The website's wins a tie.
    """
    text = json.dumps(account)
    ways = [(ranged, by_site) for by_site in (False, True) for ranged in (True, False)]
    done = dict.fromkeys(ways, 0)

    def follow(way: tuple[bool, bool]) -> tuple[str | None, float, list[Step], Site | None]:
        ranged, by_site = way

        def advance(steps: int) -> None:
            done[way] = steps
            progress(sum(done.values()), len(ways) * MOST_STEPS)
            if stopped():
                raise Stopped

        with battles() as engine:
            stage = json.loads(engine.call("start", text))["stage"]
            site = aim = None
            if by_site:
                advance(0)
                site, aim = _best_of_site(engine, account, ranged, lambda: advance(0))
            start, steps = float(engine.call("begin", ranged, json.dumps(aim) if aim else None)), []
            advance(0)
            while len(steps) < MOST_STEPS and (found := json.loads(engine.call("step"))) is not None:
                steps.append(
                    Step(found["piece"], found["from"], found["to"], found["value"], found["strength"])
                )
                advance(len(steps))
            advance(MOST_STEPS)
        return stage, start, steps, site

    with ThreadPoolExecutor(max(2, min(len(ways), os.cpu_count() or 2))) as pool:
        results = dict(zip(ways, pool.map(follow, ways)))
    stage, plans = results[True, False][0], {}
    for ranged in (True, False):
        _, start, tried, _ = results[ranged, False]
        *_, led, site = results[ranged, True]
        plans[ranged] = _choose(start, tried, led, site)
    rolls = Counter(roll["stat"] for roll in account["rolls"])
    return Advice(account["ranged"], stage, plans[True], plans[False], dict(rolls))


def _best_of_site(
    engine: Any, account: Mapping[str, Any], ranged: bool, alive: Callable[[], None]
) -> tuple[Site | None, dict[str, int] | None]:
    """Among the website's builds of this kind: each roughly, and the best three of them well."""
    aims: dict[str, tuple[str, dict[str, int]]] = {}
    for preset in PRESETS:
        if preset.is_ranged == ranged:
            aim = scaled(preset, account["rolls"])
            aims.setdefault(json.dumps(aim, sort_keys=True), (preset.key, aim))

    def whole(aim: dict[str, int], rough: bool) -> float:
        alive()
        return float(engine.call("whole", json.dumps(aim), ranged, rough))

    ranked = sorted(aims.values(), key=lambda entry: whole(entry[1], True), reverse=True)[:3]
    if not ranked:
        return None, None
    strength, key, aim = max(((whole(aim, False), key, aim) for key, aim in ranked), key=lambda entry: entry[0])
    return Site(key, strength, changes(aim, account["rolls"]), 0.0, 0.0), aim


def _choose(start: float, tried: list[Step], led: list[Step], site: Site | None) -> Plan:
    def top(steps: list[Step]) -> list[Step]:
        """Up to where it is strongest: what comes after that is not worth it."""
        reached = [start, *(step.strength for step in steps)]
        return steps[: reached.index(max(reached))]

    tried, led = top(tried), top(led)
    if site is None:
        return Plan(start, tuple(tried))
    ends = [steps[-1].strength if steps else start for steps in (led, tried)]
    follows = bool(led) and ends[0] * TIE >= ends[1]
    return Plan(start, tuple(led if follows else tried), replace(site, reached=ends[0], tried=ends[1]), follows)
