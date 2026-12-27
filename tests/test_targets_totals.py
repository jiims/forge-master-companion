"""The totals the targets are held against: what is on screen counts, and a partial scan is said to be one."""

from __future__ import annotations

from dataclasses import replace

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.domain.card import Card
from forge_master.domain.decision import Decision, DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Profile
from forge_master.domain.stats import StatCatalog

CATALOG = StatCatalog.load()


def item(name, **rolls) -> Item:
    return Item(name, tuple(Substat(s, v) for s, v in rolls.items()), health=1e6)


BODY = "[Multiverse] HoloArmor"
SHOE = "[Interstellar] Hydraulic Feet"


def test_a_worn_item_seen_on_screen_counts_for_the_other_slots() -> None:
    wanted = frozenset({"lifesteal", "critical_damage"})
    profile = Profile(wanted, smart=True, targets={"lifesteal": 30})  # nothing scanned
    judge = DecisionEngine(CATALOG, profile)
    judge.evaluate(item(BODY, critical_damage=1), item(BODY, lifesteal=20))
    decision = judge.evaluate(item(SHOE, critical_damage=90), item(SHOE, lifesteal=16))
    assert (decision.verdict, decision.reason) == (Verdict.SELL, RejectionReason.BELOW_TARGET)
    assert round(decision.value) == 20


def test_an_unreadable_worn_item_does_not_replace_what_is_known() -> None:
    profile = Profile(frozenset({"lifesteal"}), smart=True, targets={"lifesteal": 30}, gear={"Body": {"lifesteal": 20}})
    judge = DecisionEngine(CATALOG, profile)
    judge.evaluate(item(BODY, lifesteal=1), replace(item(BODY, lifesteal=2), complete=False))
    assert judge.profile.gear["Body"] == {"lifesteal": 20}


def judged(window, worn) -> None:
    window._on_event(BotEvent(
        EventLevel.DECISION, "decision", decision=Decision(Verdict.SELL, RejectionReason.NOT_AN_UPGRADE),
        item=item(BODY, critical_damage=1), replaced=worn,
    ))


def test_the_totals_follow_the_worn_item_on_screen(window) -> None:
    window._progress.collection.add(
        Card("item", "HoloArmor", "Multiverse", (Substat("lifesteal", 5),), 0, 1e6, "Body", True)
    )
    window._checkboxes["lifesteal"].setChecked(True)
    judged(window, item(BODY, lifesteal=20))
    assert window._current_profile().gear["Body"] == {"lifesteal": 20}
    assert window._goal_now["lifesteal"].text() == "now 20.0%"
    judged(window, replace(item(BODY, lifesteal=2), complete=False))
    assert window._current_profile().gear["Body"] == {"lifesteal": 20}


def test_totals_of_a_partial_scan_are_said_to_be_too_low(window) -> None:
    window._checkboxes["lifesteal"].setChecked(True)
    window._progress.collection.add(
        Card("item", "HoloArmor", "Multiverse", (Substat("lifesteal", 5),), 0, 1e6, "Body", True)
    )
    window._show_progress()
    assert "7 of 8" in window._goals_words.text()
    for slot in ("Weapon", "Helmet", "Gloves", "Belt", "Necklace", "Ring", "Shoe"):
        window._progress.collection.add(Card("item", slot, "Space", (), 1, 1, slot, True))
    window._show_progress()
    assert "of 8" not in window._goals_words.text()
