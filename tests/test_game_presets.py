"""Names, tags and places were checked against listBuilds of src/presets/presetList.ts, run with
tsx on config 2026_12_21_11_23."""

from __future__ import annotations

from forge_master.domain.stats import StatCatalog
from forge_master.game.presets import PRESETS, TAG_KINDS, compare
from forge_master.game.units import UNITS

BY_KEY = {preset.key: preset for preset in PRESETS}


def test_one_entry_per_distinct_build() -> None:
    assert len(PRESETS) == 25
    assert len({preset.name for preset in PRESETS}) == 25
    assert TAG_KINDS == ("power", "dps", "hps", "lab", "quest")
    assert [tag.label for tag in BY_KEY["power1"].tags] == ["Most Power", "DPS Melee #1"]


def test_names_match_the_site() -> None:
    assert BY_KEY["power1"].name == "Crit Chance + Crit Damage + Melee Damage, Variant 4, Lora"
    assert BY_KEY["hpsRanged3"].name == "Lifesteal + Crit Chance + Crit Damage, Variant 4, Lora"
    assert BY_KEY["lab1"].name == "Health + Block Chance + Skill Damage, Tira"


def test_details_of_the_best_arena_build() -> None:
    preset = BY_KEY["lab1"]
    assert preset.is_ranged
    assert dict(preset.rolls) == {"health": 12, "block_chance": 8, "skill_damage": 4}
    assert preset.pets == ("Golden Wisp",) * 3
    assert preset.mount == "Spectral Steed"
    assert preset.skills == ("Infinite Renewal", "Giant Forge", "Eternal Leaves")
    assert (preset.fairy, preset.arena_rank, preset.arena_win_rate) == ("Tira", 1, 0.9958)
    assert preset.quest == "Extreme 4-20"


def test_every_build_uses_names_the_helper_knows() -> None:
    stats = set(StatCatalog.load().ids)
    pets = {unit.name for unit in UNITS if unit.kind == "pet"}
    mounts = {unit.name for unit in UNITS if unit.kind == "mount"}
    for preset in PRESETS:
        assert set(preset.rolls) <= stats
        # Eight items, three pets and a mount with two substats each.
        assert sum(preset.rolls.values()) == 24
        assert set(preset.pets) <= pets and preset.mount in mounts
        assert preset.dps > 0 and preset.hps >= 0


def test_compare() -> None:
    rolls = {"health": 3, "lifesteal": 1, "damage": 2, "block_chance": 0, "attack_speed": 0}
    assert compare(BY_KEY["lab1"], rolls) == [
        ("health", 12, 3),
        ("block_chance", 8, 0),
        ("skill_damage", 4, 0),
        ("damage", 0, 2),
        ("lifesteal", 0, 1),
    ]
