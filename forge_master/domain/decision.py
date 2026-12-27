from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import Enum

from forge_master.domain.item import Item
from forge_master.domain.profile import Goal, Judge, Profile, WeaponPreference
from forge_master.domain.stats import StatCatalog
from forge_master.domain.swaps import Swap, missing
from forge_master.game.combat import BuildStats, estimate, swap
from forge_master.game.items import AGES, ItemInfo, find_item

# How long a fight the healing is credited for when survival is put in one number.
FIGHT_SECONDS = 10.0


# What is short of its target weighs as much as this many other rolls: enough to get there, and too little for
# a poor roll of it to beat two good ones.
SHORT_WEIGHT = 2.0
# Every roll is rounded.
ROUNDING = 0.05


class Verdict(Enum):
    EQUIP = "equip"
    SELL = "sell"
    # Neither: something needs the player's eyes before anything is sold.
    HOLD = "hold"


class RejectionReason(Enum):
    UNREADABLE = "unreadable"
    WEAPON_TYPE_MISMATCH = "weapon_type_mismatch"
    UNSELECTED_SUBSTAT = "unselected_substat"
    BELOW_PERFECTION = "below_perfection"
    NOT_AN_UPGRADE = "not_an_upgrade"
    NO_SUBSTATS = "no_substats"
    LOCKED_SLOT = "locked_slot"
    UNKNOWN_SLOT = "unknown_slot"
    TOO_SMALL_A_GAIN = "too_small_a_gain"
    BUILD_MISMATCH = "build_mismatch"
    LOWER_RARITY = "lower_rarity"
    NOT_THE_SWAP = "not_the_swap"
    BELOW_TARGET = "below_target"
    COSTS_MORE = "costs_more"


# These reject an item for a single figure, so a single misread digit could be the cause.
FIGURE_REASONS = frozenset(
    {
        RejectionReason.BELOW_PERFECTION,
        RejectionReason.NOT_AN_UPGRADE,
        RejectionReason.TOO_SMALL_A_GAIN,
        RejectionReason.BELOW_TARGET,
        RejectionReason.COSTS_MORE,
    }
)


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    reason: RejectionReason | None = None
    stat_id: str | None = None
    value: float | None = None
    threshold: float | None = None
    # Percent change of the build, when that is what decided.
    gain: float | None = None
    # What the item is and what it would replace, when that is what decided.
    ages: tuple[str, str] | None = None
    # What the part should be replaced for, and the item does not bring.
    swap: Swap | None = None

    @property
    def is_equip(self) -> bool:
        return self.verdict is Verdict.EQUIP

    @property
    def hinges_on_a_figure(self) -> bool:
        return self.reason in FIGURE_REASONS


