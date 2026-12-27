"""Pets & mounts, ranked by the rolls alone or by the build. The pets are Jim's of 26 December."""

from __future__ import annotations

import re

import pytest

from forge_master.domain.card import Card
from forge_master.domain.item import Substat
from forge_master.domain.progress import Progress
from forge_master.game.advisor import Advice, Plan, Step
from forge_master.ui import app


def pet(name, damage, health, *substats, worn=False, tier="Mythic", kind="pet"):
    return Card(kind, name, tier, tuple(Substat(*s) for s in substats), damage * 1e6, health * 1e6, None, worn)


PETS = (
    pet("Spectral Tiger", 7.58, 20.2, ("attack_speed", 33), ("double_chance", 13.7), worn=True),
    pet("Genie", 2.13, 51.2, ("lifesteal", 10.3), ("critical_damage", 35.7), worn=True),
    pet("Genie", 2.52, 60.6, ("critical_damage", 16.3), ("double_chance", 17.5), worn=True),
    pet("Baby Dragon", 1.88, 15.1, ("critical_chance", 4.41), ("health_regen", 3.78)),
    pet("Baby Dragon", 1.88, 15.1, ("skill_damage", 26.3), ("health", 1.06)),
)


@pytest.fixture
def page(window):
    window._progress.collection.pets.clear()
    window._progress.collection.mounts.clear()
    for card in PETS:
        window._progress.collection.add(card)
    for stat, box in window._checkboxes.items():
        box.setChecked(stat in {"critical_chance", "critical_damage", "attack_speed"})
    window._show_progress()
    return window._units_page


def said(page):
    return re.sub("<[^>]+>", "", page._summary.text().replace("<br>", "\n"))


def shown(page, kind="pet"):
    return [(tile.name, tile.score) for tile in page.tiles[kind]]


def advice(*stats):
    steps = tuple(Step("Body", "health", stat, 15.0, 1.2) for stat in stats)
    return Advice(True, None, Plan(1.0, steps), Plan(0.5, ()), {})


def test_the_build_counts_only_what_it_uses_and_the_swap_says_what_it_costs(window, page) -> None:
    assert page.view == "build"
    assert shown(page)[:4] == [("Spectral Tiger", "41%"), ("Genie", "22%"), ("Baby Dragon", "18%"), ("Genie", "10%")]
    text = said(page)
    assert "equip Baby Dragon (Critical Chance 4.41%" in text and "instead of Genie (Critical Damage 16.3%" in text
    assert "Damage at the present levels: 2.52m to 1.88m." in text
    assert "Health at the present levels: 60.6m to 15.1m." in text and "Level up" in text
    assert "Critical Chance" in page._detail.text() and "counts 0" in page._note.text()


def test_perfection_goes_by_the_rolls_alone(window, page) -> None:
    page._views["perfection"].click()
    scores = [int(score[:-1]) for _, score in shown(page)]
    assert scores == sorted(scores, reverse=True) and min(scores) > 0
    assert "whichever substat" in page._detail.text() and "counts 0" not in page._note.text()
    before = shown(page)
    for box in window._checkboxes.values():
        box.setChecked(False)
    assert shown(page) == before, "what is ticked does not matter then"


def test_a_recommendation_takes_the_place_of_the_ticks(window, page) -> None:
    window._on_advice(advice("skill_damage"))
    assert shown(page)[0][0] == "Baby Dragon" and "Skill Damage" in page._detail.text()
    assert "Best build page" in page._detail.text()


def test_rarity_stays_first_in_both(window, page) -> None:
    window._progress.collection.add(pet("Cat", 1, 1, ("critical_chance", 12), ("attack_speed", 40), tier="Epic"))
    window._show_progress()
    for view in ("build", "perfection"):
        page.view = view
        assert shown(page)[-1][0] == "Cat"


def test_mounts_follow_the_same_switch(window, page) -> None:
    for card in (
        pet("Hover Disk", 5, 5, ("lifesteal", 20), ("double_chance", 40), worn=True, kind="mount"),
        pet("Hover Board", 6, 6, ("critical_damage", 40), ("critical_chance", 5), kind="mount"),
    ):
        window._progress.collection.add(card)
    window._show_progress()
    assert "Mount: equip Hover Board" in said(page) and "Damage at the present levels: 5m to 6m" in said(page)
    assert "Level up" not in said(page).split("Mount:")[1]
    page.view = "perfection"
    assert shown(page, "mount")[0] == ("Hover Disk", "100%") and "Mount: keep" in said(page)


def test_without_a_build_the_page_says_so_and_ranks_by_the_rolls(window, page) -> None:
    for box in window._checkboxes.values():
        box.setChecked(False)
    page.view = "perfection"
    by_rolls = shown(page)
    page.view = "build"
    assert shown(page) == by_rolls and "no build yet" in page._detail.text() and "counts 0" not in page._note.text()


def test_the_choice_is_kept_and_apart_from_my_profile(window, page) -> None:
    page._views["perfection"].click()
    window._gear_page._views["build"].click()
    window._save_progress()
    kept = Progress.load(app.PROGRESS_PATH)
    assert (kept.units_view, kept.gear_view) == ("perfection", "build")
    assert Progress.from_dict({"units_view": "x"}).units_view == "build"


def test_everything_can_be_read_in_a_small_window(window, page) -> None:
    window._pages.setCurrentIndex(app.PAGES.index("units"))
    window.show()
    window.resize(1100, 760)
    for look in ("dark", "light"):
        window._choose_look(look)
        for _ in range(5):
            app.QApplication.processEvents()
        area = page._areas["pet"].viewport()
        for tile in page.tiles["pet"]:
            assert tile.height() >= tile.sizeHint().height()
            assert tile.mapTo(area, tile.rect().topRight()).x() <= area.width()
        # Red and green cannot be read on the coloured ground of the light look.
        assert ("color:" in page._summary.text()) == (look == "dark")
    window.hide()
