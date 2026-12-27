"""Reference values come from running the site's TypeScript with tsx on config 2026_12_21_11_23.

GUN and CUTTER are one build (forge ascension 1, no tech or skins) that differs only in its
weapon, as computed by calculateStats of utils/statEngine.ts.
"""

from __future__ import annotations

import math

import pytest

from forge_master.game.combat import STAT_IDS, BuildStats, estimate, hits_per_second, swap
from forge_master.game.items import find_item

OTHER_ITEMS = {
    "attack_speed": 39.5,
    "health": 12.5,
    "damage": 14,
    "melee_damage": 42,
    "ranged_damage": 11,
    "health_regen": 3.5,
    "critical_damage": 75,
    "block_chance": 4.5,
}
RAY_GUN = find_item("[Interstellar] Ray Gun")
ISOBARIC_CUTTER = find_item("[Interstellar] Isobaric Cutter")
GUN = BuildStats(
    5027422.273434694,
    37932503.12230929,
    True,
    OTHER_ITEMS | {"double_chance": 18.4 + 19, "critical_chance": 7.86, "lifesteal": 16},
    RAY_GUN.windup,
)
CUTTER = BuildStats(
    7724370.69364332,
    37932503.12230929,
    False,
    OTHER_ITEMS | {"double_chance": 18.4, "critical_chance": 12, "lifesteal": 16 + 7.4},
    ISOBARIC_CUTTER.windup,
)


@pytest.mark.parametrize(
    ("stats", "dps", "hps"),
    [
        (GUN, 5823246.419179082, 2259357.0363494786),
        (CUTTER, 8237596.668838041, 3255235.2297889274),
    ],
)
def test_estimate_matches_the_site(stats: BuildStats, dps: float, hps: float) -> None:
    result = estimate(stats)
    assert result.dps == pytest.approx(dps)
    assert result.hps == pytest.approx(hps)
    assert result.effective_health == pytest.approx(stats.total_health / 0.955)


def test_swap_matches_the_site() -> None:
    swapped = swap(
        GUN,
        (377375.3621768165, 0),
        {"double_chance": 19, "critical_chance": 7.86},
        (1176049.4115042135, 0),
        {"lifesteal": 7.4, "critical_chance": 12},
        is_ranged=False,
        windup=ISOBARIC_CUTTER.windup,
    )
    assert swapped.total_damage == pytest.approx(CUTTER.total_damage)
    assert swapped.total_health == pytest.approx(CUTTER.total_health)
    assert swapped.substats == pytest.approx({stat_id: 0 for stat_id in STAT_IDS} | dict(CUTTER.substats))
    assert estimate(swapped).dps == pytest.approx(estimate(CUTTER).dps)


def test_swapping_an_item_for_itself_changes_nothing() -> None:
    substats = {"health": 12.5, "damage": 14}
    swapped = swap(GUN, (0, 500_000), substats, (0, 500_000), substats)
    assert estimate(swapped).dps == pytest.approx(estimate(GUN).dps)
    assert swapped.total_health == pytest.approx(GUN.total_health)


# weaponHitsPerSecond of utils/constants.ts, at windup 2/3 s and 35% double chance.
@pytest.mark.parametrize(
    ("speed", "expected"),
    [
        (1.0, 0.7627118644067796),
        (1.154, 0.9183673469387754),
        (1.5, 1.0931174089068825),
        (2.0, 1.3917525773195876),
        (2.5, 1.6167664670658684),
        (3.0, 1.8367346938775508),
        (3.38, 2.25),
        (3.76, 2.5233644859813085),
        (5.01, 3.1034482758620694),
    ],
)
def test_hits_per_second(speed: float, expected: float) -> None:
    assert hits_per_second(speed, 0.35, 0.6666667000390589) == pytest.approx(expected)


# The in-game measurements quoted in the site's docs/attack-timing.md.
@pytest.mark.parametrize(
    ("bonus", "seconds"),
    [(0, 1.7), (50, 1.2), (100, 0.9), (150, 0.8), (200, 0.7), (238, 0.6), (276, 0.5), (401, 0.4)],
)
def test_measured_attack_intervals(bonus: float, seconds: float) -> None:
    assert 1 / hits_per_second(1 + bonus / 100, 0, 0.5) == pytest.approx(seconds)


def test_chances_are_capped() -> None:
    capped = {"critical_chance": 100, "double_chance": 100}
    over = {"critical_chance": 140, "double_chance": 130}
    assert estimate(BuildStats(1, 1, False, capped)) == estimate(BuildStats(1, 1, False, over))
    assert estimate(BuildStats(1, 1, False, {"block_chance": 100})).effective_health == math.inf


def test_bad_input() -> None:
    with pytest.raises(ValueError):
        BuildStats(1, 1, False, {"crit": 5})
    with pytest.raises(ValueError):
        swap(BuildStats(10, 80, False), (1000, 0), {}, (0, 0), {})
