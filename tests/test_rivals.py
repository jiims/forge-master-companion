"""The league by the profiles of the opponents: read, fought in the engine, and chosen from."""

from __future__ import annotations

from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from picture_game import DATA, near, words
from test_dailies import RIVAL_AT, DailyGame, H, W, keys, make, ocr, pages  # noqa: F401

from forge_master.bot.dailies import DailyKeeper, RivalsSeen
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.stats import StatCatalog
from forge_master.game.arena import Fighter, SeenSkill, chance, odds
from forge_master.game.items import ITEMS
from forge_master.vision.dailies import DailyReader
from forge_master.vision.loadout import LoadoutReader
from forge_master.vision.profile_card import ProfileCardReader

FACES = [(214, 670 + 205 * n) for n in range(5)]
INFO, CLOSE_X, THEIR_X = (161, 1458), (540, 1830), (540, 1640)
OWN = {
    "Ranged Damage": 6.15, "Critical Chance": 22, "Critical Damage": 261, "Health Regen": 3.62, "Lifesteal": 66.3,
    "Double Chance": 47, "Attack Speed": 155,
}
THEIRS = {
    "Damage": 17, "Melee Damage": 87.4, "Ranged Damage": 2.49, "Health": 1.5, "Critical Chance": 2.43,
    "Critical Damage": 101, "Block Chance": 9.5, "Lifesteal": 20, "Double Chance": 30, "Attack Speed": 40,
}
POWERS = ("4.84b", "1.45b", "26.6b", "1.51b", "1.3b")


@pytest.fixture(scope="module")
def cards():
    return load_cards()


def load_cards():
    own = cv2.imread(str(DATA / "profile_card.png"))[200:1152, 94:671]
    return [cv2.resize(own, (W, 1782), interpolation=cv2.INTER_CUBIC), cv2.imread(str(DATA / "real_rival_profile.jpg"))]


def test_the_weapon_and_the_skills_of_a_real_profile(ocr, cards) -> None:  # noqa: F811
    reader, eye = ProfileCardReader(ocr, StatCatalog.load()), LoadoutReader(ocr)
    seen = [eye.read(card, reader.look(card).skills) for card in cards]
    assert (seen[0].weapon.name, seen[0].weapon.is_ranged) == ("Space Gun", True)
    assert seen[0].skills == (SeenSkill("Meteorite", 14, 1), SeenSkill("Bomb", 17, 1), SeenSkill("Morale", 13, 1))
    assert (seen[1].weapon.name, seen[1].weapon.is_ranged) == ("Virtual Sword", False)
    assert seen[1].skills == (SeenSkill("HigherMorale", 19, 0), SeenSkill("Drone", 17, 0), SeenSkill("StrafeRun", 17, 0))


def fighter(strength=1.0, weapon="Space Gun", **more):
    stats = {"critical_chance": 22, "critical_damage": 261, "lifesteal": 66.3, "double_chance": 47, "attack_speed": 155}
    return Fighter(30.4e6 * strength, 276e6 * strength, True, stats | more, weapon, (SeenSkill("Morale", 13, 1),))


def test_the_fights_tell_what_power_does_not() -> None:
    bare = Fighter(30.4e6, 276e6, True, {}, "Space Gun")
    even, weaker, stronger, without = odds(fighter(), [fighter(), fighter(0.6), fighter(1.7), bare])
    assert 0.3 < even < 0.7 and weaker > 0.9 and stronger < 0.1
    assert without > 0.9, "the same damage and health, but no substats"


def test_every_weapon_can_be_fought_with() -> None:
    weapons = [item for item in ITEMS if item.slot == "Weapon"]
    others = [Fighter(1e6, 1e7, item.is_ranged, {}, item.name) for item in weapons]
    assert len(odds(fighter(), others)) == len(weapons) > 50


