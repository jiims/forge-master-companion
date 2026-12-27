"""Nothing that "Do everything" calls may spend gems, give a fight up, or go on for ever."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from picture_game import DATA, words
from test_dailies import DailyGame, make

from forge_master.bot.chores import ChoreKeeper, Wishes
from forge_master.bot.dailies import DailyKeeper
from forge_master.domain.dailies import ENTER, Choice, DailyPlan
from forge_master.vision.connection import ConnectionReader
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.ocr import OcrEngine

BLUE, WHITE = (255, 96, 0), (255, 255, 255)


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


@pytest.fixture(scope="module")
def pages():
    names = ("forge_done", "forge_tier", "forge_busy", "dungeons", "dungeon", "league", "rivals", "main", "egg_window")
    return {name: cv2.imread(str(DATA / f"real_{name}.jpg")) for name in names}


def gem(frame, center, size=20):
    x, y = center
    points = [(x, y - size), (x + size, y), (x, y + size), (x - size, y)]
    cv2.fillPoly(frame, [np.array(points)], (90, 40, 240))


def gem_button(frame, box, word, price="200"):
    """A blue button with a word, and under it a gem and a price."""
    left, top, right, bottom = box
    middle = (left + right) // 2
    frame[top:bottom, left:right] = BLUE
    words(frame, word, (middle, top + 40), 1.4, WHITE, 4)
    gem(frame, (middle - 45, top + 100))
    words(frame, price, (middle + 25, top + 100), 1.3, WHITE, 3)


def test_a_tier_up_for_gems_is_not_paid(ocr, pages) -> None:
    frame = pages["forge_tier"].copy()
    frame[1535:1590, 450:650] = BLUE
    gem(frame, (495, 1560), 26)
    words(frame, "200", (575, 1560), 1.6, WHITE, 4)
    assert DailyReader(ocr).forge(frame).tier_up is None


def test_no_sweep_or_entry_for_gems(ocr, pages) -> None:
    frame = pages["dungeon"].copy()
    gem_button(frame, (236, 1030, 536, 1165), "Sweep Last")
    gem_button(frame, (611, 1030, 911, 1165), "Enter")
    window = DailyReader(ocr).dungeon(frame)
    assert window.sweep is None and window.enter is None


def test_no_egg_is_hatched_for_gems(ocr, pages) -> None:
    frame = pages["egg_window"].copy()
    gem_button(frame, (400, 1170, 680, 1300), "Hatch")
    assert HatcheryReader(ocr).window(frame, "egg").start is None


@pytest.mark.parametrize("word", ["Continue", "OK", "Claim"])
def test_nothing_with_a_price_leads_on_after_a_fight(ocr, word) -> None:
    frame = np.full((1920, 1080, 3), (60, 120, 60), np.uint8)
    frame[600:1300, 100:980] = 255
    words(frame, "Defeat", (540, 700), 2.0, (0, 0, 0), 4)
    gem_button(frame, (380, 1040, 700, 1180), word, "50")
    assert DailyReader(ocr).go_on(frame) is None


def test_a_reward_is_not_collected_for_gems(ocr) -> None:
    frame = cv2.imread(str(DATA / "offline_reward.png"))
    eye = ConnectionReader(ocr)
    x, y = eye.read(frame).collect
    frame[y - 40 : y + 75, x - 110 : x + 110] = BLUE
    words(frame, "Collect", (x, y - 10), 1.1, WHITE, 3)
    gem(frame, (x - 30, y + 45), 14)
    words(frame, "50", (x + 20, y + 45), 1.0, WHITE, 2)
    assert eye.read(frame).collect is None


def test_a_window_with_no_keys_left_is_not_entered(monkeypatch, ocr, pages) -> None:
    class Spent(DailyGame):
        def page(self):
            frame = super().page()
            if self.at == "dungeon":
                self.cover(frame, (530, 905, 660, 965), "0/2", (595, 935), 1.3)
            return frame

    game = Spent(pages, keys=(0, 2, 0, 0))
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(True), DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == []


def test_an_upgrade_button_that_does_nothing_is_not_tapped_for_ever(monkeypatch, ocr, pages) -> None:
    class Deaf(DailyGame):
        """The last Upgrade does not answer."""

        taps = 0

        def follow(self, point):
            if self.at == "forge" and not self.boxes and not self.done and abs(point[1] - 1576) < 30:
                self.taps += 1
                assert self.taps < 10, "tapped for ever"
                return "forge"
            return super().follow(point)

    game = Deaf(pages)
    keeper, _ = make(ChoreKeeper, monkeypatch, ocr, game, Wishes(forge=True), daily_eye=DailyReader(ocr))
    monkeypatch.setattr(keeper, "_eggs", lambda: None)
    monkeypatch.setattr(keeper, "_research", lambda: None)
    started = game.clock.now
    keeper.look(game.screenshot())
    assert game.clock.now - started < 600 and game.at == "main"


class Stop(Exception):
    pass


@pytest.mark.parametrize("next_step", ["run_dungeons", "scan_timers"])
def test_a_fight_left_behind_is_not_given_up(monkeypatch, ocr, pages, next_step) -> None:
    """Stopped, or the cable lost, during a fight. The fight screen has a red X that gives it up."""

    class Fighting(DailyGame):
        quit = False

        def page(self):
            frame = super().page()
            if self.at == "fight":
                cv2.circle(frame, (540, 1800), 58, (0, 0, 0), -1)
                cv2.circle(frame, (540, 1800), 53, (28, 24, 243), -1)
            return frame

        def follow(self, point):
            if self.at == "fight":
                self.quit = True
                return "main"
            return super().follow(point)

    game = Fighting(pages, keys=(0, 1, 0, 0))
    plan = DailyPlan(True, choices={"ghosttown": Choice(ENTER)})
    first, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))

    def cable_lost(*arguments):
        raise Stop

    monkeypatch.setattr(first, "_wait_out", cable_lost)
    with pytest.raises(Stop):
        first.run_dungeons()
    assert game.at == "fight"

    second, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    getattr(second, next_step)()
    assert not game.quit and game.keys["ghosttown"] == 0
