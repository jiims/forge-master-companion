from __future__ import annotations

from dataclasses import replace

import pytest

from forge_master.domain.decision import DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Goal, Judge, Profile, ProfileError, WeaponPreference
from forge_master.domain.stats import StatCatalog
from forge_master.game.combat import BuildStats
from forge_master.game.items import find_item


@pytest.fixture(scope="module")
def catalog() -> StatCatalog:
    return StatCatalog.load()


def make_profile(
    stat_ids: set[str],
    perfection: float = 90.0,
    weapon_preference: WeaponPreference = WeaponPreference.ANY,
) -> Profile:
    return Profile(frozenset(stat_ids), perfection, weapon_preference)


def item(*substats: tuple[str, float], name: str = "Candidate", ranged: bool = False) -> Item:
    return Item(name, tuple(Substat(stat_id, value) for stat_id, value in substats), ranged)


def test_catalog_covers_every_substat(catalog: StatCatalog) -> None:
    assert len(catalog) == 13
    assert catalog.get("critical_chance").max_value == 12
    assert catalog.get("critical_damage").max_value == 80
    assert catalog.get("skill_cooldown").max_value == 7


def test_threshold_scales_with_perfection(catalog: StatCatalog) -> None:
    assert catalog.get("critical_chance").threshold(90.0) == pytest.approx(10.8)
    assert catalog.get("melee_damage").threshold(50.0) == pytest.approx(25.0)


def test_the_names_of_the_game_lead_to_the_substats(catalog: StatCatalog) -> None:
    aliases = catalog.aliases()
    assert aliases["critical chance"] == "critical_chance"
    assert aliases["attack speed"] == "attack_speed"
    assert aliases["lifesteal"] == "lifesteal"


def test_equips_when_both_substats_selected_and_above_threshold(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"lifesteal", "attack_speed"}, 90.0))
    decision = engine.evaluate(item(("lifesteal", 19.0), ("attack_speed", 38.0)))
    assert decision.verdict is Verdict.EQUIP


def test_sells_when_a_substat_is_not_selected(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"damage", "health"}, 50.0))
    decision = engine.evaluate(item(("damage", 15.0), ("critical_damage", 80.0)))
    assert decision.verdict is Verdict.SELL
    assert decision.reason is RejectionReason.UNSELECTED_SUBSTAT


def test_sells_when_one_substat_is_below_threshold(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"lifesteal", "attack_speed"}, 90.0))
    decision = engine.evaluate(item(("lifesteal", 19.0), ("attack_speed", 20.0)))
    assert decision.verdict is Verdict.SELL
    assert decision.reason is RejectionReason.BELOW_PERFECTION


def test_skill_cooldown_is_judged_by_magnitude(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"skill_cooldown", "health"}, 80.0))
    assert engine.evaluate(item(("skill_cooldown", -7.0), ("health", 13.0))).is_equip
    rejected = engine.evaluate(item(("skill_cooldown", -3.0), ("health", 13.0)))
    assert rejected.reason is RejectionReason.BELOW_PERFECTION


def test_ranged_preference_sells_unmarked_item_when_equipped_is_ranged(catalog: StatCatalog) -> None:
    engine = DecisionEngine(
        catalog, make_profile({"lifesteal", "attack_speed"}, 10.0, WeaponPreference.RANGED)
    )
    equipped = item(("lifesteal", 5.0), ("attack_speed", 5.0), name="Ray Gun", ranged=True)
    decision = engine.evaluate(item(("lifesteal", 19.0), ("attack_speed", 38.0)), equipped)
    assert decision.reason is RejectionReason.WEAPON_TYPE_MISMATCH


def test_ranged_preference_allows_non_weapon_slots(catalog: StatCatalog) -> None:
    engine = DecisionEngine(
        catalog, make_profile({"lifesteal", "attack_speed"}, 10.0, WeaponPreference.RANGED)
    )
    equipped = item(("lifesteal", 5.0), ("attack_speed", 5.0), name="Mobius Ring")
    assert engine.evaluate(item(("lifesteal", 19.0), ("attack_speed", 38.0)), equipped).is_equip


