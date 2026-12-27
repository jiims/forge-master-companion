"""Timers that the game shows, the switches for the chores, and what goes to Discord."""

from __future__ import annotations

import time

import pytest

from forge_master.bot.chores import TimersSeen
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import StockSeen
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.decision import Decision, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.progress import DISCORD, Progress
from forge_master.domain.timers import Timer, merge
from forge_master.game.tech import NODES
from forge_master.ui import app, notes
from forge_master.vision.card import Stock
from forge_master.vision.span import Span

NOW, HOUR = 10_000.0, 3600


def test_a_reading_without_minutes_does_not_move_a_timer() -> None:
    known = Timer("research", "Weapon Bonus I 3", NOW + 29.5 * HOUR)
    (timer,) = merge([known], "research", [("?", Span(29 * HOUR, HOUR))], NOW)
    assert (timer.name, timer.ends) == ("Weapon Bonus I 3", NOW + 29.5 * HOUR)
    (timer,) = merge([timer], "research", [("?", Span(20 * HOUR, HOUR))], NOW)  # sped up
    assert NOW + 20 * HOUR <= timer.ends <= NOW + 21 * HOUR


def test_a_finished_egg_is_told_once() -> None:
    timers = merge([], "egg", [("Mythic", Span(0)), ("Rare", Span(600, 60))], NOW)
    assert [timer.ends for timer in timers] == [NOW, NOW + 660]
    timers[0].told = True
    again = merge(timers, "egg", [("Mythic", Span(0)), ("Rare", Span(540, 60))], NOW + 60)
    assert [timer.told for timer in again] == [True, False]


def test_what_ran_out_unseen_is_still_told_and_the_next_one_is_new() -> None:
    old = [Timer("egg", "Mythic", NOW - 5), Timer("egg", "Epic", NOW - 5, told=True), Timer("forge", "18", NOW)]
    timers = merge(old, "egg", [("Mythic", Span(HOUR, 60))], NOW)
    assert [(t.kind, t.name, t.ends > NOW) for t in timers] == [
        ("forge", "18", False), ("egg", "Mythic", True), ("egg", "Mythic", False),
    ]
    # One that was typed in by mistake and is not in the game goes away.
    assert merge([Timer("egg", "Rare", NOW + HOUR)], "egg", [], NOW) == []


@pytest.fixture
def sent(window, monkeypatch):
    posts = {"pc": [], "discord": []}
    monkeypatch.setattr(window._alerts, "show", lambda *words: posts["pc"].append(words))
    monkeypatch.setattr(window._alerts, "send", posts["discord"].append)
    return posts


def test_the_timers_page_follows_the_game(window, sent) -> None:
    window._on_scan_event(TimersSeen("egg", (("Mythic", Span(44, 1)), ("?", Span(0)))))
    window._on_scan_event(StockSeen(Stock("forge", amount=1e6, level=17, upgrade=Span(52140, 60))))
    assert {(t.kind, t.name) for t in window._timers_page.timers} == {
        ("egg", "Mythic"), ("egg", "?"), ("forge", "18"),
    }
    assert len(sent["pc"]) == len(sent["discord"]) == 1 and "?" not in sent["pc"][0][1]
    window._on_scan_event(StockSeen(Stock("forge", amount=1e6, level=18)))
    assert "forge" not in {t.kind for t in window._timers_page.timers}


def test_only_what_was_picked_goes_to_discord(window, sent) -> None:
    ring = Item("[Space] Space Helmet", damage=1e6)
    hold = Decision(Verdict.HOLD)
    page = window._settings_page
    page.load("light", frozenset(), "", frozenset({"review", "research"}))
    window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {}, None, ring))
    window._on_event(BotEvent(EventLevel.DECISION, "decision", {}, hold, ring))
    window._timers_page.load([Timer("egg", "Mythic", time.time() - 1), Timer("research", "?", time.time() - 1)])
    window._check_timers()
    assert len(sent["discord"]) == 2 and not sent["pc"]
    assert "Space Helmet" in sent["discord"][0].text
    page.load("light", frozenset(), "", frozenset(DISCORD))
    window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {}, None, ring))
    assert len(sent["discord"]) == 3