class DecisionEngine:
    def __init__(self, catalog: StatCatalog, profile: Profile) -> None:
        profile.validate(catalog)
        self._catalog = catalog
        self._profile = profile

    @property
    def profile(self) -> Profile:
        return self._profile

    def quality(self, item: Item) -> float:
        """How good a roll an item got, as a percentage of the best it could have been.

        Every substat is scored against its own maximum, so two items are comparable even when
        they rolled nothing in common: 6% Critical Chance out of a possible 12 is the same half
        a roll as 20% Attack Speed out of a possible 40.
        """
        if not item.substats:
            return 0.0
        return sum(self._roll(substat) for substat in item.substats) / len(item.substats)

    def evaluate(self, candidate: Item, equipped: Item | None = None) -> Decision:
        self._note_worn(candidate, equipped)
        if not candidate.is_readable:
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)

        info = find_item(candidate.name)
        if self._profile.locked_slots:
            known = info or (find_item(equipped.name) if equipped is not None else None)
            if known is None:
                return Decision(Verdict.HOLD, RejectionReason.UNKNOWN_SLOT)
            if known.slot in self._profile.locked_slots:
                return Decision(Verdict.SELL, RejectionReason.LOCKED_SLOT)

        weapon_rejection = self._check_weapon_type(candidate, equipped, info)
        if weapon_rejection is not None:
            return weapon_rejection

        wrong_swap = self._check_swap(candidate, equipped, info)
        if wrong_swap is not None:
            return wrong_swap

        if self._profile.rarity_first and equipped is not None:
            by_rarity = self._judge_by_rarity(info, find_item(equipped.name))
            if by_rarity is not None:
                return by_rarity

        unticked = self._check_ticked(candidate)
        if unticked is not None:
            return unticked

        given_up = self._check_targets(candidate, equipped, info)
        if given_up is not None:
            return given_up

        by_perfection = self._judge_by_perfection(candidate, equipped, info)
        if by_perfection is not None:
            return by_perfection

        if self._profile.judge is Judge.BUILD:
            return self._judge_by_build(candidate, equipped, info)
        return self._judge_by_rules(candidate, equipped)

    def _check_ticked(self, candidate: Item) -> Decision | None:
        """Where the player picks, both substats have to be ticked, or at least one, however well they roll."""
        if self._profile.judge is not Judge.RULES or not candidate.substats:
            return None
        unticked = [stat for stat in candidate.stat_ids if stat not in self._profile.selected_stat_ids]
        allowed = 0 if self._profile.require_all else len(candidate.substats) - 1
        if len(unticked) > allowed:
            return Decision(Verdict.SELL, RejectionReason.UNSELECTED_SUBSTAT, unticked[0])
        return None

    def _check_swap(
        self, candidate: Item, equipped: Item | None, info: ItemInfo | None
    ) -> Decision | None:
        """A part with a swap of its own waits for that substat, whatever else an item has to offer."""
        known = info or (find_item(equipped.name) if equipped is not None else None)
        swaps = [swap for swap in self._profile.swaps if known is not None and swap.slot == known.slot]
        if not swaps:
            return None
        if equipped is not None and not equipped.is_readable:
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)
        offered, worn = (
            {substat.stat_id for substat in item.substats} if item is not None else set()
            for item in (candidate, equipped)
        )
        swap = missing(swaps, offered, worn)
        return Decision(Verdict.SELL, RejectionReason.NOT_THE_SWAP, swap=swap) if swap is not None else None

    def _others(self, equipped: Item | None, slot: str | None) -> dict[str, float]:
        """Percent of each substat on everything but the part in question."""
        totals: Counter[str] = Counter()
        for place, rolls in self._profile.gear.items():
            if place != slot:
                totals.update(rolls)
        if slot is None and equipped is not None:
            totals.subtract(_amounts(equipped))
        return {stat: max(0.0, value) for stat, value in totals.items()}

    def _check_targets(self, candidate: Item, equipped: Item | None, info: ItemInfo | None) -> Decision | None:
        """What has been reached is not given up again."""
        if not self._is_smart or equipped is None:
            return None
        if not equipped.is_readable:
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)
        others, new, old = self._others(equipped, _slot(equipped, info)), _amounts(candidate), _amounts(equipped)
        for stat, target in sorted(self._targets.items()):
            rest = others.get(stat, 0.0)
            if rest + old[stat] + ROUNDING >= target > rest + new[stat] + ROUNDING:
                return Decision(Verdict.SELL, RejectionReason.BELOW_TARGET, stat, rest + new[stat], target)
        return None

    @property
    def _is_smart(self) -> bool:
        return self._profile.judge is Judge.RULES and self._profile.smart

    @property
    def _targets(self) -> dict[str, float]:
        return {stat: most for stat, most in self._profile.targets.items() if stat in self._profile.selected_stat_ids}

    @staticmethod
    def _judge_by_rarity(offered: ItemInfo | None, worn: ItemInfo | None) -> Decision | None:
        """A higher age always wins. Between equals, or if one is unknown, the rest decides."""
        if offered is None or worn is None or offered.age_index == worn.age_index:
            return None
        ages = AGES[offered.age_index].name, AGES[worn.age_index].name
        if offered.age_index > worn.age_index:
            return Decision(Verdict.EQUIP, ages=ages)
        return Decision(Verdict.SELL, RejectionReason.LOWER_RARITY, ages=ages)

    def _judge_by_perfection(
        self, candidate: Item, equipped: Item | None, info: ItemInfo | None
    ) -> Decision | None:
        """Between two of one age with the same substats, the better rolls win, whatever else is asked.

        In smart mode only if both are worth the same: what is ticked, and what is short, goes first.
        Otherwise a better roll of something unwanted could win, and items could take turns for ever.
        """
        if equipped is None or not equipped.is_readable or not candidate.substats:
            return None
        kinds = [sorted(substat.stat_id for substat in item.substats) for item in (candidate, equipped)]
        worn = find_item(equipped.name)
        if kinds[0] != kinds[1] or info is None or worn is None or info.age_index != worn.age_index:
            return None
        if self._is_smart:
            others = self._others(equipped, _slot(equipped, info))
            if abs(self._wanted(candidate, others) - self._wanted(equipped, others)) > 1e-9:
                return None
        rolled, before = self.quality(candidate), self.quality(equipped)
        # With the same rolls on a stronger item, the build has something to say.
        stronger = candidate.damage >= equipped.damage and candidate.health >= equipped.health and (
            candidate.damage + candidate.health > equipped.damage + equipped.health
        )
        if self._profile.judge is Judge.BUILD and rolled == before and stronger:
            return None
        if rolled > before:
            return Decision(Verdict.EQUIP, value=rolled, threshold=before)
        return Decision(Verdict.SELL, RejectionReason.NOT_AN_UPGRADE, value=rolled, threshold=before)

    def _note_worn(self, candidate: Item, equipped: Item | None) -> None:
        """The worn item on screen is newer than any scan of its slot, or the first there is."""
        if equipped is None or not equipped.is_readable:
            return
        slot = _slot(equipped, find_item(candidate.name))
        if slot is not None:
            self._profile = replace(self._profile, gear={**self._profile.gear, slot: _amounts(equipped)})

    def commit(self, candidate: Item, equipped: Item | None) -> BuildStats | None:
        """Carry an equip that really happened into the build the next item is judged with."""
        slot = _slot(equipped, find_item(candidate.name))
        if slot is not None:
            self._profile = replace(self._profile, gear={**self._profile.gear, slot: _amounts(candidate)})
        if self._profile.build is None:
            return None
        try:
            build = self._swapped(candidate, equipped, find_item(candidate.name))
        except ValueError:
            return None
        self._profile = replace(self._profile, build=build)
        return build

    def _roll(self, substat) -> float:
        definition = self._catalog.get(substat.stat_id)
        return 100.0 * definition.magnitude(substat.value) / definition.max_value

    def _judge_by_rules(self, candidate: Item, equipped: Item | None) -> Decision:
        if not candidate.substats:
            return Decision(Verdict.SELL, RejectionReason.NO_SUBSTATS)
        if self._profile.smart:
            return self._check_upgrade(
                candidate, equipped, self._others(equipped, _slot(equipped, find_item(candidate.name)))
            )

        failures = [
            failure
            for substat in candidate.substats
            if (failure := self._check_substat(substat)) is not None
        ]
        allowed = 0 if self._profile.require_all else len(candidate.substats) - 1
        if len(failures) > allowed:
            # The near miss says more than the substat nobody asked for.
            unselected = [f for f in failures if f.reason is RejectionReason.UNSELECTED_SUBSTAT]
            return unselected[0] if unselected and self._profile.require_all else failures[-1]
        return self._check_upgrade(candidate, equipped)

    def _check_substat(self, substat) -> Decision | None:
        if substat.stat_id not in self._profile.selected_stat_ids:
            return Decision(Verdict.SELL, RejectionReason.UNSELECTED_SUBSTAT, substat.stat_id)
        definition = self._catalog.get(substat.stat_id)
        if definition.meets(substat.value, self._profile.perfection):
            return None
        return Decision(
            Verdict.SELL,
            RejectionReason.BELOW_PERFECTION,
            substat.stat_id,
            substat.magnitude,
            definition.threshold(self._profile.perfection),
        )

    def _check_upgrade(
        self, candidate: Item, equipped: Item | None, others: Mapping[str, float] | None = None
    ) -> Decision:
        """Clearing the threshold is not the same as being an improvement.

        Without this an item can pass every rule the profile asks for and still be a downgrade
        on what it replaces, which is a swap nobody wanted. Only the substats the player asked
        for count on either side: a perfect roll of something unwanted is worth nothing.
        """
        if equipped is None:
            return Decision(Verdict.EQUIP)
        if not equipped.is_readable:
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)

        rolled, worn = self._wanted(candidate, others), self._wanted(equipped, others)
        if rolled <= worn:
            return Decision(
                Verdict.SELL, RejectionReason.NOT_AN_UPGRADE, value=rolled, threshold=worn
            )
        return Decision(Verdict.EQUIP, value=rolled, threshold=worn)

    def _wanted(self, item: Item, others: Mapping[str, float] | None) -> float:
        """The wanted rolls together. With ``others`` only what is still short of a target counts there,
        but that counts double."""
        targets, total = self._targets if others is not None else {}, 0.0
        for substat in item.substats:
            if substat.stat_id not in self._profile.selected_stat_ids:
                continue
            roll = self._roll(substat)
            if substat.stat_id in targets:
                short = max(0.0, targets[substat.stat_id] - others.get(substat.stat_id, 0.0))
                roll *= SHORT_WEIGHT * min(1.0, short / substat.magnitude) if substat.magnitude else 0.0
            total += roll
        return total / 2

    def _judge_by_build(
        self, candidate: Item, equipped: Item | None, info: ItemInfo | None
    ) -> Decision:
        if equipped is not None and not equipped.is_readable:
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)
        if any(item is not None and not (item.damage or item.health) for item in (candidate, equipped)):
            return Decision(Verdict.HOLD, RejectionReason.UNREADABLE)
        try:
            after = self._swapped(candidate, equipped, info)
        except ValueError:
            return Decision(Verdict.HOLD, RejectionReason.BUILD_MISMATCH)

        before = self._score(self._profile.build)
        gain = 100.0 * (self._score(after) / before - 1.0)
        if gain < self._profile.minimum_gain:
            return Decision(Verdict.SELL, RejectionReason.TOO_SMALL_A_GAIN, gain=gain)
        loss = self._loss(after)
        if loss > gain:
            return Decision(Verdict.SELL, RejectionReason.COSTS_MORE, gain=gain, value=loss)
        return Decision(Verdict.EQUIP, gain=gain)

    def _swapped(
        self, candidate: Item, equipped: Item | None, info: ItemInfo | None
    ) -> BuildStats:
        is_weapon = _is_weapon(candidate, equipped, info)
        return swap(
            self._profile.build,
            (equipped.damage, equipped.health) if equipped is not None else (0.0, 0.0),
            {s.stat_id: s.magnitude for s in equipped.substats} if equipped is not None else {},
            (candidate.damage, candidate.health),
            {s.stat_id: s.magnitude for s in candidate.substats},
            is_ranged=candidate.ranged_marked if is_weapon else None,
            windup=info.windup if is_weapon and info is not None else None,
        )

    def _loss(self, after: BuildStats) -> float:
        """What is lost of the side that the goal leaves out, in percent."""
        if self._profile.goal is Goal.BALANCED:
            return 0.0
        other = Goal.SURVIVAL if self._profile.goal is Goal.DAMAGE else Goal.DAMAGE
        return 100.0 * (1.0 - self._score(after, other) / self._score(self._profile.build, other))

    def _score(self, build: BuildStats, goal: Goal | None = None) -> float:
        goal = goal or self._profile.goal
        figures = estimate(build)
        survival = figures.effective_health + figures.hps * FIGHT_SECONDS
        if goal is Goal.DAMAGE:
            return figures.dps
        if goal is Goal.SURVIVAL:
            return survival
        return math.sqrt(figures.dps * survival)

    def _check_weapon_type(
        self, candidate: Item, equipped: Item | None, info: ItemInfo | None
    ) -> Decision | None:
        preference = self._profile.weapon_preference
        if preference is WeaponPreference.ANY or not _is_weapon(candidate, equipped, info):
            return None
        if candidate.ranged_marked is (preference is WeaponPreference.RANGED):
            return None
        return Decision(Verdict.SELL, RejectionReason.WEAPON_TYPE_MISMATCH)


def _amounts(item: Item) -> Counter[str]:
    found: Counter[str] = Counter()
    for substat in item.substats:
        found[substat.stat_id] += substat.magnitude
    return found


def _slot(equipped: Item | None, info: ItemInfo | None) -> str | None:
    known = info or (find_item(equipped.name) if equipped is not None else None)
    return known.slot if known is not None else None


def _is_weapon(candidate: Item, equipped: Item | None, info: ItemInfo | None) -> bool:
    """The popup never names the slot. A ranged marker gives it away on either side, and the
    item list does for a melee weapon offered against another melee weapon."""
    if candidate.ranged_marked or (equipped is not None and equipped.ranged_marked):
        return True
    return info is not None and info.slot == "Weapon"
