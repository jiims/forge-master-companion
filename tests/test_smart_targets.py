"""Targets in smart mode: what is short counts, what is reached does not, and is not given up. And which mount to wear."""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from forge_master.bot.scanner import ListScanned
from forge_master.domain.card import Card
from forge_master.domain.decision import DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import UNITS, Profile, ProfileError
from forge_master.domain.stats import StatCatalog

CATALOG = StatCatalog.load()
WANTED = frozenset({"critical_chance", "critical_damage", "double_chance", "damage", "attack_speed", "lifesteal"})
# What a player wore on 25 December, with 78.5% lifesteal in all.
GEAR = {
    "Helmet": {"double_chance": 14.1, "attack_speed": 16.5}, "Body": {"block_chance": 2.9, "lifesteal": 19.7},
    "Gloves": {"attack_speed": 3.0, "critical_chance": 11.6}, "Necklace": {"critical_damage": 55.9, "double_chance": 14.1},
    "Ring": {"critical_damage": 71.3, "attack_speed": 29.0}, "Weapon": {"critical_damage": 55.6, "lifesteal": 14.2},
    "Shoe": {"lifesteal": 16.6, "critical_damage": 68.6}, "Belt": {"critical_chance": 8.37, "attack_speed": 39.1},
    UNITS: {"attack_speed": 33.0, "double_chance": 31.2, "critical_damage": 121.2, "lifesteal": 28.0},
}
SMART = Profile(WANTED, smart=True, gear=GEAR)
NAMES = {"Body": "[Multiverse] HoloArmor", "Helmet": "[Interstellar] Advanced Mech", "Shoe": "[Interstellar] Hydraulic Feet"}


def item(slot, **rolls) -> Item:
    return Item(NAMES[slot], tuple(Substat(stat, value) for stat, value in rolls.items()), health=1e6)


def engine(targets, **changes) -> DecisionEngine:
    return DecisionEngine(CATALOG, replace(SMART, targets=targets, **changes))


def judged(slot, new, targets, **changes):
    judge = engine(targets, **changes)
    return judge.evaluate(item(slot, **new), item(slot, **judge.profile.gear[slot]))


def test_a_poor_roll_of_what_is_short_does_not_beat_two_good_ones() -> None:
    assert not judged("Helmet", {"critical_chance": 2.3, "skill_damage": 17.8}, {"critical_chance": 60}).is_equip
    assert judged("Helmet", {"critical_chance": 11, "critical_damage": 10}, {"critical_chance": 60}).is_equip
    assert not judged("Helmet", {"critical_chance": 11, "critical_damage": 10}, {}).is_equip


def test_once_it_is_hit_the_others_are_looked_for() -> None:
    other = {"attack_speed": 12, "critical_damage": 20}
    # 78.5% lifesteal now, 58.8% without the body armour.
    assert not judged("Body", other, {}).is_equip
    assert judged("Body", other, {"lifesteal": 50}).is_equip
    # More of it is worth nothing, not even a perfect roll.
    assert not judged("Helmet", {"lifesteal": 20, "damage": 1}, {"lifesteal": 50}).is_equip


def test_what_was_hit_is_not_given_up_again() -> None:
    perfect = {"attack_speed": 40, "critical_damage": 80}
    decision = judged("Body", perfect, {"lifesteal": 70})
    assert decision.verdict is Verdict.SELL and decision.reason is RejectionReason.BELOW_TARGET
    assert (decision.stat_id, round(decision.value, 1), decision.threshold) == ("lifesteal", 58.8, 70)
    # Unless the new one has enough of it as well.
    assert judged("Body", {"lifesteal": 12, "critical_damage": 40}, {"lifesteal": 70}).is_equip
    assert judged("Body", {"lifesteal": 5, "critical_damage": 80}, {"lifesteal": 70}).reason is RejectionReason.BELOW_TARGET


def test_every_item_put_on_is_counted_for_the_next() -> None:
    judge, other = engine({"lifesteal": 50}), {"attack_speed": 30, "critical_damage": 75}
    kept = []
    for slot in ("Body", "Shoe"):
        new, worn = item(slot, **other), item(slot, **GEAR[slot])
        decision = judge.evaluate(new, worn)
        kept.append(decision.is_equip)
        if decision.is_equip:
            judge.commit(new, worn)
    # Without both of them only 42.2% would be left.
    assert kept == [True, False]


def test_rarity_goes_before_the_targets_while_it_is_on() -> None:
    worn, new = item("Shoe", lifesteal=16.6), Item("[Multiverse] Ethereal Socks", (Substat("damage", 3),), health=1e6)
    judge = lambda on: engine({"lifesteal": 78}, rarity_first=on).evaluate(new, worn)
    assert judge(True).is_equip
    assert not judge(False).is_equip


def test_targets_are_saved_and_those_of_before_are_left_behind() -> None:
    profile = replace(SMART, targets={"lifesteal": 50.0}, gear={})
    raw = profile.to_dict()
    assert Profile.from_dict(raw) == profile
    del raw["targets_are_ceilings"]
    old = Profile.from_dict(raw | {"targets": {"lifesteal": [50, None]}, "minimum_gain": 1.0})
    assert not old.targets and old.minimum_gain == 3.0
    with pytest.raises(ProfileError):
        replace(SMART, targets={"luck": 5}).validate(CATALOG)


