from __future__ import annotations

import re
from pathlib import Path

import pytest

from forge_master.bot.dailies import RivalsSeen
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.domain.dailies import ENTER, SKIP, Choice
from forge_master.domain.progress import DISCORD, Progress
from forge_master.ui import app as app_module
from forge_master.ui.translations import STRINGS


def test_the_choices_are_kept(window, tmp_path) -> None:
    page = window._dailies_page
    assert not page.plan.any and "forge" not in window._timers_page.chores  # nothing is spent unasked
    page._actions["invasion"][ENTER].click()
    page._actions["ghosttown"][SKIP].click()
    page._modes["invasion"].setCurrentIndex(1)
    page._below["invasion"].setValue(3)
    page._modes["hammerthief"].setCurrentIndex(2)
    for box, value in zip(page._levels["hammerthief"], (18, 7)):
        box.setValue(value)
    page._switches["dungeons"].setChecked(True)
    window._timers_page._chores["forge"].setChecked(True)
    window._store_profile()
    kept = Progress.load(tmp_path / "progress.json")
    assert kept.dailies.dungeons and not kept.dailies.challenges and "forge" in kept.chores
    assert kept.dailies.choices["invasion"] == Choice(ENTER, 3)
    assert kept.dailies.choices["hammerthief"] == Choice(level=(18, 7))
    assert not page._below["ghosttown"].isEnabled()
    page.load(kept.dailies)
    assert page.plan == kept.dailies and window._wishes().forge


def test_choices_from_before_there_were_levels_are_read() -> None:
    old = Progress.from_dict({"dailies": {"choices": {"invasion": ["enter", 2]}}})
    assert old.dailies.choices == {"invasion": Choice(ENTER, 2)}


def test_events_that_are_new_are_on_and_others_stay_as_they_were() -> None:
    old = Progress.from_dict({"discord": ["egg"]})
    assert old.discord == {"egg", "dungeon", "challenge"}
    kept = Progress(discord=frozenset({"egg"}))
    assert Progress.from_dict(kept.to_dict()).discord == {"egg"}
    assert Progress.from_dict({}).discord == set(DISCORD)


@pytest.mark.parametrize("take", ["_on_event", "_on_scan_event"])
def test_results_go_to_discord_if_wanted(window, monkeypatch, take) -> None:
    sent = []
    monkeypatch.setattr(window._alerts, "send", lambda note: sent.append((note.title, note.text)))
    window._scan_mode = "run_dungeons"
    won = BotEvent(EventLevel.ACTION, "dungeon_won", {"dungeon": "Invasion", "to": "18-7"})
    getattr(window, take)(won)
    getattr(window, take)(BotEvent(EventLevel.INFO, "dungeon_entering", won.params))
    assert sent == [("🏰 Dungeon", r"✅ Won Invasion 18\-7.")]
    window._settings_page._events["dungeon"].setChecked(False)
    getattr(window, take)(won)
    assert len(sent) == 1


def test_the_opponents_are_listed(window) -> None:
    window._on_event(RivalsSeen(1.62e9, (("A", 4.84e9, 5, 0.01), ("B", 1.45e9, 4, 0.61)), 1))
    assert window._dailies_page._rivals.count() == 2
    window._dailies_page.retranslate()
    assert window._dailies_page._rivals.count() == 2


def test_everything_the_keepers_say_has_words() -> None:
    bot = Path(app_module.__file__).parent.parent / "bot"
    said = {
        key for name in ("dailies", "chores")
        for key in re.findall(r'"((?:forge|dungeon|challenge|daily|chores)_\w+)"', (bot / f"{name}.py").read_text())
    }
    assert said <= set(STRINGS)
