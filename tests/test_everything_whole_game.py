"""One press of "Do everything" in the whole game, with something to do for every part."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest
import whole_game
from test_chores import ChoreGame, a_player, pictures, wishes_for  # noqa: F401 - fixture
from test_dailies import pages  # noqa: F401 - fixture
from test_end_to_end import screens  # noqa: F401 - fixture

from forge_master.bot import chores, everything, missions, reconnect, runner, scanner
from forge_master.bot.everything import PARTS, DoEverything, PartBegun, PartDone
from forge_master.bot.runner import BotEvent
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.game.tech import NODES
from forge_master.ui import app
from forge_master.vision.card import CardReader
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.screen import ScreenReader
from forge_master.vision.techtree import TechReader


@pytest.fixture(scope="module")
def art(pages, pictures, screens):  # noqa: F811
    return whole_game.Art(pages, pictures, screens)


def test_one_press_does_all_six_parts_with_a_mission_in_between(monkeypatch, art) -> None:
    game = whole_game.World(art, seed=1)
    for module in (runner, missions, scanner, chores, reconnect, everything):
        if hasattr(module, "time"):
            monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=game.clock.monotonic))
        if hasattr(module, "threading"):
            monkeypatch.setattr(module, "threading", SimpleNamespace(Event=whole_game.Event))
    levels = a_player(3)
    node = next(n for n in NODES["Forge"].values() if 0 < levels["Forge"][n.id] < n.max_level)
    game.chores = ChoreGame(art.pictures, levels, ["Hatched", None], done=("Forge", node.id))
    game.chores.clock = game.clock
    game.next_mission = 1e9
    game.daily.keys = dict.fromkeys(game.daily.keys, 0) | {"hammerthief": 1}
    game.daily.tickets = 1

    heard = []

    def emit(event) -> None:
        heard.append(event)
        if isinstance(event, PartDone) and event.part == "reward":
            game.next_mission = game.clock.now
        elif isinstance(event, BotEvent) and event.key == "mission_none_left":
            game.next_mission = 1e9  # one mission is enough

    ocr = app._ocr()
    matcher = StatMatcher(StatCatalog.load())
    screen = ScreenReader(ocr, matcher)
    reconnector = app._reconnector(game, ocr, screen, emit)
    wishes = replace(wishes_for(levels), research=False)  # every switch off
    keeper = DoEverything(
        game, CardReader(ocr, matcher), TechReader(ocr), HatcheryReader(ocr), emit, DailyPlan(),
        DailyReader(ocr), wishes, frozenset(PARTS),
        missions=app._mission_keeper(game, ocr, screen, emit, reconnector, app.Live(True, wishes, DailyPlan())),
    )
    keeper.collect_reward = reconnector.collect
    keeper.run_everything()

    keys = [event.key for event in heard if isinstance(event, BotEvent)]
    done = [event for event in heard if isinstance(event, PartDone)]
    told = [(event.part, [note.key for note in event.notes], event.state) for event in done]
    assert not game.wrong and not {"unexpected_error", "taps_ignored", "scan_stopped"} & set(keys), (keys, game.wrong)

    # Once per part, in order, each begun before it is done.
    order = [(type(event), event.part) for event in heard if isinstance(event, (PartBegun, PartDone))]
    assert order == [(kind, part) for part in PARTS for kind in (PartBegun, PartDone)]
    assert [event.state for event in done] == ["done"] * len(PARTS), told

    assert game.count["rewards"] == 1
    assert game.chores.log.count("opened") == 1 and game.chores.log.count("collected") == 1, game.chores.log
    assert {entry[0] for entry in game.chores.log if isinstance(entry, tuple)} == {"egg", "research"}
    assert not game.daily.done and game.daily.running and game.daily.log.count("paid") == 8
    assert not any(game.daily.keys.values()) and not game.daily.tickets

    # The mission that showed after the first part did not have to wait for the end.
    assert game.count["joined"] == 1 and not game.count["missed"], game.log
    eggs_done = next(i for i, event in enumerate(heard) if isinstance(event, PartDone) and event.part == "eggs")
    assert "mission_joined" in [event.key for event in heard[:eggs_done] if isinstance(event, BotEvent)], keys

    # Nothing forged, and every tap was one the game expects: no gem button, no ascending.
    assert not game.count["forged"] and game.forging_until is None
    assert not [tap for tap in game.trail if tap[1] == "main" and whole_game.near(tap[2], whole_game.AUTO, 55)]
    assert game.place() == "main" and keys[-1] == "everything_done"