def test_a_finished_research_says_what_comes_next_and_what_still_runs(window, sent) -> None:
    window._tech_page.load({tree: {} for tree in NODES} | {"Power": {8: 2}}, "damage", "potions")
    ends = time.time() + 7200
    window._timers_page.load([Timer("research", "Mount Damage I 3", time.time() - 1), Timer("forge", "19", ends)])
    window._check_timers()
    (note,) = sent["discord"]
    after, others = note.fields
    assert note.title == "🧪 Research done" and note.text == "**Mount Damage I 3**"
    assert "Recommended next" in after.title and after.text and after.text != "Mount Damage I 3"
    assert others.text == f"🔨 Forge to level 19 <t:{int(ends)}:R>"
    assert sent["pc"] == [("Research done", "Mount Damage I 3", False)]  # no markup on this PC


def test_an_equipped_item_shows_its_rolls_and_what_it_replaced(window, sent) -> None:
    window._checkboxes["critical_chance"].setChecked(True)
    new = Item("[Space] Space Helmet", (Substat("critical_chance", 12.0), Substat("health_regen", 1.0)))
    old = Item("[Space] Old *Hat*", (Substat("critical_chance", 3.5),))
    equip = Decision(Verdict.EQUIP)
    window._on_event(BotEvent(EventLevel.DECISION, "decision", {}, equip, new, old))
    window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {}, None, new))
    note = sent["discord"][-1]
    assert "🟢 Critical Chance **12%** · 100/100" in note.text and "🔴 Health Regen" in note.text
    instead, why = note.fields
    assert r"Old \*Hat\*" in instead.text and "🟠" in instead.text and why.text


def test_every_kind_has_a_look_of_its_own() -> None:
    assert len({emoji for emoji, _ in notes.LOOKS.values()}) == len(notes.LOOKS) - 1  # both are about memory
    colors = [color for title, (_, color) in notes.LOOKS.items() if title not in ("alert_stuck", "alert_memory", "alert_emulator")]
    assert len(set(colors)) == len(colors)


def test_the_switches_are_kept_and_reach_the_worker(window, monkeypatch) -> None:
    assert window._timers_page.chores == frozenset()  # nothing is started unless asked for
    started = []
    monkeypatch.setattr(window, "_restart_idle", lambda: started.append(window._wishes()))
    window._timers_page._chores["eggs"].setChecked(True)
    window._timers_page._chores["research"].setChecked(True)
    window._settings_page._events["equipped"].setChecked(False)
    wishes = started[-1]
    assert (wishes.eggs, wishes.research, wishes.forge) == (True, True, False)
    ranked = wishes.choose(wishes.levels)
    assert ranked and all(upgrade.node.id in NODES[upgrade.node.tree] for upgrade in ranked)
    window._save_progress()
    kept = Progress.load(app.PROGRESS_PATH)
    assert kept.chores == {"eggs", "research"} and "equipped" not in kept.discord


def test_switching_one_on_does_not_open_the_pages_of_the_others(window, monkeypatch) -> None:
    monkeypatch.setattr(window, "_restart_idle", lambda: None)
    due = whereabouts(window._client).due
    due |= {"eggs": 1e9, "research": 1e9}
    window._timers_page._chores["eggs"].setChecked(True)
    assert due["eggs"] == 0 and due["research"] == 1e9
    due["eggs"] = 1e9
    window._timers_page._chores["research"].setChecked(True)
    window._timers_page._chores["eggs"].setChecked(True)
    assert due["eggs"] == 1e9 and due["research"] == 0


def test_after_a_start_what_still_runs_is_left_alone(window) -> None:
    left = 5 * HOUR
    window._timers_page.load([Timer("egg", "Mythic", time.time() + left)], frozenset({"eggs", "research"}))
    whereabouts(window._client).due.clear()
    window._plan_chores()
    due = whereabouts(window._client).due
    assert abs(due["eggs"] - time.monotonic() - left) < 10 and "research" not in due


def test_a_file_from_before_has_everything_but_the_missions_switched_off() -> None:
    old = Progress(chores=frozenset({"eggs", "forge"}), dailies=DailyPlan(True, True)).to_dict()
    kept = Progress.from_dict(old)
    assert kept.chores == {"eggs", "forge"} and kept.dailies.any
    del old["only_when_asked"]
    old["chores"] = ["eggs", "forge", "research", "timers"]
    kept = Progress.from_dict(old)
    assert kept.missions and not kept.chores and not kept.dailies.any


def test_every_word_of_the_chores_is_translated(window) -> None:
    import re
    from pathlib import Path

    from forge_master.ui.translations import STRINGS
    keys = set(re.findall(r'"(chores_\w+|forge_read)"', Path("forge_master/bot/chores.py").read_text("utf-8")))
    assert keys and not keys - set(STRINGS)
