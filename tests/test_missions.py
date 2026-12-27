"""Missions: what is read from a player's own screens, and what is pressed in a simulated game."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import missions as missions_module
from forge_master.bot.chores import Errands
from forge_master.bot.missions import MissionKeeper
from forge_master.bot.runner import BotRunner, BotSettings
from forge_master.device.tools import DeviceError
from forge_master.ui import app
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.rally import Rallies, RallyReader
from forge_master.vision.screen import Observation, ScreenState

DATA = Path(__file__).parent / "data"
SCALES = [0.75, 1.0, 1080 / 765]


def load(name: str, scale: float = 1.0) -> np.ndarray:
    path = next(DATA.glob(f"{name}.*"))
    return cv2.resize(cv2.imread(str(path)), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


@pytest.fixture(scope="module")
def reader():
    return RallyReader(OcrEngine())


@pytest.mark.parametrize("scale", SCALES)
def test_the_icon_is_found_unless_something_covers_the_screen(reader, scale) -> None:
    frame = load("mission_icon", scale)
    assert reader.find_icon(frame) == pytest.approx((66 * scale, 491 * scale), abs=5)
    assert reader.find_icon((frame * 0.35).astype(np.uint8)) is None


@pytest.mark.parametrize(
    "name", ["list_mounts", "list_pets", "unlocked_pet", "card_item", "card_mount", "rally_done"]
)
def test_other_screens_have_no_icon(reader, name) -> None:
    assert reader.find_icon(load(name)) is None


@pytest.mark.parametrize("scale", SCALES)
def test_the_rallies_screen(reader, scale) -> None:
    def near(x, y):
        return pytest.approx((x * scale, y * scale), abs=4)

    done, join, leave = (reader.read(load(f"rally_{n}", scale)) for n in ("done", "join", "leave"))
    assert (done.collect, done.dismiss) == (near(674, 35), near(597, 430))
    assert done.rewards and done.join is None and not done.joined
    assert join.join == near(590, 341) and join.dismiss is None and not join.joined
    # Leave is noticed, and is no point to press.
    assert leave.joined and leave.join is None and leave.dismiss is None
    assert reader.read(load("mission_icon", scale)) is None


def test_a_button_that_is_greyed_out_is_not_pressed(reader) -> None:
    frame = load("rally_done")
    grey = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    seen = reader.read(grey)
    assert seen.collect is None and seen.dismiss is None


ICON, TITLE, COLLECT, CLOSE = (60, 490), (380, 35), (675, 35), (380, 1100)
BUTTON = (590, 340)
RALLY, FIGHT = 17.0, 40.0


class Game:
    """The main screen and the Rallies screen. Taps show after `lag` seconds."""

    def __init__(self, missions=1, finished=False, lag=0.0, rewards_cover=False, close=True, quiet=False):
        self.now, self.lag = 0.0, lag
        self.left, self.state = missions, "done" if finished else "open" if missions else None
        self.where, self.covered, self.rewards = "main", False, finished
        self.rewards_cover, self.can_close, self.icon_stays = rewards_cover, close, quiet
        self.until, self.pressed, self.fought = 0.0, [], 0
        self.old, self.shows_at = None, 0.0
        self.item, self.closes_first = False, False

    def view(self):
        if self.state == "joined" and self.now >= self.until:
            self.state, self.until = "fight", self.now + FIGHT
        if self.state == "fight" and self.now >= self.until:
            self.state, self.rewards, self.fought = "done", True, self.fought + 1
        if self.where == "main":
            return ("main", ICON if self.state or self.icon_stays else None)
        blank = Rallies(TITLE, close=CLOSE if self.can_close else None)
        if self.covered:
            return ("rallies", blank)
        return ("rallies", Rallies(
            TITLE, COLLECT, rewards=self.rewards,
            joined=self.state == "joined",
            join=BUTTON if self.state == "open" else None,
            dismiss=BUTTON if self.state == "done" else None,
            close=blank.close,
        ))

    def screenshot(self):
        view = self.old if self.now < self.shows_at else self.view()
        self.now += 0.4
        return view

    def tap_and_capture(self, x, y, settle=0.0):
        self.old = self.view()
        self.tap((x, y))
        self.shows_at = self.now + self.lag
        self.now += 0.4
        return self.screenshot()

    def tap(self, point):
        if self.where == "main":
            assert point == ICON, f"tapped the main screen at {point}"
            self.pressed.append("icon")
            if self.item and self.closes_first:
                self.item = False
                return
            self.where = "rallies"
        elif self.covered:
            self.covered = False
        elif point == COLLECT:
            self.pressed.append("collect")
            self.rewards, self.covered = False, self.rewards_cover
        elif point == CLOSE:
            self.pressed.append("close")
            self.where = "main"
        elif point == BUTTON:
            assert self.state in ("open", "done"), f"pressed Leave ({self.state})"
            self.pressed.append("join" if self.state == "open" else "dismiss")
            if self.state == "open":
                self.state, self.until = "joined", self.now + RALLY
            else:
                self.left -= 1
                self.state = "open" if self.left > 0 else None
        else:
            assert point == TITLE

    def eye(self):
        return SimpleNamespace(
            find_icon=lambda frame: frame[1] if frame[0] == "main" else None,
            read=lambda frame: frame[1] if frame[0] == "rallies" else None,
        )


def keeper_for(monkeypatch, game, budget=2000):
    heard = []
    keeper = MissionKeeper(game, game.eye(), lambda frame: frame[0] == "main", lambda frame: game.item, heard.append)
    monkeypatch.setattr(missions_module, "time", SimpleNamespace(monotonic=lambda: game.now))
    # The screens of this game are words, not pictures.
    monkeypatch.setattr(missions_module, "_top", lambda frame: frame)
    monkeypatch.setattr(missions_module, "_alike", lambda one, other: False)

    def wait(seconds):
        nonlocal budget
        budget -= 1
        game.now += seconds
        return budget <= 0

    monkeypatch.setattr(keeper, "_stop", SimpleNamespace(wait=wait, is_set=lambda: budget <= 0))
    return keeper, heard


@pytest.mark.parametrize("lag", [0.0, 1.0, 2.5])
@pytest.mark.parametrize("cover", [False, True])
def test_every_mission_is_joined_and_dismissed_before_the_next(monkeypatch, lag, cover) -> None:
    game = Game(missions=3, lag=lag, rewards_cover=cover)
    keeper, heard = keeper_for(monkeypatch, game)
    assert keeper.look(game.screenshot())
    order = [press for press in game.pressed if press != "collect"]
    assert order == ["icon"] + ["join", "dismiss"] * 3 + ["close"]
    assert game.fought == 3 and not game.rewards and game.where == "main"
    assert heard[-1].key == "mission_none_left" and heard[-1].params == {"joined": 3}


def test_an_old_mission_is_collected_and_dismissed_first(monkeypatch) -> None:
    game = Game(missions=2, finished=True)
    keeper, _ = keeper_for(monkeypatch, game)
    keeper.look(game.screenshot())
    assert game.pressed[:4] == ["icon", "collect", "dismiss", "join"]
    assert game.where == "main" and game.fought == 1


def test_an_icon_with_nothing_behind_it_is_left_alone_for_a_while(monkeypatch) -> None:
    game = Game(missions=0, quiet=True)
    keeper, _ = keeper_for(monkeypatch, game)
    assert keeper.look(game.screenshot())
    assert not keeper.look(game.screenshot())
    game.now += 60
    assert keeper.look(game.screenshot())
    assert game.pressed.count("icon") == 2 and "join" not in game.pressed


def test_a_screen_without_a_way_out_is_waited_on(monkeypatch) -> None:
    game = Game(missions=1, close=False)
    keeper, heard = keeper_for(monkeypatch, game, budget=400)
    keeper.look(game.screenshot())
    assert [e.key for e in heard].count("mission_cannot_leave") == 1
    assert game.fought == 1 and game.where == "rallies"


def test_watching_outlives_a_lost_phone(monkeypatch) -> None:
    game = Game(missions=1)
    keeper, heard = keeper_for(monkeypatch, game, budget=300)
    failures = iter(range(3))
    take = game.screenshot

    def screenshot():
        if next(failures, None) is not None:
            raise DeviceError("gone")
        return take()

    monkeypatch.setattr(game, "screenshot", screenshot)
    keeper.watch()
    assert game.fought == 1
    assert [e.key for e in heard].count("mission_no_phone") == 1
    # Once it is back, the message about the lost phone makes way.
    assert [e.key for e in heard][:3] == ["mission_watching", "mission_no_phone", "mission_watching"]


@pytest.mark.parametrize("busy, pictures", [(False, 12), (True, 60)])
@pytest.mark.parametrize("kind", ["missions", "errands"])
def test_few_pictures_are_taken_while_there_is_nothing_to_do(monkeypatch, kind, busy, pictures) -> None:
    """An emulator keeps some memory for each. Something that is under way goes on quickly."""
    taken, waited = [], []
    phone = SimpleNamespace(screenshot=lambda: taken.append(1))
    keeper = MissionKeeper(phone, None, None, None, lambda event: None)
    watcher = keeper if kind == "missions" else Errands(phone, lambda event: None)
    monkeypatch.setattr(watcher, "look", lambda frame: busy)
    stop = SimpleNamespace(is_set=lambda: sum(waited) >= 60, wait=waited.append)
    monkeypatch.setattr(watcher, "_stop", stop)
    watcher.watch()
    assert len(taken) == pictures


def test_the_player_may_choose_to_look_every_second(window, monkeypatch) -> None:
    taken, waited = [], []
    window._settings_page._paces[1].click()
    assert window._go_live().watch_every == 1
    window._settings_page._paces[5].click()
    assert window._live.watch_every == 5  # a worker that runs hears of it
    window._settings_page._paces[1].click()
    phone = SimpleNamespace(screenshot=lambda: taken.append(1))
    errands = Errands(phone, lambda event: None, live=window._live)
    monkeypatch.setattr(errands, "_stop", SimpleNamespace(is_set=lambda: sum(waited) >= 60, wait=waited.append))
    errands.watch()
    assert len(taken) == 60
    window._store_profile()
    assert app.Progress.load(app.PROGRESS_PATH).watch_every == 1


def test_few_pictures_are_taken_while_a_mission_runs(monkeypatch) -> None:
    game = Game(missions=1)
    keeper, _ = keeper_for(monkeypatch, game, budget=400)
    taken, take = [], game.screenshot
    monkeypatch.setattr(game, "screenshot", lambda: taken.append(game.state) or take())
    keeper.look(game.screenshot())
    assert game.fought == 1
    assert sum(state in ("joined", "fight") for state in taken) <= (RALLY + FIGHT) / 5 + 3


def test_missions_go_before_forging() -> None:
    """The loop sees to them on the main screen, before it opens the forge."""
    log = []

    class Phone:
        def ensure_device(self):
            return SimpleNamespace(label="phone")

        def screenshot(self):
            return np.zeros((1, 1, 3), np.uint8)

        def tap_and_capture(self, x, y, settle=0.0):
            log.append((x, y))
            runner.stop()
            return self.screenshot()

    left = [1, 1]

    def look(frame, over_item=False):
        log.append("missions")
        return bool(left and left.pop())

    main = Observation(ScreenState.MAIN, targets={"auto": (9, 9)})
    reader = SimpleNamespace(analyze=lambda frame, **_: main)
    runner = BotRunner(
        Phone(), reader, None, BotSettings(poll_interval=0),
        missions=SimpleNamespace(look=look, stop=lambda: log.append("stopped")),
    )
    runner.run()
    assert log == ["missions"] * 3 + [(9, 9), "stopped"]


@pytest.mark.parametrize("closes_first", [False, True])
def test_an_item_on_screen_is_only_passed_over_when_told_so(monkeypatch, closes_first) -> None:
    """A tap on the icon may open the missions at once, or first close the item's popup."""
    game = Game(missions=1)
    game.item, game.closes_first = True, closes_first
    keeper, heard = keeper_for(monkeypatch, game)
    assert not keeper.look(game.screenshot()) and not keeper.look(game.screenshot())
    assert not game.pressed and [e.key for e in heard] == ["mission_item_first"]
    assert keeper.look(game.screenshot(), over_item=True)
    assert game.fought == 1 and game.pressed.count("icon") == 1 + closes_first


