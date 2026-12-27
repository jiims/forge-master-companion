"""A part that Best build names is only replaced for the substat it names, as Jim asked."""

from __future__ import annotations

from dataclasses import replace

import pytest

from forge_master.domain.decision import DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Judge, Profile
from forge_master.domain.stats import StatCatalog
from forge_master.domain.swaps import Swap, from_steps, missing
from forge_master.game.advisor import Step
from forge_master.game.items import AGES, ITEMS

BODY = Swap("Body", "block_chance", "critical_chance")
CATALOG = StatCatalog.load()


def named(slot, age):
    return next(info.name for info in ITEMS if info.slot == slot and info.age_index == age)


def item(name, **stats):
    best = {stat: CATALOG.get(stat).max_value * share for stat, share in stats.items()}
    return Item(name, tuple(Substat(stat, value) for stat, value in best.items()), False)


def judge(offered, worn, **changes):
    wanted = frozenset({"critical_chance", "lifesteal", "attack_speed"})
    options = {"perfection": 50.0, "swaps": (BODY,), "require_all": False} | changes
    return DecisionEngine(CATALOG, Profile(wanted, **options)).evaluate(offered, worn)


WORN = item(named("Body", 5), block_chance=0.9, lifesteal=0.6)


@pytest.mark.parametrize("rarity_first", [True, False])
def test_the_body_waits_for_its_own_substat(rarity_first) -> None:
    same_age = named("Body", 5)
    better_but_not_it = item(same_age, attack_speed=1.0, lifesteal=1.0)
    decision = judge(better_but_not_it, WORN, rarity_first=rarity_first)
    assert (decision.verdict, decision.reason, decision.swap) == (Verdict.SELL, RejectionReason.NOT_THE_SWAP, BODY)
    still_block = item(same_age, critical_chance=1.0, block_chance=1.0)
    assert judge(still_block, WORN, rarity_first=rarity_first).reason is RejectionReason.NOT_THE_SWAP
    assert judge(item(same_age, critical_chance=0.9, lifesteal=0.9), WORN, rarity_first=rarity_first).is_equip


def test_a_higher_age_does_not_get_around_it() -> None:
    higher = named("Body", 6)
    assert judge(item(higher, attack_speed=1.0, lifesteal=1.0), WORN).reason is RejectionReason.NOT_THE_SWAP
    assert judge(item(higher, critical_chance=0.3, lifesteal=0.3), WORN).is_equip


def test_other_parts_are_judged_as_before_and_a_made_swap_is_kept() -> None:
    gloves = item(named("Gloves", 5), block_chance=0.9, lifesteal=0.5)
    assert judge(item(named("Gloves", 5), attack_speed=1.0, lifesteal=1.0), gloves).is_equip
    made = item(named("Body", 5), critical_chance=0.6, lifesteal=0.6)
    assert judge(item(named("Body", 6), attack_speed=1.0, lifesteal=1.0), made).reason is RejectionReason.NOT_THE_SWAP
    assert judge(item(named("Body", 5), critical_chance=1.0, attack_speed=1.0), made).is_equip


def test_two_swaps_of_one_part_are_made_one_after_the_other() -> None:
    both = (BODY, Swap("Body", "health_regen", "lifesteal"))
    worn = {"block_chance", "health_regen"}
    assert missing(both, {"critical_chance", "health_regen"}, worn) is None
    assert missing(both, {"attack_speed", "damage"}, worn) == BODY
    assert missing(both, {"block_chance", "lifesteal"}, {"critical_chance", "health_regen"}) == BODY
    assert missing(both, {"critical_chance", "lifesteal"}, {"critical_chance", "health_regen"}) is None


def test_swaps_are_kept_with_the_profile(tmp_path) -> None:
    steps = [Step("Body", "block_chance", "critical_chance", 9.0, 1.1)] * 2
    profile = replace(Profile(frozenset({"lifesteal"})), swaps=from_steps(steps))
    assert profile.swaps == (BODY,)
    profile.save(tmp_path / "p.json")
    assert Profile.load(tmp_path / "p.json") == profile
    old = profile.to_dict()
    del old["swaps"]
    assert Profile.from_dict(old).swaps == () and Profile.from_dict(old).judge is Judge.RULES
