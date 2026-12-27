"""Which build to go for. The account is one of a real player, put together from their screenshots."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from forge_master.domain.stats import StatCatalog
from forge_master.game.advisor import (
    MOST_STEPS,
    Advice,
    NotScanned,
    Plan,
    Step,
    TIE,
    Stopped,
    advise,
    changes,
    describe,
    scaled,
)
from forge_master.game.combat import BuildStats
from forge_master.game.presets import PRESETS
from forge_master.game.skills import Skill

MOST = {stat.id: stat.max_value for stat in StatCatalog.load()}


def worn(kind, slot, name="", damage=0.0, **rolls):
    substats = [SimpleNamespace(stat_id=stat, value=value) for stat, value in rolls.items()]
    return SimpleNamespace(kind=kind, name=name, slot=slot, damage=damage, substats=substats)


CARDS = [
    worn("item", "Helmet", critical_damage=68.4, lifesteal=16.3),
    worn("item", "Body", health_regen=3.62, lifesteal=4.64),
    worn("item", "Gloves", attack_speed=37.3, critical_damage=30),
    worn("item", "Belt", attack_speed=36.2, critical_chance=10.3),
    worn("item", "Necklace", double_chance=15.8, critical_damage=39.3),
    worn("item", "Ring", attack_speed=30.3, ranged_damage=6.15),
    worn("item", "Shoe", lifesteal=17.4, critical_chance=11.7),
    worn("item", "Weapon", "Ionic Blaster", 2e5),
    worn("pet", None, "Genie", attack_speed=33, double_chance=13.7),
    worn("mount", None, "Hover Disk", lifesteal=17.7, critical_damage=69.2),
]
BUILD = BuildStats(
    30.4e6, 276e6, True,
    {"ranged_damage": 6.15, "critical_chance": 22, "critical_damage": 261, "health_regen": 3.62,
     "lifesteal": 66.3, "double_chance": 47, "attack_speed": 155},
    skills=(Skill("Bomb", 2.2e6), Skill("Meteorite", 3.1e6)),
)
EXTRAS = {"move_speed": 55.0, "nth_attack": 220.0}


def advice(own, other, is_ranged=True):
    def plan(start, *strengths):
        return Plan(start, tuple(Step("Ring", "block_chance", "lifesteal", 10.0, s) for s in strengths))

    plans = plan(*own), plan(*other)
    return Advice(is_ranged, "Hard 2-14", *(plans if is_ranged else plans[::-1]), {"block_chance": 3})


def test_the_account_is_described_from_the_scan():
    account = describe(BUILD, CARDS, MOST, EXTRAS)
    assert (account["weapon"], account["weaponDamage"], account["mount"]) == ("Ionic Blaster", 2e5, "Hover Disk")
    assert (account["moveSpeed"], account["nthAttack"]) == (55.0, 220.0)
    assert {roll["piece"] for roll in account["rolls"] if roll["fixed"]} == {"pet 8", "mount 9"}
    assert 0.4 <= account["quality"] <= 0.8


@pytest.mark.parametrize("build, cards", [(None, CARDS), (BUILD, []), (BUILD, CARDS[-2:])])
def test_without_the_card_or_the_items_there_is_no_advice(build, cards):
    with pytest.raises(NotScanned):
        describe(build, cards, MOST, {})


@pytest.mark.parametrize("own, other, after, ranged", [
    ((1.0, 1.1, 1.2), (0.8, 0.9, 1.0), None, True),
    ((1.0, 1.1, 1.2), (0.9, 1.1, 1.24), None, True),  # ahead, but by no more than the noise
    ((1.0, 1.05, 1.1), (0.9, 1.0, 1.2), 2, True),
    ((1.0, 1.05), (1.1, 1.2), 0, False),
    ((1.0,), (0.8, 1.02, 1.3), 1, True),  # nothing to gain with the kind in hand
])
def test_when_to_switch(own, other, after, ranged):
    found = advice(own, other)
    assert (found.switch_after, found.go_ranged) == (after, ranged)
    mirrored = advice(own, other, is_ranged=False)
    assert (mirrored.switch_after, mirrored.go_ranged) == (after, not ranged)


def test_what_to_look_for_and_what_the_build_ends_up_with():
    found = advice((1.0, 1.1), (0.8, 0.9))
    assert found.target(True) == {"block_chance": 2, "lifesteal": 1}
    assert found.wanted() == {"lifesteal"}  # not what is being replaced
    assert Advice.from_dict(json.loads(json.dumps(found.to_dict()))) == found


def test_the_battles_of_a_real_account():
    seen = []
    found = advise(describe(BUILD, CARDS, MOST, EXTRAS), lambda done, total: seen.append((done, total)))
    assert found.stage.startswith("Hard 2-")
    assert found.ranged.start == pytest.approx(1.0, abs=0.03)
    for plan in (found.ranged, found.melee):
        strengths = [plan.start, *(step.strength for step in plan.steps)]
        assert plan.steps and strengths == sorted(strengths)
        assert {step.piece for step in plan.steps} <= {card.slot for card in CARDS if card.slot}
    assert all(step.new != "melee_damage" for step in found.ranged.steps)
    assert found.melee.start < found.ranged.start
    assert seen[-1] == (4 * MOST_STEPS, 4 * MOST_STEPS)
    for plan, ranged in ((found.ranged, True), (found.melee, False)):
        preset = next(preset for preset in PRESETS if preset.key == plan.site.key)
        assert preset.is_ranged == ranged and plan.site.missing > 0
        if plan.follows_site:
            assert plan.best * TIE >= plan.site.tried and {step.new for step in plan.steps} <= set(preset.rolls)
        else:
            assert plan.best > plan.site.reached * TIE


def test_a_build_of_the_website_is_scaled_to_the_account():
    rolls = describe(BUILD, CARDS, MOST, EXTRAS)["rolls"]
    forged, pieces = [roll for roll in rolls if not roll["fixed"]], 7
    for preset in PRESETS:
        aim = scaled(preset, rolls)
        assert sum(aim.values()) == len(forged) and max(aim.values()) <= pieces and set(aim) <= set(preset.rolls)
    # What the pets and the mount bring does not have to be forged.
    healing = next(preset for preset in PRESETS if preset.key == "hpsRanged1")
    more = [*rolls, *({"piece": "pet 1", "stat": "lifesteal", "value": 10.0, "fixed": True} for _ in range(4))]
    assert scaled(healing, more).get("lifesteal", 0) < scaled(healing, rolls)["lifesteal"]
    assert changes(scaled(healing, rolls), rolls) < len(forged)


def test_it_can_be_stopped():
    with pytest.raises(Stopped):
        advise(describe(BUILD, CARDS, MOST, EXTRAS), stopped=lambda: True)
