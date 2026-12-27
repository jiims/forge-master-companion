"""Sees to what the game does by itself: reads the timers, opens hatched eggs and collects finished
research, and starts the next ones.

It never presses a button unless it is blue and says one of a few known words, and gems are never
spent. A window that offers nothing of the kind is closed again with its red X, and a picture of it
is kept, so that the word can be added.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Protocol, Sequence

import cv2
import numpy as np

from forge_master.bot.missions import BUSY_PAUSE, DEVICE_PAUSE, WATCH_PAUSE, MissionKeeper
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import CANVAS, OPEN_TIMEOUT, PICTURES_LATE, SWIPE_SETTLE, _Frozen, _StillOpen, _Stopped
from forge_master.bot.tech_scanner import (
    MOST_SWIPES,
    ROW_PITCH,
    STILL,
    SWIPE_MS,
    SWIPE_ROWS,
    Readings,
    TechScanned,
    TechScanner,
    _agrees,
)
from forge_master.device.tools import DeviceError
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.progress import EVERYTHING
from forge_master.game.forge import upgrade as forge_upgrade
from forge_master.game.tech import NODES, ROWS, TREES, Upgrade
from forge_master.vision.card import Sight, find_close
from forge_master.vision.connection import IDLE_ICON
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import RARITIES, Egg, Hatchery, Window, is_covered, shows_catch
from forge_master.vision.rally import find_back_arrow
from forge_master.vision.span import Span
from forge_master.vision.techtree import MAX, SOME_TREE, Label, TechSight

UNKNOWN = "?"
# From the words under a node to its middle, in units of the canvas.
NODE_ABOVE_LABEL = 100
# From the word of a finished node, which may stand a line further down.
NODE_ABOVE_WORD = 115
LIST_ROWS, LIST_DRAG, MOST_DRAGS = (0.08, 0.45), (0.42, 0.2), 30
LOOK_PAUSE = 0.6
MOST_STEPS = 8
# How long the rest waits when something came up in between, and how often that may happen.
INTERRUPTED, MOST_INTERRUPTIONS = 60.0, 3
# How long a page is left alone after a failure, and when there was nothing to wait for.
AFTER_FAILURE, WITH_NOTHING = 3600.0, 3 * 3600.0
# A little later than the game says, so that it is over for sure.
MARGIN = 2.0
GLANCE_EVERY = 5.0
# So long the last look at the main screen saves another one.
JUST_NOW = 3.0
# For how many looks a pressed button is given time, before it is pressed once more.
PATIENCE = 8
# How often finished research is asked for before it is left for the next visit.
MOST_PRESSES = 2
STEADY_LOOKS, STEADY_PAUSE = 6, 0.5
# On the main screen something always moves. The clock of the phone at the top does not count.
FROZEN_LOOKS, FROZEN_PAUSE, FROZEN_TOP, FROZEN_NOISE = 6, 1.0, 0.04, 12
# The bottom bar beside its middle icon, in widths of the screen.
BAR = {"bar_1": 0.094, "bar_2": 0.298, "bar_4": 0.706, "bar_5": 0.91}
BAR_TOP = 0.88
FORGE_PLACE = (252, 34)
"""The middle of the Forge button, the way the scanner writes the places of slots."""
MOST_IDLE = 5
# What hatched is shown until it is tapped. On the page under it there is nothing in these places.
CATCH_TAPS, MOST_CATCHES = ((0.5, 0.03), (0.93, 0.7)), 4
# Take the finished one and start the next, and once more if a tap got lost.
MOST_UPGRADE_TAPS = 3
KINDS = ("forge", "eggs", "research")
REWARD = "reward"
"""Comes as often as the player says, and has no timer in the game to read."""


@dataclass(frozen=True, slots=True)
class TimersSeen:
    """Everything of one kind that the game shows: name and time left. No time is a finished one."""

    kind: str
    entries: tuple[tuple[str, Span], ...]


Choose = Callable[[dict[str, dict[int, int]]], Sequence[Upgrade]]


@dataclass(slots=True)
class Wishes:
    """What the player has switched on. Nothing leaves the main screen for anything else."""

    eggs: bool = False
    research: bool = False
    levels: dict[str, dict[int, int]] = field(default_factory=lambda: {tree: {} for tree in TREES})
    choose: Choose = lambda levels: ()
    """What to research, best first."""
    forge: bool = False
    reward: float = 0.0
    """Seconds from one offline reward to the next. 0 leaves it alone."""
    only_eggs: str = ""
    """The one rarity that is hatched. Empty takes the highest first."""

    def wants(self, kind: str) -> bool:
        return {"eggs": self.eggs, "research": self.research, "forge": self.forge, REWARD: self.reward > 0}[kind]


@dataclass(slots=True)
class Live:
    """The switches as they are now. The window changes them while a worker runs."""

    missions: bool
    wishes: Wishes
    plan: DailyPlan
    parts: frozenset[str] = frozenset(EVERYTHING)
    """What "Do everything" does."""
    skill_tech: float | None = None
    """The bonus of the Skill Damage techs, as a fraction, if the tech tree is known."""
    watch_every: float = WATCH_PAUSE
    """Seconds from one picture to the next while there is only waiting to do."""


class Switched:
    """Missions, for as long as they are switched on. A lost connection is seen to in any case."""

    def __init__(self, keeper: MissionKeeper, live: Live, reconnect: Callable[[np.ndarray], bool]) -> None:
        self._keeper, self._live, self._reconnect = keeper, live, reconnect

    @property
    def wanted(self) -> bool:
        return self._live.missions

    def look(self, frame: np.ndarray, over_item: bool = False) -> bool:
        return self._keeper.look(frame, over_item) if self._live.missions else self._reconnect(frame)

    def stop(self) -> None:
        self._keeper.stop()


class NestEye(Protocol):
    def look(self, frame: np.ndarray) -> Hatchery | None: ...

    def window(self, frame: np.ndarray, kind: str) -> Window: ...


class ChoreKeeper(TechScanner):
    def __init__(self, phone, eye, tech_eye, nest_eye: NestEye, emit, wishes: Wishes, pictures: Path | None = None, daily_eye: DailyReader | None = None) -> None:
        super().__init__(phone, eye, tech_eye, emit)
        self._listener = emit
        self._nest_eye = nest_eye
        self._wishes = wishes
        self._pictures = pictures
        self._daily_eye = daily_eye
        self._kind = KINDS[0]
        """What is being seen to. One at a time, so that no page is opened for the sake of another."""
        self._steps: list[Callable[[], None]] = []
        self._arrived: tuple[Sight, float] | None = None
        """The main screen as it was just seen, and when, unless something has been tapped since."""
        self._read: set[str] = set()
        self._full = False
        """The last egg could not be started, since every place is taken."""
        self._next_glance = self._hold = 0.0
        self._interrupted = self._lost = 0
        self.busy = False
        """The forge is running, so an item may come up where a button was a moment ago."""
        self._waits: list[float] = []
        self._failed = False
        self._collected: set[str] = set()
        self._opened: set[str] = set()
        self._tree_open = ""
        self.collect_reward: Callable[[np.ndarray], bool | None] | None = None
        """Sees to the Offline Reward window, if set. None if that is not what is open."""

    def take(self, live: Live) -> None:
        self._wishes = live.wishes

    def look(self, frame: np.ndarray) -> bool:
        """See to it if it is time and this is the main screen. True if it took over the screen.

        One step at a time, and back to the main screen after each: a mission may have come up.
        """
        now = self._now()
        if self._steps and not self._wishes.wants(self._kind):
            self._steps = []
        if now < self._hold:
            return False
        if not self._steps:
            due = [kind for kind in (REWARD, *KINDS) if self._wishes.wants(kind) and now >= self._notes.due.get(kind, 0.0)]
            if not due or now < self._next_glance:
                return False
            self._kind = due[0]
        self._next_glance = now + GLANCE_EVERY
        try:
            if self._see(frame).auto is None:
                return False
            if not self._steps:
                self._begin(self._kind)
            self._steps.pop(0)()
            if self._steps:
                if not self._go_home():
                    raise _StillOpen
                return True
            if not self._go_home():
                raise _StillOpen
        except _Stopped:
            return True
        except _Frozen:
            self._steps, self._notes.due[self._kind] = [], self._now() + AFTER_FAILURE
            self._say("game_frozen", EventLevel.WARNING)
            return True
        except DeviceError:
            self._steps, self._notes.due[self._kind] = [], self._now() + INTERRUPTED
            raise
        except _StillOpen:
            self._interrupted += 1
            if self._interrupted < MOST_INTERRUPTIONS:
                # A forged item may have come up in between. The rest has time until it is gone.
                self._hold = self._now() + INTERRUPTED
                return True
            self._steps, self._failed = [], True
            self._say("scan_still_open", EventLevel.WARNING)
        self._interrupted = 0
        wait = min(self._waits, default=WITH_NOTHING) + MARGIN
        self._notes.due[self._kind] = self._now() + (max(wait, AFTER_FAILURE) if self._failed else wait)
        return True

    def come_home(self) -> bool:
        """From a page that a part of the app left open. True if it took over the screen."""
        if self._now() < self._hold:
            return False
        try:
            while self._go_home():
                self._lost = 0
                if not self._notes.away:
                    return True
                self._pause(LOOK_PAUSE)  # until this is no picture of before the last tap
        except _Stopped:
            return True
        except _StillOpen:
            pass
        self._lost += 1
        self._hold = self._now() + INTERRUPTED / 2
        if self._lost >= MOST_INTERRUPTIONS:
            # Whatever this is, the player has to see to it.
            self._lost, self._notes.away = 0, False
        return True

    def scan_timers(self) -> None:
        """Only read, whatever is switched on, from the main screen or what can be closed to it."""
        self._wishes = Wishes()
        self._guard(self._round)

    def scan_forge(self) -> None:
        def read() -> None:
            home = self._home()
            if home is None or home.stock is None or home.stock.level is None:
                self._say("scan_need_main", EventLevel.WARNING)
                return
            self._tell_stock(home)
            self._say("forge_read", to=home.stock.level)
            self._reward()

        self._guard(read)

    def _round(self) -> None:
        self._say("chores_looking")
        failed = False
        for kind in KINDS:
            self._begin(kind)
            while self._steps:
                self._steps.pop(0)()
            failed = failed or self._failed
            if kind == "forge" and self._failed:
                break  # this is not the main screen
        if not self._go_home():
            raise _StillOpen
        if not failed:
            self._say("chores_done")

    def _begin(self, kind: str) -> None:
        self._waits, self._failed, self._collected, self._read = [], False, set(), set()
        self._opened = set()
        self._steps = [{
            "forge": self._see_forge, "eggs": self._eggs, "research": self._research, REWARD: self._take_reward,
        }[kind]]

    def _see_forge(self) -> None:
        """From the main screen, which is only left to take an upgrade or to pay for one."""
        home = self._home()
        if home is None or home.hub is None:
            self._fail("scan_need_main")
            return
        ready = home.stock is not None and home.stock.level is not None and home.stock.upgrade is None
        if self._wishes.forge and ready and self.busy:
            self._waits.append(INTERRUPTED)  # Equip would come up right under that tap
        elif self._wishes.forge and ready:
            home = self._forge(home.stock.level, self._from_auto(home.auto, FORGE_PLACE)) or home
        self._tell_stock(home)
        if home.stock is not None and home.stock.upgrade is not None:
            self._waits.append(home.stock.upgrade.seconds + home.stock.upgrade.step)

    def _take_reward(self) -> None:
        done = self._reward()
        if self._stop.is_set():
            raise _Stopped
        if done:
            self._waits.append(self._wishes.reward)
            return
        self._waits.append(0.0)  # so that the next try does not wait for all of the player's hours
        self._fail("reward_not_closing" if done is False else "reward_not_found")

    def _reward(self) -> bool | None:
        """Collect the offline reward, which fills up all the time. What an hour brings is written there too.

        False if its window does not close, and None if it was not to be opened.
        """
        if self.collect_reward is None:
            return None
        if not self._go_home():
            raise _StillOpen
        icon = IDLE_ICON.find(self._fresh())
        if icon is None:
            return None
        frame = self._tap(icon)
        deadline = self._now() + OPEN_TIMEOUT
        while (done := self.collect_reward(frame)) is None:
            if self._now() >= deadline:
                if not self._go_home():
                    raise _StillOpen  # a forged item has come up instead, which is no window to tell about
                if self._is_frozen():
                    raise _Frozen
                if self._see(frame).auto is None:
                    self._keep_picture(frame, "reward")
                return None
            frame = self._fresh()
        return done

    def _is_frozen(self) -> bool:
        """Whether the game itself hangs: the main screen is there, and not a dot of it moves."""
        before = self._fresh()
        if self._see(before).auto is None:
            return False
        top = int(FROZEN_TOP * before.shape[0])
        for _ in range(FROZEN_LOOKS):
            self._pause(FROZEN_PAUSE)
            frame = self._phone.screenshot()
            if frame.shape != before.shape or cv2.absdiff(before[top:], frame[top:]).max() > FROZEN_NOISE:
                return False
        return True

    def _fail(self, key: str, **params: object) -> None:
        if key.endswith("_page") and self._is_frozen():
            raise _Frozen
        self._failed = True
        self._say(key, EventLevel.WARNING, **params)

    def _wait_for(self, spans: Sequence[Span]) -> None:
        # Minutes leave out up to a minute, which is waited for, so that one visit is enough. Days leave
        # out up to an hour: looked at again when it may be over at the soonest.
        self._waits += [float(max(span.seconds, 1)) + (span.step if span.step <= 60 else 0) for span in spans]

    # Forge

    def _forge(self, level: int, button: tuple[int, int]) -> Sight | None:
        """Take a finished upgrade, and pay for the next while the coins last."""
        self._tap(button)
        paid, before, steps, pressed = 0, None, forge_upgrade(level), 0
        most = (steps.steps if steps is not None else 0) + 1
        deadline = self._now() + 2 * OPEN_TIMEOUT
        while self._now() < deadline:
            window = self._daily_eye.forge(self._fresh())
            if window is None or window != before:
                before = window
                continue
            before = None
            if window.running is not None:
                self._say("forge_upgrade_running", EventLevel.ACTION, to=level + 1)
                break
            if window.tier_up is not None:
                if window.price is None or window.coins is None or window.coins < window.price:
                    if not paid:
                        self._say("forge_too_dear", to=level + 1)
                    break
                if paid >= most:
                    break
                paid += 1
                self._tap(window.tier_up)
            elif window.upgrade is not None and pressed < MOST_UPGRADE_TAPS and not (pressed and not paid):
                pressed += 1
                self._tap(window.upgrade)
                self._say("forge_upgrade_pressed", EventLevel.ACTION)
            else:
                continue
            deadline = self._now() + 2 * OPEN_TIMEOUT
        if paid:
            self._say("forge_paid", EventLevel.ACTION, steps=paid)
        if not self._go_home():
            raise _StillOpen
        return self._home()

    # Eggs

    def _eggs(self) -> None:
        nest = self._nest(self._open_pets() is not None)
        if nest is None or not nest.lamps:
            self._fail("chores_no_eggs_page")
            return
        self._tell_eggs(nest)
        if not self._wishes.eggs:
            self._wait_for([lamp.left for lamp in nest.lamps if lamp.left is not None])
            return
        for _ in range(MOST_STEPS):
            if self._is_long_away():
                nest = self._nest(self._open_pets() is not None)
                if nest is None:
                    self._fail("chores_no_eggs_page")
                    return
            ready = next((lamp for lamp in nest.lamps if lamp.ready is not None), None)
            empty = any(lamp.empty for lamp in nest.lamps)
            if ready is not None:
                waiting = sum(lamp.ready is not None for lamp in nest.lamps)
                self._open_ready(ready.ready, ready.egg, lambda frame: _any_ready(self._nest_eye.look(frame)))
                self._leave_windows("egg", collecting=True)
                nest = self._nest()
                if nest is None or sum(lamp.ready is not None for lamp in nest.lamps) >= waiting:
                    self._keep_picture(self._fresh(), "egg")
                    self._fail("chores_egg_stuck")
                    break
                self._say("chores_egg_opened", EventLevel.ACTION, name=ready.rarity or UNKNOWN)
            elif empty and (egg := self._next_egg(nest := self._find_eggs(nest))) is not None:
                running = _running(nest)
                pressed = self._press("egg", egg.point, self._wishes.only_eggs)
                nest = self._nest()
                if not pressed and self._full:
                    self._say("chores_eggs_full")
                    break
                if nest is None or _running(nest) <= running:
                    self._fail("chores_egg_not_started")
                    break
                self._say("chores_egg_started", EventLevel.ACTION, name=egg.rarity or UNKNOWN)
            else:
                if empty:
                    only = self._wishes.only_eggs
                    self._say("chores_no_such_eggs", name=only) if only else self._say("chores_no_eggs")
                break
        if nest is not None:
            self._tell_eggs(nest)
            self._wait_for([lamp.left for lamp in nest.lamps if lamp.left is not None])

    def _nest(self, there: bool = True) -> Hatchery | None:
        """The Pets page once two looks agree on it: things may still be moving."""
        before, deadline = None, self._now() + OPEN_TIMEOUT
        while there and self._now() < deadline:
            nest = self._nest_eye.look(self._fresh())
            if nest is not None and before is not None and _same_nest(nest, before):
                return nest
            before = nest
        return None

    def _next_egg(self, nest: Hatchery) -> Egg | None:
        only = self._wishes.only_eggs
        return next((egg for egg in nest.eggs if not only or egg.rarity == only), None)

    def _find_eggs(self, nest: Hatchery) -> Hatchery:
        """The eggs come after all pets in the list, so it may have to be dragged up."""
        lower = RARITIES[: RARITIES.index(self._wishes.only_eggs)] if self._wishes.only_eggs else ()
        frame = None
        for _ in range(MOST_DRAGS):
            # The highest come first, so nothing is left once lower ones are there.
            if self._next_egg(nest) is not None or any(egg.rarity in lower for egg in nest.eggs):
                break
            if frame is None:
                frame = self._fresh()
            if self._stop.is_set():
                raise _Stopped
            height, width = frame.shape[:2]
            start, end = ((width // 2, int(ratio * height)) for ratio in LIST_DRAG)
            self._phone.swipe_and_capture(start, end, SWIPE_MS, SWIPE_SETTLE)
            nest, following = self._nest() or nest, self._fresh()
            top, bottom = (int(ratio * height) for ratio in LIST_ROWS)
            if (cv2.absdiff(frame[top:bottom], following[top:bottom]).max(axis=2) > 40).mean() < 0.005:
                break
            frame = following
        return nest

    def _open_ready(
        self, word: tuple[int, int], picture: tuple[int, int], waits: Callable[[np.ndarray], bool]
    ) -> None:
        """Tap the word of what is done, and its picture if that did nothing."""
        self._tap(word)
        for _ in range(3):
            frame = self._fresh()
            if is_covered(frame):
                return
        if waits(frame):
            self._tap(picture)

    def _tell_eggs(self, nest: Hatchery) -> None:
        self._emit(TimersSeen("egg", tuple(
            (lamp.rarity or UNKNOWN, lamp.left if lamp.left is not None else Span(0))
            for lamp in nest.lamps if lamp.left is not None or lamp.ready is not None
        )))

    # Research

    def _research(self) -> None:
        menu = self._tech_menu()
        if menu is None:
            self._fail("chores_no_research_page")
            return
        self._tell_research(menu)
        running = [span for span in menu.running.values() if span is not None]
        if running or not self._wishes.research:
            self._wait_for(running)
            return
        collected = len(self._collected)
        menu = self._collect_research(menu)
        if self._failed:
            return
        if menu is not None and any(tree in TREES and span is None for tree, span in menu.running.items()):
            # Nothing can start before that is collected, so looking through the other trees is no use.
            self._fail("chores_research_stuck")
            return
        if len(self._collected) > collected and menu is not None:
            # That took a while. What comes next is another step.
            self._steps.insert(0, self._research)
            return
        if menu is None or not self._read_levels(menu):
            return
        menu = self._tech_menu()
        if menu is None or menu.potions is None:
            self._fail("chores_no_research_page")
            return
        ranked = self._wishes.choose(self._wishes.levels)
        if not ranked:
            self._say("chores_all_researched")
            return
        upgrade = next((option for option in ranked if option.potions <= menu.potions), None)
        name = f"{ranked[0].node.name} {ranked[0].to_level}"
        if upgrade is None:
            self._say("chores_too_dear", name=name)
            return
        name = f"{upgrade.node.name} {upgrade.to_level}"
        tree = upgrade.node.tree
        point = self._find_node(menu, upgrade)
        if point is None:
            self._fail("chores_node_not_found", name=name)
            return
        if not self._press("research", point) and not self._collected:
            # Something that is done and still waits in a tree is in the way of the next.
            self._steps.insert(0, lambda: self._look_for_finished(list(TREES), name))
            return
        menu = self._tech_menu()
        span = menu.running.get(tree) if menu is not None else None
        if span is None:
            self._fail("chores_research_not_started", name=name)
            return
        self._say("chores_research_started", EventLevel.ACTION, name=name)
        self._emit(TimersSeen("research", ((name, span),)))
        self._wait_for([span])

    def _look_for_finished(self, trees: list[str], name: str) -> None:
        """One tree in each step, since reading one takes half a minute."""
        menu = self._tech_menu()
        if menu is None:
            self._fail("chores_no_research_page")
            return
        if self._collect_research(menu, [trees.pop(0)]) is None or self._failed:
            return
        if self._collected:
            self._steps.insert(0, self._research)
        elif trees:
            self._steps.insert(0, lambda: self._look_for_finished(trees, name))
        else:
            self._fail("chores_research_not_started", name=name)

    def _tech_menu(self) -> TechSight | None:
        sight = self._look(self._phone.screenshot())
        if sight.menu is None and sight.tree is None:
            if sight.tab is not None:
                sight = self._until(self._tap(sight.tab), lambda seen: seen.menu is not None or seen.tree is not None)
            else:
                home = self._home()
                if home is None or home.hub is None:
                    return None
                sight = self._open_tech(home.hub)
        return self._menu(sight)

    def _tell_research(self, menu: TechSight) -> None:
        self._emit(TimersSeen("research", tuple(
            (UNKNOWN, span) for tree, span in menu.running.items() if tree in TREES and span is not None
        )))

    def _collect_research(self, menu: TechSight, trees: Sequence[str] = ()) -> TechSight | None:
        """The trees that say something other than a time are the ones where something is done."""
        for tree in trees or [tree for tree, span in menu.running.items() if span is None and tree in TREES]:
            if tree in self._opened:
                continue
            self._opened.add(tree)
            sight = self._until(self._tap(menu.menu[tree]), lambda seen, tree=tree: seen.tree in (tree, SOME_TREE))
            if sight is None:
                self._fail("chores_no_research_page")
                return None
            self._tree_open = tree
            self._tree(tree)
            menu = self._menu(self._look(self._phone.screenshot()))
            if menu is None:
                self._fail("chores_no_research_page")
                return None
        return menu

    def _is_wanted(self, ready: tuple[int, int]) -> bool:
        """A node that is done is collected on the way through its tree, once."""
        if not self._wishes.research or self._tree_open in self._collected:
            return False
        self._collected.add(self._tree_open)
        picture = ready[0], ready[1] - int(NODE_ABOVE_WORD * self._unit(self._fresh()))
        self._open_ready(ready, picture, lambda frame: self._look(frame).ready is not None)
        if self._leave_windows("research", collecting=True):
            self._say("chores_research_collected", EventLevel.ACTION)
            return True
        self._fail("chores_research_stuck")
        return False

    def _read_levels(self, menu: TechSight) -> bool:
        """What is known already is only read again where the game's percentage says otherwise."""
        for tree in TREES:
            known, percent = self._wishes.levels[tree], menu.percents.get(tree)
            total = sum(node.max_level for node in NODES[tree].values())
            if percent is not None and _agrees(sum(known.values()), total, percent):
                continue
            opened = self._menu(self._look(self._phone.screenshot()))
            if opened is None or opened.menu is None or tree not in opened.menu:
                self._fail("tech_missed", tree=tree)
                return False
            if tree in self._read:
                self._failed = True  # it does not agree with its percentage however often it is read
                return False
            self._read.add(tree)
            sight = self._until(
                self._tap(opened.menu[tree]), lambda seen, tree=tree: seen.tree in (tree, SOME_TREE)
            )
            self._tree_open = tree
            if sight is None or not self._tree(tree):
                self._failed = True
                return False
            # A tree takes half a minute to read. What comes next is another step.
            self._steps.insert(0, self._research)
            return False
        return True

    def _tree(self, tree: str) -> bool:
        """The levels are kept here as well, for choosing what comes next."""
        listener, self._emit = self._emit, self._keep_levels
        try:
            return super()._tree(tree)
        finally:
            self._emit = listener

    def _keep_levels(self, event: object) -> None:
        if isinstance(event, TechScanned):
            self._wishes.levels[event.tree] = {**self._wishes.levels[event.tree], **event.levels}
        self._listener(event)

    def _find_node(self, menu: TechSight, upgrade: Upgrade) -> tuple[int, int] | None:
        """Swipe down its tree until it shows. The levels around it have to fit those that are known."""
        tree, known = upgrade.node.tree, self._wishes.levels[upgrade.node.tree]
        if menu.menu is None or tree not in menu.menu:
            return None
        if self._until(self._tap(menu.menu[tree]), lambda seen: seen.tree in (tree, SOME_TREE)) is None:
            return None
        row = next(index for index, ids in enumerate(ROWS[tree]) if upgrade.node.id in ids)
        ids = ROWS[tree][row]
        column = 0 if len(ids) == 1 else -1 if ids[0] == upgrade.node.id else 1
        frame, scrolled, readings = self._to_the_top(), 0, None
        for _ in range(MOST_SWIPES):
            sight = self._look(frame)
            if sight.tree not in (tree, SOME_TREE):
                return None
            if readings is None:
                readings = Readings(tree, ROW_PITCH * self._unit(frame))
            readings.add(sight.labels, scrolled)
            shift = readings.shift(known)
            if shift is not None and row - shift in readings.places:
                y = readings.places[row - shift] - scrolled
                label = next(
                    (l for l in sight.labels if l.column == column and abs(l.y - y) < STILL + readings.pitch / 4),
                    None,
                )
                if label is not None and _says(label, upgrade):
                    return label.x, label.y - int(NODE_ABOVE_LABEL * self._unit(frame))
            following = self._swipe(*SWIPE_ROWS, SWIPE_MS)
            moved = self._tech_eye.moved(frame, following)
            if moved is None or moved <= STILL:
                return None
            frame, scrolled = following, scrolled + moved
        return None

    # Windows

    def _go_home(self) -> bool:
        closed = False
        for _ in range(6):
            frame = self._settled(closed)
            sight = self._see(frame)
            if sight.auto is not None:
                self._arrived = sight, self._now()
                return True
            if sight.card is not None:
                self._clear(sight)
                continue
            # On a page that nothing covers, a round red thing further up is part of the page.
            bar, window = int(BAR_TOP * frame.shape[0]), int(0.3 * frame.shape[0])
            point = (find_close(frame, window) if is_covered(frame) else None) or (
                find_close(frame, bar, anywhere=True) or find_back_arrow(frame) or find_close(frame, window)
            )
            if point is not None:
                self._tap(point)
                closed = True
            else:
                self._wait_for_fight(frame)
        return False

    def _tap(self, point: tuple[int, int]) -> np.ndarray:
        self._arrived = None
        return super()._tap(point)

    def _reach_home(self) -> Sight | None:
        if self._arrived is not None and self._now() - self._arrived[1] < JUST_NOW:
            return self._arrived[0]
        return super()._reach_home()

    def _see_to_missions(self, main: np.ndarray) -> bool:
        done = super()._see_to_missions(main)
        if done:
            self._arrived = None
        return done

    def _wait_for_fight(self, frame: np.ndarray) -> None:
        """For those who know what one looks like."""

    def _settled(self, closed: bool = False) -> np.ndarray:
        """Once nothing moves, or once this is the main screen, where something always does.

        A picture may be of before the last tap. Not if that tap has just ``closed`` something else.
        """
        before, homes = self._fresh(), 0
        for _ in range(STEADY_LOOKS):
            homes = homes + 1 if self._see(before).auto is not None else 0
            if homes and self._now() - self._notes.tapped_at >= PICTURES_LATE or closed and homes >= 2:
                return before
            self._pause(STEADY_PAUSE)
            frame = self._phone.screenshot()
            if self._eye.same_picture(before, frame):
                return frame
            before = frame
        return before

    def _canvas_unit(self) -> float:
        return min(self._size[0] / CANVAS[0], self._size[1] / CANVAS[1])

    def _press(self, kind: str, point: tuple[int, int], only: str = "") -> bool:
        """Tap something, and the button that starts it in the window that opens.

        With ``only`` the window must name an egg of that rarity.
        """
        self._full = False
        frame = self._tap(point)
        deadline, before = self._now() + OPEN_TIMEOUT, None
        while True:
            window = self._nest_eye.window(frame, kind) if is_covered(frame) else Window()
            button = window.start or window.price
            if window.full and window == before:
                self._full = True
                self._leave_windows(kind)
                return False
            if button is not None and window == before and only in ("", window.rarity):
                self._tap(button)
                self._leave_windows(kind)
                return True
            if self._now() >= deadline:
                break
            before, frame = window, self._fresh()
        if is_covered(frame):
            self._keep_picture(frame, kind)
            self._leave_windows(kind)
        return False

    def _leave_windows(self, kind: str, collecting: bool = False) -> bool:
        """Until the page is back: collect what is offered, close, or tap to go on. True if there was
        something to press other than the X, and it did not stay there."""
        before, quiet, idle = None, 0, 0
        pressed, waited, presses, catches = False, 0, 0, 0
        unknown = collecting
        for _ in range(4 * MOST_STEPS):
            frame = self._fresh()
            if not is_covered(frame):
                quiet += 1
                if quiet >= 2:
                    return pressed
                continue
            quiet, window = 0, self._nest_eye.window(frame, kind)
            stuck = kind == "research" and presses >= MOST_PRESSES and window.collect is not None and waited >= PATIENCE
            point = window.collect or window.go_on or window.close
            if kind == "research" and pressed and point is not None and point == window.collect and waited < PATIENCE:
                # The next level is offered in the very same place, and a second tap could start it.
                before, waited = None, waited + 1
                continue
            may_start = collecting and not (kind == "research" and pressed)
            if may_start and window.start is not None and window.collect is None:
                point = window.start  # the button that collects research says Hatch or the like
            if stuck:
                point, pressed = window.close, False
            if point is not None and window == before:
                if unknown and point == window.close:
                    self._keep_picture(frame, kind)  # it is over, but the button that says so is not known
                unknown = False
                if point != window.close:
                    pressed, waited, presses = True, 0, presses + 1
                self._tap(point)
                before, idle = None, 0
                continue
            before, idle = window, idle + 1 if point is None else 0
            if kind == "egg" and point is None and shows_catch(frame) and catches < MOST_CATCHES:
                if idle == 2:
                    # It stays until it is tapped. Should one place not do, the other might.
                    x, y = CATCH_TAPS[catches % len(CATCH_TAPS)]
                    self._tap((int(x * frame.shape[1]), int(y * frame.shape[0])))
                    before, idle, catches = None, 0, catches + 1
                continue
            if idle and idle % MOST_IDLE == 0:
                # Nothing to press: something that goes on with a tap anywhere, such as an egg breaking.
                if idle == MOST_IDLE:
                    self._keep_picture(frame, kind)
                self._tap((frame.shape[1] // 2, int(0.03 * frame.shape[0])))
        self._keep_picture(frame, kind)
        raise _StillOpen

    def _keep_picture(self, frame: np.ndarray, kind: str) -> None:
        if self._pictures is None:
            return
        path = self._pictures / f"{kind}_window_{datetime.now():%Y%m%d_%H%M%S}.png"
        try:
            self._pictures.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".png", frame)[1].tobytes())
        except OSError:
            return
        self._say("chores_unknown_window", EventLevel.WARNING, path=str(path))

    def _fresh(self) -> np.ndarray:
        self._pause(LOOK_PAUSE)
        frame = self._phone.screenshot()
        self._size = frame.shape[1], frame.shape[0]
        return frame


