"""Which personal tech tree upgrade to research next.

Trees are "Forge", "Power" and "SkillsPetTech"; the clan tree is not covered. ``levels`` is always
``{tree: {node id: level}}`` with missing entries meaning 0. Tiers are numbered as displayed, from 1.

Unlock rule
-----------
A node opens as soon as every node in its requirements is at level 1; they need not be finished,
and there is no tier or ascension gate. That is the game's PlayerTechTreeModel.NodeRequirementsMet
as documented in the site's src/utils/gameDataTransforms.ts (buildTechTreeMapping, "The game checks
a node's prerequisites ...") and applied in src/utils/techOptimizer.ts (optimizeTechTree, `reqsMet`).

How gains are estimated
-----------------------
* Combat goals: total damage and total health are a sum of main stats (items, pets, mount, skill
  passives) times multipliers that no tech touches. All nodes of one type add up to one bonus, so
  going from bonus ``b`` to ``b + step`` changes a printed main stat, which already contains
  ``1 + b``, by ``step / (1 + b)``. The gain is that change times the share of the main stat in the
  total. "balanced" is the geometric mean of the damage and the health factor.
* Skins multiply the totals and are not visible to the helper, so with skins gains come out too low,
  by one factor for all damage and one for all health, which leaves the order for those two goals
  alone. The clan tree multiplies separately and cancels.
* Total damage drives weapon hits; what active skills add to real damage is not part of the gain.
* Forging: the percentage is how much more you get for the same input (forge upgrades per coin or per
  hour, forges per hammer, coins per sale, ...). One percent of any of them counts the same, which is
  a choice, not a game rule. Dungeon and offline income is only part of all income and its share is
  unknown, so those gains are upper limits and marked ``rough``.
* Without context, or for parts of it that are missing, ``NEUTRAL_SHARES`` is assumed and the result is
  marked ``rough``.
* Active skill damage, max item levels, summon, egg and dungeon nodes have no gain here: what they are
  worth depends on things the helper does not see. ``other_available`` lists them.

Looking ahead
-------------
A node is worth the best rate among itself and every path through it. The path to a locked node is
all of its unresearched ancestors plus the node itself, one level each: requirements have no
alternatives, so this is also the cheapest path. Its gain and price are those of all its upgrades
together, at today's cost and speed techs.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib import resources
from typing import Literal

from .combat import BuildStats, _multipliers

# Written by tools/extract_tech_data.py.
_TECH = json.loads(
    resources.files("forge_master.game").joinpath("data", "tech.json").read_text(encoding="utf-8")
)

Goal = Literal["damage", "survival", "balanced", "forging"]
Levels = Mapping[str, Mapping[int, int]]

GOALS: tuple[Goal, ...] = ("damage", "survival", "balanced", "forging")
TREES: tuple[str, ...] = tuple(_TECH["trees"])
ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")


@dataclass(frozen=True, slots=True)
class TechLevel:
    potions: int
    """Price without cost techs."""
    seconds: int
    """Research time without speed techs."""
    bonus: float
    """What the node grants in total at this level: 0.04 for +4%, or a plain number."""


@dataclass(frozen=True, slots=True)
class TechNode:
    tree: str
    id: int
    tier: int
    type: str
    requirements: tuple[int, ...]
    """Ids in the same tree that need level 1."""
    levels: tuple[TechLevel, ...]
    """``levels[0]`` is the step from level 0 to level 1."""

    @property
    def max_level(self) -> int:
        return len(self.levels)

    @property
    def name(self) -> str:
        return f"{_TECH['types'][self.type]['name']} {ROMAN[self.tier - 1]}"

    @property
    def effect(self) -> str:
        """What the first level grants, e.g. "+2% ring damage"; later levels add the same."""
        text = _TECH["types"][self.type]["effect"]
        return text.format(f"{self.levels[0].bonus * (100 if '%' in text else 1):g}")


@dataclass(frozen=True, slots=True)
class Upgrade:
    """One level of one node, priced with the player's own cost and speed techs."""

    node: TechNode
    from_level: int
    to_level: int
    potions: int
    seconds: float


