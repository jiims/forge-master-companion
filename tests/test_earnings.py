"""Hammers on the anvil, and what an hour brings according to the Offline Reward window."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import pytest
from picture_game import alive

from forge_master.bot import reconnect as reconnect_module
from forge_master.bot import scanner as scanner_module
from forge_master.bot.chores import ChoreKeeper, Wishes
from forge_master.bot.reconnect import EarningsSeen, Reconnector
from forge_master.bot.scanner import StockSeen
from forge_master.domain.matching import StatMatcher
from forge_master.domain.progress import Progress
from forge_master.domain.stats import StatCatalog
from forge_master.ui import app
from forge_master.vision.card import CardReader, Stock
from forge_master.vision.connection import IDLE_ICON, ConnectionReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.techtree import TechReader

RATES = pytest.approx(1.08 * 3600), pytest.approx(1.09 * 60)


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


@pytest.fixture(scope="module")
def screens():
    reward = cv2.imread("tests/data/offline_reward.png")
    return {"main": cv2.imread("tests/data/real_main.jpg"), "reward": reward}


@pytest.mark.parametrize("scale", [0.6, 1.0, 1.3])
def test_the_hammers_and_the_rates_are_read(ocr, screens, scale) -> None:
    main, reward = (cv2.resize(screens[name], None, fx=scale, fy=scale) for name in ("main", "reward"))
    assert CardReader(ocr, StatMatcher(StatCatalog.load())).look(main).stock.hammers == 123_618
    seen = ConnectionReader(ocr).read(reward)
    assert (seen.coins, seen.hammers) == RATES
    x, y = IDLE_ICON.find(main)
    assert abs(x - 68 * scale) < 6 and abs(y - 997 * scale) < 6
    assert IDLE_ICON.find(reward) is None


class Game:
    def __init__(self, screens, opens=True):
        self.screens, self.at, self.now, self.taps, self.opens = screens, "main", 100.0, [], opens
        self.frozen = False

    def screenshot(self):
        self.now += 0.3
        shown = self.screens[self.at]
        return alive(shown, self.now) if self.at == "main" and not self.frozen else shown.copy()

    def tap_and_capture(self, x, y, settle=0.0):
        self.taps.append((self.at, x, y))
        if self.at == "main":
            assert abs(x - 68) < 6 and abs(y - 997) < 6
            self.at = "reward" if self.opens else "main"
        elif abs(x - 374) < 20 and abs(y - 1033) < 20:
            self.at = "main"
        return self.screenshot()


def made(monkeypatch, ocr, game):
    heard, clock = [], SimpleNamespace(monotonic=lambda: game.now)
    monkeypatch.setattr(scanner_module, "time", clock)
    monkeypatch.setattr(reconnect_module, "time", clock)

    def wait(seconds):
        game.now += seconds
        return False

    keeper = ChoreKeeper(
        game, CardReader(ocr, StatMatcher(StatCatalog.load())), TechReader(ocr), HatcheryReader(ocr), heard.append,
        Wishes(),
    )
    reconnector = Reconnector(game, ConnectionReader(ocr), lambda frame: True, heard.append)
    for part in (keeper, reconnector):
        monkeypatch.setattr(part, "_stop", SimpleNamespace(wait=wait, is_set=lambda: False, set=lambda: None))
    keeper.collect_reward = reconnector.collect
    return keeper, heard


def test_reading_the_forge_looks_at_the_offline_reward(monkeypatch, ocr, screens) -> None:
    game = Game(screens)
    keeper, heard = made(monkeypatch, ocr, game)
    keeper.scan_forge()
    (seen,) = (event for event in heard if isinstance(event, EarningsSeen))
    assert (seen.coins, seen.hammers) == RATES
    assert game.at == "main" and [at for at, *_ in game.taps].count("main") == 1


def test_an_icon_that_opens_nothing_is_no_trouble(monkeypatch, ocr, screens) -> None:
    game = Game(screens, opens=False)
    keeper, heard = made(monkeypatch, ocr, game)
    keeper.scan_forge()
    assert len(game.taps) == 1 and not any(isinstance(event, EarningsSeen) for event in heard)


def test_the_forge_page_shows_and_keeps_them(window) -> None:
    window._on_idle_event(StockSeen(Stock("forge", 1e6, level=17, hammers=122_273)))
    window._on_idle_event(EarningsSeen(3888.0, 65.4))
    page = window._forge_page
    assert page._hammers.value() == 122_273
    assert "3.888k coins and 65.4 hammers" in page._earnings.text()
    assert window._progress.holdings["forge"].per_day == 24 * 3888
    window._on_idle_event(EarningsSeen(4000.0, None))
    assert window._progress.holdings["forge"].per_day == 24 * 4000
    window._change_holding("forge", per_day=5e6)
    window._on_idle_event(EarningsSeen(4100.0, None))
    assert window._progress.holdings["forge"].per_day == 5e6  # typed in by hand
    window._save_progress()
    kept = Progress.load(app.PROGRESS_PATH)
    assert kept.hammers == 122_273 and kept.earnings == {"coins": 4100.0, "hammers": 65.4}


def test_the_eggs_alone_keep_the_app_with_the_game(window, monkeypatch) -> None:
    ran = []
    monkeypatch.setattr(window, "_run", lambda worker, on_event: ran.append(worker))
    monkeypatch.setattr(window, "_selected_serial", lambda: "phone")
    monkeypatch.setattr(window._client, "bind", lambda serial: None, raising=False)
    window._missions.setChecked(False)
    ran.clear()
    window._timers_page.load([], frozenset())
    window._sync_idle()
    assert not ran
    window._timers_page.load([], frozenset({"eggs"}))
    window._sync_idle()
    assert len(ran) == 1 and ran[0]._live.wishes.eggs and not ran[0]._live.wishes.research


def test_missions_go_on_while_the_battles_are_worked_out(monkeypatch) -> None:
    done = []

    class Beside:
        def start(self):
            done.append("watching")

        def stop(self):
            done.append("stopped")

    monkeypatch.setattr(app, "advise", lambda account, progress, stopped: done.append("advice"))
    app.AdviceWorker({}, Beside()).start()
    assert sorted(done[:2]) == ["advice", "watching"] and done[-1] == "stopped"
