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
