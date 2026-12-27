"""Opens what the player owns, one card at a time, and writes down what each card says.

It only ever taps an item slot, a tile in the list of pets or mounts, the icon and the tab that lead
to the pets, the close button of a list or a card and, for item cards, which have none, the empty
scenery above them. When asked to lock good pets and mounts it also taps an open padlock, once: a
second tap would open it again.
Nothing else is tapped while a card is still open, because the buttons on it upgrade things and
take them off.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from typing import Callable, Protocol

import numpy as np

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.device.tools import DeviceError
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.card import ACTIVE_PETS, Card
from forge_master.domain.profile import SLOTS
from forge_master.game.units import RARITIES
from forge_master.vision.card import Sight, Stock, Tile

# The game lays its screens out on a canvas of this size and fits it inside the screen.
CANVAS = (1080, 2331)
# Where the slots are, in canvas units from the middle of the screen and the Auto button.
SLOT_X = (-402, -202, -2, 198, 398)
SLOT_ROWS = (-385, -185)
SLOT_PLACES = {
    slot: (SLOT_X[index % 5], SLOT_ROWS[index // 5])
    for index, slot in enumerate(
        ("Helmet", "Body", "Gloves", "Necklace", "Ring", "Weapon", "Shoe", "Belt")
    )
}
MOUNT_PLACE = (299, -185)
SCENERY_RATIOS = (0.5, 0.35)

# A picture may show the page of before for as long as this after a tap.
PICTURES_LATE = 3.0
OPEN_TIMEOUT = 4.0
CLOSE_TIMEOUT = 2.5
CLOSE_TAPS = 3
SETTLE = 0.15
WATCH_PAUSE = 0.3
LOCK_TIMEOUT = 3.0
MOST_LOOKS = 4
LIST_PAUSE = 1.0
# Without a list to go through. Each picture costs the emulator memory that it does not give back.
NO_LIST_PAUSE = 5.0
DEVICE_PAUSE = 10.0
# Two backgrounds closer than this, in any channel, are the same rarity.
SAME_COLOR = 40
SAME_PLACE = 8
SWIPE_MS = 1200
SWIPE_SETTLE = 0.6
MAX_PAGES = 12
# A mission is open for a minute and shows on the main screen only, so nothing stays away for longer.
MOST_AWAY = 20.0
MOST_VISITS = 3

assert set(SLOT_PLACES) == set(SLOTS)


class Phone(Protocol):
    def screenshot(self) -> np.ndarray: ...

    def tap_and_capture(self, x: int, y: int, settle: float = 0.0) -> np.ndarray: ...

    def tap_often_and_capture(self, x: int, y: int, times: int, settle: float = 0.0) -> np.ndarray: ...

    def swipe_and_capture(
        self, start: tuple[int, int], end: tuple[int, int], milliseconds: int, settle: float = 0.0
    ) -> np.ndarray: ...


class Missions(Protocol):
    def look(self, frame: np.ndarray) -> bool: ...

    def stop(self) -> None: ...


class Eye(Protocol):
    def look(self, frame: np.ndarray) -> Sight: ...

    def same_picture(self, mine: np.ndarray, theirs: np.ndarray) -> bool: ...


@dataclass(frozen=True, slots=True)
class StockSeen:
    """Currency and levels, from a screen that the scan passes anyway."""

    stock: Stock


@dataclass(frozen=True, slots=True)
class Scanned:
    card: Card


@dataclass(frozen=True, slots=True)
class ListScanned:
    """Everything worth wearing that the player still has. Others have been sold or merged since."""

    kind: str
    cards: tuple[Card, ...]


class _Stopped(Exception):
    pass


class _Frozen(Exception):
    """The main screen does not move any more, and nothing that is tapped does anything."""


class _StillOpen(Exception):
    """A card would not close. Tapping on regardless could hit its buttons."""


class Scanner:
    Stopped = _Stopped

    def __init__(
        self,
        phone: Phone,
        eye: Eye,
        emit: Callable[[BotEvent | Scanned], None],
        keep: Callable[[Card], bool] = lambda card: False,
        meanwhile: Callable[[np.ndarray], object] = lambda frame: None,
        no_list_pause: Callable[[], float] = lambda: NO_LIST_PAUSE,
    ) -> None:
        self._phone, self._no_list_pause = phone, no_list_pause
        self._eye = eye
        self._emit = emit
        self._keep = keep
        self._meanwhile = meanwhile
        self._last: np.ndarray | None = None
        self._tiers: dict[str, list[tuple[tuple[int, int, int], str]]] = {"pet": [], "mount": []}
        self._stop = threading.Event()
        self._size = (0, 0)
        self.missions: Missions | None = None
        """What goes first whenever the main screen is there, if set."""
        self._left_at = 0.0
        self._notes = whereabouts(phone)
        self._roams = True
        """Whether it goes to other pages by itself, and not only taps on the one the player opened."""

    def stop(self) -> None:
        self._stop.set()
        if self.missions is not None:
            self.missions.stop()

    def scan_profile(self) -> None:
        """The eight worn items, the worn mount and the worn pets, starting from the main screen,
        or from a list that can be closed to get there."""
        self._guard(self._profile)

    def scan_list(self) -> None:
        """Every pet or mount visible in the list that is open."""
        self._roams = False
        self._guard(self._list)

    def scan_pets(self) -> None:
        """All of them that could be worth wearing, from the main screen."""
        self._guard(lambda: self._whole("pet"))

    def scan_mounts(self) -> None:
        self._guard(lambda: self._whole("mount"))

    def watch(self) -> None:
        """Taps nothing, and writes down each card the player opens."""
        self._guard(self._watch)

    def lock_good(self) -> None:
        """Lock what is worth keeping, now and whenever the open list has changed.

        Between two rounds it only looks, so the player can go on summoning.
        """
        self._roams = False
        self._guard(self._lock_good)

    def _guard(self, work: Callable[[], None]) -> None:
        try:
            work()
        except _Stopped:
            self._say("scan_stopped")
        except _StillOpen:
            self._say("scan_still_open", EventLevel.WARNING)
        except _Frozen:
            self._say("game_frozen", EventLevel.WARNING)

    def _profile(self) -> None:
        sight = self._home()
        if sight is None or sight.auto is None:
            self._say("scan_need_main", EventLevel.WARNING)
            return
        self._tell_stock(sight)
        auto = sight.auto
        read = 0
        for slot, place in SLOT_PLACES.items():
            if self._see_to_missions(self._last) and self._home() is None:
                self._say("scan_need_main", EventLevel.WARNING)
                return
            card = self._read_tile(self._from_auto(auto, place))
            if card is not None and card.kind == "item":
                read += 1
                self._emit(Scanned(card))
            else:
                self._say("scan_slot_missed", EventLevel.WARNING, slot=slot)
        if self._see_to_missions(self._last) and self._home() is None:
            self._say("scan_need_main", EventLevel.WARNING)
            return
        self._mounts(self._from_auto(auto, MOUNT_PLACE))
        self._pets()
        self._say("scan_items_done", read=read, total=len(SLOT_PLACES))

    def _tell_stock(self, sight: Sight) -> None:
        if sight.stock is not None:
            self._emit(StockSeen(sight.stock))

    def _mounts(self, tile: tuple[int, int]) -> None:
        sight = self._wait(self._tap(tile), OPEN_TIMEOUT, lambda seen: seen.grid == "mount" and bool(seen.tiles))
        if sight is None:
            self._say("scan_mounts_missed", EventLevel.WARNING)
            return
        self._tell_stock(sight)
        worn = tuple(tile for tile in sight.tiles if tile.tag == "equipped")
        self._tiles(replace(sight, tiles=worn or sight.tiles))

    def _pets(self) -> None:
        """Through the icon at the bottom, which opens skills, pets and tech, whichever was last."""
        sight = self._open_pets(skills=True)
        worn = ()
        if sight is not None:
            if not sight.tiles:
                sight = self._wait(self._phone.screenshot(), OPEN_TIMEOUT, lambda seen: bool(seen.tiles)) or sight
            sight = self._steady(sight)
            self._tell_stock(sight)
            worn = tuple(tile for tile in sight.tiles if tile.tag == "equipped")
        # The game lists the equipped ones first, in case their tags were not readable.
        worn = worn or (sight.tiles[:ACTIVE_PETS] if sight is not None else ())
        if sight is None or not worn:
            self._say("scan_pets_missed", EventLevel.WARNING)
        else:
            self._tiles(replace(sight, tiles=worn))
        self._home()

    def _open_pets(self, skills: bool = False) -> Sight | None:
        """With a look at the skill tickets on the way, if asked for."""
        home = self._home()
        if home is None or home.hub is None:
            return None
        sight = self._wait(self._tap(home.hub), OPEN_TIMEOUT, lambda seen: seen.pets_tab is not None)
        if skills and sight is not None:
            if not _shows_skills(sight) and sight.skills_tab is not None:
                sight = self._wait(self._tap(sight.skills_tab), OPEN_TIMEOUT, _shows_skills) or sight
            if _shows_skills(sight):
                self._tell_stock(sight)
        if sight is not None and sight.grid != "pet" and sight.pets_tab is not None:
            sight = self._wait(
                self._tap(sight.pets_tab), OPEN_TIMEOUT, lambda seen: seen.grid == "pet"
            )
        return sight

    def _home(self) -> Sight | None:
        """The main screen, with no mission left to join."""
        sight = self._reach_home()
        for _ in range(MOST_VISITS):
            if sight is None or not self._see_to_missions(self._last):
                break
            sight = self._reach_home()
        return sight

    def _see_to_missions(self, main: np.ndarray) -> bool:
        """True if something was done, and the screen has to be looked at anew."""
        self._left_at = self._now()
        return self.missions is not None and self.missions.look(main)

    def _is_long_away(self) -> bool:
        return self.missions is not None and self._now() - self._left_at >= MOST_AWAY

    def _reach_home(self) -> Sight | None:
        """The main screen. A list or a tab that is open is closed; anything else is waited out."""
        sight: Sight | None = self._clear(self._see(self._phone.screenshot()))
        for _ in range(CLOSE_TAPS):
            if sight is not None and sight.auto is not None:
                return sight
            if sight is not None and sight.close is not None:
                frame = self._tap(sight.close)
            else:
                frame = self._phone.screenshot()
            # Long enough for the tap to show: another one would land on the main screen.
            sight = self._wait(frame, OPEN_TIMEOUT, lambda seen: seen.auto is not None)
            sight = sight or self._see(self._phone.screenshot())
        return sight if sight.auto is not None else None

    def _list(self) -> None:
        sight = self._clear(self._see(self._phone.screenshot()))
        if sight.grid is None:
            self._say("scan_need_list", EventLevel.WARNING)
            return
        self._tiles(sight)

    def _open_list(self, kind: str, home: Sight) -> Sight | None:
        if kind == "pet":
            sight = self._open_pets()
        else:
            place = self._from_auto(home.auto, MOUNT_PLACE)
            sight = self._wait(self._tap(place), OPEN_TIMEOUT, lambda seen: seen.grid == kind)
        if sight is not None and sight.grid == kind and not sight.tiles:
            # The page is there before what is on it.
            sight = self._wait(self._phone.screenshot(), OPEN_TIMEOUT, lambda seen: bool(seen.tiles))
        return self._steady(sight) if sight is not None and sight.grid == kind else None

    def _back_and_forth(self, kind: str, pages: int) -> Sight | None:
        """Over the main screen, where a mission may wait, to the same page of the list."""
        home = self._home()
        sight = self._open_list(kind, home) if home is not None else None
        for _ in range(pages):
            sight = self._scroll(sight, kind, 1) if sight is not None else None
        return sight

    def _whole(self, kind: str) -> None:
        home = self._home()
        if home is None:
            self._say("scan_need_main", EventLevel.WARNING)
            return
        sight = self._open_list(kind, home)
        if sight is None:
            self._say(f"scan_{kind}s_missed", EventLevel.WARNING)
            return
        self._tell_stock(sight)
        self._pages(sight, kind)
        self._home()

    def _pages(self, sight: Sight, kind: str) -> None:
        """What is worn or locked comes first in the game's list, and then the highest rarities.

        So everything on the first page is read, and further down only what is of the best rarity.
        """
        cards: list[Card] = []
        opened = read = pages = 0
        everything = False
        while True:
            if pages and self._is_long_away():
                sight = self._back_and_forth(kind, pages)
                if sight is None:
                    self._say(f"scan_{kind}s_missed", EventLevel.WARNING)
                    return
            top = max((card.tier for card in cards), key=RARITIES.index, default=None)
            for tile in sight.tiles:
                if not pages and self._is_long_away():
                    # The first page is long, and always in the same place.
                    again = self._back_and_forth(kind, 0)
                    if again is None or not _same_list(again, sight):
                        self._say(f"scan_{kind}s_missed", EventLevel.WARNING)
                        return
                tier = self._tier_of(tile, kind)
                if pages and tier not in (top, None):
                    continue
                card = self._read_tile(tile.point)
                opened += 1
                if card is None or card.kind != kind:
                    continue
                read += 1
                card = replace(card, locked=tile.tag == "locked")
                if tile.tag is None and tier is None:
                    self._tiers[kind].append((tile.color, card.tier))
                cards.append(card)
                self._emit(Scanned(card))
            top = max((card.tier for card in cards), key=RARITIES.index, default=None)
            last_row = max((tile.point[1] for tile in sight.tiles), default=0)
            lower = any(
                tile.tag is None and self._tier_of(tile, kind) not in (top, None)
                for tile in sight.tiles if last_row - tile.point[1] < SAME_PLACE
            )
            following = None if lower or pages == MAX_PAGES or not sight.tiles else self._scroll(sight, kind, 1)
            if following is None or _same_list(following, sight):
                everything = pages < MAX_PAGES
                break
            sight, pages = following, pages + 1
        if everything and read == opened > 0:
            self._emit(ListScanned(kind, tuple(cards)))
        self._say(f"scan_{kind}s_done", read=read, total=opened)

    def _tiles(self, sight: Sight) -> None:
        kind, read = sight.grid, 0
        for tile in sight.tiles:
            card = self._read_tile(tile.point)
            if card is not None and card.kind == kind:
                read += 1
                self._emit(Scanned(replace(card, locked=tile.tag == "locked")))
        self._say(f"scan_{kind}s_done", read=read, total=len(sight.tiles))

    def _lock_good(self) -> None:
        self._say("lock_waiting")
        done: Sight | None = None
        previous: Sight | None = None
        connected = True
        while True:
            try:
                done, previous = self._lock_round(done, previous)
                connected = True
            except DeviceError as error:
                if connected:
                    self._say("mission_no_phone", EventLevel.WARNING, error=str(error))
                connected, previous = False, None
                self._pause(DEVICE_PAUSE)

    def _lock_round(self, done: Sight | None, previous: Sight | None) -> tuple[Sight | None, Sight | None]:
        """One look. Returns the list that is done with, and the one that was seen last."""
        frame = self._phone.screenshot()
        if self._stop.is_set():
            raise _Stopped
        if self._notes.away and self._meanwhile(frame):
            return done, None  # a page that was left open by another part, not by the player
        sight = self._see(frame)
        if sight.card is None and sight.grid is None and self._meanwhile(frame):
            return done, previous
        if sight.grid is None or not sight.tiles or _same_list(sight, done):
            self._pause(self._no_list_pause())
            return done, None
        if not _same_list(sight, previous):
            previous = sight  # new ones may still be dropping in
        else:
            self._lock_list(sight)
            done, previous = self._see(self._phone.screenshot()), None
        self._pause(LIST_PAUSE)
        return done, previous

    def _lock_list(self, sight: Sight) -> None:
        kind = sight.grid
        assert kind is not None
        self._say("lock_checking")
        checked, locked, pages = 0, 0, 0
        while True:
            top = self._top_tier(sight, kind)
            for tile in sight.tiles:
                # Locking moves a tile to the front. Those between move up by one place, so the
                # next place still holds the next tile that has not been looked at.
                if tile.tag is None and top is not None and self._tier_of(tile, kind) == top:
                    card = self._read_tile(tile.point, lock=top)
                    if card is not None and card.kind == kind:
                        checked += 1
                        locked += card.locked
                        self._emit(Scanned(card))
            last_row = max(tile.point[1] for tile in sight.tiles)
            more = top is not None and all(
                tile.tag is not None or self._tier_of(tile, kind) == top
                for tile in sight.tiles
                if last_row - tile.point[1] < SAME_PLACE
            )
            if not more or pages == MAX_PAGES:
                break
            following = self._scroll(sight, kind, 1)
            if following is None or _same_list(following, sight):
                break
            sight, pages = following, pages + 1
        for _ in range(pages):
            back = self._scroll(sight, kind, -1)
            if back is None:
                break
            sight = back
        self._say("lock_done", checked=checked, locked=locked, tier=top or "?")

    def _scroll(self, sight: Sight, kind: str, direction: int) -> Sight | None:
        """Drag the list by all but one of its rows, staying between its first and last row."""
        rows = sorted(tile.point[1] for tile in sight.tiles)
        x, top, bottom = sight.tiles[0].point[0], rows[0], rows[-1]
        if bottom - top < SAME_PLACE:
            return None
        start, end = ((x, bottom), (x, top)) if direction > 0 else ((x, top), (x, bottom))
        if self._stop.is_set():
            raise _Stopped
        frame = self._phone.swipe_and_capture(start, end, SWIPE_MS, SWIPE_SETTLE)
        return self._wait(frame, OPEN_TIMEOUT, lambda seen: seen.grid == kind and bool(seen.tiles))

    def _tier_of(self, tile: Tile, kind: str) -> str | None:
        return next(
            (tier for color, tier in self._tiers[kind] if _same_color(color, tile.color)), None
        )

    def _top_tier(self, sight: Sight, kind: str) -> str | None:
        """The highest rarity in the list. One tile of each colour is opened to learn its name."""
        for tile in sight.tiles:
            if self._tier_of(tile, kind) is None:
                card = self._read_tile(tile.point)
                if card is not None and card.kind == kind:
                    self._tiers[kind].append((tile.color, card.tier))
        return max((tier for _, tier in self._tiers[kind]), key=RARITIES.index, default=None)

    def _press_lock(self, sight: Sight) -> Sight:
        """Press the open padlock once, and see that it closed."""
        assert sight.card is not None and sight.unlocked is not None
        closed: list[Card] = []

        def settled(seen: Sight) -> bool:
            if seen.card is None or seen.unlocked is not None or not seen.card.is_same_as(sight.card):
                closed.clear()
                return False
            closed.append(seen.card)
            return len(closed) > 1

        after = self._wait(self._tap(sight.unlocked), LOCK_TIMEOUT, settled)
        if after is None:
            self._say("lock_failed", EventLevel.WARNING, name=sight.card.name)
            return self._see(self._phone.screenshot())
        return replace(after, card=replace(sight.card, locked=True))

    def _watch(self) -> None:
        self._say("scan_watching")
        previous: Card | None = None
        written: Card | None = None
        while True:
            card = self._see(self._phone.screenshot()).card
            # The popup of a forged item can pass for a card. Only a worn one says Equipped.
            if card is not None and card.complete and (card.kind != "item" or card.equipped):
                if card.reads_like(previous) and not card.reads_like(written):
                    written = card
                    self._emit(Scanned(card))
            previous = card
            self._pause(WATCH_PAUSE)

    def _read_tile(self, tile: tuple[int, int], lock: str | None = None) -> Card | None:
        """Open what is there, read it, close it. None if no readable card came up.

        With a rarity to lock, a card of that rarity that is worth keeping is locked as well.
        """
        behind = self._last
        seen: list[Card] = []

        def settled(sight: Sight) -> bool:
            card = sight.card
            if card is None:
                return False
            # Two substats are all there can be. With fewer, one may still be fading in, and two
            # readings have to agree.
            full = card.complete and len(card.substats) == 2
            agreed = card.complete and card.reads_like(seen[-1] if seen else None)
            seen.append(card)
            return agreed or full

        sight = self._wait(self._tap(tile), OPEN_TIMEOUT, settled, behind)
        card = sight.card if sight is not None else None
        if sight is not None and card is not None and card.tier == lock and self._keep(card):
            sight = self._steady(sight)
            same = sight.card is not None and sight.card.is_same_as(card)
            if same and sight.unlocked is not None and not card.equipped:
                sight = self._press_lock(sight)
                if sight.card is not None and sight.card.is_same_as(card):
                    card = replace(card, locked=sight.card.locked)
        # Also when nothing came up: a card that opens late must not be there for the next tap.
        self._clear(sight or self._see(self._phone.screenshot()), behind)
        return card

    def _steady(self, sight: Sight) -> Sight:
        """What is on screen once nothing about it, the lock button included, moves any more."""
        for _ in range(MOST_LOOKS):
            after = self._see(self._phone.screenshot())
            if after == sight:
                return after
            sight = after
        return sight

    def _clear(self, sight: Sight, behind: np.ndarray | None = None) -> Sight:
        """Close the card that is open, if one is, and make sure that it is gone."""
        for _ in range(CLOSE_TAPS):
            if sight.card is None:
                return sight
            if sight.close is not None:
                point = sight.close
            elif sight.card.kind == "item":
                point = tuple(int(r * size) for r, size in zip(SCENERY_RATIOS, self._size))
            else:
                raise _StillOpen
            cleared = self._wait(self._tap(point), CLOSE_TIMEOUT, lambda seen: seen.card is None, behind)
            sight = cleared or self._see(self._phone.screenshot())
        if sight.card is None:
            return sight
        raise _StillOpen

    def _wait(
        self,
        frame: np.ndarray,
        timeout: float,
        done: Callable[[Sight], bool],
        behind: np.ndarray | None = None,
    ) -> Sight | None:
        """Look until it is done. A frame that shows what was there before the card, `behind`,
        has no card on it, and comparing takes a fraction of the time that reading does."""
        deadline = time.monotonic() + timeout
        while True:
            if behind is not None and self._eye.same_picture(frame, behind):
                if self._stop.is_set():
                    raise _Stopped
                self._last, sight = frame, Sight()
            else:
                sight = self._see(frame)
            if done(sight):
                return sight
            if time.monotonic() >= deadline:
                return None
            frame = self._phone.screenshot()

    def _from_auto(self, auto: tuple[int, int], place: tuple[int, int]) -> tuple[int, int]:
        width, height = self._size
        unit = min(width / CANVAS[0], height / CANVAS[1])
        return int(width / 2 + place[0] * unit), int(auto[1] + place[1] * unit)

    def _see(self, frame: np.ndarray) -> Sight:
        if self._stop.is_set():
            raise _Stopped
        self._size = frame.shape[1], frame.shape[0]
        self._last = frame
        sight = self._eye.look(frame)
        if sight.auto is not None and self._now() - self._notes.tapped_at >= PICTURES_LATE:
            self._notes.away = self._notes.fighting = False
        return sight

    def _tap(self, point: tuple[int, int]) -> np.ndarray:
        if self._stop.is_set():
            raise _Stopped
        if self._roams:
            self._notes.away, self._notes.tapped_at = True, self._now()
        return self._phone.tap_and_capture(*point, settle=SETTLE)

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    def _pause(self, seconds: float) -> None:
        if self._stop.wait(seconds):
            raise _Stopped

    def _say(self, key: str, level: EventLevel = EventLevel.INFO, **params: object) -> None:
        self._emit(BotEvent(level, key, params))


def _shows_skills(sight: Sight) -> bool:
    return sight.stock is not None and sight.stock.kind == "skill"


def _same_color(mine: tuple[int, int, int], theirs: tuple[int, int, int]) -> bool:
    return max(abs(a - b) for a, b in zip(mine, theirs)) < SAME_COLOR


def _same_list(mine: Sight, theirs: Sight | None) -> bool:
    """The same tiles in the same places, whatever moved behind them."""
    if theirs is None or mine.grid != theirs.grid or len(mine.tiles) != len(theirs.tiles):
        return False
    return all(
        max(abs(a.point[0] - b.point[0]), abs(a.point[1] - b.point[1])) < SAME_PLACE
        and _same_color(a.color, b.color)
        and a.tag == b.tag
        for a, b in zip(mine.tiles, theirs.tiles)
    )
