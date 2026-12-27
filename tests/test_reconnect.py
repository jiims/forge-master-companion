"""The game loses its connection, comes back, and hands out an offline reward."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import missions as missions_module, reconnect as reconnect_module
from forge_master.bot.missions import MissionKeeper
from forge_master.bot.reconnect import ALARM, Reconnector
from forge_master.bot.runner import BotRunner, BotSettings
from forge_master.device.adb import Device
from forge_master.domain.decision import DecisionEngine
from forge_master.domain.profile import Profile
from forge_master.domain.stats import StatCatalog
from forge_master.vision.connection import ConnectionReader, Lost, OfflineReward
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.screen import Observation, ScreenState

DATA = Path(__file__).parent / "data"
TAP, COLLECT, CLOSE = (378, 758), (374, 864), (374, 1033)


@pytest.fixture(scope="module")
def reader() -> ConnectionReader:
    ocr = OcrEngine()
    ocr.warm_up()
    return ConnectionReader(ocr)


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.444])
def test_both_pages_are_read(reader, scale) -> None:
    def load(name):
        return cv2.resize(cv2.imread(str(DATA / name)), None, fx=scale, fy=scale)

    def near(point, expected):
        return max(abs(a / scale - b) for a, b in zip(point, expected)) < 8

    lost = reader.read(load("connection_lost.png"))
    assert isinstance(lost, Lost) and near(lost.tap, TAP)
    reward = reader.read(load("offline_reward.png"))
    assert isinstance(reward, OfflineReward)
    assert near(reward.collect, COLLECT) and near(reward.close, CLOSE)
    assert reward.amount == pytest.approx(259.6, abs=0.1)


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.849])
def test_the_window_is_still_there_once_everything_is_collected(reader, scale) -> None:
    picture = cv2.imread(str(DATA / "offline_reward_collected.png"))
    reward = reader.read(cv2.resize(picture, None, fx=scale, fy=scale))
    assert isinstance(reward, OfflineReward) and reward.collect is None
    assert max(abs(a / scale - b) for a, b in zip(reward.close, (302, 785))) < 8


def test_no_other_screen_looks_like_them(reader) -> None:
    ours = {"connection_lost.png", "offline_reward.png", "offline_reward_collected.png"}
    names = {path.name for path in DATA.iterdir()} - ours
    assert len(names) > 10
    for name in names:
        assert reader.read(cv2.imread(str(DATA / name))) is None, name
    assert reader.read(np.zeros((1920, 1080, 3), np.uint8)) is None  # loading, or the screen is off


class Game:
    """A frame is the name of the page that shows."""

    def __init__(self, page="lost", offline_for=0.0, lag=0.0, reward=True, loses=(), leaves=True, stuck=False):
        self.page, self.lag, self.reward, self.loses = page, lag, reward, set(loses)
        self.offline_for, self.leaves, self.stuck = offline_for, leaves, stuck
        self.now, self.amount, self.taps, self.later = 100.0, 259.6, [], []

    def screenshot(self):
        for at, page in list(self.later):
            if self.now >= at:
                self.page = page
                self.later.remove((at, page))
        return self.page

    def ensure_device(self):
        return Device("game", "Game")

    def tap_and_capture(self, x, y, settle=0.0):
        self.screenshot()
        self.taps.append((self.page, (x, y)))
        if len(self.taps) not in self.loses:
            if self.page == "lost" and self.now - 100.0 >= self.offline_for:
                self.page = "loading"
                self.later = [(self.now + 10, "main")]
                if self.reward:
                    self.later.append((self.now + 12, "reward"))
            elif self.page == "reward" and (x, y) == COLLECT:
                self.amount = 0.0
                if not self.leaves:
                    self.page = "main"
            elif self.page == "reward" and (x, y) == CLOSE and not self.stuck:
                self.later = [(self.now + self.lag, "main")]
        self.now += settle
        return self.screenshot()

    def read(self, frame):
        if frame == "lost":
            return Lost(TAP)
        if frame != "reward":
            return None
        return OfflineReward(COLLECT if self.amount else None, CLOSE, self.amount)


def reconnector_for(monkeypatch, game, budget=3000):
    heard = []
    made = Reconnector(game, game, lambda frame: frame == "main", lambda event: heard.append(event.key))
    monkeypatch.setattr(reconnect_module, "time", SimpleNamespace(monotonic=lambda: game.now))

    def wait(seconds):
        nonlocal budget
        budget -= 1
        game.now += seconds
        return budget <= 0

    monkeypatch.setattr(
        made, "_stop", SimpleNamespace(wait=wait, is_set=lambda: budget <= 0, set=lambda: None)
    )
    return made, heard


@pytest.mark.parametrize("lag", [0.0, 1.5, 3.0])
def test_it_reconnects_collects_and_closes(monkeypatch, lag) -> None:
    game = Game(lag=lag)
    made, heard = reconnector_for(monkeypatch, game)
    assert made.look(game.screenshot())
    assert game.taps == [("lost", TAP), ("reward", COLLECT), ("reward", CLOSE)]
    assert game.page == "main"
    assert heard == ["connection_lost", "reward_collecting", "connection_back"]
    assert not made.look(game.screenshot())


def test_a_window_that_was_left_open_with_nothing_to_collect_is_closed(monkeypatch) -> None:
    game = Game(page="reward")
    game.amount = 0.0
    made, heard = reconnector_for(monkeypatch, game)
    assert made.look(game.screenshot())
    assert game.taps == [("reward", CLOSE)] and game.page == "main" and heard[-1] == "connection_back"


def test_a_reward_that_closes_by_itself_or_never_comes(monkeypatch) -> None:
    for game in (Game(leaves=False), Game(reward=False)):
        made, heard = reconnector_for(monkeypatch, game)
        assert made.look(game.screenshot())
        assert game.page == "main" and heard[-1] == "connection_back"
        assert CLOSE not in [point for _, point in game.taps]


@pytest.mark.parametrize("lost", [1, 2, 3])
def test_a_lost_tap_is_made_again(monkeypatch, lost) -> None:
    game = Game(loses=[lost])
    made, _ = reconnector_for(monkeypatch, game)
    made.look(game.screenshot())
    assert game.page == "main" and game.amount == 0.0 and len(game.taps) == 4


def test_a_long_outage_is_reported_once_and_outlasted(monkeypatch) -> None:
    game = Game(offline_for=3600.0)
    made, heard = reconnector_for(monkeypatch, game, budget=20_000)
    made.look(game.screenshot())
    assert heard.count("connection_lost") == heard.count("connection_still_lost") == 1
    assert game.page == "main" and heard[-1] == "connection_back"
    assert len(game.taps) < 3600 / 30, "it does not hammer the page"
    assert ALARM < 3600


def test_a_window_that_will_not_close_is_left_to_the_player(monkeypatch) -> None:
    game = Game(page="reward", stuck=True)
    made, heard = reconnector_for(monkeypatch, game)
    assert made.look(game.screenshot()) and heard[-1] == "reward_not_closing"
    assert not made.look(game.screenshot())  # not again at once


def test_a_mission_is_given_up_when_the_connection_goes(monkeypatch) -> None:
    game = Game()
    made, heard = reconnector_for(monkeypatch, game)
    eye = SimpleNamespace(find_icon=lambda frame: None, read=lambda frame: None)
    keeper = MissionKeeper(game, eye, lambda frame: False, lambda frame: False, lambda event: None, made.look)
    monkeypatch.setattr(missions_module, "time", SimpleNamespace(monotonic=lambda: game.now))
    keeper._visit("lost", opening=False)
    assert game.page == "main" and heard[-1] == "connection_back"


def test_forging_starts_over_afterwards(monkeypatch) -> None:
    """Also when it went while a batch was being forged."""
    game = Game(page="main", reward=True)
    made, _ = reconnector_for(monkeypatch, game)
    auto, start = (600, 1200), (370, 1100)
    pressed, bot = [], None
    tap = game.tap_and_capture

    def tapped(x, y, settle=0.0):
        nonlocal bot
        if (x, y) == auto:
            pressed.append("auto")
            game.page = "dialog"
        elif (x, y) == start:
            pressed.append("start")
            if pressed.count("start") == 2:
                bot.stop()
            game.page = "lost"
        else:
            pressed.append(game.page)
            return tap(x, y, settle)
        return game.page

    game.tap_and_capture = tapped

    class Reader:
        def analyze(self, frame, read_text=True, detail=False):
            if not read_text:
                return Observation(ScreenState.UNKNOWN)
            if frame == "dialog":
                return Observation(ScreenState.AUTO_FORGE_DIALOG, {"start": start})
            return Observation(ScreenState.MAIN, {"auto": auto}) if frame == "main" else Observation(
                ScreenState.UNKNOWN)

    bot = BotRunner(
        game, Reader(), DecisionEngine(StatCatalog.load(), Profile(frozenset({"lifesteal"}), 70.0)),
        BotSettings(), recovery=made,
    )
    bot.run()
    assert pressed == ["auto", "start", "lost", "reward", "reward", "auto", "start"]
