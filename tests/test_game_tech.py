"""Reference values come from running the site's TypeScript with tsx on config 2026_12_21_11_23.

MID, FRESH and LATE were priced with techUpgradeCostAndDuration and calculateTechBonuses of
utils/techOptimizer.ts; the build around TOTAL is calculateStats of utils/statEngine.ts, run once
with MID and once more per upgraded node (forge ascension 1, melee weapon, no skins, no skills).
"""

from __future__ import annotations

import pytest

from forge_master.game.combat import BuildStats
from forge_master.game.tech import (
    GOALS,
    NODES,
    BuildContext,
    available,
    bonuses,
    levels_from_completed_tiers,
    other_available,
    recommend,
)


def finished(forge: int, power: int, skills: int) -> dict[str, dict[int, int]]:
    counts = {"Forge": forge, "Power": power, "SkillsPetTech": skills}
    return {tree: levels_from_completed_tiers(tree, tiers) for tree, tiers in counts.items()}


FRESH = finished(0, 0, 0)
LATE = finished(5, 5, 5)
MID = finished(2, 2, 3)
MID["Power"] |= {40: 3, 41: 1}
MID["SkillsPetTech"] |= {51: 4}

TOTAL = (12182662.84223466, 62489187.79733212)
UPGRADED = {
    ("Power", 40): (12264636.75592349, 62489187.79733212),
    ("Power", 41): (12182662.84223466, 62804634.97493847),
    ("Power", 42): (12224651.134531902, 62489187.79733212),
}
# Main stats as the popups print them: with forge ascension (x50) and the melee x1.6.
BUILD = BuildContext(
    items={
        "Weapon": (46415.34 * 50 * 1.6, 0),
        "Gloves": (36228 * 50, 0),
        "Necklace": (13485 * 50, 0),
        "Ring": (45094 * 50, 0),
        "Helmet": (0, 342085 * 50),
        "Body": (0, 97660 * 50),
        "Belt": (0, 320146 * 50),
        "Shoe": (0, 301592 * 50),
    },
    pets=[(13012, 312281), (36048, 96127), (529, 12698)],
    mount=(256324, 2050589),
    stats=BuildStats(*TOTAL, False, {"damage": 14, "melee_damage": 22, "health": 12.5}),
)


@pytest.mark.parametrize(
    ("levels", "expected"),
    [
        (
            FRESH,
            [
                ("Forge", 0, 0, 30, 300),
                ("Forge", 1, 0, 30, 300),
                ("Power", 0, 0, 30, 300),
                ("Power", 1, 0, 30, 300),
                ("SkillsPetTech", 0, 0, 30, 300),
            ],
        ),
        (
            MID,
            [
                ("Forge", 20, 0, 608, 52800),
                ("Forge", 21, 0, 608, 52800),
                ("Power", 40, 3, 948, 70276.704),
                ("Power", 41, 1, 705, 58080.113),
                ("Power", 42, 0, 608, 52800),
                ("Power", 43, 0, 608, 52800),
                ("SkillsPetTech", 51, 4, 2310, 124499.431),
                ("SkillsPetTech", 52, 0, 1276, 85034.659),
            ],
        ),
        (
            LATE,
            [
                ("Forge", 50, 0, 7500, 194091.5),
                ("Forge", 51, 0, 7500, 194091.5),
                ("Power", 100, 0, 7500, 194091.5),
                ("Power", 101, 0, 7500, 194091.5),
                ("SkillsPetTech", 85, 0, 7500, 194091.5),
            ],
        ),
    ],
)
def test_available_upgrades_and_prices_match_the_site(levels, expected) -> None:
    found = [(u.node.tree, u.node.id, u.from_level, u.potions, u.seconds) for u in available(levels)]
    assert found == expected


def test_whole_tree_totals_match_the_site() -> None:
    totals = {
        tree: tuple(
            sum(getattr(level, key) for node in nodes.values() for level in node.levels)
            for key in ("potions", "seconds")
        )
        for tree, nodes in NODES.items()
    }
    assert totals == {
        "Forge": (1178008, 45795794),
        "Power": (2115440, 89875518),
        "SkillsPetTech": (2723674, 96893808),
    }


def test_bonuses_match_the_site() -> None:
    found = bonuses(MID)
    for node_type, value in {
        "ForgeTimerSpeed": 0.2,
        "AutoForge": 3,
        "FreeForgeChance": 0.1,
        "MaxOfflineReward": 1.6,
        "WeaponBonus": 0.26,
        "HelmetBonus": 0.22,
        "WeaponLevelUp": 20,
        "TechResearchTimer": 0.76,
        "TechNodeUpgradeCost": 0.3,
        "CommonEggTimer": 1.5,
    }.items():
        assert found[node_type] == pytest.approx(value), node_type
    assert "HeroicEggTimer" not in found