def test_the_icon_is_found_beside_an_item_popup(reader) -> None:
    popup = cv2.imread(str(DATA.parents[1] / "captures/en_screen_item_popup.jpg"))
    assert reader.find_icon(popup) is None
    unit = popup.shape[1] / 1080
    icon = cv2.resize(load("mission_icon")[455:530, 25:110], None, fx=unit / 0.583, fy=unit / 0.583)
    popup[380 : 380 + icon.shape[0], 8 : 8 + icon.shape[1]] = icon
    assert reader.find_icon(popup) is not None


@pytest.mark.parametrize("collected", [False, True])
def test_a_mission_is_joined_within_seconds(monkeypatch, collected) -> None:
    """Also right after a visit where there was only something to collect."""
    game = Game(missions=1, finished=collected, lag=1.0, rewards_cover=True)
    keeper, _ = keeper_for(monkeypatch, game)
    if collected:
        keeper.look(game.screenshot())
        assert "join" not in game.pressed
        keeper.look(game.screenshot())
    game.left, game.state, appeared = 1, "open", game.now
    game.rewards = True  # there may be some from before, and they can wait
    while "join" not in game.pressed:
        assert game.now - appeared < 8
        if not keeper.look(game.screenshot()):
            game.now += 0.7
    joined = game.pressed.index("join")
    assert "collect" not in game.pressed[game.pressed.index("icon", 1 if collected else 0):joined]


