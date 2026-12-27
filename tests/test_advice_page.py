"""The page with the best build, and the way there: scan everything, then fight the battles."""

from __future__ import annotations

from dataclasses import replace

import pytest
from PySide6.QtWidgets import QLabel

from forge_master.bot.build_scanner import BuildScanned
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.domain.card import Card, Substat
from forge_master.domain.profile import WeaponPreference
from forge_master.domain.progress import Progress
from forge_master.game.advisor import Advice, Plan, Site, Step
from forge_master.ui import app
from forge_master.vision.profile_card import ProfileCard


def plan(start, *strengths, new="lifesteal"):
    return Plan(start, tuple(Step("Ring", "block_chance", new, 10.0, s) for s in strengths))


LATER = Advice(
    True, "Hard 2-14", plan(1.0, 1.05), plan(0.9, 1.0, 1.2, new="melee_damage"), {"block_chance": 2}
)
CARD = Card("item", "Ray Gun", "Multiverse", (Substat("lifesteal", 12.0),), 2e6, 0.0, "Weapon", True)


def tell(window, *keys):
    window._scan_mode = "scan_all"
    for key in keys:
        window._on_scan_event(BotEvent(EventLevel.INFO, key))


def test_the_page_says_what_to_do_and_hands_it_to_the_equip_helper(window):
    page = window._advice_page
    page.show_advice(LATER)
    assert page._verdict.text() == "Stay ranged for now, go melee later"
    assert "2 swaps" in page._why.text() and "Hard 2-14" in page._why.text()
    assert (page._steps.count(), page._later.count()) == (1, 2)
    window._progress.advice = LATER
    page._use.click()
    assert window._wanted() == {"lifesteal"}
    assert window._weapon_buttons[WeaponPreference.RANGED].isChecked()
    assert window._rarity_first.isChecked()  # the player's own rule stays


def test_it_says_which_build_of_the_website_it_comes_from(window):
    site = Site("hpsRanged5", 1.3, 7, 1.27, 1.3)
    follows = replace(plan(1.0, 1.27), site=site, follows_site=True)
    other = replace(plan(0.8, 1.0), site=Site("hpsMelee1", 1.1, 9, 0.9, 1.0))
    page = window._advice_page
    page.show_advice(Advice(True, None, follows, other, {}))
    words = " ".join(made.text() for made in page.findChildren(QLabel))
    assert 'website\'s build "Ranged, Healing #5"' in words and "All 7 swaps of it would bring you to 130%" in words
    assert '"Melee, Healing #1"' in words and "90% here" in words
    page.retranslate()


@pytest.mark.parametrize("advice, verdict", [
    (Advice(True, None, plan(1.0, 1.2), plan(0.8), {}), "Stay ranged"),
    (Advice(True, None, plan(1.0), plan(1.2), {}), "Switch to melee"),
    (Advice(False, None, plan(1.2), plan(1.0), {}), "Switch to ranged"),
    (Advice(False, None, plan(0.9), plan(1.0), {}), "Stay melee"),
])
def test_every_verdict(window, advice, verdict):
    window._advice_page.show_advice(advice)
    assert window._advice_page._verdict.text() == verdict


def test_after_a_full_scan_the_battles_follow(window, monkeypatch):
    ran = []
    monkeypatch.setattr(window, "_run", lambda worker, on_event: ran.append(worker))
    window._scan_mode, window._worker = "scan_all", app.ScanWorker(window._client, "scan_all")
    window._on_scan_event(app.Scanned(CARD))
    window._on_scan_event(
        BuildScanned(1e6, 2e6, {"lifesteal": 12.0}, None, None, {"move_speed": 20.0})
    )
    window._on_finished()
    (worker,) = ran
    assert isinstance(worker, app.AdviceWorker)
    assert (worker._account["weapon"], worker._account["moveSpeed"]) == ("Ray Gun", 20.0)
    window._on_advice(BotEvent(EventLevel.INFO, "advice_working", {"percent": 50}))
    assert "50%" in window._advice_page.scan_bar.status.text()
    window._on_advice(LATER)
    assert window._advice_page.scan_bar.status.text() == ""
    assert Progress.from_dict(window._progress.to_dict()).advice == LATER


def test_a_scan_that_was_stopped_or_missed_the_card_leads_to_nothing(window, monkeypatch):
    ran = []
    monkeypatch.setattr(window, "_run", lambda worker, on_event: ran.append(worker))
    window._scan_mode, window._worker = "scan_all", app.ScanWorker(window._client, "scan_all")
    window._on_scan_event(BotEvent(EventLevel.WARNING, "build_missed"))
    window._on_finished()
    assert not [worker for worker in ran if isinstance(worker, app.AdviceWorker)]


def test_without_a_scan_it_asks_for_one(window):
    window._progress.collection.items.clear()
    window.work_out_advice()
    assert "have to be read first" in window._advice_page.scan_bar.status.text()


def test_a_full_scan_reads_the_items_and_then_the_card(monkeypatch):
    done = []

    class Part:
        def __init__(self, *_): ...
        def scan_profile(self): done.append("items")
        def scan_build(self): done.append("card")
        def stop(self): ...

    class Client:
        def ensure_device(self): ...

    monkeypatch.setattr(app, "Scanner", Part)
    monkeypatch.setattr(app, "BuildScanner", Part)
    app.ScanWorker(Client(), "scan_all").start()
    assert done == ["items", "card"]


def test_the_card_tells_the_move_speed_and_the_fairys_hits():
    rows = ("+55% Move Speed", "+220% Damage on every 5th Attack", "+12.5% Lifesteal")
    card = ProfileCard(1.0, 1.0, (), rows, (0, 0), (0, 0), None)
    assert card.extras == {"move_speed": 55.0, "nth_attack": 220.0}
