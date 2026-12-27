from __future__ import annotations

import pytest

from forge_master.game.items import AGES, ITEMS, find_item
from forge_master.game.units import RARITIES, UNITS, expected_unit_substats, find_unit


def test_the_lists_match_the_game() -> None:
    assert RARITIES == (
        "Common", "Rare", "Epic", "Legendary", "Ultimate", "Mythic", "Heroic", "Infinite", "Eternal",
    )
    assert [sum(unit.kind == kind for unit in UNITS) for kind in ("pet", "mount")] == [34, 21]
    assert {unit.pet_type for unit in UNITS if unit.kind == "pet"} == {"Balanced", "Damage", "Health"}
    assert {unit.pet_type for unit in UNITS if unit.kind == "mount"} == {None}


@pytest.mark.parametrize("unit", UNITS, ids=lambda unit: f"{unit.kind} {unit.name}")
def test_every_unit_is_found(unit) -> None:
    assert find_unit(f"[{unit.rarity}] {unit.name}") is unit
    assert find_unit(f"{unit.rarity} {unit.name}") is unit
    # A pet and a mount share the name Turtle, so only the rarity tells them apart.
    assert find_unit(unit.name) is (None if unit.name == "Turtle" else unit)


@pytest.mark.parametrize(
    ("header", "kind", "rarity", "name"),
    [
        ("[Mythic] Genie", "pet", "Mythic", "Genie"),
        ("[Mythic] Hover Disk", "mount", "Mythic", "Hover Disk"),
        ("[Myth1c]HoverD1sk", "mount", "Mythic", "Hover Disk"),
        ("lMythicl Gen1e", "pet", "Mythic", "Genie"),
        ("[Eterna1] Cosmic Je11yfish", "pet", "Eternal", "Cosmic Jellyfish"),
        ("[Common] Turtle", "pet", "Common", "Turtle"),
        ("[Rare] Turtle", "mount", "Rare", "Turtle"),
        ("[Rare] Bear", "pet", "Rare", "Bear"),
    ],
)
def test_headers(header: str, kind: str, rarity: str, name: str) -> None:
    unit = find_unit(header)
    assert unit is not None
    assert (unit.kind, unit.rarity, unit.name) == (kind, rarity, name)


@pytest.mark.parametrize("item", ITEMS, ids=lambda item: item.name)
def test_an_item_is_never_a_unit(item) -> None:
    age = AGES[item.age_index].name
    for header in (f"[{age}] {item.name}", f"{age} {item.name}", item.name):
        assert find_unit(header) is None


def test_the_only_unit_that_reads_as_an_item() -> None:
    # Callers that do not know which popup is open have to ask find_unit first.
    mistaken = [unit.name for unit in UNITS if find_item(f"[{unit.rarity}] {unit.name}")]
    assert mistaken == ["Bear"]


@pytest.mark.parametrize("header", ["", "[Mythic]", "Equipped", "Lv. 21", "3.17m Damage", "[Mythic] Nothing known"])
def test_other_text_is_not_guessed(header: str) -> None:
    assert find_unit(header) is None


def test_expected_substats() -> None:
    assert [expected_unit_substats(rarity, False) for rarity in RARITIES] == [1, 1, 1, 2, 2, 2, 2, 2, 2]
    assert {expected_unit_substats(rarity, True) for rarity in RARITIES} == {2}
    with pytest.raises(ValueError):
        expected_unit_substats("Divine", False)