@dataclass(frozen=True, slots=True)
class Recommendation(Upgrade):
    gain_percent: float
    """Gain of this upgrade alone; 0 when it only leads somewhere."""
    rough: bool
    """The gain rests on an assumption, see the module docstring."""
    reason: str
    unlocks: TechNode | None = None
    """Set when the rank comes from the path to this locked node. The path_ fields cover the whole
    path, this upgrade included; without a path they repeat this upgrade."""
    path_gain_percent: float = 0.0
    path_potions: int = 0
    path_seconds: float = 0.0


@dataclass(frozen=True, slots=True)
class OtherUpgrade(Upgrade):
    note: str


@dataclass(frozen=True, slots=True)
class BuildContext:
    """What is known about the build. Main stats are (damage, health) as printed in the popups."""

    items: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    """By slot name as in ``ItemInfo.slot``. A missing slot is unknown; pass (0, 0) for an empty one."""
    pets: Sequence[tuple[float, float]] | None = None
    """All active pets, or None when unknown."""
    mount: tuple[float, float] | None = None
    skill_passives: tuple[float, float] | None = None
    """Sum over all owned skills. Without it passive skill nodes stay in ``other_available``."""
    stats: BuildStats | None = None

    def __post_init__(self) -> None:
        unknown = set(self.items) - set(NEUTRAL_SHARES)
        if unknown:
            raise ValueError(f"unknown item slots: {', '.join(sorted(unknown))}")


# (damage, health) share of each source when it is not known: a third each for items, pets and
# mount, and items split evenly over the four slots that carry the stat (their base values are equal
# in ItemBalancingLibrary). No build looks exactly like this.
NEUTRAL_SHARES: dict[str, tuple[float, float]] = {
    **dict.fromkeys(("Weapon", "Gloves", "Necklace", "Ring"), (1 / 12, 0.0)),
    **dict.fromkeys(("Helmet", "Body", "Belt", "Shoe"), (0.0, 1 / 12)),
    "Pets": (1 / 3, 1 / 3),
    "Mount": (1 / 3, 1 / 3),
}

# How a bonus turns into output for the same input, what there is more of, and whether that is only
# one of several sources of the resource.
_FORGING: dict[str, tuple[Literal["more", "less"], str, bool]] = {
    "ForgeUpgradeCost": ("less", "forge upgrades for the same coins", False),
    "ForgeTimerSpeed": ("more", "forge upgrades in the same time", False),
    "FreeForgeChance": ("less", "forged items for the same hammers", False),
    "EquipmentSellPrice": ("more", "coins from sold items", False),
    "HammerThiefHammerReward": ("more", "hammers from the Hammer Thief dungeon", True),
    "HammerThiefCoinReward": ("more", "coins from the Hammer Thief dungeon", True),
    "HammerOfflineReward": ("more", "hammers from offline time", True),
    "CoinOfflineReward": ("more", "coins from offline time", True),
}

_COST, _SPEED = "TechNodeUpgradeCost", "TechResearchTimer"


def _load_nodes() -> dict[str, dict[int, TechNode]]:
    nodes: dict[str, dict[int, TechNode]] = {}
    for tree, rows in _TECH["trees"].items():
        nodes[tree] = {}
        for node_id, tier, node_type, requirements in rows:
            bonuses = _TECH["types"][node_type]["values"][tier]
            levels = tuple(
                TechLevel(potions, seconds, bonus)
                for (potions, seconds), bonus in zip(_TECH["tiers"][tier], bonuses)
            )
            nodes[tree][node_id] = TechNode(tree, node_id, tier + 1, node_type, tuple(requirements), levels)
    return nodes


NODES: dict[str, dict[int, TechNode]] = _load_nodes()
"""Every node by tree and id."""


