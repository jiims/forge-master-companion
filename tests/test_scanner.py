"""Scanning against a game drawn from real screens, read by the real OCR."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import scanner as scanner_module
from forge_master.bot.scanner import SLOT_PLACES, ListScanned, Scanned, Scanner, StockSeen
from forge_master.domain.card import Card, Collection
from forge_master.domain.item import Substat
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.vision.card import CardReader, Sight, Tile
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.screen import ScreenReader, ScreenState

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 591, 1280
UNIT = HEIGHT / 2331
# Measured on en_screen_main.jpg: left edge of the first tile, top edges, size, pitch.
TILE_LEFT, TILE_TOPS, TILE_SIZE, TILE_PITCH = 29, (747, 856), 94, 109.5
MOUNT_TILE = (358, 856, 560, 948)
BUTTONS = {"upgrade": (60, 555, 200, 625), "remove": (220, 555, 360, 625)}
CLOSE = (183, 664, 238, 718)
LIST_CLOSE = (183, 750, 238, 805)
# On the pages behind the icon at the bottom of the main screen, and that icon itself.
PETS_TAB, TAB_CLOSE, HUB = (150, 795, 275, 835), (180, 855, 240, 912), (255, 1165, 335, 1245)


def load(path: str) -> np.ndarray:
    image = cv2.imread(str(ROOT / path))
    assert image is not None, path
    return image


@pytest.fixture(scope="module")
def tools():
    return OcrEngine(), StatMatcher(StatCatalog.load())


@pytest.fixture(scope="module")
def eye(tools):
    """The real reader, which remembers what it has already read: OCR is most of the time."""
    reader, seen = CardReader(*tools), {}

    def look(frame):
        key = frame.tobytes()
        if key not in seen:
            seen[key] = reader.look(frame)
        return seen[key]

    return SimpleNamespace(look=look, same_picture=lambda *_: False)


@pytest.fixture(scope="module")
def screens():
    gown, mount, pet = (load(f"tests/data/card_{name}.jpg") for name in ("item", "mount", "pet"))
    main = load("captures/en_screen_main.jpg")
    rings, weapons = (load(f"captures/en_screen_item_popup{n}.jpg") for n in ("", "_ranged"))
    panels = {
        "Ring": rings[625:775, 72:522], "Helmet": rings[796:946, 72:522],
        "Weapon": weapons[625:775, 72:522], "Belt": weapons[796:946, 72:522],
    }

    def worn(slot):
        dim = (main * 0.35).astype(np.uint8)
        dim[760:985, 50:540] = 255
        if slot in panels:
            dim[790:940, 72:522] = panels[slot]
        else:
            big = cv2.resize(gown[571:732, 36:384], None, fx=1.4, fy=1.4)
            dim[760 : 760 + big.shape[0], 52 : 52 + big.shape[1]] = big
        return dim

    def listed(image, cover_from):
        """The list with nothing on top: brightened again, and the card painted over."""
        lit = np.clip(image.astype(np.float32) * 2.4, 0, 255).astype(np.uint8)
        plain = lit[205, 8] if image is pet else lit[260, 60]
        lit[cover_from:760] = plain
        return lit

    mounts = listed(mount, 393)
    x1, y1, x2, y2 = LIST_CLOSE
    cv2.circle(mounts, ((x1 + x2) // 2, (y1 + y2) // 2), 27, (88, 88, 250), -1)
    return SimpleNamespace(
        main=main, worn={slot: worn(slot) for slot in SLOT_PLACES}, mounts=mounts,
        mount=mount, pets=listed(pet, 393), pet=pet,
        skills=load("tests/data/tab_skills.jpg"),
    )


class Game:
    """Shows a tap's result only after `lag`, like a phone does."""

    def __init__(self, screens, clock, lag, at="main", empty=(), last_tab="skills"):
        self.screens, self.clock, self.lag, self.at, self.empty = screens, clock, lag, at, empty
        self.last_tab = last_tab
        self.taps, self.old, self.changes_at = Counter(), None, 0.0

    def draw(self):
        if self.at.startswith("slot:"):
            return self.screens.worn[self.at[5:]]
        return getattr(self.screens, self.at)

    def screenshot(self):
        frame = self.old if self.clock.now < self.changes_at else self.draw()
        self.clock.now += 0.4
        return frame.copy()

    def tap_and_capture(self, x, y, settle=0.0):
        self.old, before = self.draw(), self.at
        self.at = self.after(x, y)
        self.taps[f"{before}>{self.at}"] += 1
        self.changes_at = self.clock.now + self.lag
        self.clock.now += settle
        return self.screenshot()

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        """All fits on the screen, so nothing moves."""
        assert self.at in ("pets", "mounts")
        return self.screenshot()

    def after(self, x, y):
        def hits(box):
            return box[0] <= x <= box[2] and box[1] <= y <= box[3]

        if self.at == "main":
            if hits(MOUNT_TILE):
                return "mounts"
            if hits(HUB):
                return self.last_tab
            for index, slot in enumerate(SLOT_PLACES):
                left, top = TILE_LEFT + TILE_PITCH * (index % 5), TILE_TOPS[index // 5]
                if hits((left, top, left + TILE_SIZE, top + TILE_SIZE)) and slot not in self.empty:
                    return f"slot:{slot}"
        elif self.at.startswith("slot:"):
            return self.at if hits((50, 760, 540, 985)) else "main"
        elif self.at in ("mount", "pet"):
            for name, box in BUTTONS.items():
                if hits(box):
                    self.taps[f"pressed {name}"] += 1
            return f"{self.at}s" if hits(CLOSE) else self.at
        elif self.at == "mounts":
            return "mount" if hits((40, 300, 92, 355)) else "main" if hits(LIST_CLOSE) else "mounts"
        elif self.at in ("pets", "skills") and hits(TAB_CLOSE):
            return "main"
        elif self.at in ("pets", "skills") and hits(PETS_TAB):
            return "pets"
        elif self.at in ("pets", "skills") and y > 795 and x < 150:
            return "skills"
        elif self.at == "pets":
            assert 128 <= y <= 340, f"tapped {x, y} on the Pets page"
            return "pet"
        elif self.at == "skills":
            raise AssertionError(f"tapped {x, y} on the Skills page")
        return self.at


def scan(monkeypatch, screens, eye, work, lag=0.0, **options):
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    game, heard = Game(screens, clock, lag, **options), []
    getattr(Scanner(game, eye, heard.append), work)()
    cards = [entry.card for entry in heard if isinstance(entry, Scanned)]
    events = {entry.key: entry.params for entry in heard if not isinstance(entry, (Scanned, ListScanned, StockSeen))}
    assert not any(name.startswith("pressed") for name in game.taps)
    return game, cards, events


@pytest.mark.parametrize("last_tab", ["skills", "pets"])
@pytest.mark.parametrize("lag", [0.0, 0.9, 1.8])
def test_the_profile_scan_reads_everything_worn(monkeypatch, screens, eye, lag, last_tab) -> None:
    game, cards, events = scan(monkeypatch, screens, eye, "scan_profile", lag, last_tab=last_tab)
    assert [card.name for card in cards] == [
        "Rarium Ring", "Holy Gown", "Holy Gown", "Holy Gown", "Mobius Ring", "Ray Gun",
        "Holy Gown", "Isobaric Cutter", "Hover Disk", "Genie", "Genie", "Genie",
    ]
    assert all(card.complete for card in cards)
    assert events["scan_items_done"] == {"read": 8, "total": 8}
    assert events["scan_mounts_done"] == {"read": 1, "total": 1}
    assert events["scan_pets_done"] == {"read": 3, "total": 3}
    assert game.at == "main"
    # Every slot was opened once and no more.
    assert all(game.taps[f"main>slot:{slot}"] == 1 for slot in SLOT_PLACES)


def test_an_empty_slot_is_reported_and_the_rest_still_read(monkeypatch, screens, eye) -> None:
    _, cards, events = scan(monkeypatch, screens, eye, "scan_profile", empty=("Gloves",))
    assert events["scan_slot_missed"] == {"slot": "Gloves"}
    assert events["scan_items_done"]["read"] == 7 and len(cards) == 11


@pytest.mark.parametrize("lag", [0.0, 1.8])
def test_the_pet_scan_opens_every_visible_pet(monkeypatch, screens, eye, lag) -> None:
    game, cards, events = scan(monkeypatch, screens, eye, "scan_list", lag, at="pets")
    assert events["scan_pets_done"] == {"read": 15, "total": 15}
    assert game.taps["pets>pet"] == 15 and game.at == "pets"
    assert {card.name for card in cards} == {"Genie"}


@pytest.mark.parametrize("kind, count", [("pet", 15), ("mount", None)])
def test_a_whole_list_is_opened_from_the_main_screen(monkeypatch, screens, eye, kind, count) -> None:
    game, cards, events = scan(monkeypatch, screens, eye, f"scan_{kind}s")
    done = events[f"scan_{kind}s_done"]
    assert done["read"] == done["total"] == (count or done["total"]) > 0 and game.at == "main"
    assert {card.kind for card in cards} == {kind}


@pytest.mark.parametrize("kind", ["pet", "mount"])
@pytest.mark.parametrize("empty_for", [2.0, 1e9])
def test_a_list_that_is_still_empty_is_waited_for_and_never_taken_for_all(monkeypatch, screens, eye, kind, empty_for) -> None:
    """The report of version 28: "Read 0 of the 0 mounts", and all that were known had been forgotten."""
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    game, heard, look, opened = Game(screens, clock, 0.0), [], eye.look, []

    def late(frame):
        sight = look(frame)
        if sight.grid != kind:
            return sight
        opened.append(clock.now)
        return sight if clock.now - opened[0] > empty_for else replace(sight, tiles=())

    slow = SimpleNamespace(look=late, same_picture=eye.same_picture)
    getattr(Scanner(game, slow, heard.append), f"scan_{kind}s")()
    lists = [entry for entry in heard if isinstance(entry, ListScanned)]
    said = [entry.key for entry in heard if hasattr(entry, "key")]
    if empty_for > 100:
        assert not lists and f"scan_{kind}s_missed" in said and f"scan_{kind}s_done" not in said
    else:
        assert lists and lists[0].cards and f"scan_{kind}s_done" in said


class Visits:
    """Missions, which want to be looked at often enough."""

    def __init__(self, comes_at=()) -> None:
        self.clock, self.seen, self.comes_at = None, [], list(comes_at)

    def look(self, frame) -> bool:
        self.seen.append(self.clock())
        if self.comes_at and self.seen[-1] >= self.comes_at[0]:
            self.comes_at.pop(0)
            return True
        return False

    def stop(self) -> None: ...


@pytest.mark.parametrize("work, count", [("scan_profile", 12), ("scan_pets", 15), ("scan_mounts", None)])
def test_a_scan_sees_to_missions_all_along(monkeypatch, screens, eye, work, count) -> None:
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    game, heard, visits = Game(screens, clock, 0.0), [], Visits((104.0, 118.0))
    scanner = Scanner(game, eye, heard.append)
    scanner.missions, visits.clock = visits, lambda: clock.now
    getattr(scanner, work)()
    cards = [entry for entry in heard if isinstance(entry, Scanned)]
    assert len(cards) == count or count is None and cards
    seen = [100.0, *visits.seen, clock.now]
    assert max(b - a for a, b in zip(seen, seen[1:])) < scanner_module.MOST_AWAY + 8
    assert game.at == "main"


def test_scans_say_which_screen_they_need(monkeypatch, screens, eye) -> None:
    bare = SimpleNamespace(**{**vars(screens), "main": np.zeros_like(screens.main)})
    game, _, events = scan(monkeypatch, bare, eye, "scan_profile")
    assert "scan_need_main" in events and not game.taps
    game, _, events = scan(monkeypatch, screens, eye, "scan_list")
    assert "scan_need_list" in events and not game.taps


@pytest.mark.parametrize("scale", [1.0, 1.5, 2.57])
def test_cards_are_read_to_the_digit(tools, scale) -> None:
    def read(name):
        image = cv2.resize(load(f"tests/data/card_{name}.jpg"), None, fx=scale, fy=scale)
        return CardReader(*tools).look(image).card

    assert read("item") == Card(
        "item", "Holy Gown", "Divine",
        (Substat("critical_chance", 11.2), Substat("health", 9.22)), 0, 1.89e9, "Body", True,
    )
    assert read("pet") == Card(
        "pet", "Genie", "Mythic",
        (Substat("health", 5.74), Substat("critical_chance", 10.4)), 76.3e6, 1.83e9, None, True,
    )
    assert read("mount") == Card(
        "mount", "Hover Disk", "Mythic",
        (Substat("ranged_damage", 10.6), Substat("critical_chance", 11.8)), 714e6, 5.71e9, None, True,
    )


def test_the_equip_loop_leaves_pet_and_mount_cards_alone(tools) -> None:
    """Their red button takes the thing off; on the popup of a forged item it sells."""
    for name in ("pet", "mount"):
        observation = ScreenReader(*tools).analyze(load(f"tests/data/card_{name}.jpg"))
        assert observation.state is ScreenState.UNKNOWN and not observation.targets


GENIE = Card("pet", "Genie", "Mythic", (Substat("health", 5.74), Substat("damage", 9.0)), 1e6, 2e6)


class Script:
    """A phone whose frames are the sights themselves; the last one stays."""

    def __init__(self, *sights):
        self.sights, self.taps, self.scanner = list(sights), [], None

    def screenshot(self):
        if len(self.sights) == 1 and self.scanner is not None:
            self.scanner.stop()
        return SimpleNamespace(shape=(2331, 1080, 3), sight=self.sights.pop(0) if len(self.sights) > 1 else self.sights[0])

    def tap_and_capture(self, x, y, settle=0.0):
        self.taps.append((x, y))
        return self.screenshot()


def follow(monkeypatch, work, *sights, until_the_end=False):
    clock = iter(range(10_000))
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(scanner_module, "WATCH_PAUSE", 0)
    phone, heard = Script(*sights), []
    scanner = Scanner(phone, SimpleNamespace(look=lambda frame: frame.sight, same_picture=lambda *_: False), heard.append)
    phone.scanner = scanner if until_the_end else None
    getattr(scanner, work)()
    return phone, [e.card for e in heard if isinstance(e, Scanned)], [
        e.key for e in heard if not isinstance(e, (Scanned, ListScanned, StockSeen))
    ]


def test_a_card_that_will_not_close_ends_the_scan(monkeypatch) -> None:
    grid = Sight(grid="pet", tiles=(Tile((100, 100)), Tile((300, 100))))
    phone, _, said = follow(monkeypatch, "scan_list", grid, Sight(GENIE), Sight(GENIE))
    assert phone.taps == [(100, 100)]
    assert said == ["scan_still_open"]


def test_a_half_drawn_card_is_not_written_down(monkeypatch) -> None:
    half = Card("pet", "Genie", "Mythic", (Substat("health", 5.7),), 1e6, 2e6, complete=False)
    grid = Sight(grid="pet", tiles=(Tile((100, 100)),))
    open_card = Sight(GENIE, close=(5, 5))
    phone, cards, _ = follow(
        monkeypatch, "scan_list", grid, Sight(half), open_card, open_card, grid
    )
    assert cards == [GENIE] and phone.taps == [(100, 100), (5, 5)]


def test_watching_writes_each_card_once_and_never_taps(monkeypatch) -> None:
    other = Card("pet", "Genie", "Mythic", (Substat("health", 9.0), Substat("damage", 9.0)), 1e6, 2e6)
    forged = Card("item", "Holy Gown", "Divine", (Substat("health", 9.0), Substat("damage", 9.0)), 0, 1e6, "Body")
    frames = [Sight(card) for card in (GENIE, GENIE, GENIE, other, other, forged, forged, forged)]
    phone, cards, said = follow(monkeypatch, "watch", *frames, Sight(), until_the_end=True)
    assert cards == [GENIE, other] and not phone.taps
    assert said == ["scan_watching", "scan_stopped"]


def test_a_collection_keeps_the_newest_reading_and_the_game_limits() -> None:
    def pet(value, equipped=True, damage=1e6):
        return Card("pet", "Genie", "Mythic", (Substat("health", value),), damage, 2e6, equipped=equipped)

    owned = Collection()
    for value in (1.0, 2.0, 3.0, 4.0):
        owned.add(pet(value))
    assert [card.substats[0].value for card in owned.active_pets] == [2.0, 3.0, 4.0]
    owned.add(pet(3.0, damage=5e6))
    assert len(owned.pets) == 4 and owned.pets[-1].damage == 5e6
    assert owned.rolls == {"health": 3}
    assert Collection.from_dict(owned.to_dict()) == owned


@pytest.mark.parametrize("at", ["pets", "skills", "mounts"])
def test_the_profile_scan_finds_its_way_to_the_main_screen(monkeypatch, screens, eye, at) -> None:
    game, cards, events = scan(monkeypatch, screens, eye, "scan_profile", 0.9, at=at)
    assert "scan_need_main" not in events and len(cards) == 12 and game.at == "main"


def test_a_red_egg_is_not_the_close_button(tools) -> None:
    pets = load("tests/data/list_pets.png")
    egg = pets[205:275, 105:165].copy()  # the red one in the first column
    pets[205:275, 352:412] = egg
    seen = CardReader(*tools).look(pets)
    assert seen.grid == "pet" and seen.close is None and seen.pets_tab is not None
    cv2.circle(pets, (382, 1290), 40, (30, 30, 240), -1)
    assert CardReader(*tools).look(pets).close == pytest.approx((382, 1290), abs=3)


def test_the_icon_that_leads_to_the_pets(tools) -> None:
    main = load("captures/en_screen_main.jpg")
    for scale in (0.8, 1.0, 1.83):
        seen = CardReader(*tools).look(cv2.resize(main, None, fx=scale, fy=scale))
        assert seen.hub == pytest.approx((295 * scale, 1205 * scale), abs=12 * scale)
