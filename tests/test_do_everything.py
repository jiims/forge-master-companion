"""One press that sees to everything, in the simulated games of the other tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_chores import ChoreGame, pictures, wishes_for  # noqa: F401
from test_dailies import DailyGame, pages  # noqa: F401
from test_earnings import Game, screens  # noqa: F401
from test_tech_scanner import a_player

from forge_master.bot import chores as chores_module
from forge_master.bot import reconnect as reconnect_module
from forge_master.bot import scanner as scanner_module
from forge_master.bot.chores import ChoreKeeper, Wishes
from forge_master.bot.everything import PARTS, DoEverything, PartBegun, PartDone
from forge_master.bot.reconnect import Reconnector
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import _StillOpen
from forge_master.domain.dailies import SKIP, SWEEP, Choice, DailyPlan
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.vision.card import CardReader
from forge_master.vision.connection import ConnectionReader
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.techtree import TechReader


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


def make(monkeypatch, ocr, game, parts, wishes=None, plan=DailyPlan(), stopped=lambda: False, missions=None):
    heard = []
    clock = getattr(game, "clock", None)
    now = (lambda: clock.now) if clock else (lambda: game.now)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=now))
    keeper = DoEverything(
        game, CardReader(ocr, StatMatcher(StatCatalog.load())), TechReader(ocr), HatcheryReader(ocr), heard.append,
        plan, DailyReader(ocr), wishes or Wishes(), parts, missions=missions,
    )

    def wait(seconds):
        if clock:
            clock.now += seconds
        else:
            game.now += seconds
        return stopped()

    monkeypatch.setattr(keeper, "_stop", SimpleNamespace(wait=wait, is_set=stopped, set=lambda: None))
    return keeper, heard


def states(heard):
    return {done.part: done.state for done in heard if isinstance(done, PartDone)}


def keys(heard):
    return [event.key for event in heard if hasattr(event, "key")]


def test_the_eggs_alone(monkeypatch, ocr, pictures) -> None:
    game = ChoreGame(pictures, a_player(1), ["Hatched", None], running=("Power", "1d 5h"))
    keeper, heard = make(monkeypatch, ocr, game, {"eggs"})
    keeper.run_everything()
    assert game.log == ["opened", ("egg", 0), ("egg", 0)], keys(heard)
    assert states(heard) == {"eggs": "done"} and keys(heard)[-1] == "everything_done" and game.at == "main"
    assert [event.part for event in heard if isinstance(event, PartBegun)] == ["eggs"]
    (done,) = (event for event in heard if isinstance(event, PartDone))
    assert [n.key for n in done.notes if n.level is EventLevel.ACTION] == [
        "chores_egg_opened", "chores_egg_started", "chores_egg_started",
    ]
    # What is always switched on does not go there again.
    assert keeper._notes.due["eggs"] > game.clock.now + 3600


def test_research_alone_ignores_what_is_due_and_switched_off(monkeypatch, ocr, pictures) -> None:
    levels = a_player(3)
    game = ChoreGame(pictures, levels, ["44s", "45s"])
    wishes = wishes_for(levels)
    wishes.research = False
    keeper, heard = make(monkeypatch, ocr, game, {"research"}, wishes)
    keeper._notes.due["research"] = 1e9
    keeper.run_everything()
    assert [entry[0] for entry in game.log] == ["research"], keys(heard)
    assert states(heard) == {"research": "done"} and not wishes.research
    assert keeper._notes.due["research"] < 1e6


def test_the_forge_alone(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages)
    keeper, heard = make(monkeypatch, ocr, game, {"forge"})
    keeper.run_everything()
    assert game.log == ["paid"] * 8 and game.forge_level == 18 and game.at == "main", keys(heard)
    assert states(heard) == {"forge": "done"} and game.tickets == 5


def test_the_dungeons_alone_leave_the_rest_untouched(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(0, 1, 1, 0))
    plan = DailyPlan(choices={"ghosttown": Choice(SKIP)})
    asked = []
    missions = SimpleNamespace(look=lambda frame: asked.append(game.at), stop=lambda: None)
    keeper, heard = make(monkeypatch, ocr, game, {"dungeons"}, plan=plan, missions=missions)
    keeper.run_everything()
    assert game.log == [(SWEEP, "invasion", 30)], keys(heard)
    assert (game.tickets, game.forge_level, game.boxes) == (5, 17, 8)
    assert states(heard) == {"dungeons": "done"} and "daily_done" not in keys(heard)
    assert asked and set(asked) == {"main"}


def test_the_challenges_alone_and_nothing_left(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, tickets=1)
    keeper, heard = make(monkeypatch, ocr, game, {"challenges"})
    keeper.run_everything()
    assert game.log == [1] and states(heard) == {"challenges": "done"}, keys(heard)
    keeper.run_everything()
    assert game.log == [1] and [d.state for d in heard if isinstance(d, PartDone)] == ["done", "nothing"]


@pytest.mark.parametrize("opens, state", [(True, "done"), (False, "nothing")])
def test_the_offline_reward_alone(monkeypatch, ocr, screens, opens, state) -> None:
    game = Game(screens, opens)
    keeper, heard = make(monkeypatch, ocr, game, {"reward"})
    monkeypatch.setattr(reconnect_module, "time", SimpleNamespace(monotonic=lambda: game.now))
    reconnector = Reconnector(game, ConnectionReader(ocr), lambda frame: True, heard.append)
    monkeypatch.setattr(reconnector, "_stop", keeper._stop)
    keeper.collect_reward = reconnector.collect
    keeper.run_everything()
    assert states(heard) == {"reward": state} and game.at == "main", keys(heard)


def test_without_an_icon_there_is_no_reward(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages)
    keeper, heard = make(monkeypatch, ocr, game, {"reward"})
    monkeypatch.setattr(chores_module, "IDLE_ICON", SimpleNamespace(find=lambda frame: None))
    keeper.collect_reward = lambda frame: pytest.fail("nothing was opened")
    keeper.run_everything()
    assert states(heard) == {"reward": "nothing"} and not game.log


def test_eggs_that_fail_do_not_stop_research(monkeypatch, ocr, pictures) -> None:
    levels = a_player(3)
    game = ChoreGame(pictures, levels, [None, "44s"], egg_button="Buy")
    keeper, heard = make(monkeypatch, ocr, game, {"eggs", "research"}, wishes_for(levels))
    keeper.run_everything()
    assert states(heard) == {"eggs": "failed", "research": "done"}, keys(heard)
    assert [entry[0] for entry in game.log] == ["research"] and keys(heard)[-1] == "everything_done"
    assert keeper._notes.due["eggs"] >= game.clock.now + 3000


def test_a_window_that_stays_open_only_fails_its_part(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, tickets=1)
    keeper, heard = make(monkeypatch, ocr, game, {"eggs", "dungeons", "challenges"})

    def stuck():
        raise _StillOpen

    monkeypatch.setattr(keeper, "_eggs", stuck)
    monkeypatch.setattr(keeper, "_dungeon", stuck)
    keeper.run_everything()
    assert states(heard) == {"eggs": "failed", "dungeons": "failed", "challenges": "done"}, keys(heard)
    assert game.log == [1] and keys(heard)[-1] == "everything_done"


def test_a_stop_halfway_ends_the_run(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages)
    keeper, heard = make(monkeypatch, ocr, game, PARTS[3:], stopped=lambda: len(game.log) >= 10)
    keeper.run_everything()
    assert len(game.log) == 10 and game.tickets == 5, keys(heard)
    assert states(heard) == {"forge": "done"} and keys(heard)[-1] == "scan_stopped"
    assert "everything_done" not in keys(heard)


def test_with_nothing_ticked_nothing_is_tapped(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages)
    game.follow = lambda point: None
    keeper, heard = make(monkeypatch, ocr, game, ())
    keeper.run_everything()
    assert keys(heard) == ["everything_done"] and not states(heard)


def test_a_later_watcher_waits(monkeypatch, ocr, pictures) -> None:
    game = ChoreGame(pictures, a_player(1), ["2h 30m", "5h 10m"], running=("Power", "1d 5h"))
    keeper, _ = make(monkeypatch, ocr, game, {"eggs", "research"})
    keeper.run_everything()
    later = ChoreKeeper(game, keeper._eye, keeper._tech_eye, keeper._nest_eye, lambda e: None, Wishes(True, True))
    game.follow = lambda point: None
    assert not later.look(game.screenshot())


def test_a_lost_dungeon_is_not_called_nothing_to_do() -> None:
    said = []
    keeper = DoEverything.__new__(DoEverything)
    keeper.__dict__.update(_out=said.append, missions=None, _parts=frozenset(PARTS))
    keeper._go_home = lambda: True

    def lose(icon, step) -> bool:
        keeper._said.append(BotEvent(EventLevel.WARNING, "dungeon_lost", {}))
        return False

    keeper._daily = lose
    keeper._part("dungeons")
    assert said[-1].state == "failed" and said[-1].notes[0].key == "dungeon_lost"


def test_a_game_that_hangs_ends_it_all_with_one_message(monkeypatch, ocr, screens) -> None:
    game = Game(screens, opens=False)
    game.frozen = True
    keeper, heard = make(monkeypatch, ocr, game, {"reward", "eggs", "research", "dungeons"})
    keeper.collect_reward = lambda frame: None
    keeper.run_everything()
    assert states(heard) == {"reward": "failed"} and keys(heard)[-1] == "game_frozen", keys(heard)
    assert "chores_unknown_window" not in keys(heard)
