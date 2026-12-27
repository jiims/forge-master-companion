"""Reads how far each tech tree is researched, by swiping through it from top to bottom.

It taps the way to the trees and back, never a node: a node opens a window with a button that
spends potions. Swipes run beside the nodes, where there is nothing to tap.

Where a level belongs follows from its row, since the game draws one step of the research order to
a row. The percentage under the title says whether everything was read right.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol

import numpy as np

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import CANVAS, OPEN_TIMEOUT, Eye, Phone, Scanned, Scanner
from forge_master.game.tech import NODES, ROWS, TREES
from forge_master.vision.techtree import MAX, SOME_TREE, Label, TechSight

ROW_PITCH = 249.5
"""From one row to the next, in units of the canvas."""
# Beside the nodes: sideways from the middle in units, up and down in screen heights.
SWIPE_X, SWIPE_ROWS = 370, (0.62, 0.36)
SWIPE_MS, FLING_MS, SETTLE = 1500, 250, 0.4
MOST_FLINGS, MOST_SWIPES, MOST_LOOKS = 30, 60, 8
STILL = 4
# Rows at the top without a label that could be read, and labels that make no sense.
MOST_UNSEEN, MOST_MISFITS = 2, 1
TRIES = 4


class TechEye(Protocol):
    def look(self, frame: np.ndarray) -> TechSight: ...

    def moved(self, before: np.ndarray, after: np.ndarray) -> int | None: ...


@dataclass(frozen=True, slots=True)
class TechScanned:
    tree: str
    levels: dict[int, int]


@dataclass(frozen=True, slots=True)
class Outcome:
    levels: dict[int, int]
    missing: tuple[int, ...] = ()
    agreed: bool = False
    """The percentage confirms the levels."""
    misfits: int = 0
    """Labels in places where the tree has no node, or one with another number of levels."""


@dataclass(slots=True)
class Readings:
    """The labels of one tree, put in their rows. Each row is seen more than once."""

    tree: str
    pitch: float
    votes: dict[tuple[int, int], Counter] = field(default_factory=dict)
    """(level, out of) by row and column."""
    places: dict[int, float] = field(default_factory=dict)
    """How far down the whole tree each row was last seen, in pixels."""

    def add(self, labels: tuple[Label, ...], scrolled: float) -> None:
        for label in sorted(labels, key=lambda label: label.y):
            y = label.y + scrolled
            row = 0
            if self.places:
                near = min(self.places, key=lambda row: abs(self.places[row] - y))
                row = near + round((y - self.places[near]) / self.pitch)
            self.places[row] = y
            self.votes.setdefault((row, label.column), Counter())[label.level, label.out_of] += 1

    @property
    def end(self) -> int | None:
        """The first row with nothing researched: what is below it needs it, so has nothing."""
        for row in sorted(self.places):
            found = {column: self._level(row, column) for column in (-1, 0, 1)}
            seen = [level for level in found.values() if level is not None]
            if seen and not any(seen) and (found[0] is not None or len(seen) == 2):
                return row
        return None

    def shift(self, known: Mapping[int, int]) -> int | None:
        """How many rows at the top went unseen, if the labels fit the known levels in one way only."""
        fits = []
        for shift in range(MOST_UNSEEN + 1):
            wrong = 0
            for (row, column), votes in self.votes.items():
                node = _node(self.tree, row + shift, column)
                level, out_of = votes.most_common(1)[0][0]
                top = NODES[self.tree][node].max_level if node is not None else None
                own = known.get(node, 0) if node is not None else None
                if node is None or (own != top if level == MAX else (level, out_of) != (own, top)):
                    wrong += 1
            if wrong <= MOST_MISFITS:
                fits.append((wrong, shift))
        fits.sort()
        return fits[0][1] if fits and (len(fits) == 1 or fits[0][0] < fits[1][0]) else None

    def _level(self, row: int, column: int) -> int | None:
        votes = self.votes.get((row, column))
        return votes.most_common(1)[0][0][0] if votes else None

    def finish(self, percent: float | None) -> Outcome | None:
        """All levels; None if it is not clear where they belong.

        The first rows may have had no label that could be read. Then everything belongs further
        down, which shows in the shape of the rows and in the percentage.
        """
        outcomes = [self._finish(shift, percent) for shift in range(MOST_UNSEEN + 1)]
        agreed = [outcome for outcome in outcomes if outcome.agreed]
        fitting = agreed or [outcome for outcome in outcomes if outcome.misfits <= MOST_MISFITS]
        return fitting[0] if len(fitting) == 1 and (agreed or fitting[0].missing) else None

    def _finish(self, shift: int, percent: float | None) -> Outcome:
        rows, nodes = ROWS[self.tree], NODES[self.tree]
        levels: dict[int, int] = {}
        misfits = 0
        for (row, column), votes in self.votes.items():
            node = _node(self.tree, row + shift, column)
            level, out_of = votes.most_common(1)[0][0]
            if node is not None and level == MAX:
                levels[node] = nodes[node].max_level
            elif node is not None and out_of == nodes[node].max_level and level <= out_of:
                levels[node] = level
            else:
                misfits += 1
        if self.end is not None:
            for row in rows[self.end + shift :]:
                levels.update(dict.fromkeys(row, 0))
        missing = tuple(node for row in rows for node in row if node not in levels)
        total = sum(node.max_level for node in nodes.values())
        if len(missing) == 1 and percent is not None:
            # One gap, for instance the node that is being researched: the percentage fills it.
            known = sum(levels.values())
            fits = [
                level for level in range(nodes[missing[0]].max_level + 1)
                if _agrees(known + level, total, percent)
            ]
            if len(fits) == 1:
                levels[missing[0]], missing = fits[0], ()
        agreed = (
            not missing and misfits <= MOST_MISFITS
            and percent is not None and _agrees(sum(levels.values()), total, percent)
        )
        return Outcome(levels, missing, agreed, misfits)


def _node(tree: str, row: int, column: int) -> int | None:
    rows = ROWS[tree]
    if not 0 <= row < len(rows):
        return None
    if len(rows[row]) == 1:
        return rows[row][0] if column == 0 else None
    return rows[row][column > 0] if column else None


def _agrees(done: int, total: int, percent: float) -> bool:
    """The game cuts the percentage after three digits: 49%, 40.9%, and 8.28% below ten."""
    digits = 10 if percent >= 10 else 100
    return math.floor(100 * digits * done / total + 1e-9) == round(digits * percent)


class TechScanner(Scanner):
    def __init__(
        self, phone: Phone, eye: Eye, tech_eye: TechEye,
        emit: Callable[[BotEvent | Scanned | TechScanned], None],
    ) -> None:
        super().__init__(phone, eye, emit)
        self._tech_eye = tech_eye

    def scan_tech(self) -> None:
        """All three trees, from the main screen or any page that can be closed to get there."""
        self._guard(self._trees)

    def _trees(self) -> None:
        sight = self._look(self._phone.screenshot())
        if sight.menu is None and sight.tree is None:
            home = self._home()
            if home is None or home.hub is None:
                self._say("scan_need_main", EventLevel.WARNING)
                return
            sight = self._open_tech(home.hub)
        good = 0
        for tree in TREES:
            if self.missions is not None:
                home = self._home()  # reading a tree takes half a minute
                sight = self._open_tech(home.hub) if home is not None and home.hub is not None else None
            sight = self._menu(sight)
            if sight is None or sight.menu is None or tree not in sight.menu:
                self._say("tech_missed", EventLevel.WARNING, tree=tree)
                continue
            sight = self._until(self._tap(sight.menu[tree]), lambda seen, tree=tree: seen.tree in (tree, SOME_TREE))
            if sight is None:
                self._say("tech_missed", EventLevel.WARNING, tree=tree)
                continue
            good += self._tree(tree)
            sight = self._look(self._phone.screenshot())
        self._menu(sight)
        self._home()
        self._say("tech_done", read=good, total=len(TREES))

    def _open_tech(self, hub: tuple[int, int]) -> TechSight | None:
        sight = self._until(self._tap(hub), lambda seen: seen.tab is not None)
        if sight is not None and sight.menu is None and sight.tree is None and sight.tab is not None:
            sight = self._until(self._tap(sight.tab), _somewhere)
        return sight

    def _menu(self, sight: TechSight | None) -> TechSight | None:
        """Back to the choice of trees."""
        for _ in range(TRIES):
            if sight is None:
                sight = self._look(self._phone.screenshot())
            if sight.menu is not None:
                return self._until(self._phone.screenshot(), _twice())
            if sight.back is None:
                return None
            sight = self._until(self._tap(sight.back), lambda seen: seen.menu is not None)
        return None

    def _tree(self, tree: str) -> bool:
        """Read one tree. True if every level was read and the percentage confirms them."""
        self._say("tech_reading", tree=tree)
        frame = self._to_the_top()
        readings, scrolled, percent = None, 0, None
        for _ in range(MOST_SWIPES):
            sight = self._look(frame)
            if sight.ready is not None and self._is_wanted(sight.ready):
                return self._tree(tree)  # what is done now has another level
            if sight.tree not in (tree, SOME_TREE):
                self._say("tech_lost", EventLevel.WARNING, tree=tree)
                return False
            if readings is None:
                readings = Readings(tree, ROW_PITCH * self._unit(frame))
            percent = percent if sight.percent is None else sight.percent
            readings.add(sight.labels, scrolled)
            if readings.end is not None or len(ROWS[tree]) - 1 in readings.places:
                break
            following = self._swipe(*SWIPE_ROWS, SWIPE_MS)
            moved = self._tech_eye.moved(frame, following)
            if moved is None or moved < -STILL:
                self._say("tech_lost", EventLevel.WARNING, tree=tree)
                return False
            if moved <= STILL:
                break
            frame, scrolled = following, scrolled + moved
        assert readings is not None
        outcome = readings.finish(percent)
        if outcome is None:
            # A wrong level is worse than none: it would be advice for somebody else's tree.
            self._say("tech_mismatch", EventLevel.WARNING, tree=tree, percent=percent or 0.0)
            return False
        self._emit(TechScanned(tree, outcome.levels))
        if outcome.missing:
            missing = outcome.missing
            names = ", ".join(NODES[tree][node].name for node in missing[:5])
            self._say("tech_unread", EventLevel.WARNING, tree=tree, names=names, count=len(missing))
        return not outcome.missing

    def _is_wanted(self, ready: tuple[int, int]) -> bool:
        """Whether a node that is done was seen to, so that the tree has to be read anew."""
        return False

    def _to_the_top(self) -> np.ndarray:
        frame = self._still(self._phone.screenshot())
        for _ in range(MOST_FLINGS):
            following = self._swipe(*reversed(SWIPE_ROWS), FLING_MS)
            moved = self._tech_eye.moved(frame, following)
            frame = following
            if moved is not None and abs(moved) <= STILL:
                break
        return frame

    def _swipe(self, start: float, end: float, milliseconds: int) -> np.ndarray:
        if self._stop.is_set():
            raise self.Stopped
        width, height = self._size
        x = int(width / 2 + SWIPE_X * min(width / CANVAS[0], height / CANVAS[1]))
        frame = self._phone.swipe_and_capture(
            (x, int(start * height)), (x, int(end * height)), milliseconds, SETTLE
        )
        return self._still(frame)

    def _still(self, frame: np.ndarray) -> np.ndarray:
        """The first picture that the next one looks just like: the list has stopped gliding."""
        for _ in range(MOST_LOOKS):
            self._pause(0)
            following = self._phone.screenshot()
            moved = self._tech_eye.moved(frame, following)
            frame = following
            if moved is not None and abs(moved) <= STILL:
                break
        return frame

    def _look(self, frame: np.ndarray) -> TechSight:
        if self._stop.is_set():
            raise self.Stopped
        self._size = frame.shape[1], frame.shape[0]
        return self._tech_eye.look(frame)

    def _until(self, frame: np.ndarray, done: Callable[[TechSight], bool]) -> TechSight | None:
        deadline = self._now() + OPEN_TIMEOUT
        while True:
            sight = self._look(frame)
            if done(sight):
                return sight
            if self._now() >= deadline:
                return None
            frame = self._phone.screenshot()

    @staticmethod
    def _unit(frame: np.ndarray) -> float:
        return min(frame.shape[1] / CANVAS[0], frame.shape[0] / CANVAS[1])


def _twice() -> Callable[[TechSight], bool]:
    """The whole choice of trees, and no longer sliding in."""
    seen: list[TechSight] = []

    def done(sight: TechSight) -> bool:
        full = sight.menu is not None and set(sight.menu) >= set(TREES)
        settled = full and bool(seen) and seen[-1].menu == sight.menu
        seen.append(sight)
        return settled

    return done


def _somewhere(sight: TechSight) -> bool:
    return sight.menu is not None or sight.tree is not None or sight.back is not None
