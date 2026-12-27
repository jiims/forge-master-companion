"""The forge upgrade, the dungeons and the league, in a game made of a player's own windows."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from picture_game import DATA, alive, near, words

from forge_master.bot import dailies as dailies_module
from forge_master.bot import scanner as scanner_module
from forge_master.bot.chores import ChoreKeeper, Wishes
from forge_master.bot.dailies import DailyKeeper, RivalsSeen
from forge_master.domain.dailies import DUNGEONS, ENTER, SKIP, SWEEP, Choice, DailyPlan, level_at, level_number
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.game.arena import Opponent, best, chance
from forge_master.game.forge import upgrade
from forge_master.vision.card import CardReader
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.techtree import TechReader

W, H = 1080, 1920
DOOR, SKULL, FORGE = (321, 1808), (101, 1808), (747, 1549)
OPENS = dict(zip(DUNGEONS, ((829, 419), (829, 678), (829, 940), (828, 1201))))
EASIER, HARDER, SWEEP_AT, ENTER_AT, CLOSE = (365, 676), (747, 676), (386, 1087), (761, 1086), (546, 1300)
RIVAL_AT, RIVALS_CLOSE = [(788, y) for y in (668, 873, 1079, 1282, 1487)], (540, 1690)


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


def on_a_screen(window, scale=1.95):
    """A picture of a window alone, in the middle of a dark screen."""
    window = cv2.resize(window, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    height, width = window.shape[:2]
    frame = np.full((H, W, 3), 12, np.uint8)
    frame[400 : 400 + height, (W - width) // 2 : (W - width) // 2 + width] = window
    return frame


@pytest.fixture(scope="module")
def pages():
    def load(name):
        return cv2.imread(str(DATA / f"real_{name}.jpg"))

    names = ("forge_done", "forge_tier", "forge_busy", "dungeons", "dungeon", "league", "rivals", "main")
    ends = {name: cv2.imread(str(DATA / f"real_{name}.png")) for name in ("dungeon_won", "dungeon_lost")}
    for name in ("won", "lost"):
        ends[f"challenge_{name}"] = on_a_screen(cv2.imread(str(DATA / f"real_challenge_{name}.png")))
    ends["challenge_fight"] = cv2.resize(cv2.imread(str(DATA / "real_challenge_fight.png")), (W, H))
    return {name: load(name) for name in names} | ends


def test_the_windows_of_the_real_game_are_read(ocr, pages) -> None:
    eye = DailyReader(ocr)
    done, tier, busy = (eye.forge(pages[f"forge_{name}"]) for name in ("done", "tier", "busy"))
    assert done.upgrade is not None and done.running is done.tier_up is None
    assert (tier.price, tier.coins, tier.upgrade) == (116e3, 20.3e6, None) and tier.tier_up is not None
    assert busy.running.seconds == 32 * 60 + 30 and busy.upgrade is busy.tier_up is None  # Skip costs gems
    assert [(d.name, d.keys) for d in eye.dungeons(pages["dungeons"])] == list(zip(DUNGEONS, (0, 2, 2, 2)))
    window = eye.dungeon(pages["dungeon"])
    assert (window.level, window.keys, window.harder) == ("18-7", 2, None)
    assert None not in (window.easier, window.sweep, window.enter)
    league, rivals = eye.league(pages["league"]), eye.rivals(pages["rivals"])
    assert (league.power, league.stars, rivals.tickets) == (1.62e9, 48, 5)
    assert [(r.power, r.stars) for r in rivals.opponents] == [
        (4.84e9, 5), (1.45e9, 4), (26.6e9, 3), (1.51e9, 2), (1.3e9, 1),
    ]
    assert _pick(league.power, rivals.opponents).stars == 4  # the player's own example
    assert all(near(rival.profile, (214, 670 + 205 * n)) for n, rival in enumerate(rivals.opponents))
    assert eye.dungeons(pages["dungeon"]) is None and eye.forge(pages["main"]) is None
    main = pages["main"].copy()
    assert eye.has_dot(main, DOOR) and eye.has_dot(main, SKULL)
    main[1750:1810, 360:420] = main[1890, 540]
    assert not eye.has_dot(main, DOOR)


def _pick(ours, rivals):
    return best(rivals, [chance(ours, rival.power) for rival in rivals])


def test_five_stars_are_worth_a_risk_but_not_a_lost_cause() -> None:
    def pick(*rivals):
        return _pick(1e9, [Opponent(str(i), power, stars) for i, (power, stars) in enumerate(rivals)]).stars

    assert pick((1.1e9, 5), (0.9e9, 3)) == 5 and pick((1.8e9, 5), (0.9e9, 3)) == 3
    assert pick((0.5e9, 5), (0.1e9, 4)) == 5
    assert chance(1e9, 1e9) == 0.5 and best([], []) is None


class DailyGame:
    """Taps on anything that is not expected fail. A fight moves, and ends in a window of its own."""

    def __init__(self, pages, keys=(0, 2, 2, 2), wins=(), result="Continue", tickets=5, coins=20.3e6, paid=8, done=True):
        self.pages, self.clock = pages, SimpleNamespace(now=100.0)
        self.keys = dict(zip(DUNGEONS, keys))
        self.level, self.top, self.result = {name: 30 for name in DUNGEONS}, 30, result
        self.wins, self.tickets, self.stars, self.at, self.until = list(wins), tickets, 48, "main", 0.0
        self.coins, self.boxes, self.done, self.running, self.forge_level = coins, paid, done, False, 17
        self.log, self.inside, self.fight, self.won, self.lately = [], None, None, False, 0.0
        self.bursts, self.lost = [], []

    def cover(self, frame, box, text, center, scale=1.3, ground=(255, 255, 255), color=(0, 0, 0)):
        left, top, right, bottom = box
        frame[top:bottom, left:right] = ground
        words(frame, text, center, scale, color, 3)

    def page(self):
        if self.at == "fight" and self.clock.now >= self.until:
            self.at = "result"
            if self.fight == "challenge":
                self.stars += self.won
            elif self.won:
                self.keys[self.inside] -= 1
        if self.at == "main":
            frame = self.pages["main"].copy()
            for (x, y), left in ((DOOR, any(self.keys.values())), (SKULL, self.tickets)):
                if not left:
                    frame[1755:1812, x + 45 : x + 95] = frame[1890, 540]
            self.cover(frame, (670, 1530, 825, 1580), f"Level {self.forge_level}", (747, 1556), 0.95, (255, 96, 0), (255, 255, 255))
            frame[1595:1650, 660:830] = frame[1700, 750]
            if self.running:
                words(frame, "2d 3h", (747, 1617), 0.9, (0, 0, 0), 3)
            return frame
        if self.at == "forge":
            name = "forge_done" if self.done else "forge_tier" if self.boxes else "forge_busy" if self.running else "start"
            frame = self.pages["forge_done" if name == "start" else name].copy()
            if name == "start":
                frame[1320:1460, 150:930] = 255
            self.cover(frame, (385, 340, 490, 384), f"{self.coins / 1e6:.3g}m", (437, 362), 0.9, (30, 30, 30), (255, 255, 255))
            return frame
        if self.at == "dungeons":
            frame = self.pages["dungeons"].copy()
            for name, (x, y) in OPENS.items():
                self.cover(frame, (800, y - 95, 900, y - 40), f"{self.keys[name]}/2", (850, y - 67), 1.2, (120, 120, 120), (255, 255, 255))
            return frame
        if self.at == "dungeon":
            frame, level = self.pages["dungeon"].copy(), self.level[self.inside]
            self.cover(frame, (440, 678, 640, 730), "{}-{}".format(*level_at(level)), (540, 704), 1.3)
            self.cover(frame, (530, 905, 660, 965), f"{self.keys[self.inside]}/2", (595, 935), 1.3)
            if level < self.top:
                cv2.fillPoly(frame, [np.array([(715, 636), (715, 716), (790, 676)])], (255, 96, 0))
            return frame
        if self.at == "league":
            frame = self.pages["league"].copy()
            self.cover(frame, (800, 1490, 860, 1530), str(self.stars), (830, 1510), 1.0, (60, 30, 0), (255, 255, 255))
            return frame
        if self.at == "rivals":
            frame = self.pages["rivals"].copy()
            self.cover(frame, (520, 428, 600, 480), f"{self.tickets}/5", (560, 454), 1.1, (30, 30, 30), (255, 255, 255))
            return frame
        frame = np.full((H, W, 3), (60, 120, 60), np.uint8)
        if self.at == "fight":
            x = int(self.clock.now * 137) % 800
            frame[900 : 1200, x : x + 250] = (20, 20, 200)
            frame[700 : 850, 800 - x : 1000 - x] = (200, 20, 20)
            return frame
        if self.result.startswith("real") and self.fight == "challenge":
            return self.pages["challenge_won" if self.won else "challenge_lost"].copy()
        if self.result.startswith("real"):
            return cv2.resize(self.pages["dungeon_won" if self.won else "dungeon_lost"], (W, H), interpolation=cv2.INTER_AREA)
        frame[600:1300, 100:980] = 255
        words(frame, "Victory" if self.won else "Defeat", (540, 700), 2.0, (0, 0, 0), 4)
        if self.result == "X":
            cv2.circle(frame, (540, 1300), 58, (0, 0, 0), -1)
            cv2.circle(frame, (540, 1300), 53, (28, 24, 243), -1)
        else:
            cv2.rectangle(frame, (400, 1050), (680, 1150), (255, 96, 0), -1)
            words(frame, self.result, (540, 1100), 1.4, (255, 255, 255), 3)
        return frame

    def screenshot(self):
        self.clock.now += 0.3
        page = self.page()
        return alive(page, self.clock.now) if self.at == "main" else page.copy()

    def tap_and_capture(self, x, y, settle=0.0):
        before, self.at = self.at, self.follow((x, y))
        assert self.at is not None, f"tapped {x, y} on {before}"
        return self.screenshot()

    def tap_often_and_capture(self, x, y, times, settle=0.0):
        self.bursts.append(times)
        for _ in range(times):
            if (self.at, x > 540, self.level.get(self.inside)) == ("dungeon", True, self.top):
                continue  # the arrow is gone, and nothing is in its place
            if self.lost and self.lost.pop(0):
                continue
            self.follow((x, y))
        return self.screenshot()

    def begin(self, kind):
        self.fight, self.until = kind, self.clock.now + 25
        self.won = self.wins.pop(0) if self.wins else True
        return "fight"

    def follow(self, point):
        at = self.at
        if at == "main":
            return next((to for spot, to in ((DOOR, "dungeons"), (SKULL, "league"), (FORGE, "forge")) if near(point, spot)), None)
        if at == "forge":
            if near(point, (540, 1736)):
                return "main"
            if self.done and near(point, (528, 1576)):
                self.done, self.forge_level = False, self.forge_level + 1
                return "forge"
            if not self.done and self.boxes and near(point, (539, 1506)):
                assert self.coins >= 116e3
                self.boxes, self.coins = self.boxes - 1, self.coins - 116e3
                self.log.append("paid")
                return "forge"
            if not self.done and not self.boxes and not self.running and near(point, (528, 1576)):
                self.running = True
                return "forge"
        if at == "dungeons":
            for name, spot in OPENS.items():
                if near(point, spot):
                    self.inside = name
                    return "dungeon"
            return "main" if near(point, DOOR) else None
        if at == "dungeon":
            level = self.level[self.inside]
            if near(point, EASIER) or near(point, HARDER) and level < self.top:
                self.level[self.inside] += 1 if point[0] > 540 else -1
                return at
            if near(point, SWEEP_AT):
                self.keys[self.inside] -= 1
                self.log.append((SWEEP, self.inside, level))
                self.won, self.fight = True, "sweep"
                return "result"
            if near(point, ENTER_AT):
                self.log.append((ENTER, self.inside, level))
                return self.begin("dungeon")
            return "dungeons" if near(point, CLOSE) else None
        if at == "league":
            return "rivals" if near(point, (543, 1663)) else "main" if near(point, SKULL) else None
        if at == "rivals":
            if near(point, RIVALS_CLOSE):
                return "league"
            for index, spot in enumerate(RIVAL_AT):
                if near(point, spot):
                    assert self.tickets
                    self.tickets -= 1
                    self.log.append(index)
                    return self.begin("challenge")
        if at == "result" and self.fight == "challenge" and self.result.startswith("real"):
            return "league" if near(point, (556, 1375) if self.won else (548, 1350)) else None
        if at == "result" and near(point, (540, 1300 if self.result == "X" else 1100 if self.result[:4] != "real" else 1356 if self.won else 1138)):
            return "league" if self.fight == "challenge" else "dungeon" if self.result == "real window" else "dungeons"
        return None


def make(kind, monkeypatch, ocr, game, *arguments, **options):
    heard = []
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: game.clock.now))
    keeper = kind(
        game, CardReader(ocr, StatMatcher(StatCatalog.load())), TechReader(ocr), HatcheryReader(ocr),
        heard.append, *arguments, **options,
    )

    def wait(seconds):
        game.clock.now += seconds
        return False

    monkeypatch.setattr(keeper, "_stop", SimpleNamespace(wait=wait, is_set=lambda: False, set=lambda: None))
    return keeper, heard


def keys(heard):
    return [event.key for event in heard if hasattr(event, "key")]


def test_dungeons_are_swept_or_entered_as_chosen(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(1, 1, 2, 2))
    game.level["invasion"] = 27  # left there by the player
    plan = DailyPlan(True, choices={"hammerthief": Choice(ENTER, 1), "ghosttown": Choice(SKIP), "invasion": Choice(SWEEP)})
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [
        (ENTER, "hammerthief", 29), (SWEEP, "invasion", 30), (SWEEP, "invasion", 30),
        (SWEEP, "zombierush", 30), (SWEEP, "zombierush", 30),
    ], keys(heard)
    assert game.at == "main" and game.keys["ghosttown"] == 1
    assert keys(heard).count("dungeon_swept") == 4 and "dungeon_won" in keys(heard)


@pytest.mark.parametrize("result", ["Continue", "X"])
def test_a_dungeon_that_is_lost_twice_is_left_alone(monkeypatch, ocr, pages, result) -> None:
    game = DailyGame(pages, keys=(0, 2, 0, 0), wins=[False] * 9, result=result)
    plan = DailyPlan(True, choices={"ghosttown": Choice(ENTER)})
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [(ENTER, "ghosttown", 30)] * 2 and keys(heard).count("dungeon_lost") == 2


def test_challenges_go_to_the_best_odds_until_the_tickets_are_gone(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, tickets=2, wins=[4, 0], result="Claim")
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(challenges=True), DailyReader(ocr))
    keeper.run_challenges()
    assert game.log == [1, 1] and game.tickets == 0 and game.at == "main", keys(heard)
    assert {"challenge_won", "challenge_lost"} <= set(keys(heard))
    seen = next(event for event in heard if isinstance(event, RivalsSeen))
    assert seen.chosen == 1 and len(seen.rivals) == 5


def test_only_a_red_dot_calls_for_a_visit_and_then_all_are_done_in_a_row(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(0, 0, 0, 0), tickets=0)
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(True, True), DailyReader(ocr))
    assert not keeper.look(game.screenshot())
    game.keys["invasion"], game.clock.now = 2, game.clock.now + 60
    assert keeper.look(game.screenshot())
    assert game.log == [(SWEEP, "invasion", 30)] * 2 and game.at == "main"


def test_the_forge_is_upgraded_and_paid_for(monkeypatch, ocr, pages) -> None:
    assert upgrade(18).steps == 8
    game = DailyGame(pages)
    keeper, heard = make(ChoreKeeper, monkeypatch, ocr, game, Wishes(forge=True), daily_eye=DailyReader(ocr))
    monkeypatch.setattr(keeper, "_eggs", lambda: None)
    monkeypatch.setattr(keeper, "_research", lambda: None)
    keeper.look(game.screenshot())
    assert game.log == ["paid"] * 8 and game.running and game.at == "main", keys(heard)
    assert game.forge_level == 18


def test_the_forge_waits_for_enough_coins(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, coins=0.3e6, done=False)
    keeper, heard = make(ChoreKeeper, monkeypatch, ocr, game, Wishes(forge=True), daily_eye=DailyReader(ocr))
    monkeypatch.setattr(keeper, "_eggs", lambda: None)
    monkeypatch.setattr(keeper, "_research", lambda: None)
    keeper.look(game.screenshot())
    assert game.log == ["paid"] * 2 and not game.running and game.at == "main", keys(heard)


@pytest.mark.parametrize("by_itself", [True, False])
def test_all_dungeons_are_done_without_going_to_the_main_screen(monkeypatch, ocr, pages, by_itself) -> None:
    game, asked = DailyGame(pages, keys=(2, 2, 2, 2)), []
    missions = SimpleNamespace(look=lambda frame: asked.append(len(game.log)), stop=lambda: None)
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(True), DailyReader(ocr), missions=missions)
    before, homes = game.page, []

    def page():
        homes.append(len(game.log)) if game.at == "main" else None
        return before()

    game.page = page
    keeper.look(game.screenshot()) if by_itself else keeper.run_dungeons()
    assert len(game.log) == 8 and game.at == "main" and set(homes) == {0, 8}


def test_missions_come_between_two_challenges(monkeypatch, ocr, pages) -> None:
    monkeypatch.setattr(dailies_module, "MOST_STAY", 0.0)  # as after a fight that took long
    game, asked = DailyGame(pages, tickets=2), []
    missions = SimpleNamespace(look=lambda frame: asked.append((game.at, len(game.log))), stop=lambda: None)
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(), DailyReader(ocr), missions=missions)
    keeper.run_challenges()
    assert {("main", 1), ("main", 2)} <= set(asked)  # after each of them


@pytest.mark.parametrize("asked, played", [((2, 5), 15), ((1, 2), 2), ((9, 9), 30)])
def test_the_arrows_go_to_the_level_that_was_chosen(monkeypatch, ocr, pages, asked, played) -> None:
    game = DailyGame(pages, keys=(0, 1, 0, 0))
    plan = DailyPlan(choices={"ghosttown": Choice(SWEEP, level=asked)})
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [(SWEEP, "ghosttown", played)]
    assert len(game.bursts) <= 4 and max(game.bursts, default=0) <= 8


def test_ten_stages_make_a_chapter() -> None:
    assert [level_at(number) for number in (1, 10, 11, 141, 150)] == [(1, 1), (1, 10), (2, 1), (15, 1), (15, 10)]
    assert all(level_number(level_at(number)) == number for number in range(1, 400))
    kept = DailyPlan.from_dict({"choices": {"invasion": [ENTER, 0, [15, 14]]}})  # from before
    assert kept.choices["invasion"].level == (15, 10)


def test_a_lost_tap_on_the_way_to_a_level_is_made_up_for(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(0, 1, 0, 0))
    game.lost = [False, True, False, False, True]
    plan = DailyPlan(choices={"ghosttown": Choice(ENTER, level=(1, 5))})
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [(ENTER, "ghosttown", 5)] and game.bursts == [8, 8, 8, 1, 2]


def test_from_far_below_it_goes_up_to_the_highest(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(0, 1, 0, 0))
    game.level["ghosttown"] = 3
    plan = DailyPlan(choices={"ghosttown": Choice(SWEEP, 2)})
    keeper, _ = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [(SWEEP, "ghosttown", 28)]


@pytest.mark.parametrize("scale", [1.0, 2.045])
def test_the_window_of_a_won_dungeon(ocr, pages, scale) -> None:
    eye = DailyReader(ocr)
    won = cv2.resize(pages["dungeon_won"], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    assert near(eye.go_on(won), (261 * scale, 652 * scale)) and eye.outcome(won) is True
    # The level stands behind it, and in a fight. That is not the window to choose one in.
    assert eye.dungeon(won) is None and eye.dungeons(won) is None
    fight = won.copy()
    fight[: int(130 * scale)] = 255
    words(fight, "Difficulty 15 - 1", (int(264 * scale), int(80 * scale)), 1.0 * scale, (0, 0, 0), 3)
    assert eye.dungeon(fight) is None
    assert all(eye.outcome(pages[name]) is None for name in ("dungeons", "dungeon", "main"))


@pytest.mark.parametrize("scale", [1.0, 1.545])
def test_the_window_of_a_lost_dungeon(ocr, pages, scale) -> None:
    eye = DailyReader(ocr)
    lost = cv2.resize(pages["dungeon_lost"], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    assert near(eye.go_on(lost), (372 * scale, 752 * scale)) and eye.outcome(lost) is False
    assert eye.dungeon(lost) is None
    # The fight as it was before the window came up: nothing to press, and above all not Leave.
    fight = cv2.convertScaleAbs(lost, alpha=6)
    fight[int(440 * scale) : int(850 * scale)] = 0
    assert eye.go_on(fight) is eye.dungeon(fight) is eye.close(fight) is None


@pytest.mark.parametrize("result", ["real", "real window"])
def test_a_real_defeat_is_left_with_okay_and_counted_as_lost(monkeypatch, ocr, pages, result) -> None:
    """Wherever the game goes from there, and even if the key were gone."""
    class Costly(DailyGame):
        def begin(self, kind):
            self.keys[self.inside] -= 1
            return super().begin(kind)

    game = Costly(pages, keys=(2, 0, 0, 0), wins=[False, False], result=result)
    keeper, heard = make(
        DailyKeeper, monkeypatch, ocr, game, DailyPlan(choices={"hammerthief": Choice(ENTER)}), DailyReader(ocr)
    )
    keeper.run_dungeons()
    assert len(game.log) == 2 and game.at == "main"
    assert keys(heard).count("dungeon_lost") == 2 and not {"dungeon_won", "chores_unknown_window"} & set(keys(heard))


def test_a_real_result_is_collected_and_counted_as_won(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, keys=(1, 0, 0, 0), result="real")
    plan = DailyPlan(choices={"hammerthief": Choice(ENTER, level=(2, 1))})
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, plan, DailyReader(ocr))
    keeper.run_dungeons()
    assert game.log == [(ENTER, "hammerthief", 11)] and game.at == "main"
    (won,) = (event for event in heard if getattr(event, "key", "") == "dungeon_won")
    assert won.params["to"] == "2-1" and "dungeon_lost" not in keys(heard) and "chores_unknown_window" not in keys(heard)


def test_the_result_of_a_challenge_is_read_and_a_fight_is_not_touched(ocr, pages) -> None:
    eye = DailyReader(ocr)
    for name, won in (("won", True), ("lost", False)):
        frame = pages[f"challenge_{name}"]
        assert eye.outcome(frame) is won and eye.close(frame) is not None and eye.go_on(frame) is None
    fight = pages["challenge_fight"]
    assert eye.fight(fight) and eye.outcome(fight) is eye.close(fight) is eye.go_on(fight) is None
    assert not any(eye.fight(pages[name]) for name in ("league", "rivals", "main", "dungeon", "challenge_won"))


def test_real_challenges_are_told_by_their_result(monkeypatch, ocr, pages) -> None:
    game = DailyGame(pages, tickets=3, wins=[4, 0, 4], result="real")
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(challenges=True), DailyReader(ocr))
    keeper.run_challenges()
    told = [key for key in keys(heard) if key.startswith("challenge_") and key != "challenge_started"]
    assert told == ["challenge_won", "challenge_lost", "challenge_won"] and game.tickets == 0 and game.at == "main"
    assert "chores_unknown_window" not in keys(heard)


def test_a_fight_that_the_player_has_started_is_waited_out(monkeypatch, ocr, pages) -> None:
    class Quick(DailyGame):
        """Challenge leads right into a fight, as if the player had tapped an opponent meanwhile."""

        def follow(self, point):
            if self.at == "league" and near(point, (543, 1663)) and self.tickets == 2:
                self.tickets -= 1
                return self.begin("challenge")
            return super().follow(point)

        def page(self):
            frame = super().page()
            return self.pages["challenge_fight"].copy() if self.at == "fight" else frame

    game = Quick(pages, tickets=2, wins=[4, 4], result="real")
    keeper, heard = make(DailyKeeper, monkeypatch, ocr, game, DailyPlan(challenges=True), DailyReader(ocr))
    keeper.run_challenges()
    assert game.tickets == 0 and game.at == "main" and "challenge_no_list" not in keys(heard)