class ProfileGame(DailyGame):
    """Everyone has the same profile, apart from the totals."""

    def __init__(self, pages, cards, weak=(), opens=True, **more):  # noqa: F811
        super().__init__(pages, **more)
        self.cards, self.weak, self.opens = cards, weak, opens
        self.whose, self.offset, self.visits, self.under = None, 0, [], "rivals"

    def page(self):
        if self.at != "profile":
            return super().page()
        mine = self.whose is None
        frame = np.full((H, W, 3), 255, np.uint8)
        card, lines = self.cards[0 if mine else 1], OWN if mine else THEIRS
        frame[: min(H, len(card))] = card[:H]
        size = 1.0 if mine else 0.74
        left, top, step = (150, 1200, 48) if mine else (258, 1175, 36)
        area = np.full((round(330 * size), 640, 3), 255, np.uint8)
        for n, (name, value) in enumerate(lines.items()):
            y = round(30 * size) + n * step - self.offset
            if -20 < y < len(area) + 20:
                cv2.putText(area, f"+{value:g}% {name}", (0, y + 12), cv2.FONT_HERSHEY_SIMPLEX, 1.25 * size, (50, 50, 50), 4 if mine else 3, cv2.LINE_AA)
        frame[top - 10 : 1430, left - 5 : left + 640] = 255
        frame[top : top + len(area), left : left + 640] = area
        if mine:
            self.cover(frame, (270, 165, 460, 235), "1.62b", (340, 200), 1.4, color=(0, 100, 220))
            frame[1530:] = 255
            cv2.circle(frame, CLOSE_X, 78, (0, 0, 0), -1)
            cv2.circle(frame, CLOSE_X, 72, (28, 24, 243), -1)
            cv2.line(frame, (520, 1810), (560, 1850), (255, 255, 255), 12)
            cv2.line(frame, (560, 1810), (520, 1850), (255, 255, 255), 12)
        else:
            low = self.whose in self.weak
            self.cover(frame, (340, 396, 450, 442), POWERS[self.whose], (390, 419), 1.0, color=(0, 100, 220))
            self.cover(frame, (650, 383, 885, 436), "5m Total Damage" if low else "900m Total Damage", (770, 394), 0.75)
            words(frame, "20m Total Health" if low else "9b Total Health", (770, 422), 0.75, (0, 0, 0), 2)
        return frame

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        assert self.at == "profile"
        self.scroll(start, end)
        return self.screenshot()

    def scroll(self, start, end):
        count = len(OWN if self.whose is None else THEIRS)
        self.offset = min(max(0, 30 + count * 48 - 330 if self.whose is None else 22 + count * 36 - 244), self.offset + start[1] - end[1])

    def follow(self, point):
        if self.at == "profile":
            if not near(point, CLOSE_X if self.whose is None else THEIR_X):
                return None
            under, self.under = self.under, "rivals"
            return "main" if self.whose is None else under
        if self.at == "main" and near(point, INFO):
            self.whose, self.offset = None, 0
            self.visits.append("me")
            return "profile"
        if self.at == "rivals":
            for n, face in enumerate(FACES):
                if near(point, face):
                    self.visits.append(n)
                    self.whose, self.offset = n, 0
                    return "profile" if self.opens else "rivals"
        return super().follow(point)


def play(monkeypatch, ocr, game, missions=None):  # noqa: F811
    keeper, heard = make(
        DailyKeeper, monkeypatch, ocr, game, DailyPlan(challenges=True), DailyReader(ocr), missions=missions,
        card_eye=ProfileCardReader(ocr, StatCatalog.load()), loadout_eye=LoadoutReader(ocr),
    )
    keeper.run_challenges()
    return heard, next((event for event in heard if isinstance(event, RivalsSeen)), None)


def test_every_profile_is_read_once_and_the_best_real_chance_is_taken(monkeypatch, ocr, pages, cards) -> None:  # noqa: F811
    game = ProfileGame(pages, cards, weak={0}, tickets=2)
    heard, seen = play(monkeypatch, ocr, game)
    assert game.visits == ["me", 0, 1, 2, 3, 4], keys(heard)
    # By power alone nobody would dare: three times as strong, but without the build for it.
    assert game.log == [0, 0] and game.tickets == 0 and game.at == "main"
    assert chance(1.62e9, 4.84e9) < 0.05 and [round(won, 2) for *_, won in seen.rivals] == [0.99, 0.01, 0.01, 0.01, 0.01]
    assert seen.me.substats == {name.lower().replace(" ", "_"): value for name, value in OWN.items()}
    assert seen.profiles[0].substats == {name.lower().replace(" ", "_"): value for name, value in THEIRS.items()}
    assert (seen.profiles[0].damage, seen.profiles[1].health, seen.profiles[0].ranged) == (5e6, 9e9, False)


def test_profiles_that_do_not_open_leave_the_power_to_go_by(monkeypatch, ocr, pages, cards) -> None:  # noqa: F811
    game = ProfileGame(pages, cards, opens=False, tickets=2)
    heard, seen = play(monkeypatch, ocr, game)
    assert game.visits == ["me", 0, 1] and game.log == [1, 1]
    assert keys(heard).count("challenge_no_profile") == 1 and set(seen.profiles) == {None}


def test_missions_are_looked_for_while_the_profiles_are_read(monkeypatch, ocr, pages, cards) -> None:  # noqa: F811
    asked = []
    missions = SimpleNamespace(wanted=True, look=lambda frame: asked.append(game.clock.now), stop=lambda: None)
    game = ProfileGame(pages, cards, weak={0}, tickets=1)
    play(monkeypatch, ocr, game, missions)
    assert game.visits == ["me", 0, 1, 2, 3, 4] and game.log == [0]
    assert max(b - a for a, b in zip(asked, asked[1:])) < 60, "a mission is open for a minute"


def test_a_profile_that_the_player_has_opened_is_closed_first(monkeypatch, ocr, pages, cards) -> None:  # noqa: F811
    """Jim's report of 27 December: someone's profile lay over the league when the app pressed Challenge."""
    game = ProfileGame(pages, cards, weak={0}, tickets=1)
    follow, once = game.follow, [True]

    def meddle(point):
        if game.at == "league" and near(point, (543, 1663)) and once and once.pop():
            game.whose, game.offset, game.under = 1, 0, "league"
            return "profile"
        return follow(point)

    game.follow = meddle
    heard, _ = play(monkeypatch, ocr, game)
    assert game.log == [0] and "challenge_no_list" not in keys(heard)