class Errands:
    """Missions first, then the rest: what is seen to beside the forging.

    `chores` are asked in turn, and the first that has something to do does one step of it. `guide`
    leaves the page that an interrupted part of the app left open.
    """

    def __init__(
        self, phone, emit, missions=None, *chores, reconnect=lambda frame: False, guide=None, live: Live | None = None
    ) -> None:
        self._live = live
        self._guide, self._notes = guide, whereabouts(phone) if guide is not None else None
        self._phone, self._emit = phone, emit
        self._missions, self._chores, self._reconnect = missions, chores, reconnect
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        for part in (self._missions, self._guide, *self._chores):
            if part is not None:
                part.stop()

    def look(self, frame: np.ndarray, over_item: bool = False) -> bool:
        if self._live is not None:
            for part in self._chores:
                part.take(self._live)
        if self._missions is not None:
            if self._missions.look(frame, over_item):
                return True
        elif self._reconnect(frame):
            return True
        if over_item:
            return False
        if self._guide is not None and self._notes.away:
            return self._guide.come_home()
        return any(part.look(frame) for part in self._chores)

    @property
    def busy(self) -> bool:
        return any(part.busy for part in self._chores)

    @busy.setter
    def busy(self, on: bool) -> None:
        for part in self._chores:
            part.busy = on

    @property
    def _pause(self) -> float:
        return WATCH_PAUSE if self._live is None else self._live.watch_every

    @property
    def greeting(self) -> str:
        missions = self._missions is not None if self._live is None else self._live.missions
        return "mission_watching" if missions else "chores_watching"

    def watch(self) -> None:
        """Until stopped, through lost connections as well."""
        connected, greeting = True, self.greeting
        self._emit(BotEvent(EventLevel.INFO, greeting, {}))
        while not self._stop.is_set():
            try:
                frame = self._phone.screenshot()
                if not connected:
                    connected = True
                    self._emit(BotEvent(EventLevel.INFO, greeting, {}))
                self._stop.wait(BUSY_PAUSE if self.look(frame) else self._pause)
            except DeviceError as error:
                if connected:
                    self._emit(BotEvent(EventLevel.WARNING, "mission_no_phone", {"error": str(error)}))
                connected = False
                self._stop.wait(DEVICE_PAUSE)


def _any_ready(nest: Hatchery | None) -> bool:
    return nest is not None and any(lamp.ready is not None for lamp in nest.lamps)


def _running(nest: Hatchery) -> int:
    return sum(lamp.left is not None for lamp in nest.lamps)


def _same_nest(mine: Hatchery, theirs: Hatchery) -> bool:
    """The same places and eggs. The seconds go on meanwhile."""
    def shape(nest: Hatchery) -> list[object]:
        return [(lamp.left is None, lamp.ready is None, lamp.rarity) for lamp in nest.lamps] + [
            egg.rarity for egg in nest.eggs
        ]
    return shape(mine) == shape(theirs)


def _says(label: Label, upgrade: Upgrade) -> bool:
    return label.level != MAX and label.level == upgrade.from_level and label.out_of == upgrade.node.max_level
