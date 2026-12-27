"""Stops, lost cables and windows that come up in the middle of eggs, research, dungeons and scans."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import test_missions
from picture_game import DATA
from test_chores import ChoreGame, a_player, keeper_of, keys, ocr, pictures  # noqa: F401 - fixtures
from test_dailies import DailyGame, make, pages  # noqa: F401 - fixtures

from forge_master.bot.chores import INTERRUPTED, ChoreKeeper, Errands, Live, Switched, Wishes
from forge_master.bot.dailies import FORGIVEN, DailyKeeper
from forge_master.bot.scanner import Scanner
from forge_master.device.tools import DeviceError
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.dailies import Choice, DailyPlan
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.vision.card import CardReader
from forge_master.vision.dailies import DailyReader


@pytest.mark.parametrize("trouble", ["stop", "cable"])
def test_a_page_left_open_is_left_again(monkeypatch, ocr, pictures, trouble) -> None:  # noqa: F811
    game = ChoreGame(pictures, a_player(1), ["44s", "45s"], running=("Power", "1d 5h"))
    keeper, _ = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    look = game.screenshot

    def screenshot():
        if game.at == "pets":
            game.screenshot = look
            raise keeper.Stopped if trouble == "stop" else DeviceError("offline")
        return look()

    game.screenshot = screenshot
    try:
        keeper.look(game.screenshot())
    except DeviceError:
        assert trouble == "cable"
    assert game.at == "pets" and whereabouts(game).away
    # The next worker knows, even with nothing else to do.
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes())
    errands = Errands(game, heard.append, None, keeper, guide=keeper)
    assert errands.look(game.screenshot())
    assert game.at == "main" and not whereabouts(game).away
    assert not errands.look(game.screenshot())


def test_a_page_the_player_opened_is_left_alone(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    game = ChoreGame(pictures, a_player(1), ["44s", "45s"], running=("Power", "1d 5h"))
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes())
    game.at = "menu"
    assert not Errands(game, heard.append, None, keeper, guide=keeper).look(game.screenshot())
    assert game.at == "menu"


def test_an_item_that_comes_up_in_between_keeps_the_rest_for_later(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    popup = cv2.resize(cv2.imread(str(DATA / "popup_shield.png")), (765, 1342))

    class Game(ChoreGame):
        covered = False

        def follow(self, point):
            assert not (self.covered and self.at == "main"), "tapped on the item"
            page = super().follow(point)
            if self.at == "pets" and page == "main" and not self.log[1:]:
                self.covered = True
            return page

        def page(self):
            return popup if self.covered and self.at == "main" else super().page()

    levels = a_player(3)
    game = Game(pictures, levels, ["44s", None])
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    assert keeper.look(game.screenshot())
    assert game.covered and "scan_still_open" not in keys(heard)
    assert not keeper.look(game.screenshot())
    game.covered, game.clock.now = False, game.clock.now + INTERRUPTED
    game.log.append("seen")
    assert keeper.look(game.screenshot())
    assert game.at == "main" and "scan_still_open" not in keys(heard)
    assert not keeper.look(game.screenshot())  # it is done, and waits for the first egg


def test_the_forge_is_not_opened_while_it_runs(monkeypatch, ocr, pages) -> None:  # noqa: F811
    game = DailyGame(pages)
    keeper, _ = make(ChoreKeeper, monkeypatch, ocr, game, Wishes(forge=True), None, DailyReader(ocr))
    opened = []
    monkeypatch.setattr(keeper, "_forge", lambda *arguments: opened.append(arguments))
    ready = SimpleNamespace(auto=(1, 1), hub=(1, 1), stock=SimpleNamespace(level=17, upgrade=None))
    monkeypatch.setattr(keeper, "_home", lambda: ready)
    monkeypatch.setattr(keeper, "_tell_stock", lambda home: None)
    errands = Errands(game, lambda event: None, None, keeper)
    for busy in (True, False):
        errands.busy = busy
        keeper._waits = []
        keeper._see_forge()
        assert len(opened) == (0 if busy else 1)


def test_a_lost_dungeon_gets_another_chance_the_next_day(monkeypatch, ocr, pages) -> None:  # noqa: F811
    game = DailyGame(pages, keys=(0, 2, 0, 0), wins=(False, False))
    plan = DailyPlan(True, False, {"ghosttown": Choice("enter")})
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    for _ in range(3):
        keeper.look(game.screenshot())
        game.clock.now += 3700
    assert len(game.log) == 2
    game.keys = dict.fromkeys(game.keys, 0) | {"ghosttown": 1}
    keeper.look(game.screenshot())
    assert len(game.log) == 2
    game.clock.now += FORGIVEN
    keeper.look(game.screenshot())
    assert len(game.log) == 3


def test_locking_goes_on_after_a_lost_cable(monkeypatch, ocr) -> None:  # noqa: F811
    clock, heard, looks = SimpleNamespace(now=0.0), [], []
    main = cv2.imread(str(DATA / "real_main.jpg"))

    class Phone:
        def screenshot(self):
            looks.append(1)
            if len(looks) in (3, 4):
                raise DeviceError("offline")
            return main

    scanner = Scanner(Phone(), CardReader(ocr, StatMatcher(StatCatalog.load())), heard.append)

    def wait(seconds):
        clock.now += seconds
        return len(looks) > 8

    monkeypatch.setattr(scanner, "_stop", SimpleNamespace(wait=wait, is_set=lambda: len(looks) > 8, set=lambda: None))
    scanner.lock_good()
    assert len(looks) > 8 and keys(heard).count("mission_no_phone") == 1


def test_switches_count_while_a_worker_runs() -> None:
    joined, lost, live = [], [], Live(True, Wishes(), DailyPlan())
    keeper = SimpleNamespace(look=lambda frame, over=False: joined.append(1) or False, stop=lambda: None)
    given = []
    part = SimpleNamespace(take=given.append, look=lambda frame: False, stop=lambda: None, busy=False)
    errands = Errands(None, None, Switched(keeper, live, lambda frame: lost.append(1) or False), part, live=live)
    errands.look(np.zeros(1))
    assert (len(joined), len(lost), errands.greeting) == (1, 0, "mission_watching")
    live.missions = False
    errands.look(np.zeros(1))
    assert (len(joined), len(lost), errands.greeting) == (1, 1, "chores_watching")
    assert given == [live, live]


def test_a_mission_that_is_called_off_does_not_hide_the_next(monkeypatch) -> None:
    class Game(test_missions.Game):
        began = called_off = None

        def view(self):
            if self.state == "joined" and self.called_off is None and self.now - self.began >= 5:
                self.called_off, self.state = self.now, "open"
            return super().view()

        def tap(self, point):
            before = self.state
            super().tap(point)
            if before == "open" and self.state == "joined":
                self.began = self.now

    game = Game(missions=1)
    keeper, _ = test_missions.keeper_for(monkeypatch, game, budget=3000)
    keeper.look(game.screenshot())
    assert game.began - game.called_off < 10 and game.fought == 1


@pytest.mark.parametrize("kind, result", [("sweep", "Continue"), ("enter", "Continue"), ("enter", "X")])
def test_a_fight_that_was_left_is_seen_through(monkeypatch, ocr, pages, kind, result) -> None:  # noqa: F811
    game = DailyGame(pages, keys=(0, 1, 0, 0), wins=(True,), tickets=0, result=result)
    plan = DailyPlan(True, False, {"ghosttown": Choice(kind)})
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    look = game.screenshot

    def screenshot():
        if game.at in ("fight", "result"):
            game.screenshot = look
            raise DeviceError("offline")
        return look()

    game.screenshot = screenshot
    with pytest.raises(DeviceError):
        keeper.look(game.screenshot())
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    errands = Errands(game, heard.append, None, keeper, guide=keeper)
    assert errands.look(game.screenshot())
    assert game.at == "main" and game.keys["ghosttown"] == 0 and not whereabouts(game).away


def test_a_late_picture_does_not_pass_for_the_way_home(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    """Stopped right after a tap, while the pictures still show the main screen."""
    game = ChoreGame(pictures, a_player(1), ["44s", "45s"], running=("Power", "1d 5h"))
    keeper, _ = keeper_of(monkeypatch, ocr, game, Wishes())
    before, tap = game.screenshot(), game.tap_and_capture

    def late(*arguments, **options):
        tap(*arguments, **options)
        return before

    game.tap_and_capture = late
    keeper._see(keeper._tap((383, 1290)))
    assert game.at == "pets" and whereabouts(game).away
    game.tap_and_capture = tap
    assert Errands(game, lambda event: None, None, keeper, guide=keeper).look(game.screenshot())
    assert game.at == "main" and not whereabouts(game).away


def test_locking_stops_on_a_page_that_was_left_open(monkeypatch, ocr) -> None:  # noqa: F811
    looks = []
    phone = SimpleNamespace(screenshot=lambda: looks.append(1) or np.zeros((1342, 765, 3), np.uint8))

    def meanwhile(frame):
        scanner.stop()  # and the others with it, which have nothing more to say than True
        assert len(looks) < 5
        return True

    scanner = Scanner(phone, CardReader(ocr, StatMatcher(StatCatalog.load())), lambda event: None, None, meanwhile)
    whereabouts(phone).away = True
    scanner.lock_good()
    assert len(looks) <= 2