def _load_rows() -> dict[str, tuple[tuple[int, ...], ...]]:
    rows: dict[str, tuple[tuple[int, ...], ...]] = {}
    for tree, nodes in NODES.items():
        depth: dict[int, int] = {}
        for node in sorted(nodes.values(), key=lambda node: node.id):
            depth[node.id] = 1 + max((depth[required] for required in node.requirements), default=-1)
        rows[tree] = tuple(
            tuple(sorted(i for i, own in depth.items() if own == row))
            for row in range(max(depth.values()) + 1)
        )
    return rows


ROWS: dict[str, tuple[tuple[int, ...], ...]] = _load_rows()
"""How the game draws each tree, from the top: one or two node ids to a row, left to right."""


def levels_from_completed_tiers(tree: str, tiers: int) -> dict[int, int]:
    """Levels of one tree with tiers 1 to ``tiers`` finished and nothing else started."""
    if tree not in NODES:
        raise ValueError(f"unknown tree {tree!r}")
    top = max(node.tier for node in NODES[tree].values())
    if not 0 <= tiers <= top:
        raise ValueError(f"tiers must be between 0 and {top}")
    return {node.id: node.max_level for node in NODES[tree].values() if node.tier <= tiers}


def bonuses(levels: Levels) -> dict[str, float]:
    """Sum of all researched nodes by node type; types without a researched node are missing."""
    totals: dict[str, float] = {}
    for tree, ids in levels.items():
        if tree not in NODES:
            raise ValueError(f"unknown tree {tree!r}")
        for node_id, level in ids.items():
            node = NODES[tree].get(node_id)
            if node is None:
                raise ValueError(f"unknown node {node_id} in {tree}")
            if not 0 <= level <= node.max_level:
                raise ValueError(f"{node.name} goes from level 0 to {node.max_level}")
            if level:
                totals[node.type] = totals.get(node.type, 0.0) + node.levels[level - 1].bonus
    return totals


def offline_hours(levels: Levels) -> float:
    """After how long away the offline reward is full."""
    return 4 * (1 + bonuses(levels).get("MaxOfflineReward", 0.0))


def _level(levels: Levels, node: TechNode) -> int:
    return levels.get(node.tree, {}).get(node.id, 0)


def _is_open(levels: Levels, node: TechNode) -> bool:
    ids = levels.get(node.tree, {})
    return all(ids.get(required, 0) >= 1 for required in node.requirements)


