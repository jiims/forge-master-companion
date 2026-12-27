"""Several missions at once: the one that starts soonest goes first."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import pytest
from test_missions import CLOSE, DATA, ICON, TITLE, keeper_for

from forge_master.vision.ocr import OcrEngine
from forge_master.vision.rally import Rallies, Rally, RallyReader

FIGHT = 40.0


class Mission:
    def __init__(self, name, starts, appears=0.0, full_at=1e9, opens_at=0.0):
        self.name, self.starts, self.appears, self.full_at = name, starts, appears, full_at
        self.state = "open"


class Game:
    """Every mission is a card, one below the other. Only one can be joined at a time."""

    def __init__(self, *missions, grey=False, stuck=False, refuses=()):
        self.now, self.missions, self.where, self.pressed = 0.0, list(missions), "main", []
        self.grey, self.stuck, self.refuses, self.item = grey, stuck, refuses, False
        self.won = []

    def shown(self):
        for mission in self.missions:
            if mission.state == "joined" and self.now >= mission.starts:
                mission.state = "fight"
            if mission.state == "fight" and self.now >= mission.starts + FIGHT:
                mission.state = "done"
                self.won.append(mission.name)
        self.missions = [m for m in self.missions if not (m.state == "open" and self.now >= m.starts)]
        return [m for m in self.missions if self.now >= m.appears]

    def point(self, mission):
        return 590, 340 + 300 * self.shown().index(mission)

    def view(self):
        shown = self.shown()
        if self.where == "main":
            return "main", ICON if shown else None
        busy = any(m.state in ("joined", "fight") for m in shown)
        rallies = tuple(
            Rally(
                m.name, "somebody", int(m.starts - self.now) if m.state in ("open", "joined") else None,
                self.point(m) if m.state == "open" and self.now < m.full_at and not (busy and self.grey) else None,
                self.point(m) if m.state == "joined" else None, self.now < m.full_at,
            )
            for m in shown
        )
        done = next((m for m in shown if m.state == "done"), None)
        return "rallies", Rallies(
            TITLE, join=next((r.join for r in rallies if r.join), None),
            dismiss=self.point(done) if done else None, joined=any(r.leave for r in rallies), close=CLOSE,
            rallies=rallies,
        )

    def screenshot(self):
        self.now += 0.4
        return self.view()

    def tap_and_capture(self, x, y, settle=0.0):
        self.now += 0.4
        if self.where == "main":
            self.where = "rallies"
        elif (x, y) == CLOSE:
            self.where = "main"
        elif (x, y) != TITLE:
            mission = next(m for m in self.shown() if self.point(m) == (x, y))
            if mission.state == "open":
                assert not any(m.state == "joined" for m in self.missions), "joined two at once"
                self.pressed.append(("join", mission.name))
                if mission.name not in self.refuses:
                    mission.state = "joined"
            elif mission.state == "joined":
                self.pressed.append(("leave", mission.name))
                mission.state = "joined" if self.stuck else "open"
            elif mission.state == "done":
                self.missions.remove(mission)
        return self.screenshot()

    def eye(self):
        return SimpleNamespace(
            find_icon=lambda frame: frame[1] if frame[0] == "main" else None,
            read=lambda frame: frame[1] if frame[0] == "rallies" else None,
        )


def play(monkeypatch, *missions, **options):
    game = Game(*missions, **options)
    keeper, heard = keeper_for(monkeypatch, game, budget=4000)
    keeper.look(game.screenshot())
    return game, [event.key for event in heard], heard


def test_the_soonest_is_joined_first_wherever_it_stands(monkeypatch) -> None:
    game, _, _ = play(monkeypatch, Mission("long", 600), Mission("short", 55))
    assert game.pressed == [("join", "short"), ("join", "long")] and game.won == ["short", "long"]


@pytest.mark.parametrize("grey", [False, True])
def test_a_longer_one_is_left_for_a_shorter_one_and_joined_again(monkeypatch, grey) -> None:
    """Whether or not Join is blue on the others while the player is in one."""
    game, keys, heard = play(monkeypatch, Mission("long", 300), Mission("short", 90, appears=30), grey=grey)
    assert game.pressed == [("join", "long"), ("leave", "long"), ("join", "short"), ("join", "long")]
    assert game.won == ["short", "long"] and game.where == "main"
    assert keys.count("mission_joined") == 2 and keys.count("mission_rejoined") == 1
    assert heard[-1].params == {"joined": 2}


@pytest.mark.parametrize("other", [
    Mission("equal", 295, appears=30),  # nearly the same time
    Mission("later", 500, appears=30),
    Mission("full", 90, appears=30, full_at=30),
    Mission("over", 34, appears=30),  # no time to get in
])
def test_there_is_no_leaving_without_a_reason(monkeypatch, other) -> None:
    game, _, _ = play(monkeypatch, Mission("long", 300), other)
    assert ("leave", "long") not in game.pressed and game.won[0] == "long"


def test_when_the_shorter_one_fills_up_it_goes_straight_back(monkeypatch) -> None:
    # Between Leave and the look that follows it.
    game, _, _ = play(monkeypatch, Mission("long", 300), Mission("short", 90, appears=30, full_at=32.2))
    assert game.pressed == [("join", "long"), ("leave", "long"), ("join", "long")] and game.won == ["long"]


def test_when_the_shorter_one_lets_nobody_in_it_goes_back_and_stays(monkeypatch) -> None:
    game, _, _ = play(monkeypatch, Mission("long", 300), Mission("short", 120, appears=30), refuses=("short",))
    assert game.pressed == [
        ("join", "long"), ("leave", "long"), ("join", "short"), ("join", "short"), ("join", "long"),
    ] and game.won == ["long"]


def test_leave_that_does_nothing_is_not_pressed_over_and_over(monkeypatch) -> None:
    game, keys, _ = play(monkeypatch, Mission("long", 100), Mission("short", 60, appears=10), stuck=True)
    assert game.pressed.count(("leave", "long")) <= 2 and game.won == ["long"]
    assert keys.count("mission_joined") == 1


def test_what_the_cards_say(monkeypatch) -> None:
    reader = RallyReader(OcrEngine())
    minutes, short = (cv2.imread(str(DATA / f"rally_{name}.png")) for name in ("minutes", "join"))
    (mine,) = reader.read(minutes).rallies
    assert (mine.name, mine.left, mine.join, mine.free) == ("thethreemusketeers", 129, None, True)
    assert mine.leave == pytest.approx((573, 297), abs=5) and reader.read(minutes).joined
    # Two at once, the second in the place below.
    both = cv2.resize(minutes, (765, 1305))
    both[400:660] = short[138:398]
    first, second = reader.read(both).rallies
    assert (first.left, second.left, second.name) == (129, 17, "toxicvanguard")
    assert first.leave is not None and first.join is None and second.join is not None and second.free
    # All three places taken.
    both[500:600, 250:530] = 255
    assert not reader.read(both).rallies[1].free