def piece(slot, **rolls) -> Card:
    return Card("item", slot, "Space", tuple(Substat(s, v) for s, v in rolls.items()), 1, 1, slot, True)


def test_the_equip_helper_adds_up_and_keeps_the_targets(window, tmp_path) -> None:
    for card in (piece("Body", lifesteal=19.7), piece("Shoe", lifesteal=16.6), mount("Disk", equipped=True, lifesteal=17.7)):
        window._progress.collection.add(card)
    assert window._goal_cells["lifesteal"].isHidden()
    window._checkboxes["lifesteal"].setChecked(True)
    assert not window._goal_cells["lifesteal"].isHidden() and window._goal_now["lifesteal"].text() == "now 54.0%"
    window._targets["lifesteal"].setValue(50)
    assert window._goal_now["lifesteal"].text() == "now 54.0% ✓"
    profile = window._current_profile()
    assert profile.targets == {"lifesteal": 50} and profile.gear[UNITS] == {"lifesteal": 17.7}
    window._store_profile()
    window._targets["lifesteal"].setValue(0)
    window._load_profile()
    assert window._current_profile().targets == {"lifesteal": 50} == Profile.load(tmp_path / "profile.json").targets


def mount(name, tier="Mythic", equipped=False, damage=1e6, **rolls) -> Card:
    return Card("mount", name, tier, tuple(Substat(s, v) for s, v in rolls.items()), damage, 1e6, None, equipped)


def test_the_advice_names_the_mount_to_equip_and_forgets_sold_ones(window) -> None:
    window._checkboxes["critical_chance"].setChecked(True)
    disk, dragon = mount("Hover Disk", equipped=True, lifesteal=18, damage=9e6), mount("Dragon", critical_chance=11)
    window._progress.collection.add(disk)
    window._show_progress()
    assert "Scan my mounts" in window._units_page._summary.text()
    window._on_scan_event(ListScanned("mount", (disk, dragon)))
    text = re.sub("<[^>]+>", "", window._units_page._summary.text())  # the rolls are in colour
    assert "equip Dragon (Critical Chance 11%) instead of Hover Disk (Lifesteal 18%)" in text and "Level up" in text
    window._on_scan_event(ListScanned("mount", (disk,)))
    assert window._progress.collection.mounts == [disk]


def test_the_page_grows_and_shrinks_with_the_targets(window) -> None:
    from PySide6.QtWidgets import QApplication

    window.resize(1280, 880)
    window.show()
    heights = []
    for ticked in (True, False, True):
        for made in window._checkboxes.values():
            made.setChecked(ticked)
        for _ in range(5):
            QApplication.processEvents()
        page = window._criteria_group
        heights.append(page.height())
        assert page.height() >= page.heightForWidth(page.width())
    assert heights[0] == heights[2] > heights[1]


def test_the_same_substats_are_weighed_by_what_is_ticked() -> None:
    ticked = {"require_all": False, "selected_stat_ids": frozenset({"damage"}), "gear": {"Helmet": {"damage": 10, "health": 1}}}
    assert not judged("Helmet", {"damage": 5, "health": 15}, {}, **ticked).is_equip
    assert judged("Helmet", {"damage": 11, "health": 1}, {}, **ticked).is_equip
    assert judged("Helmet", {"damage": 10, "health": 9}, {}, **ticked).is_equip  # a tie goes to the better rolls
    short = {"Helmet": {"lifesteal": 2, "critical_damage": 70}}
    assert judged("Helmet", {"lifesteal": 14, "critical_damage": 10}, {"lifesteal": 30}, gear=short).is_equip


def test_both_substats_have_to_be_ticked_if_the_player_says_so() -> None:
    """A swap of 25 December: the helmet had Health, which was not ticked."""
    worn = {"Helmet": {"critical_chance": 3, "damage": 3}}
    robo = {"health": 2.97, "double_chance": 16.1}
    assert judged("Helmet", robo, {}, gear=worn, require_all=False).is_equip
    decision = judged("Helmet", robo, {"double_chance": 90}, gear=worn, require_all=True)
    assert (decision.verdict, decision.reason, decision.stat_id) == (
        Verdict.SELL, RejectionReason.UNSELECTED_SUBSTAT, "health")
    assert judged("Helmet", {"lifesteal": 6, "double_chance": 16.1}, {}, gear=worn, require_all=True).is_equip


@pytest.mark.parametrize("smart", [True, False])
def test_better_rolls_of_the_same_two_only_count_if_they_are_ticked(smart) -> None:
    def better(worn, new, **changes):
        return judged("Helmet", new, {}, gear={"Helmet": worn}, smart=smart, perfection=90.0, **changes)

    health, robo = {"health": 2, "double_chance": 10}, {"health": 2.97, "double_chance": 16.1}
    assert better(health, robo, require_all=True).stat_id == "health"
    assert better(health, robo, require_all=False).is_equip
    assert better({"lifesteal": 5, "damage": 4}, {"lifesteal": 6, "damage": 5}, require_all=True).is_equip
    # Two that nobody wants are never put on for their rolls.
    unwanted = {"health": 2, "block_chance": 1}, {"health": 9, "block_chance": 4}
    assert not better(*unwanted, require_all=False).is_equip
