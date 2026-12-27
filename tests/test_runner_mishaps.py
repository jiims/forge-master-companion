"""Slow pictures, stops at bad moments, windows in the way: what the loop must not do then."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest
import test_loop_against_a_game as loop
from test_loop_against_a_game import BETTER, CONFIRM, EQUIP, GOOD, JUNK, SELL, WORN, Clock, play
from test_runner import AUTO, START, forge_dialog, main_screen

from forge_master.bot import runner as runner_module
from forge_master.bot.runner import BotRunner, BotSettings
from forge_master.device.adb import Device, DeviceError
from forge_master.domain.decision import DecisionEngine
from forge_master.domain.item import Item
from forge_master.domain.matching import StatMatcher
from forge_master.domain.profile import Profile
from forge_master.domain.stats import StatCatalog
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.screen import Observation, ScreenReader, ScreenState

CANCEL = (750, 1680)


class Phone:
    def __init__(self, clock, on_tap=lambda point: None):
        self.clock, self.on_tap, self.taps = clock, on_tap, []

    def ensure_device(self):
        return Device("game", "Game")

    def screenshot(self):
        self.clock.now += 0.3
        return np.zeros((40, 40, 3), np.uint8)

    def tap_and_capture(self, x, y, settle=0.0):
        self.taps.append((x, y))
        self.on_tap((x, y))
        return self.screenshot()


def follow(monkeypatch, phone, analyze, seconds=60.0, wanted=("lifesteal",), **parts):
    """The loop with ``analyze(text)`` as its eyes, until so much time has gone by."""
    clock, events, end = phone.clock, [], phone.clock.now + seconds
    monkeypatch.setattr(runner_module, "time", SimpleNamespace(monotonic=clock.monotonic))

    def look(frame, read_text=True, detail=False):
        if clock.now >= end:
            made.stop()
        return analyze(read_text or detail)

    made = BotRunner(
        phone, SimpleNamespace(analyze=look), DecisionEngine(StatCatalog.load(), Profile(frozenset(wanted), 80.0)),
        BotSettings(), events.append, **parts,
    )

    def sleep(seconds):
        clock.now += seconds

    monkeypatch.setattr(made, "_sleep", sleep)
    made.run()
    return made, [event.key for event in events]


@pytest.mark.parametrize("seconds", [4.5, 6.0, 9.0])
@pytest.mark.parametrize("slow", [{0}, {1}, set(range(99))])
def test_a_slow_picture_never_costs_an_item(monkeypatch, seconds, slow) -> None:
    tap = loop.Game.tap_and_capture

    def tapped(self, *args, **options):
        monkeypatch.setattr(loop, "CAPTURE_SECONDS", seconds if self.taps in slow else 0.3)
        try:
            return tap(self, *args, **options)
        finally:
            monkeypatch.setattr(loop, "CAPTURE_SECONDS", 0.3)

    monkeypatch.setattr(loop.Game, "tap_and_capture", tapped)
    game, _, keys = play(monkeypatch, [JUNK[0], GOOD, JUNK[1], BETTER], 0.5)
    assert game.equipped == [GOOD, BETTER] and "tap_lost" not in keys
    assert GOOD not in game.sold[:1] and BETTER not in game.sold


def test_nothing_is_tapped_after_stop(monkeypatch) -> None:
    phone = Phone(Clock())

    def analyze(text):
        if text:
            made[0].stop()
        return Observation(ScreenState.ITEM_POPUP, {"sell": SELL, "equip": EQUIP}, WORN, JUNK[0])

    made = []
    init = BotRunner.__init__
    monkeypatch.setattr(BotRunner, "__init__", lambda self, *a, **k: (made.append(self), init(self, *a, **k))[1])
    runner, keys = follow(monkeypatch, phone, analyze)
    assert not phone.taps and runner.statistics.items_sold == 0 and keys[-1] == "stopped"


@pytest.mark.parametrize("known", [True, False])
def test_a_question_left_from_before_is_cancelled_and_missions_go_on(monkeypatch, known) -> None:
    state, looks = {"open": True}, []

    def analyze(text):
        if not state["open"]:
            return Observation(ScreenState.UNKNOWN)
        return Observation(ScreenState.SELL_CONFIRM, {"confirm": CONFIRM} | ({"cancel": CANCEL} if known else {}))

    phone = Phone(Clock(), lambda point: state.update(open=point != CANCEL))
    missions = SimpleNamespace(look=lambda frame, over_item=False: bool(looks.append(1)), stop=lambda: None)
    follow(monkeypatch, phone, analyze, missions=missions)
    assert phone.taps == ([CANCEL] if known else []) and looks


def test_a_start_that_was_not_taken_is_pressed_again(monkeypatch) -> None:
    state = {"at": main_screen(), "starts": 0}

    def tapped(point):
        if point == AUTO:
            state["at"] = forge_dialog()
        elif point == START:
            state["starts"] += 1
            if state["starts"] == 2:
                state["at"] = main_screen()

    phone = Phone(Clock(), tapped)
    follow(
        monkeypatch, phone, lambda text: state["at"] if text else Observation(ScreenState.UNKNOWN), 30.0,
        indicator=SimpleNamespace(is_forging=lambda frame, point: bool(phone.taps)),
    )
    assert phone.taps == [AUTO, START, START]


def test_another_page_over_the_forge_is_reported(monkeypatch) -> None:
    state = {"at": main_screen()}

    def tapped(point):
        state["at"] = forge_dialog() if point == AUTO else Observation(ScreenState.UNKNOWN)

    phone = Phone(Clock(), tapped)
    _, keys = follow(
        monkeypatch, phone, lambda text: state["at"] if text else Observation(ScreenState.UNKNOWN),
        120.0, indicator=SimpleNamespace(is_forging=lambda frame, point: bool(phone.taps)),
    )
    assert keys.count("unknown_screen") > 10


def test_items_that_look_the_same_are_all_sold(monkeypatch) -> None:
    same = Item("[Primitive] Stone Ring", (), damage=10)
    game, runner, keys = play(monkeypatch, [same] * 8, 0.3, steps=3000)
    assert len(game.sold) == 8 and "taps_ignored" not in keys


def test_an_equip_counts_once_when_the_next_look_fails(monkeypatch) -> None:
    clock, shown, state = Clock(), [], {"at": GOOD, "worn": WORN, "failed": False}

    def analyze(text):
        return Observation(ScreenState.ITEM_POPUP, {"sell": SELL, "equip": EQUIP}, state["worn"], state["at"])

    def tapped(point):
        if point == EQUIP and state["at"] is GOOD:
            state.update(at=BETTER, worn=GOOD)
        shown.append(point)

    phone = Phone(clock, tapped)
    take = phone.screenshot

    def screenshot():
        if state["at"] is BETTER and len(shown) == 1 and not state["failed"] and not phone_busy[0]:
            state["failed"] = True
            raise DeviceError("offline")
        return take()

    phone_busy, tap = [False], phone.tap_and_capture

    def tap_and_capture(*args, **options):
        phone_busy[0] = True
        try:
            return tap(*args, **options)
        finally:
            phone_busy[0] = False

    phone.screenshot, phone.tap_and_capture = screenshot, tap_and_capture
    _, keys = follow(monkeypatch, phone, analyze, 12.0, ("lifesteal", "attack_speed"))
    assert state["failed"] and keys.count("equip_confirmed") == 1


@pytest.fixture(scope="module")
def reader():
    return ScreenReader(OcrEngine(), StatMatcher(StatCatalog.load()))


@pytest.mark.parametrize("scale", [0.7, 1.0])
def test_skip_and_cancel_of_a_running_research_are_no_item(reader, scale) -> None:
    frame = cv2.resize(cv2.imread("tests/data/real_node_busy.jpg"), None, fx=scale, fy=scale)
    for text in (True, False):
        assert reader.analyze(frame, read_text=text).state is ScreenState.UNKNOWN


def test_a_forge_that_runs_already_is_not_stopped(monkeypatch) -> None:
    """The cable came loose while Start was pressed, or the player started it."""
    phone = Phone(Clock())
    forging = SimpleNamespace(is_forging=lambda frame, point: phone.clock.now < 1055)
    follow(monkeypatch, phone, lambda text: main_screen() if text else Observation(ScreenState.UNKNOWN), 50, indicator=forging)
    assert not phone.taps
    follow(monkeypatch, phone, lambda text: main_screen() if text else Observation(ScreenState.UNKNOWN), 40, indicator=forging)
    assert phone.taps and phone.taps[0] == AUTO