def test_melee_preference_sells_ranged_item(catalog: StatCatalog) -> None:
    engine = DecisionEngine(
        catalog, make_profile({"lifesteal", "attack_speed"}, 10.0, WeaponPreference.MELEE)
    )
    decision = engine.evaluate(item(("lifesteal", 19.0), ("attack_speed", 38.0), ranged=True))
    assert decision.reason is RejectionReason.WEAPON_TYPE_MISMATCH


def test_an_unreadable_item_is_held_not_sold(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"lifesteal", "attack_speed"}))
    decision = engine.evaluate(Item("?", (Substat("lifesteal", 19.0),), complete=False))
    assert decision.verdict is Verdict.HOLD
    assert decision.reason is RejectionReason.UNREADABLE


def test_profile_requires_a_substat(catalog: StatCatalog) -> None:
    with pytest.raises(ProfileError):
        make_profile(set()).validate(catalog)


def test_profile_rejects_unknown_substats(catalog: StatCatalog) -> None:
    with pytest.raises(ProfileError):
        DecisionEngine(catalog, make_profile({"lifesteal", "mana_regen"}))


def test_profile_round_trips_through_json(tmp_path, catalog: StatCatalog) -> None:
    profile = make_profile({"lifesteal", "attack_speed"}, 75.0, WeaponPreference.RANGED)
    path = tmp_path / "user_profile.json"
    profile.save(path)
    assert Profile.load(path) == profile


def test_quality_is_the_share_of_the_maximum_roll(catalog: StatCatalog) -> None:
    """Half of Critical Chance's 12 and half of Attack Speed's 40 are the same half a roll."""
    engine = DecisionEngine(catalog, make_profile({"critical_chance", "attack_speed"}))
    assert engine.quality(item(("critical_chance", 6.0), ("attack_speed", 20.0))) == pytest.approx(50.0)
    assert engine.quality(item(("critical_chance", 12.0), ("attack_speed", 40.0))) == pytest.approx(100.0)
    assert engine.quality(item(("skill_cooldown", -7.0), ("critical_chance", 12.0))) == pytest.approx(100.0)


def test_an_item_that_passes_every_rule_but_is_worse_is_sold(catalog: StatCatalog) -> None:
    """The whole point: clearing the bar is not the same as being an improvement."""
    engine = DecisionEngine(catalog, make_profile({"critical_chance", "attack_speed"}, 80.0))
    equipped = item(("critical_chance", 12.0), ("attack_speed", 40.0), name="Worn")
    candidate = item(("critical_chance", 10.0), ("attack_speed", 34.0))

    assert engine.evaluate(candidate).verdict is Verdict.EQUIP, "passes on its own merits"

    decision = engine.evaluate(candidate, equipped)
    assert decision.verdict is Verdict.SELL
    assert decision.reason is RejectionReason.NOT_AN_UPGRADE
    assert decision.value == pytest.approx(84.17, abs=0.01)
    assert decision.threshold == pytest.approx(100.0)


def test_a_better_roll_still_replaces_what_is_worn(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"critical_chance", "attack_speed"}, 80.0))
    equipped = item(("critical_chance", 10.0), ("attack_speed", 33.0), name="Worn")
    candidate = item(("critical_chance", 11.5), ("attack_speed", 38.0))
    decision = engine.evaluate(candidate, equipped)
    assert decision.verdict is Verdict.EQUIP
    assert decision.value > decision.threshold


def test_the_two_items_need_nothing_in_common_to_be_compared(catalog: StatCatalog) -> None:
    engine = DecisionEngine(
        catalog, make_profile({"critical_chance", "attack_speed", "lifesteal", "damage"}, 80.0)
    )
    equipped = item(("lifesteal", 19.0), ("damage", 14.5), name="Worn")
    candidate = item(("critical_chance", 10.0), ("attack_speed", 33.0))
    assert engine.evaluate(candidate, equipped).reason is RejectionReason.NOT_AN_UPGRADE


def test_an_identical_roll_is_not_worth_the_swap(catalog: StatCatalog) -> None:
    engine = DecisionEngine(catalog, make_profile({"critical_chance", "attack_speed"}, 80.0))
    worn = item(("critical_chance", 11.0), ("attack_speed", 36.0), name="Worn")
    assert engine.evaluate(item(("critical_chance", 11.0), ("attack_speed", 36.0)), worn).verdict is Verdict.SELL


