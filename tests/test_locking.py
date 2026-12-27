"""Locking good pets and mounts, on lists and cards cut from a player's own screens."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import scanner as scanner_module
from forge_master.bot.scanner import ListScanned, Scanned, Scanner, StockSeen
from forge_master.domain.card import Card, KeepRule, rate
from forge_master.domain.item import Substat
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.vision.card import CardReader, Sight, Stock
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.screen import ScreenReader, ScreenState

DATA = Path(__file__).parent / "data"
CATALOG = StatCatalog.load()


def load(name: str) -> np.ndarray:
    image = cv2.imread(str(DATA / f"{name}.png"))
    assert image is not None, name
    return image


@pytest.fixture(scope="module")
def reader():
    return CardReader(OcrEngine(), StatMatcher(CATALOG))


@pytest.mark.parametrize("scale", [0.75, 1.0, 1080 / 765])
def test_the_list_is_read_tile_by_tile(reader, scale) -> None:
    def look(name):
        return reader.look(cv2.resize(load(name), None, fx=scale, fy=scale))

    mounts, pets = look("list_mounts"), look("list_pets")
    # Twenty whole tiles. The five that are cut off, the eggs and Summon are not among them.
    assert (mounts.grid, len(mounts.tiles)) == ("mount", 20)
    assert [tile.tag for tile in mounts.tiles[:3]] == ["equipped", "locked", None]
    assert max(tile.point[1] for tile in mounts.tiles) < 800 * scale
    assert (pets.grid, len(pets.tiles)) == ("pet", 5)
    assert [tile.tag for tile in pets.tiles] == ["equipped"] * 3 + [None] * 2
    # The red X at the bottom, not one of the red tiles above it.
    assert mounts.close == pytest.approx((382 * scale, 1097 * scale), abs=4)


@pytest.mark.parametrize("scale", [0.75, 1.0, 1080 / 765])
@pytest.mark.parametrize("name", ["unlocked_mount", "unlocked_pet"])
def test_an_open_padlock_is_found_and_a_closed_one_is_not(reader, name, scale) -> None:
    frame = load(name)
    x, y = {"unlocked_mount": (641, 479), "unlocked_pet": (637, 487)}[name]
    seen = reader.look(cv2.resize(frame, None, fx=scale, fy=scale))
    assert seen.unlocked == pytest.approx((x * scale, y * scale), abs=3)
    assert seen.card.complete and not seen.card.equipped
    closed = close_padlock(frame, (x, y))
    seen = reader.look(cv2.resize(closed, None, fx=scale, fy=scale))
    assert seen.card.complete and seen.unlocked is None


@pytest.mark.parametrize("name", ["card_pet", "card_mount"])
def test_the_black_padlock_of_a_worn_one_is_not_pressed(reader, name) -> None:
    assert reader.look(cv2.imread(str(DATA / f"{name}.jpg"))).unlocked is None


def test_the_equip_loop_ignores_these_screens() -> None:
    eye = ScreenReader(OcrEngine(), StatMatcher(CATALOG))
    for name in ("unlocked_mount", "unlocked_pet", "list_mounts", "list_pets"):
        seen = eye.analyze(load(name))
        assert seen.state is ScreenState.UNKNOWN and not seen.targets


def close_padlock(frame, center):
    """The same button with the shackle joined at both sides."""
    frame, (x, y) = frame.copy(), center
    face = frame[y - 11 : y - 2, x - 9 : x + 10]
    face[:] = (255, 98, 0)
    cv2.rectangle(frame, (x - 7, y - 9), (x + 6, y + 1), (255, 255, 255), 2)
    return frame


def mount(tier, *rolls):
    names = {"Mythic": "Hover Disk", "Ultimate": "One Wheel", "Legendary": "Bicycle"}
    return Card("mount", names[tier], tier, tuple(Substat(*roll) for roll in rolls), 1e6, 2e6)


GOOD = (("critical_chance", 11.0), ("attack_speed", 35.0))
HALF = (("critical_chance", 11.0), ("block_chance", 4.9))
LOW = (("critical_chance", 2.0), ("attack_speed", 35.0))
RULE = KeepRule(CATALOG, frozenset({"critical_chance", "attack_speed"}), 70, True)


def test_what_is_worth_keeping() -> None:
    any_rule = KeepRule(CATALOG, RULE.wanted, 70, False)
    good, half, low = (mount("Mythic", *rolls) for rolls in (GOOD, HALF, LOW))
    assert [RULE(card) for card in (good, half, low)] == [True, False, False]
    assert [any_rule(card) for card in (good, half, low)] == [True, True, True]
    single = mount("Mythic", GOOD[0])
    assert rate(single, CATALOG, RULE.wanted).quality < 50 and not RULE(single)


@dataclass
class Owned:
    card: Card
    equipped: bool = False
    locked: bool = False


# Sprites from list_mounts.png: a tile with its label, by what it shows.
SPRITES = {"equipped": (168, 432), "locked": (275, 432), "Mythic": (382, 432),
           "Ultimate": (275, 646), "Legendary": None}
COLUMNS, FIRST_ROW, PITCH, VIEW = (168, 275, 382, 489, 596), 432, 107, (385, 883)
ORDER = ("Mythic", "Ultimate", "Legendary")
SUMMON, LOCK, CLOSE = (275, 897, 490, 1005), (625, 465, 657, 495), (340, 855, 424, 940)


class Game:
    """The list of mounts, drawn; cards are handed over as they would be read.

    Locked ones move to the front as soon as the list is seen again, as in the game.
    """

    def __init__(self, owned, clock, lag=0.0, lock_works=True, script=()):
        self.sheet = load("list_mounts")
        self.owned, self.clock, self.lag, self.lock_works = owned, clock, lag, lock_works
        self.open, self.scroll, self.pressed = None, 0, []
        self.old, self.changes_at, self.script = None, 0.0, list(script)
        self.opened = []
        self.sort()

    def sort(self):
        self.owned.sort(key=lambda o: (not o.equipped, not o.locked, ORDER.index(o.card.tier)))

    def sprite(self, owned):
        key = "equipped" if owned.equipped else "locked" if owned.locked else owned.card.tier
        if key == "Legendary":
            tile = self.sprite(Owned(mount("Ultimate"))).copy()
            tile[np.all(tile == (28, 28, 255), axis=2)] = (28, 255, 255)
            return tile
        x, y = SPRITES[key]
        return self.sheet[y - 40 : y + 60, x - 45 : x + 45]

    def places(self):
        for index, owned in enumerate(self.owned):
            yield owned, COLUMNS[index % 5], FIRST_ROW + PITCH * (index // 5) - self.scroll

    def draw(self):
        if self.open is not None:
            card = self.open
            lock = None if card.locked or card.equipped else (641, 479)
            shown = Card(**{**{f: getattr(card.card, f) for f in card.card.__slots__},
                            "equipped": card.equipped})
            return SimpleNamespace(sight=Sight(shown, (382, 895), unlocked=lock))
        frame = self.sheet.copy()
        frame[VIEW[0] : VIEW[1], 110:655] = 255
        for owned, x, y in self.places():
            sprite = self.sprite(owned)
            top, bottom = max(VIEW[0], y - 40), min(VIEW[1], y + 60)
            if top < bottom:
                frame[top:bottom, x - 45 : x + 45] = sprite[top - y + 40 : bottom - y + 40]
        return SimpleNamespace(frame=frame)

    def screenshot(self):
        picture = self.old if self.clock.now < self.changes_at else self.draw()
        self.clock.now += 0.4
        return Frame(picture)

    def act(self, change):
        self.old = self.draw()
        change()
        self.changes_at = self.clock.now + self.lag
        self.clock.now += 0.4
        return self.screenshot()

    def tap_and_capture(self, x, y, settle=0.0):
        return self.act(lambda: self.tap(x, y))

    def tap(self, x, y):
        def hits(box):
            return box[0] <= x <= box[2] and box[1] <= y <= box[3]

        if self.open is not None:
            if hits(LOCK):
                self.pressed.append(self.open.card)
                if self.lock_works:
                    self.open.locked = not self.open.locked
            else:
                assert hits(CLOSE), f"tapped a card at {x, y}"
                self.open = None
                self.sort()
            return
        assert not hits(SUMMON), "pressed Summon"
        for owned, left, top in self.places():
            if abs(x - left) < 37 and abs(y - top) < 37 and VIEW[0] < y < VIEW[1]:
                self.open = owned
                self.opened.append(owned.card)

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        assert self.open is None
        bottom = FIRST_ROW + PITCH * ((len(self.owned) - 1) // 5) + 60 - VIEW[1]
        moved = min(max(0, self.scroll + start[1] - end[1]), max(0, bottom))
        return self.act(lambda: setattr(self, "scroll", moved))


class Frame:
    shape = (1360, 765, 3)

    def __init__(self, picture):
        self.picture = picture


def run(monkeypatch, reader, owned, events=(), rounds=60, work=Scanner.lock_good, **options):
    """Let the switch be on for a while. `events` are (time, what the player does)."""
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    game, heard, seen, todo = Game(owned, clock, **options), [], {}, list(events)

    def look(frame):
        if hasattr(frame.picture, "sight"):
            return frame.picture.sight
        key = frame.picture.frame.tobytes()
        if key not in seen:
            seen[key] = reader.look(frame.picture.frame)
        return seen[key]

    def same(mine, theirs):
        mine, theirs = mine.picture, theirs.picture
        return hasattr(mine, "frame") and hasattr(theirs, "frame") and np.array_equal(mine.frame, theirs.frame)

    scanner = Scanner(game, SimpleNamespace(look=look, same_picture=same), heard.append, RULE)
    pauses = iter(range(rounds))

    def pause(seconds):
        clock.now += seconds
        while todo and next(iter(todo))[0] <= len(done()):
            todo.pop(0)[1](game)
        if next(pauses, None) is None:
            raise scanner_module._Stopped

    def done():
        return [e for e in heard if getattr(e, "key", "") == "lock_done"]

    monkeypatch.setattr(scanner, "_pause", pause)
    work(scanner)
    return game, [e.card for e in heard if isinstance(e, Scanned)], done(), [
        e.key for e in heard if not isinstance(e, (Scanned, ListScanned, StockSeen))
    ]


def test_the_whole_list_is_read_down_to_the_best_rarity(monkeypatch, reader) -> None:
    found = []

    def whole(scanner):
        monkeypatch.setattr(scanner, "_emit", lambda event, tell=scanner._emit: (found.append(event), tell(event)))
        scanner._pages(scanner._see(scanner._phone.screenshot()), "mount")

    owned = [Owned(mount("Mythic", ("lifesteal", n / 10)), equipped=n == 1) for n in range(1, 34)]
    owned += [Owned(mount("Ultimate", ("lifesteal", n / 10))) for n in range(1, 30)]
    game, cards, *_ = run(monkeypatch, reader, owned, work=whole)
    best = {card.substats for card in cards if card.tier == "Mythic"}
    assert len(best) == 33 and not game.pressed and game.open is None
    listed = [event for event in found if isinstance(event, ListScanned)]
    assert len(listed) == 1 and {card.substats for card in listed[0].cards} >= best
    assert sum(card.tier == "Ultimate" for card in cards) < 15


def names(cards):
    return [tuple(s.stat_id for s in card.substats) for card in cards]


@pytest.mark.parametrize("lag", [0.0, 1.0, 2.0])
def test_good_ones_of_the_top_rarity_are_locked_once(monkeypatch, reader, lag) -> None:
    top = [mount("Mythic", *rolls) for rolls in (HALF, GOOD, LOW, GOOD, HALF, GOOD)]
    # Different numbers, so that every one of them is told apart.
    top = [Card("mount", c.name, c.tier, c.substats, 1e6 * (i + 1), 2e6) for i, c in enumerate(top)]
    owned = [Owned(mount("Mythic", *GOOD), equipped=True), Owned(mount("Mythic", *GOOD), locked=True)]
    owned += [Owned(card) for card in top]
    owned += [Owned(mount("Ultimate", *GOOD)) for _ in range(4)]
    owned += [Owned(mount("Legendary", GOOD[0])) for _ in range(3)]
    game, cards, done, _ = run(monkeypatch, reader, owned, lag=lag)
    assert sorted(c.damage for c in game.pressed) == [2e6, 4e6, 6e6]
    assert {o.card.damage for o in game.owned if o.locked} == {1e6, 2e6, 4e6, 6e6}
    assert {c.damage for c in cards} == {c.damage for c in top}
    assert [e.params for e in done] == [{"checked": 6, "locked": 3, "tier": "Mythic"}]
    # The lower rarities were opened once each, to learn what the colour stands for.
    assert [c.tier for c in game.opened].count("Ultimate") == 1
    assert [c.tier for c in game.opened].count("Legendary") == 1


def test_a_new_one_is_checked_when_it_arrives(monkeypatch, reader) -> None:
    def summon(game):
        game.owned.append(Owned(Card("mount", "Hover Disk", "Mythic", mount("Mythic", *GOOD).substats, 9e6, 2e6)))
        game.sort()

    owned = [Owned(mount("Mythic", *HALF)), Owned(mount("Ultimate", *GOOD))]
    game, _, done, _ = run(monkeypatch, reader, owned, events=[(1, summon)])
    assert [c.damage for c in game.pressed] == [9e6]
    assert [e.params["locked"] for e in done] == [0, 1]


def test_nothing_is_locked_below_the_rarity_that_is_worn(monkeypatch, reader) -> None:
    owned = [Owned(mount("Mythic", *HALF), equipped=True)]
    owned += [Owned(mount("Ultimate", *GOOD)) for _ in range(3)]
    game, _, done, _ = run(monkeypatch, reader, owned)
    assert not game.pressed and done[0].params["tier"] == "Mythic"


def test_a_long_list_is_scrolled_and_scrolled_back(monkeypatch, reader) -> None:
    owned = []
    for index in range(33):
        rolls = GOOD if index in (3, 21, 32) else HALF
        owned.append(Owned(Card("mount", "Hover Disk", "Mythic", mount("Mythic", *rolls).substats, 1e6 + index * 1e5, 2e6)))
    game, _, done, _ = run(monkeypatch, reader, owned, rounds=8)
    assert sorted(round((c.damage - 1e6) / 1e5) for c in game.pressed) == [3, 21, 32]
    assert game.scroll == 0 and len(done) == 1


def test_the_main_screen_is_left_to_the_missions(monkeypatch) -> None:
    """With its shortcuts and stock on it, as in the real game."""
    main = Sight(auto=(905, 1521), hub=(538, 1808), stock=Stock("forge", 20.3e6))
    asked = []
    scanner = Scanner(
        SimpleNamespace(screenshot=lambda: None), SimpleNamespace(look=lambda frame: main), lambda event: None,
        RULE, lambda frame: asked.append(1),
    )
    monkeypatch.setattr(scanner, "_pause", lambda seconds: scanner.stop() if len(asked) > 2 else None)
    monkeypatch.setattr(scanner, "_say", lambda *args, **params: None)

    def see(frame):
        if scanner._stop.is_set():
            raise scanner.Stopped
        return main

    monkeypatch.setattr(scanner, "_see", see)
    scanner.lock_good()
    assert len(asked) == 3


def test_a_padlock_that_stays_open_is_pressed_only_once(monkeypatch, reader) -> None:
    game, _, done, said = run(monkeypatch, reader, [Owned(mount("Mythic", *GOOD))], lock_works=False)
    assert len(game.pressed) == 1 and "lock_failed" in said
    assert done[0].params["locked"] == 0
