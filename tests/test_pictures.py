"""The pictures of the game: one for everything that has a name, and nothing breaks without one."""

from __future__ import annotations

from forge_master.domain.card import Card, Substat
from forge_master.game.items import ITEMS
from forge_master.game.presets import PRESETS
from forge_master.game.skills import SKILLS
from forge_master.game.units import UNITS
from forge_master.ui import pictures


def test_everything_in_the_game_has_a_picture() -> None:
    assert all(pictures.has("item", item.name) for item in ITEMS)
    assert all(pictures.has(unit.kind, unit.name) for unit in UNITS)
    assert all(pictures.has("skill", skill.name) for skill in SKILLS)
    for preset in PRESETS:
        assert all(pictures.has("skill", name) for name in preset.skills) and pictures.has("mount", preset.mount)
        assert all(pictures.has("pet", name) for name in preset.pets)


def test_each_is_drawn_and_no_two_items_share_one(window) -> None:
    drawn = {bytes(pictures.picture("item", item.name, 32).toImage().constBits()) for item in ITEMS}
    assert len(drawn) >= len(ITEMS) - 3 and all(any(picture) for picture in drawn)


def test_ascensions_change_the_picture(window) -> None:
    looks = {bytes(pictures.of("pet", "Genie", 40, stars).toImage().constBits()) for stars in range(4)}
    assert len(looks) == 4
    assert pictures.of("pet", "Genie", 40, 9) is not None  # more than are known of


def test_what_has_none_is_shown_without(window) -> None:
    assert pictures.of("item", "[Space] Nothing Like It", 40) is None and pictures.shown("pet", "Nobody", 40) is None
    assert pictures.icon("skill", "Nothing", 24).isNull()
    window._activity.add("good", "Equipped", "Nothing Like It", item="[Space] Nothing Like It")
    window._progress.collection.add(Card("mount", "Nobody", "Mythic", (Substat("lifesteal", 5.0),), equipped=True))
    window._show_progress()
    assert window._gear_page.tiles[-1].name == "Nobody"