def test_an_unreadable_equipped_item_does_not_block_the_swap(catalog: StatCatalog) -> None:
    """Nothing to compare against is not a reason to reject a roll that passed every rule."""
    engine = DecisionEngine(catalog, make_profile({"critical_chance", "attack_speed"}, 80.0))
    candidate = item(("critical_chance", 10.0), ("attack_speed", 34.0))
    for equipped in (None, item(name="Unreadable"), item(("critical_chance", 5.0), name="Half")):
        assert engine.evaluate(candidate, equipped).verdict is Verdict.EQUIP


def test_one_wanted_substat_is_enough_when_asked_for(catalog: StatCatalog) -> None:
    candidate = item(("lifesteal", 19.0), ("block_chance", 1.0))
    both = make_profile({"lifesteal", "attack_speed"})
    assert DecisionEngine(catalog, both).evaluate(candidate).verdict is Verdict.SELL
    either = replace(both, require_all=False)
    assert DecisionEngine(catalog, either).evaluate(candidate).verdict is Verdict.EQUIP


def test_perfect_rolls_of_unwanted_substats_do_not_block_an_upgrade(catalog: StatCatalog) -> None:
    worn = item(("block_chance", 5.0), ("health_regen", 4.0), name="Worn")
    candidate = item(("lifesteal", 18.5), ("attack_speed", 37.0))
    engine = DecisionEngine(catalog, make_profile({"lifesteal", "attack_speed"}))
    assert engine.evaluate(candidate, worn).verdict is Verdict.EQUIP


def test_locked_slots_are_never_replaced(catalog: StatCatalog) -> None:
    candidate = item(("lifesteal", 20.0), ("attack_speed", 40.0), name="[Interstellar] Rarium Ring")
    profile = replace(make_profile({"lifesteal", "attack_speed"}), locked_slots=frozenset({"Ring"}))
    decision = DecisionEngine(catalog, profile).evaluate(candidate)
    assert decision.reason is RejectionReason.LOCKED_SLOT
    unknown = replace(candidate, name="???")
    assert DecisionEngine(catalog, profile).evaluate(unknown).verdict is Verdict.HOLD


def build_profile(goal: Goal = Goal.DAMAGE) -> Profile:
    build = BuildStats(10e6, 80e6, True, {"attack_speed": 40, "lifesteal": 20, "damage": 10})
    return Profile(frozenset(), judge=Judge.BUILD, goal=goal, build=build)


def test_build_mode_weighs_the_main_stat_too(catalog: StatCatalog) -> None:
    worn = Item("Worn", (Substat("damage", 5.0),), damage=1e6)
    stronger = Item("New", (Substat("damage", 5.0),), damage=3e6)
    engine = DecisionEngine(catalog, build_profile())
    decision = engine.evaluate(stronger, worn)
    assert decision.verdict is Verdict.EQUIP and decision.gain > 15
    assert engine.evaluate(worn, stronger).verdict is not Verdict.EQUIP


def test_a_confirmed_equip_moves_the_build_on(catalog: StatCatalog) -> None:
    worn = Item("Worn", (Substat("damage", 5.0),), damage=1e6)
    new = Item("New", (Substat("lifesteal", 9.0),), damage=3e6)
    engine = DecisionEngine(catalog, build_profile())
    build = engine.commit(new, worn)
    assert build.substats["lifesteal"] == pytest.approx(29)
    assert build.substats["damage"] == pytest.approx(5)
    assert engine.profile.build == build


def test_build_mode_holds_when_the_numbers_cannot_be_right(catalog: StatCatalog) -> None:
    worn = Item("Worn", damage=99e6)
    decision = DecisionEngine(catalog, build_profile()).evaluate(Item("New", damage=1e6), worn)
    assert decision.reason is RejectionReason.BUILD_MISMATCH


