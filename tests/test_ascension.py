"""When to ascend. The account is one of a real player, from their screenshots of 24 December 2026."""

from __future__ import annotations

import cv2
import pytest

from forge_master.domain.card import Card
from forge_master.domain.item import Substat
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.game.ascension import (
    RARITIES,
    Account,
    Holding,
    account_of,
    guess,
    levels,
    plan,
)
from forge_master.game.combat import BuildStats
from forge_master.game.skills import BY_ID, Skill
from forge_master.vision.card import CardReader
from forge_master.vision.ocr import OcrEngine

ITEMS = [
    Card("item", "Space Helmet", "Space", health=1.22e6, slot="Helmet"),
    Card("item", "Exoskeleton", "Space", health=1.42e6, slot="Body"),
    Card("item", "Halffingers", "Modern", damage=20.6e3, slot="Gloves"),
    Card("item", "Belt", "Space", health=1.38e6, slot="Belt"),
    Card("item", "Necklace", "Space", damage=183e3, slot="Necklace"),
    Card("item", "Ring", "Space", damage=176e3, slot="Ring"),
    Card("item", "Shoes", "Space", health=1.42e6, slot="Shoe"),
]
PETS = [
    Card("pet", "Spectral Tiger", "Mythic", damage=7.58e6, health=20.2e6),
    Card("pet", "Genie", "Mythic", (Substat("health", 9.0),), damage=2.53e6, health=60.7e6),
    Card("pet", "Genie", "Mythic", damage=2.2e6, health=52e6),
]
MOUNT = Card("mount", "Hover Disk", "Mythic", damage=14.3e6, health=114e6)
SKILLS = (Skill("Bomb", 50 * BY_ID["Bomb"].damage[16]), Skill("Meteorite", 50 * BY_ID["Meteorite"].damage[13]))
BUILD = BuildStats(30.4e6, 276e6, True, {"ranged_damage": 6.15}, skills=SKILLS)
ACCOUNT = account_of(BUILD, ITEMS, PETS, MOUNT, {})


def test_how_often_each_kind_was_ascended_shows_in_its_main_stats():
    assert guess("forge", ITEMS) == 1
    assert guess("pet", PETS) == 0
    assert guess("mount", [MOUNT]) == 0
    assert guess("skill", SKILLS) == 1
    assert guess("pet", []) is None


def test_pets_are_ready_and_agree_with_the_sums_made_by_hand():
    found = plan("pet", Holding(0, 100, 73_100, 0), ACCOUNT)
    assert (found.state, found.goal) == ("ready", "Legendary")
    assert found.dip == pytest.approx(0.54, abs=0.02)  # "about half"
    assert found.goal_strength == pytest.approx(1.28, abs=0.05)  # "about 30% stronger"
    assert found.seconds == 16 * 3600
    assert found.chance > 0.99


def test_the_mount_has_to_wait():
    found = plan("mount", Holding(0, 100, 6_160, 700), ACCOUNT)
    assert (found.state, found.goal) == ("save", "Legendary")
    assert found.needed == pytest.approx(45_000, rel=0.1)
    assert found.short == found.needed - 6_160
    assert found.days == pytest.approx(found.short / 700)
    assert plan("mount", Holding(0, 100, 6_160), ACCOUNT).days is None
    assert plan("mount", Holding(0, 100, 6_160, price=25), ACCOUNT).needed == pytest.approx(found.needed / 2)


def test_below_the_highest_level_the_way_there_is_part_of_it():
    at_top, below = (plan("mount", Holding(0, level, 0), ACCOUNT) for level in (100, 60))
    assert below.state == "climb"
    assert below.to_top == 50 * sum(row[0] for row in levels("mount", 0)[60:])
    assert below.needed == at_top.needed + below.to_top


def test_the_forge():
    found = plan("forge", Holding(1, 17, 1.25e6, 1e6), ACCOUNT)
    assert (found.state, found.top_level, found.goal) == ("climb", 35, "Early-Modern")
    assert found.dip > 0.95  # items are next to nothing in this account
    assert found.needed > 3e6 + found.to_top
    ready = plan("forge", Holding(1, 35, 1e9), ACCOUNT)
    assert ready.state == "ready" and ready.seconds < found.seconds


def test_what_is_not_known_is_asked_for():
    assert plan("pet", Holding(), Account()).missing == ("level", "amount", "card", "worn")
    assert plan("skill", Holding(1, 40, 0), Account()).missing == ("worn",)
    assert plan("pet", Holding(3), Account()).state == "done"
    two = account_of(BUILD, ITEMS, PETS[:2], None, {})
    assert plan("pet", Holding(0, 100, 0), two).missing == ("worn",)


def test_the_last_ascension_adds_levels_and_rarities():
    assert [len(levels("pet", stars)) for stars in range(4)] == [100, 100, 100, 150]
    assert levels("pet", 2)[-1][1 + RARITIES.index("Eternal")] == 0
    assert levels("pet", 3)[-1][1 + RARITIES.index("Eternal")] > 0


@pytest.mark.parametrize("picture, kind, amount, maxed, stage", [
    ("tests/data/list_pets.png", "pet", 73_800, True, None),
    ("tests/data/list_mounts.png", "mount", 6_160, True, None),
    ("captures/en_screen_main.jpg", "forge", 1.25e6, False, "Hard 3-17"),
])
def test_the_screens_that_a_scan_passes_say_what_there_is(picture, kind, amount, maxed, stage):
    eye = CardReader(OcrEngine(), StatMatcher(StatCatalog.load()))
    stock = eye.look(cv2.imread(picture)).stock
    assert (stock.kind, stock.amount, stock.maxed, stock.stage) == (kind, amount, maxed, stage)
    assert stock.level == (21 if kind == "forge" else None)
    assert stock.price in (None, 100)


def test_worn_skills_known_by_rarity_and_level_plan_like_those_from_their_popups():
    by_popup = plan("skill", Holding(1, 40, 87_700), ACCOUNT)
    by_list = plan("skill", Holding(1, 40, 87_700, worn=(("Legendary", 17), ("Legendary", 14))), Account())
    assert by_list.state == by_popup.state and by_list.goal == by_popup.goal


def test_a_skill_without_numbers_is_like_one_that_was_not_scanned():
    from dataclasses import replace

    empty = tuple(replace(skill, damage=0.0, health=0.0) for skill in SKILLS)
    assert plan("skill", Holding(1, 40, 0), Account(skills=empty)).missing == ("worn",)
    half = Account(skills=(SKILLS[0], *empty[1:]))
    alone = Account(skills=SKILLS[:1])
    assert plan("skill", Holding(1, 40, 87_700), half) == plan("skill", Holding(1, 40, 87_700), alone)