def test_node_text() -> None:
    assert (NODES["Power"][102].name, NODES["Power"][102].effect) == ("Glove Bonus VI", "+2% gloves damage")
    assert NODES["Forge"][5].name == "Auto Forge I" and NODES["Forge"][5].max_level == 1
    # The last tier of the late egg timers is worth more than the others.
    assert NODES["SkillsPetTech"][100].effect == "+60% hatching speed of Eternal eggs"
    assert all("{" not in node.effect for nodes in NODES.values() for node in nodes.values())


@pytest.mark.parametrize(("goal", "index"), [("damage", 0), ("survival", 1)])
def test_gains_match_the_site(goal, index) -> None:
    found = {(r.node.tree, r.node.id): r for r in recommend(MID, goal, BUILD)}
    checked = 0
    for key, after in UPGRADED.items():
        gain = (after[index] / TOTAL[index] - 1) * 100
        if gain > 0:
            assert found[key].gain_percent == pytest.approx(gain, rel=1e-4)
            assert not found[key].rough
            checked += 1
    assert checked


def test_balanced_combines_damage_and_health() -> None:
    [helmet] = [r for r in recommend(MID, "balanced", BUILD) if r.node.id == 41]
    assert helmet.gain_percent == pytest.approx(((62804634.97 / TOTAL[1]) ** 0.5 - 1) * 100, rel=1e-4)


def test_a_stronger_item_moves_its_node_up() -> None:
    def first(items) -> str:
        return recommend(LATE, "damage", BuildContext(items=items, pets=[], mount=(0, 0)))[0].node.type

    ring = {"Weapon": (10, 0), "Gloves": (10, 0), "Necklace": (10, 0), "Ring": (1000, 0)}
    options = recommend(LATE, "damage", BuildContext(items=ring, pets=[], mount=(0, 0)))
    assert first(ring | {"Weapon": (1000, 0)}) == "WeaponBonus"
    assert options[0].unlocks.type == "RingBonus"


def test_ranking_order_and_paths() -> None:
    for goal in GOALS:
        ranked = recommend(MID, goal, BUILD)
        rates = [r.path_gain_percent / r.path_potions for r in ranked]
        assert rates == sorted(rates, reverse=True)
        rates = [r.path_gain_percent / r.path_seconds for r in recommend(MID, goal, BUILD, by="hours")]
        assert rates == sorted(rates, reverse=True)
        open_now = {(u.node.tree, u.node.id) for u in available(MID)}
        assert {(r.node.tree, r.node.id) for r in ranked} <= open_now

    timer = recommend(FRESH, "damage")[-1]
    assert (timer.node.type, timer.gain_percent, timer.rough) == ("TechResearchTimer", 0, True)
    # Research Timer, Skill Damage, both passives, Upgrade Cost, then the pet node.
    assert (timer.unlocks.name, timer.path_potions, timer.path_seconds) == ("Pet Bonus Damage I", 180, 1800)


def test_forging_goal() -> None:
    [cost] = [r for r in recommend(MID, "forging") if r.node.type == "ForgeUpgradeCost"]
    assert cost.gain_percent == pytest.approx((0.90 / 0.89 - 1) * 100)
    levels = {"Forge": levels_from_completed_tiers("Forge", 1) | {8: 0, 9: 0}}
    offline = [r for r in recommend(levels, "forging") if r.gain_percent]
    assert {r.node.type for r in offline} == {"CoinOfflineReward", "HammerOfflineReward"}
    assert all(r.rough for r in offline)


def test_incomparable_nodes_are_listed_without_a_score() -> None:
    others = {o.node.type: o for o in other_available(MID, "damage", BUILD)}
    assert "SkillDamage" in others and "WeaponBonus" not in others
    # 2310 potions / 124499.431 s at +76% speed; the next level makes it +80%.
    assert "64.8 days" in others["TechResearchTimer"].note

    passives = {"SkillsPetTech": {0: 5, 1: 5}}
    assert "SkillPassiveDamage" in {o.node.type for o in other_available(passives, "damage")}
    context = BuildContext(BUILD.items, BUILD.pets, BUILD.mount, (100000, 800000), BUILD.stats)
    assert "SkillPassiveDamage" not in {o.node.type for o in other_available(passives, "damage", context)}


def test_nothing_left() -> None:
    everything = finished(6, 6, 6)
    assert available(everything) == []
    assert all(recommend(everything, goal) == [] for goal in GOALS)


@pytest.mark.parametrize("levels", [{"Clan": {0: 1}}, {"Forge": {99: 1}}, {"Forge": {5: 2}}])
def test_bad_levels_are_rejected(levels) -> None:
    with pytest.raises(ValueError):
        available(levels)


def test_bad_arguments_are_rejected() -> None:
    with pytest.raises(ValueError):
        levels_from_completed_tiers("Forge", 7)
    with pytest.raises(ValueError):
        recommend({}, "speed")
    with pytest.raises(ValueError):
        BuildContext(items={"Boots": (1, 1)})