def _upgrade(node: TechNode, level: int, current: Mapping[str, float]) -> Upgrade:
    # As techUpgradeCostAndDuration of the site: the game works in millionths, rounds the price half
    # up, cuts the time to a 32-bit fraction of a second and then to whole milliseconds.
    step = node.levels[level]
    price = step.potions * (1_000_000 - round(current.get(_COST, 0.0) * 1_000_000))
    speed = 1_000_000 + round(current.get(_SPEED, 0.0) * 1_000_000)
    seconds = (step.seconds * 1_000_000 * 1_000_000 // speed << 32) // 1_000_000
    return Upgrade(node, level, level + 1, (price + 500_000) // 1_000_000, (seconds * 1000 >> 32) / 1000)


def available(levels: Levels) -> list[Upgrade]:
    """Every upgrade that can be started now, by tree and node id."""
    current = bonuses(levels)
    return [
        _upgrade(node, _level(levels, node), current)
        for nodes in NODES.values()
        for node in nodes.values()
        if _level(levels, node) < node.max_level and _is_open(levels, node)
    ]


@dataclass(frozen=True, slots=True)
class _Share:
    value: float
    known: bool


def _shares(context: BuildContext) -> tuple[dict[str, _Share], dict[str, _Share]]:
    """Share of each source in total damage and in total health."""
    result = []
    for index in (0, 1):
        known = {slot: main[index] for slot, main in context.items.items()}
        if context.pets is not None:
            known["Pets"] = sum(pet[index] for pet in context.pets)
        if context.mount is not None:
            known["Mount"] = context.mount[index]
        neutral = {source: pair[index] for source, pair in NEUTRAL_SHARES.items()}

        found = sum(known.values())
        passives = context.skill_passives[index] if context.skill_passives else 0.0
        if context.stats:
            total = (context.stats.total_damage, context.stats.total_health)[index]
            # Printed numbers are rounded, so the parts may exceed the whole by a little.
            base = max(total / _multipliers(context.stats)[index], found + passives)
        else:
            covered = sum(neutral[source] for source in known)
            base = found / covered + passives if covered else 0.0

        if context.skill_passives:
            known["Skill passives"] = passives
        exact = context.stats is not None
        if base <= 0:
            result.append({source: _Share(share, False) for source, share in neutral.items()})
            continue
        shares = {source: _Share(value / base, exact) for source, value in known.items()}
        left = max(0.0, 1 - sum(share.value for share in shares.values()))
        for source, share in neutral.items():
            shares.setdefault(source, _Share(min(share, left), False))
        result.append(shares)
    return result[0], result[1]


class _Judge:
    """Compares two sets of bonuses under one goal."""

    def __init__(self, goal: Goal, context: BuildContext | None) -> None:
        if goal not in GOALS:
            raise ValueError(f"goal must be one of {', '.join(GOALS)}")
        self.goal = goal
        shares = dict(zip(("damage", "health"), _shares(context or BuildContext())))
        wanted = {"damage": ("damage",), "survival": ("health",), "balanced": ("damage", "health")}
        self.shares = {stat: shares[stat] for stat in wanted.get(goal, ())}

    def boosts(self, node_type: str) -> list[tuple[str, str, _Share]]:
        """(source, stat, share) of the main stats this type raises, as far as the goal cares."""
        source, stats = _TECH["types"][node_type].get("boosts", ("", ()))
        found = [(source, stat, self.shares.get(stat, {}).get(source)) for stat in stats]
        return [(source, stat, share) for source, stat, share in found if share and share.value > 0]

    def gain(self, before: Mapping[str, float], steps: Mapping[str, float]) -> float:
        """Fraction gained by adding ``steps`` to the bonuses."""
        if self.goal == "forging":
            factor = 1.0
            for node_type, step in steps.items():
                if node_type in _FORGING:
                    old = before.get(node_type, 0.0)
                    if _FORGING[node_type][0] == "more":
                        factor *= (1 + old + step) / (1 + old)
                    else:
                        factor *= (1 - old) / (1 - old - step)
            return factor - 1
        factors = dict.fromkeys(self.shares, 1.0)
        for node_type, step in steps.items():
            for _, stat, share in self.boosts(node_type):
                factors[stat] += share.value * step / (1 + before.get(node_type, 0.0))
        return math.prod(factors.values()) ** (1 / len(factors)) - 1

    def rough(self, node_types: Mapping[str, float]) -> bool:
        if self.goal == "forging":
            return any(node_type in _FORGING and _FORGING[node_type][2] for node_type in node_types)
        return any(not share.known for node_type in node_types for _, _, share in self.boosts(node_type))

    def reason(self, node: TechNode, gain: float) -> str:
        if self.goal == "forging":
            _, output, partial = _FORGING[node.type]
            return f"{gain:.1%} more {output}{', one of several sources' if partial else ''}."
        boosts = self.boosts(node.type)
        source = boosts[0][0]
        parts = " and ".join(f"{share.value:.0%} of your {stat}" for _, stat, share in boosts)
        verb = "give" if source in ("Gloves", "Pets") else "gives"
        about = "" if all(share.known for _, _, share in boosts) else "about "
        return f"{node.effect}, and your {source.lower()} {verb} {about}{parts}."


def _step(node: TechNode, level: int) -> float:
    return node.levels[level].bonus - (node.levels[level - 1].bonus if level else 0.0)


def _path(levels: Levels, target: TechNode) -> list[TechNode]:
    """Unresearched nodes needed for the first level of ``target``, itself included."""
    path: dict[int, TechNode] = {}
    queue = [target]
    while queue:
        node = queue.pop()
        if node.id not in path:
            path[node.id] = node
            queue += [NODES[node.tree][i] for i in node.requirements if not _level(levels, NODES[node.tree][i])]
    return list(path.values())


def recommend(
    levels: Levels,
    goal: Goal,
    context: BuildContext | None = None,
    *,
    by: Literal["potions", "hours"] = "potions",
) -> list[Recommendation]:
    """Upgrades that can be started now and serve the goal, best gain per potion or per hour first.

    Includes nodes that only lead to a useful one, see ``Recommendation.unlocks``.
    """
    if by not in ("potions", "hours"):
        raise ValueError("by must be 'potions' or 'hours'")
    judge = _Judge(goal, context)
    current = bonuses(levels)

    def rate(option: Recommendation) -> float:
        return option.path_gain_percent / (option.path_potions if by == "potions" else option.path_seconds)

    best: dict[tuple[str, int], Recommendation] = {}
    own: dict[tuple[str, int], float] = {}
    for upgrade in available(levels):
        node, key = upgrade.node, (upgrade.node.tree, upgrade.node.id)
        steps = {node.type: _step(node, upgrade.from_level)}
        own[key] = gain = judge.gain(current, steps)
        if gain > 0:
            best[key] = Recommendation(
                *_fields(upgrade), gain * 100, judge.rough(steps), judge.reason(node, gain),
                None, gain * 100, upgrade.potions, upgrade.seconds,
            )  # fmt: skip

    for nodes in NODES.values():
        for target in nodes.values():
            if (
                _level(levels, target)
                or _is_open(levels, target)
                or judge.gain(current, {target.type: _step(target, 0)}) <= 0
            ):
                continue
            path = [_upgrade(node, 0, current) for node in _path(levels, target)]
            steps = {}
            for upgrade in path:
                steps[upgrade.node.type] = steps.get(upgrade.node.type, 0.0) + _step(upgrade.node, 0)
            gain = judge.gain(current, steps) * 100
            potions, seconds = sum(u.potions for u in path), sum(u.seconds for u in path)
            price = f"{potions:,} potions" if by == "potions" else f"{_duration(seconds)} of research"
            for upgrade in path:
                key = (target.tree, upgrade.node.id)
                if key not in own:
                    continue
                option = Recommendation(
                    *_fields(upgrade), own[key] * 100, judge.rough(steps),
                    f"Leads to {target.name}: {len(path)} upgrades, {gain:+.2f}% together for {price}.",
                    target, gain, potions, seconds,
                )  # fmt: skip
                if key not in best or rate(option) > rate(best[key]):
                    best[key] = option
    return sorted(best.values(), key=lambda r: (-rate(r), r.potions, r.node.tree, r.node.id))


def _fields(upgrade: Upgrade) -> tuple[TechNode, int, int, int, float]:
    return upgrade.node, upgrade.from_level, upgrade.to_level, upgrade.potions, upgrade.seconds


def _duration(seconds: float) -> str:
    hours = seconds / 3600
    return f"{hours / 24:,.1f} days" if hours >= 48 else f"{hours:.1f} hours"


def other_available(levels: Levels, goal: Goal, context: BuildContext | None = None) -> list[OtherUpgrade]:
    """Upgrades that can be started now but have no gain of their own for the goal, cheapest first.

    ``note`` is what they do. ``recommend`` may still list the same upgrade as a step towards a
    useful node.
    """
    judge = _Judge(goal, context)
    current = bonuses(levels)
    result = []
    for upgrade in available(levels):
        node, step = upgrade.node, _step(upgrade.node, upgrade.from_level)
        if judge.gain(current, {node.type: step}) > 0:
            continue
        note = f"{node.effect}."
        if node.type == _COST:
            payback = upgrade.potions * (1 - current.get(_COST, 0.0)) / step
            note = f"{node.effect}; earns its price back over the next {payback:,.0f} potions of research."
        elif node.type == _SPEED:
            payback = upgrade.seconds * (1 + current.get(_SPEED, 0.0) + step) / step
            note = f"{node.effect}; earns its own time back over the next {_duration(payback)} of research."
        result.append(OtherUpgrade(*_fields(upgrade), note))
    return sorted(result, key=lambda other: other.potions)
