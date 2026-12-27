"""The equip loop against a game that behaves like the real one: it animates.

A tap takes effect after a while, and until then every screenshot still shows the item that was
already answered. The loop this project started from judged that stale popup again and tapped a
second time, which equipped or sold the *next* item without looking at it.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from forge_master.bot import runner as runner_module
from forge_master.bot.runner import BotRunner, BotSettings
from forge_master.device.adb import Device
from forge_master.domain.decision import DecisionEngine
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Profile
from forge_master.domain.stats import StatCatalog
from forge_master.vision.screen import Observation, ScreenState

SELL, EQUIP, CONFIRM, AUTO, PILE = (1, 1), (2, 1), (3, 1), (4, 1), (5, 1)
CAPTURE_SECONDS = 0.3


def ring(name: str, lifesteal: float, attack_speed: float) -> Item:
    return Item(name, (Substat("lifesteal", lifesteal), Substat("attack_speed", attack_speed)))


WORN = ring("Worn Ring", 10, 20)
GOOD = ring("Good Ring", 19, 39)
BETTER = ring("Better Ring", 19.5, 39.5)
JUNK = [ring(f"Junk Ring {letter}", 2 + index, 3) for index, letter in enumerate("ABC")]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


class Game:
    """Items queue up; a tap changes the screen ``lag`` seconds after it is made."""

    def __init__(self, clock, queue, lag, swaps_in_place=True, loses=(), asks_before_selling=()):
        self.clock, self.queue, self.lag = clock, list(queue), lag
        self.swaps_in_place, self.loses = swaps_in_place, set(loses)
        self.asks = {item.name for item in asks_before_selling}
        self.worn, self.sold, self.equipped = WORN, [], []
        self.asking = False
        self.opened = True
        self.taps = 0
        self._before: Observation | None = None
        self._changes_at = 0.0
        self.shown = self._screen()

    def ensure_device(self) -> Device:
        return Device("game", "Game")

    def screenshot(self) -> np.ndarray:
        self.shown = self._visible()
        self.clock.now += CAPTURE_SECONDS
        return np.zeros((4, 4, 3), np.uint8)

    def tap_and_capture(self, x, y, settle=0.0) -> np.ndarray:
        self.taps += 1
        if self.clock.now >= self._changes_at and self.taps not in self.loses:
            before = self._screen()
            self._react((x, y))
            self._before, self._changes_at = before, self.clock.now + self.lag
        elif self.taps not in self.loses:
            # Too early: the game takes it, and it lands on what comes next.
            self._react((x, y))
        self.clock.now += settle
        return self.screenshot()

    def _visible(self) -> Observation:
        if self._before is not None and self.clock.now < self._changes_at:
            return self._before
        return self._screen()

    def _screen(self) -> Observation:
        if not self.queue or not self.opened:
            targets = {"auto": AUTO}
            if self.queue:
                targets["pile"] = PILE
            return Observation(ScreenState.MAIN, targets)
        if self.asking:
            return Observation(ScreenState.SELL_CONFIRM, {"confirm": CONFIRM})
        return Observation(
            ScreenState.ITEM_POPUP, {"sell": SELL, "equip": EQUIP}, self.worn, self.queue[0]
        )

    def _react(self, point) -> None:
        if point == PILE:
            self.opened = True
        if not self.queue or not self.opened:
            return
        item = self.queue[0]
        if self.asking:
            if point == CONFIRM:
                self.asking = False
                self.sold.append(self.queue.pop(0))
        elif point == SELL:
            if item.name in self.asks:
                self.asking = True
            else:
                self.sold.append(self.queue.pop(0))
        elif point == EQUIP:
            self.equipped.append(item)
            old, self.worn = self.worn, item
            if self.swaps_in_place:
                self.queue[0] = old
            else:
                self.queue.pop(0)


def play(monkeypatch, queue, lag, settings=BotSettings(), opened=True, steps=400, missions=None, **behaviour):
    clock = Clock()
    monkeypatch.setattr(runner_module, "time", SimpleNamespace(monotonic=clock.monotonic))
    game = Game(clock, queue, lag, **behaviour)
    game.opened = opened
    events = []
    bot = None

    class Reader:
        looks = 0

        def analyze(self, frame, read_text=True, detail=False):
            self.looks += 1
            if self.looks > steps:
                bot.stop()
            shown = game.shown
            if shown.state is ScreenState.MAIN:
                if not game.queue:
                    bot.stop()
                if not read_text:
                    return Observation(ScreenState.UNKNOWN)
            return shown

    profile = Profile(frozenset({"lifesteal", "attack_speed"}), 80.0)
    bot = BotRunner(
        game, Reader(), DecisionEngine(StatCatalog.load(), profile), settings, events.append,
        missions=missions and missions(game),
    )

    def sleep(seconds: float) -> None:
        clock.now += seconds

    bot._sleep = sleep
    bot.run()
    assert not [e for e in events if e.key == "unexpected_error"], events[-3:]
    return game, bot, [event.key for event in events]


LAGS = [0.0, 0.05, 0.2, 0.31, 0.5, 0.9, 1.4, 2.5]


@pytest.mark.parametrize("swaps_in_place", [True, False])
@pytest.mark.parametrize("lag", LAGS)
def test_only_the_intended_items_are_equipped(monkeypatch, lag, swaps_in_place) -> None:
    queue = [GOOD, JUNK[0], JUNK[1], BETTER, JUNK[2]]
    game, bot, _ = play(monkeypatch, queue, lag, swaps_in_place=swaps_in_place)
    assert game.equipped == [GOOD, BETTER]
    assert game.worn == BETTER
    replaced = [WORN, GOOD] if swaps_in_place else []
    assert sorted(i.name for i in game.sold) == sorted(i.name for i in [*JUNK, *replaced])
    assert bot.statistics.items_equipped == 2
    assert bot.statistics.items_reviewed == 5, "every item is judged once, and none is skipped"
    assert bot.statistics.items_sold == len(game.sold)


@pytest.mark.parametrize("lag", LAGS)
def test_a_sale_the_game_asks_about_is_confirmed_once(monkeypatch, lag) -> None:
    game, _, _ = play(monkeypatch, [JUNK[0], GOOD, JUNK[1]], lag, asks_before_selling=[JUNK[0]])
    assert game.equipped == [GOOD]
    assert game.sold == [JUNK[0], WORN, JUNK[1]]


@pytest.mark.parametrize("lost", [1, 2, 3])
def test_a_tap_the_phone_loses_is_made_again(monkeypatch, lost) -> None:
    game, bot, keys = play(monkeypatch, [GOOD, JUNK[0]], 0.4, loses=[lost])
    assert "tap_lost" in keys
    assert game.equipped == [GOOD]
    assert game.sold == [WORN, JUNK[0]]
    assert bot.statistics.items_sold == 2


def test_a_game_that_ignores_every_tap_stops_the_loop(monkeypatch) -> None:
    # A pile of equal items looks the same after each sale, so it takes longer to be sure.
    most = BotSettings().lost_taps * runner_module.LIKE_EACH_OTHER
    game, _, keys = play(monkeypatch, [JUNK[0]], 0.4, loses=range(1, 100), steps=2000)
    assert "taps_ignored" in keys
    assert game.taps == most


def test_items_waiting_in_the_pile_are_opened_before_forging_more(monkeypatch) -> None:
    game, _, keys = play(monkeypatch, [JUNK[0], GOOD], 0.6, opened=False)
    assert game.equipped == [GOOD]
    assert keys.count("opening_pile") == 1
    assert "opening_dialog" not in keys


def test_advice_never_taps(monkeypatch) -> None:
    game, _, keys = play(monkeypatch, [GOOD], 0.0, BotSettings(advise_only=True), steps=60)
    assert game.taps == 0
    assert keys.count("decision") == 1, "one item on screen is one piece of advice"


def test_an_unreadable_item_is_never_sold(monkeypatch) -> None:
    blurred = Item("Good Ring", (Substat("lifesteal", 19.0),), complete=False)
    game, _, keys = play(monkeypatch, [blurred], 0.0)
    assert game.taps == 0
    assert "unreadable_giving_up" in keys


class Mission:
    """Shows up while an item is on screen. The game goes back to its pile afterwards."""

    def __init__(self, game, at) -> None:
        self.game, self.at, self.taken_over = game, at, None

    def look(self, frame, over_item=False):
        shown = self.game.shown
        if self.taken_over or len(self.game.sold) + len(self.game.equipped) < self.at:
            return False
        if shown.state is ScreenState.ITEM_POPUP and not over_item:
            return False
        self.taken_over = shown.candidate.name if shown.candidate else "nothing"
        self.game.opened = False
        self.game.clock.now += 60
        return True

    def stop(self):
        pass


@pytest.mark.parametrize("lag", LAGS)
@pytest.mark.parametrize("at", range(5))
def test_a_mission_interrupts_the_pile_and_no_item_is_lost(monkeypatch, lag, at) -> None:
    made = []

    def missions(game):
        made.append(Mission(game, at))
        return made[0]

    queue = [JUNK[0], GOOD, JUNK[1], BETTER, JUNK[2]]
    game, bot, _ = play(monkeypatch, queue, lag, missions=missions)
    # Before the pile was done, and never while an item worth wearing was on offer.
    assert made[0].taken_over.startswith(("Junk", "Worn", "Good")) or at > 3
    assert made[0].taken_over not in ("Better Ring",)
    assert game.equipped == [GOOD, BETTER]
    assert sorted(i.name for i in game.sold) == sorted(i.name for i in [*JUNK, WORN, GOOD])


def test_missions_are_joined_in_advice_mode_too(monkeypatch) -> None:
    made = []

    def missions(game):
        made.append(Mission(game, 0))
        return made[0]

    game, _, _ = play(
        monkeypatch, [GOOD], 0.0, BotSettings(advise_only=True), opened=False, steps=60,
        missions=missions,
    )
    assert made[0].taken_over == "nothing" and game.taps == 0