def test_a_profile_survives_saving(tmp_path) -> None:
    profile = replace(build_profile(Goal.SURVIVAL), locked_slots=frozenset({"Weapon"}))
    profile.save(tmp_path / "profile.json")
    assert Profile.load(tmp_path / "profile.json") == profile


def test_a_higher_age_wins_whatever_the_substats() -> None:
    engine = DecisionEngine(StatCatalog.load(), Profile(frozenset({"lifesteal"}), 95.0))

    def item(name, *substats):
        return Item(name, tuple(substats), damage=1e6)

    ages = {info.age_index: name for name in ("Holy Gown", "Beard") if (info := find_item(name))}
    low, high = (ages[index] for index in sorted(ages))
    wanted = Substat("lifesteal", 20.0)
    up = engine.evaluate(item(high, Substat("health", 1.0)), item(low, wanted))
    assert up.verdict is Verdict.EQUIP and up.ages is not None
    down = engine.evaluate(item(low, wanted), item(high))
    assert (down.verdict, down.reason) == (Verdict.SELL, RejectionReason.LOWER_RARITY)
    # Between equals the substats decide, as they do when the rule is switched off.
    same = engine.evaluate(item(high, Substat("health", 1.0)), item(high, wanted))
    assert same.reason is RejectionReason.UNSELECTED_SUBSTAT
    plain = DecisionEngine(
        StatCatalog.load(), Profile(frozenset({"lifesteal"}), 95.0, rarity_first=False)
    )
    assert plain.evaluate(item(low, wanted), item(high)).verdict is Verdict.EQUIP


@pytest.mark.parametrize("judge", [Judge.RULES, Judge.BUILD])
def test_between_the_same_substats_the_higher_perfection_wins(judge) -> None:
    """Also below the perfection that is asked for. Where the player picks, they have to be ticked."""
    build = BuildStats(1e7, 1e8, True, {"critical_chance": 5.0})
    profile = Profile(frozenset({"lifesteal", "critical_chance"}), 90.0, judge=judge, build=build)
    engine = DecisionEngine(StatCatalog.load(), profile)

    def ring(first, second, name="[Interstellar] Rarium Ring"):
        return Item(name, (Substat("lifesteal", first), Substat("critical_chance", second)), damage=4e5)

    worn = Item(worn_name := ring(1, 1).name, tuple(reversed(ring(5.0, 6.0).substats)), damage=9e5)
    assert worn_name and engine.evaluate(ring(6.0, 6.0), worn).is_equip
    assert engine.evaluate(ring(5.0, 5.0), worn).reason is RejectionReason.NOT_AN_UPGRADE
    assert engine.evaluate(ring(5.0, 6.0), worn).reason is RejectionReason.NOT_AN_UPGRADE


@pytest.mark.parametrize("new, worn, better", [
    # The body armour of a player: neither roll was high enough on its own, and nothing of the old one was wanted.
    ({"attack_speed": 24.2, "critical_damage": 76.6}, {"block_chance": 2.9, "lifesteal": 19.7}, True),
    # The helmet that was swapped for 2.3% of something wanted.
    ({"critical_chance": 2.3, "skill_damage": 17.8}, {"double_chance": 14.1, "attack_speed": 16.5}, False),
    ({"lifesteal": 20, "block_chance": 5}, {"block_chance": 2.9, "health": 1}, False),
])
def test_smart_mode_wears_the_better_one_however_low_it_rolled(new, worn, better) -> None:
    wanted = frozenset({"critical_chance", "critical_damage", "double_chance", "damage", "attack_speed"})
    profile = Profile(wanted, 80.0, smart=True)
    items = [
        Item("[Multiverse] HoloArmor", tuple(Substat(*roll) for roll in rolls.items()), health=9e6)
        for rolls in (new, worn)
    ]
    assert DecisionEngine(StatCatalog.load(), profile).evaluate(*items).is_equip is better
    assert not DecisionEngine(StatCatalog.load(), replace(profile, smart=False)).evaluate(*items).is_equip


def test_smart_mode_is_on_in_files_from_before_it() -> None:
    raw = Profile(frozenset({"lifesteal"})).to_dict()
    assert not Profile.from_dict(raw).smart
    del raw["smart"]
    assert Profile.from_dict(raw).smart