def test_an_icon_that_stays_after_a_visit_is_not_new(monkeypatch) -> None:
    game = Game(missions=0, quiet=True)
    keeper, _ = keeper_for(monkeypatch, game)
    keeper.look(game.screenshot())
    for _ in range(5):
        assert not keeper.look(game.screenshot())
    game.icon_stays = False
    keeper.look(game.screenshot())
    game.icon_stays = True
    assert keeper.look(game.screenshot())


def test_an_item_that_nobody_answers_does_not_cost_the_mission(monkeypatch) -> None:
    game = Game(missions=1)
    game.item = True
    keeper, _ = keeper_for(monkeypatch, game)
    while not keeper.look(game.screenshot()):
        game.now += 0.7
        assert game.now < 20
    assert 10 <= game.now and game.fought == 1


def test_a_screen_that_stays_the_same_is_not_read_over_and_over(monkeypatch, reader) -> None:
    now, asked = [100.0], []
    monkeypatch.setattr(missions_module, "time", SimpleNamespace(monotonic=lambda: now[0]))

    class Eye:
        def find_icon(self, frame):
            return None

        def read(self, frame):
            asked.append(now[0])
            return None

    keeper = MissionKeeper(None, Eye(), lambda frame: True, lambda frame: False, lambda event: None)
    main = cv2.resize(load("real_main"), (1080, 1920))
    for _ in range(80):
        moving = main.copy()
        moving[60:90, int(now[0]) * 7 % 900 :][:, :120] = 255  # something small goes by
        assert not keeper.look(moving)
        now[0] += 1
    assert len(asked) == 3
    now[0] += missions_module.OPEN_SCREEN_EVERY
    begun = len(asked)
    keeper.look(cv2.resize(load("rally_join"), (1080, 1920)))
    assert len(asked) == begun + 1  # another screen is read at once
