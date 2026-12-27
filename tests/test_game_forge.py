"""Reference values printed by the site's utils/forgeConfig.ts for config 2026_12_21_11_23."""

from __future__ import annotations

import math

import pytest

from forge_master.game import forge


def test_age_chances() -> None:
    assert forge.age_chances(1) == (1.0,) + (0.0,) * 12
    assert forge.age_chances(18) == pytest.approx((0, 0, 0, 0.6575, 0.32, 0.02, 0.0025) + (0,) * 6)
    assert forge.age_chances(35) == pytest.approx((0,) * 7 + (0.6, 0.36, 0.04, 0, 0, 0))
    assert forge.age_chances(50) == pytest.approx((0,) * 10 + (0.8, 0.19, 0.01))
    for level in range(1, 51):
        assert sum(forge.age_chances(level)) == pytest.approx(1)


@pytest.mark.parametrize("level", [0, 51])
def test_unknown_level(level: int) -> None:
    with pytest.raises(ValueError):
        forge.age_chances(level)


def test_expected_hammers() -> None:
    assert forge.expected_hammers(18, 6) == pytest.approx(400)
    assert forge.expected_hammers(18, 7) == math.inf


def test_ascension() -> None:
    assert [forge.max_level(ascension) for ascension in range(4)] == [35, 35, 35, 50]
    assert forge.ascension_cost(0) == 3_000_000
    with pytest.raises(ValueError):
        forge.max_level(4)


@pytest.mark.parametrize(
    ("level", "coins", "steps", "seconds"),
    [
        (1, 400, 1, 300),
        (8, 99_999, 3, 67_200),
        (17, 1_129_996, 7, 247_200),
        (34, 3_000_000, 10, 757_200),
        (35, 5_500_000, 10, 1_757_200),
        (49, 40_500_000, 10, 2_597_200),
    ],
)
def test_upgrade(level: int, coins: int, steps: int, seconds: int) -> None:
    assert forge.upgrade(level) == forge.ForgeUpgrade(level, coins, steps, seconds)


def test_no_upgrade_from_the_top() -> None:
    assert forge.upgrade(50) is None


def test_the_way_to_a_level() -> None:
    way = forge.climb(18, 20)
    assert (way.coins, way.seconds, way.gems) == (1_240_000 + 1_350_000, 277_200 + 307_200, 638 + 707)
    less = forge.climb(18, 20, {"ForgeUpgradeCost": 0.2, "ForgeTimerSpeed": 0.25})
    assert (less.coins, less.seconds, less.gems) == pytest.approx((0.8 * way.coins, way.seconds / 1.25, way.gems / 1.25))
    assert forge.climb(20, 20) == forge.climb(20, 5) == forge.Climb(0, 0, 0)
    assert forge.climb(1, 50).gems == sum(forge._GEMS)
    with pytest.raises(ValueError):
        forge.climb(49, 51)


def test_gems_go_with_the_time() -> None:
    """A slip in the table would stand out: a gem is worth about 7 minutes at every level."""
    for level in range(6, 50):
        assert 430 < forge.upgrade(level).seconds / forge.climb(level, level + 1).gems < 436


def test_where_an_age_begins() -> None:
    assert [forge.first_level(age) for age in range(13)] == [1, 2, 5, 8, 11, 14, 17, 20, 24, 29, 36, 41, 46]


def test_the_page_tells_what_a_level_takes(window) -> None:
    page = window._forge_page
    page.set_level(18)
    cells = [page._table.item(4, column).text() for column in range(4)]
    assert cells == ["Space", "32%", "64%", "11"]
    page._goal.setValue(20)
    assert "2.59m coins and 6d 18h" in page._goal_words.text() and "1,345 gems" in page._goal_words.text()
    assert page._levels.item(19, 1).text() == "1.35m" and "Quantum 0.05" in page._levels.item(19, 6).text()
    page.set_earnings({"coins": 1e5})
    assert "the coins take 1d 1h" in page._goal_words.text()
    page._goal.setValue(40)
    assert "stops at level 35" in page._goal_words.text()
    page.set_bonuses({"ForgeUpgradeCost": 0.5}, 3)
    page._goal.setValue(20)
    assert "1.295m coins" in page._goal_words.text() and "taken off" in page._note.text()
    page.set_level(50)
    assert page._table.item(12, 2).text() == "-" and "there already" in page._goal_words.text()
