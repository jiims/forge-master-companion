from __future__ import annotations

import pytest

from forge_master.game.items import AGES, ITEMS, expected_substats, find_item


def test_ages_match_the_game() -> None:
    assert [age.name for age in AGES] == [
        "Primitive", "Medieval", "Early-Modern", "Modern", "Space", "Interstellar", "Multiverse",
        "Quantum", "Underworld", "Divine", "Heroic", "Infinite", "Eternal",
    ]
    assert AGES[6].color == "#74FFEE"


@pytest.mark.parametrize("item", ITEMS, ids=lambda item: item.name)
def test_every_item_is_found(item) -> None:
    age = AGES[item.age_index].name
    assert find_item(f"[{age}] {item.name}") is item
    assert find_item(f"{age} {item.name}") is item
    assert find_item(item.name) is item


@pytest.mark.parametrize(
    ("line", "age", "slot", "name"),
    [
        ("[Interstellar] Rarium Ring", 5, "Ring", "Rarium Ring"),
        ("[lnterstel1ar] Rar1um Rlng", 5, "Ring", "Rarium Ring"),
        ("[Interstellar]RariumRing", 5, "Ring", "Rarium Ring"),
        ("lInterstellarl Rarium Rinq", 5, "Ring", "Rarium Ring"),
        ("[Multiverse] Rarium Ring", 5, "Ring", "Rarium Ring"),
        ("[Space] Space Boots", 4, "Shoe", "Space Boots"),
        ("[Multiverse] HoloArmor", 6, "Body", "HoloArmor"),
    ],
)
def test_misread_headers(line: str, age: int, slot: str, name: str) -> None:
    item = find_item(line)
    assert item is not None
    assert (item.age_index, item.slot, item.name) == (age, slot, name)


@pytest.mark.parametrize(
    "line",
    ["", "[Quantum]", "NEW!", "Equipped", "3.17m Damage", "Forge Level 21", "[Divine] Sword of nothing",
     # one letter from both Phoenix Plate and Phoenix Blade
     "[Heroic] Phoenix Blate"],
)
def test_unknown_or_ambiguous_text_is_not_guessed(line: str) -> None:
    assert find_item(line) is None


def test_weapon_details() -> None:
    gun = find_item("[Interstellar] Ray Gun")
    cutter = find_item("[Interstellar] Isobaric Cutter")
    assert gun.is_ranged and gun.windup == pytest.approx(0.966667, abs=1e-6)
    assert not cutter.is_ranged and cutter.windup == pytest.approx(0.716667, abs=1e-6)
    assert find_item("Rarium Ring").windup is None


def test_expected_substats() -> None:
    assert [expected_substats(age, False) for age in range(13)] == [0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 2, 2]
    assert {expected_substats(age, True) for age in range(13)} == {2}
    with pytest.raises(ValueError):
        expected_substats(13, False)
