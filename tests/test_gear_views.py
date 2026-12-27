"""My profile, judged by the rolls alone or by the build."""

from __future__ import annotations

from dataclasses import replace

import pytest

from forge_master.domain.card import Card
from forge_master.domain.item import Substat
from forge_master.domain.progress import Progress
from forge_master.game.advisor import Advice, Plan, Site, Step
from forge_master.ui import app


def worn(slot, name, *substats, tier="Space"):
    return Card("item", name, tier, tuple(Substat(*s) for s in substats), slot=slot, equipped=True)


@pytest.fixture
def page(window):
    window._progress.collection.items.clear()
    for card in (
        worn("Body", "Corset", ("attack_speed", 39.3), ("double_chance", 40.0)),
        worn("Ring", "Icarus Ring", ("attack_speed", 39.9), ("lifesteal", 5.0)),
        worn("Gloves", "Remote", ("critical_damage", 90.0), ("lifesteal", 18.0)),
    ):
        window._progress.collection.add(card)
    window._show_progress()
    return window._gear_page


def advice(rolls, follows=True):
    steps = (Step("Body", "double_chance", "lifesteal", 15.0, 1.2), Step("Ring", "lifesteal", "critical_chance", 9.0, 1.3))
    plan = Plan(1.0, steps, Site("hpsRanged5", 1.3, 2, 1.3, 1.2), follows)
    return Advice(True, None, plan, Plan(0.5, ()), rolls)


def shown(page):
    return {tile.name: tile.score for tile in page.tiles if tile.name}


def test_perfection_goes_by_the_rolls_alone(window, page) -> None:
    window._checkboxes["lifesteal"].setChecked(True)
    page.show_advice(advice(window._progress.collection.rolls))
    assert page.view == "perfection"
    scores = shown(page)
    assert int(scores["Corset"][:-1]) > 95 and int(scores["Remote"][:-1]) > 85
    first = page._summary.text().split("Replace first: ")[1]
    assert first.startswith("Ring (") and " to " not in first


def test_best_build_goes_by_the_recommendation(window, page) -> None:
    window._checkboxes["double_chance"].setChecked(True)  # what is ticked does not matter then
    rolls = window._progress.collection.rolls
    page.show_advice(advice(rolls))
    page._views["build"].click()
    assert int(shown(page)["Corset"][:-1]) < 55
    # The same pieces and changes, in the same order, as the page of the best build.
    assert "Replace first: Body (Double Chance to Lifesteal), Ring (Lifesteal to Critical Chance), Gloves (" in page._summary.text()
    assert "Ranged, Healing #" in page._judged.text() and "changed" not in page._judged.text()
    # A change that has been made is not asked for again.
    window._progress.collection.add(worn("Body", "Corset", ("attack_speed", 39.3), ("lifesteal", 18.0)))
    window._show_progress()
    assert "Body (Double" not in page._summary.text() and "changed" in page._judged.text()


def test_what_there_is_enough_of_already_still_belongs_to_the_build() -> None:
    made = advice({"lifesteal": 4, "double_chance": 1, "attack_speed": 3})
    assert {"lifesteal", "critical_chance", "attack_speed"} <= made.uses() and "double_chance" not in made.uses()
    assert replace(made, ranged=replace(made.ranged, follows_site=False)).uses() == made.wanted()


def test_without_a_recommendation_the_ticks_count_and_without_those_nothing_is_judged(window, page) -> None:
    page.show_advice(None)
    page.view = "build"
    for box in window._checkboxes.values():
        box.setChecked(False)
    assert set(shown(page).values()) == {"-"} and "no build" in page._summary.text() and page._figure.isHidden()
    window._checkboxes["lifesteal"].setChecked(True)
    assert "Lifesteal" in page._judged.text() and "Equip helper" in page._judged.text()
    assert "Body (" in page._summary.text()


def test_each_button_opens_its_view_and_the_switch_needs_no_scan(window, page, monkeypatch) -> None:
    asked = []
    page.scan_bar.scan_requested.disconnect()
    page.scan_bar.scan_requested.connect(asked.append)
    page.scan_bar.buttons["gear_scan_build"].click()
    assert page.view == "build" and asked == ["scan_all"]
    page.scan_bar.buttons["gear_scan_perfection"].click()
    assert page.view == "perfection" and asked == ["scan_all", "scan_profile"]
    page._views["build"].click()
    assert page.view == "build" and len(asked) == 2
    window._save_progress()
    kept = Progress.load(app.PROGRESS_PATH)
    assert kept.gear_view == "build" and Progress.from_dict({"gear_view": "x"}).gear_view == "perfection"


def test_the_boxes_are_as_large_as_the_window_has_room_for(window, page) -> None:
    window._pages.setCurrentIndex(app.PAGES.index("gear"))
    window.show()
    heights = []
    for size, more in (((1100, 760), 0), ((1400, 950), 1), ((1920, 1050), 3)):
        window.resize(*size)
        for _ in range(5):
            app.QApplication.processEvents()
        assert page._more == more
        tile = next(tile for tile in page.tiles if tile.name == "Remote")
        heights.append(tile.height() - tile.sizeHint().height())
    assert max(heights[1:]) <= 2, "empty space in a box"
    window.hide()
