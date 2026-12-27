"""The offline reward, collected every so many hours and minutes."""

from __future__ import annotations

import time
from datetime import timedelta

import cv2
from test_earnings import Game, made, ocr, screens  # noqa: F401 - fixtures

from forge_master.bot.chores import AFTER_FAILURE, INTERRUPTED, Wishes
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.progress import Progress
from forge_master.game.tech import NODES
from forge_master.ui import app

HOUR = 3600.0


def keys(heard):
    return [event.key for event in heard if isinstance(event, BotEvent)]


def run(keeper, game, seconds):
    end = game.now + seconds
    while game.now < end:
        keeper.look(game.screenshot())
        game.now += 5


def test_it_is_collected_each_time_that_long_has_passed(monkeypatch, ocr, screens) -> None:  # noqa: F811
    game = Game(screens)
    keeper, heard = made(monkeypatch, ocr, game)
    keeper._wishes = Wishes(reward=0.5 * HOUR)
    run(keeper, game, 1.6 * HOUR)
    assert keys(heard) == ["reward_collecting"] * 4 and game.at == "main"
    assert not any(event.level is EventLevel.WARNING for event in heard if isinstance(event, BotEvent))
    keeper._wishes = Wishes()
    run(keeper, game, HOUR)
    assert len(keys(heard)) == 4


def test_when_it_does_not_open_it_is_tried_again_an_hour_later(monkeypatch, ocr, screens) -> None:  # noqa: F811
    game = Game(screens, opens=False)
    keeper, heard = made(monkeypatch, ocr, game)
    keeper._wishes = Wishes(reward=20 * HOUR)
    run(keeper, game, AFTER_FAILURE - 60)
    assert keys(heard) == ["reward_not_found"] and len(game.taps) == 1
    run(keeper, game, 120)
    assert len(game.taps) == 2


def test_an_item_that_comes_up_under_the_tap_is_no_trouble(monkeypatch, ocr, screens) -> None:  # noqa: F811
    """It is left to the equip helper, and the reward waits for a minute."""
    class Forging(Game):
        until = 0.0

        def screenshot(self):
            if self.at == "item" and self.now > self.until:
                self.at = "main"
            return super().screenshot()

        def tap_and_capture(self, x, y, settle=0.0):
            if self.at == "main" and not self.until:
                self.taps.append((self.at, x, y))
                self.at, self.until = "item", self.now + 30
                return self.screenshot()
            assert self.at != "item", "an item was tapped"
            return super().tap_and_capture(x, y, settle)

    game = Forging({**screens, "item": cv2.imread("tests/data/popup_shield.png")})
    keeper, heard = made(monkeypatch, ocr, game)
    keeper._wishes = Wishes(reward=HOUR)
    run(keeper, game, 60 + 2 * INTERRUPTED)
    assert keys(heard) == ["reward_collecting"] and game.at == "main"


def test_the_switch_the_hours_and_the_last_time_are_kept(window, monkeypatch) -> None:
    started = []
    monkeypatch.setattr(window, "_restart_idle", lambda: started.append(window._wishes().reward))
    page, due = window._timers_page, whereabouts(window._client).due
    assert "reward" not in page.chores and window._wishes().reward == 0
    page._hours.setValue(3)
    page._minutes.setValue(30)
    assert not started  # nothing to do while it is off
    page._chores["reward"].setChecked(True)
    assert started == [3.5 * HOUR] and due["reward"] <= time.monotonic()
    window._on_event(BotEvent(EventLevel.ACTION, "reward_collecting", {}))
    assert abs(due["reward"] - time.monotonic() - 3.5 * HOUR) < 5 and "3h 30m" in page._reward_next.text()
    page._hours.setValue(1)
    assert started[-1] == 1.5 * HOUR and abs(due["reward"] - time.monotonic() - 1.5 * HOUR) < 5
    window._save_progress()
    kept = Progress.load(app.PROGRESS_PATH)
    assert kept.chores == {"reward"} and kept.reward_every == 90 and abs(kept.reward_at - time.time()) < 5
    # After a start the time goes on from where it was.
    kept.reward_at -= timedelta(minutes=80).total_seconds()
    window._progress = kept
    due.clear()
    window._show_loaded()
    assert abs(due["reward"] - time.monotonic() - 600) < 5 and page.reward_every == 90


def test_a_time_of_nothing_cannot_be_chosen(window) -> None:
    page = window._timers_page
    page._hours.setValue(0)
    page._minutes.setValue(0)
    assert page.reward_every == 5
    page._hours.setValue(2)
    page._minutes.setValue(0)
    assert page.reward_every == 120


def test_it_says_when_the_reward_is_full_before_it_is_collected(window) -> None:
    page = window._timers_page
    page._hours.setValue(5)
    window._check_timers()
    assert not page._reward_full.isHidden() and "4h" in page._reward_full.text()
    for tree, nodes in NODES.items():
        for node in nodes.values():
            if node.type == "MaxOfflineReward":
                window._tech_page.levels[tree][node.id] = node.max_level
    window._check_timers()
    assert page._reward_full.isHidden()


def test_a_game_that_hangs_is_told_from_one_that_does_not_open_the_window(monkeypatch, ocr, screens) -> None:  # noqa: F811
    """As in a real report: every tap did nothing, and all pictures were the same."""
    game = Game(screens, opens=False)
    game.frozen = True
    keeper, heard = made(monkeypatch, ocr, game)
    keeper._wishes = Wishes(reward=HOUR)
    run(keeper, game, 600)
    assert keys(heard) == ["game_frozen"] and len(game.taps) == 1
