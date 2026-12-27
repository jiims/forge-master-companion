"""Joins missions: taps the icon on the main screen, collects, joins, waits, dismisses, repeats.

Only the buttons Collect All, Join and Dismiss are pressed on the Rallies screen, and Leave for a
single reason: another mission starts sooner and has a free place. The one that was left is joined
again afterwards, if it is still open then.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from typing import Callable, Protocol, Sequence

import cv2
import numpy as np

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.device.tools import DeviceError
from forge_master.vision.rally import Rallies, Rally

# Missions close after a minute, so everything before Join is as short as the game allows.
LOOK_PAUSE = 0.3
# BlueStacks keeps about a quarter of a megabyte for good for each picture that is taken of it, which
# adds up to gigabytes over a night. So while there is only waiting to do, there are few of them,
# unless the player would rather see a mission at once.
WATCH_PAUSE = 5.0
# Right after something was done, more of it may follow.
BUSY_PAUSE = 1.0
DEVICE_PAUSE = 10.0
SETTLE = 0.3
# How long a tap may take to show. Only past this is it taken for lost.
RETAP = 4.0
MOST_TAPS = 3
OPEN_TAPS = 2
OPEN_TIMEOUT = 8.0
# Nothing to press for this long means that there is nothing left to do.
QUIET = 3.0
# A list of rewards may have covered the screen after Collect All.
REWARDS_TIMEOUT = 2.0
# After Leave has gone the fight is on. It ends with a Dismiss button, or, if the rally was
# called off, with nothing at all.
FIGHT_TIMEOUT = 300.0
CALLED_OFF = 4.0
# One mission is left for another only if that starts at least this much sooner, and not within the
# seconds that getting in takes. When it did not work, the next try has to wait.
SOONER, TIME_TO_JOIN, SWITCH_PAUSE = 20, 6, 30.0
# After so many presses on Join without getting in, another mission has its turn.
MOST_REFUSED = 2
# How long the player has for an item on screen that nobody else answers. A mission is open for a minute.
ITEM_PATIENCE = 10.0
# The icon can stay although there was nothing to do behind it. Once it was gone, a new one is news.
FRUITLESS_PAUSE = 20.0
OPEN_SCREEN_EVERY = 5.0
# While the upper part of the screen looks as it did when it was not that screen, only this often.
SAME_SCREEN_EVERY = 30.0
SAME_TOP, SAME_CELLS, SAME_COLOR, SAME_SHARE = 0.3, (24, 14), 30, 0.2
SAME_PLACE = 8
# The icon may bob up and down. Its middle stays inside of it.
SAME_ICON = 40
# What is behind each kind of press, and how it is announced.
PRESSES = {"collect": "mission_collecting", "dismiss": "mission_dismissing", "join": "mission_joining"}


class Phone(Protocol):
    def screenshot(self) -> np.ndarray: ...

    def tap_and_capture(self, x: int, y: int, settle: float = 0.0) -> np.ndarray: ...


class Eye(Protocol):
    def find_icon(self, frame: np.ndarray) -> tuple[int, int] | None: ...

    def read(self, frame: np.ndarray) -> Rallies | None: ...


class _Stopped(Exception):
    pass


class MissionKeeper:
    def __init__(
        self,
        phone: Phone,
        eye: Eye,
        is_main: Callable[[np.ndarray], bool],
        has_item: Callable[[np.ndarray], bool],
        emit: Callable[[BotEvent], None],
        reconnect: Callable[[np.ndarray], bool] = lambda frame: False,
        pause: Callable[[], float] = lambda: WATCH_PAUSE,
    ) -> None:
        """`is_main` also says yes when something of the forge lies over the main screen, and
        `has_item` when that is a forged item waiting to be sold or equipped. `reconnect` brings
        the game back when its connection is lost, and says whether it had to. `pause` is how long
        to go without a picture while there is only waiting to do."""
        self._phone = phone
        self._eye = eye
        self._is_main = is_main
        self._has_item = has_item
        self._reconnect, self._pause = reconnect, pause
        self._item_said, self._item_since = False, None
        self._emit = emit
        self._stop = threading.Event()
        self._not_before = 0.0
        self._next_read = self._read_at = 0.0
        self._other: np.ndarray | None = None
        """The upper part of the last screen that was not the one with the missions."""

    def stop(self) -> None:
        self._stop.set()

    def watch(self) -> None:
        """Look for missions until stopped, through lost connections as well."""
        self._say("mission_watching")
        connected = True
        while not self._stop.is_set():
            try:
                frame = self._phone.screenshot()
                if not connected:
                    connected = True
                    self._say("mission_watching")
                self._stop.wait(BUSY_PAUSE if self.look(frame) else self._pause())
            except DeviceError as error:
                if connected:
                    self._say("mission_no_phone", EventLevel.WARNING, error=str(error))
                connected = False
                self._stop.wait(DEVICE_PAUSE)

    def look(self, frame: np.ndarray, over_item: bool = False) -> bool:
        """See to the missions if any show on this screen. Returns once there are none left.

        True if it took over the screen, so that the caller has to look again.

        The popup of a forged item leaves the icon in reach. Tapping it may close that popup, so
        this is only done when the caller says, with `over_item`, that the item is of no use, or when
        nobody has answered it for a while.
        """
        if self._reconnect(frame):
            return True
        now = time.monotonic()
        try:
            icon = self._eye.find_icon(frame)
            if icon is None and now < self._not_before and self._is_main(frame) and not self._has_item(frame):
                self._not_before = 0.0
            if icon is not None:
                if now < self._not_before:
                    return False
                if not over_item and self._has_item(frame):
                    if not self._item_said:
                        self._say("mission_item_first")
                    self._item_said = True
                    self._item_since = now if self._item_since is None else self._item_since
                    if now - self._item_since < ITEM_PATIENCE:
                        return False
                self._item_said, self._item_since = False, None
                # Twice in about the same place: the screen may just be sliding away.
                before, icon = icon, self._eye.find_icon(self._again(LOOK_PAUSE))
                if icon is None or not _near(before, icon, SAME_ICON):
                    return False
                self._say("mission_found", EventLevel.ACTION)
                self._visit(self._tap(icon), opening=True)
                return True
            self._item_since = None
            if over_item or now < self._next_read:
                return False
            self._next_read = now + OPEN_SCREEN_EVERY
            top = _top(frame)
            if self._other is not None and now - self._read_at < SAME_SCREEN_EVERY and _alike(top, self._other):
                return False
            self._read_at = now
            if self._eye.read(frame) is None:
                self._other = top
                return False
            self._other = None
            self._visit(frame, opening=False)
            return True
        except _Stopped:
            return True

    def _visit(self, frame: np.ndarray, opening: bool) -> None:
        """Everything on the Rallies screen, until it is closed again."""
        tries = 1
        started = last_seen = busy_at = time.monotonic()
        taps = dict.fromkeys(PRESSES, 0)
        pressed_at = dict.fromkeys(PRESSES, -RETAP)
        previous: Rallies | None = None
        title: tuple[int, int] | None = None
        inside, collected, uncovered = False, False, 0
        joined, waiting_said, stuck_said, done = 0, False, False, False
        open_since: float | None = None
        fight_ends, leaving = 0.0, False
        mine: tuple[str, str] | None = None
        """The mission that the player is in."""
        given_up: set[tuple[str, str]] = set()
        refused: set[tuple[str, str]] = set()
        switching: tuple[Rally, float] | None = None
        no_switch_before = 0.0
        wanted: tuple[str, str] | None = None
        while True:
            now = time.monotonic()
            seen = self._eye.read(frame)
            if seen is None:
                previous = None
                if self._reconnect(frame):
                    # The game starts again on its main screen. If a mission is left there, its
                    # icon will show.
                    return
                if opening and tries < OPEN_TAPS and now - started >= RETAP:
                    # The first tap may only have closed what lay over the main screen.
                    icon = self._eye.find_icon(frame)
                    if icon is not None:
                        tries, started = tries + 1, now
                        frame = self._tap(icon)
                        continue
                if leaving or self._is_main(frame) and (not opening or now - started >= RETAP):
                    break
                if title is None and now - started >= OPEN_TIMEOUT:
                    self._say("mission_not_opening", EventLevel.WARNING)
                    break
                if inside and now >= fight_ends:
                    inside = False
                if not inside and now - last_seen >= (
                    REWARDS_TIMEOUT if collected and not uncovered else OPEN_TIMEOUT
                ):
                    if title is None or uncovered >= MOST_TAPS:
                        self._say("mission_lost", EventLevel.WARNING)
                        break
                    # A list of rewards may lie over the screen. A tap where the title was
                    # closes it, and does nothing if there is no such thing.
                    uncovered, last_seen = uncovered + 1, now
                    frame = self._tap(title)
                    continue
                frame = self._again(LOOK_PAUSE)
                continue

            opening, leaving, last_seen, title = False, False, now, seen.title
            current = next((rally for rally in seen.rallies if rally.leave is not None), None)
            if switching is not None:
                target, pressed = switching
                if not seen.joined:
                    # Out of it. The way back is the same as the way in, should the other one be full now.
                    switching, inside, waiting_said = None, False, False
                    joined, taps["join"], pressed_at["join"] = joined - 1, 0, -RETAP
                    given_up.add(mine)
                    if not any(rally.key == target.key and rally.join is not None for rally in seen.rallies):
                        refused.add(target.key)
                    no_switch_before = now + SWITCH_PAUSE
                elif now - pressed >= RETAP:
                    switching, no_switch_before = None, now + SWITCH_PAUSE
            chosen = _soonest(seen.rallies, refused)
            if seen.rallies:
                seen = replace(seen, join=chosen.join if chosen is not None else None)
            if chosen is not None and chosen.key != wanted:
                wanted, taps["join"], pressed_at["join"] = chosen.key, 0, -RETAP
            if seen.joined:
                if current is not None:
                    mine = current.key
                if not inside:
                    joined += 1
                    self._say("mission_rejoined" if mine in given_up else "mission_joined", EventLevel.ACTION)
                    given_up.discard(mine)
                inside, busy_at, fight_ends = True, now, now + FIGHT_TIMEOUT
            # Join is there although the player should be in: that mission was called off.
            off = seen.join is not None and (
                not seen.rallies or mine is None or any(r.key == mine and r.join is not None for r in seen.rallies)
                or all(r.name != mine[0] for r in seen.rallies)
            )
            open_since = (open_since or now) if inside and off and not seen.joined else None
            if open_since is not None and now - open_since >= CALLED_OFF:
                inside, waiting_said, open_since = False, False, None
                taps["join"] = 0
            for kind in PRESSES:
                # Collect All may stay when it has done its work. The single buttons do not.
                if getattr(seen, kind) is None or (kind == "collect" and not seen.rewards):
                    taps[kind] = 0

            if inside and current is not None and switching is None and now >= no_switch_before:
                sooner = _sooner(seen.rallies, current, refused)
                before = next((r for r in previous.rallies if r.leave is not None), None) if previous else None
                if sooner is not None:
                    if before is not None and _near(current.leave, before.leave) and _sooner(
                        previous.rallies, before, refused
                    ) is not None:
                        self._say("mission_switching", EventLevel.ACTION)
                        switching, busy_at, previous = (sooner, now), now, None
                        frame = self._tap(current.leave)
                        continue
                    previous, busy_at = seen, now
                    frame = self._again(LOOK_PAUSE)
                    continue

            kind = self._choose(seen, inside, collected, taps)
            if kind is not None:
                busy_at = now
                point = getattr(seen, kind)
                steady = previous is not None and _near(point, getattr(previous, kind))
                previous = seen
                if kind == "join" and taps[kind] >= MOST_REFUSED and seen.dismiss is None and any(
                    rally.join is not None and rally.key not in refused | {wanted} for rally in seen.rallies
                ):
                    if now - pressed_at[kind] >= RETAP:
                        refused.add(wanted)
                    frame = self._again(LOOK_PAUSE)
                    continue
                if steady and now - pressed_at[kind] >= RETAP:
                    taps[kind] += 1
                    pressed_at[kind] = now
                    if taps[kind] == 1:
                        self._say(PRESSES[kind], EventLevel.ACTION)
                    if kind == "collect":
                        collected = True
                    if kind == "dismiss":
                        inside, waiting_said = seen.joined, False
                    done, uncovered = True, 0
                    frame = self._tap(point)
                    continue
                frame = self._again(LOOK_PAUSE)
                continue

            previous = seen
            if inside and now < fight_ends:
                if not waiting_said:
                    waiting_said = True
                    self._say("mission_waiting")
                busy_at = now
                frame = self._again(self._pause())
                continue
            inside = False
            if now - busy_at < QUIET:
                frame = self._again(LOOK_PAUSE)
                continue
            if collected and not uncovered:
                uncovered, busy_at = 1, now
                frame = self._tap(seen.title)
                continue
            if seen.close is None:
                if not stuck_said:
                    stuck_said = True
                    self._say("mission_cannot_leave", EventLevel.WARNING)
                frame = self._again(self._pause())
                continue
            busy_at, leaving = now, True
            frame = self._tap(seen.close)
        self._say("mission_none_left", joined=joined)
        self._not_before = time.monotonic() + (QUIET if done and joined else FRUITLESS_PAUSE)

    @staticmethod
    def _choose(
        seen: Rallies, inside: bool, collected: bool, taps: dict[str, int]
    ) -> str | None:
        def possible(kind: str) -> bool:
            return getattr(seen, kind) is not None and taps[kind] < MOST_TAPS

        # A place in a mission is gone within a minute, and rewards are not. If the game wants the
        # old mission seen to before, nothing comes of the first press, and Join waits its turn.
        joinable = possible("join") and not inside and not seen.joined
        if joinable and not taps["join"]:
            return "join"
        # The button may stay blue with nothing to collect, so that alone counts only once.
        if possible("collect") and (not collected or seen.rewards):
            return "collect"
        if possible("dismiss"):
            return "dismiss"
        return "join" if joinable else None

    def _again(self, seconds: float) -> np.ndarray:
        if self._stop.wait(seconds):
            raise _Stopped
        return self._phone.screenshot()

    def _tap(self, point: tuple[int, int]) -> np.ndarray:
        if self._stop.is_set():
            raise _Stopped
        return self._phone.tap_and_capture(*point, settle=SETTLE)

    def _say(self, key: str, level: EventLevel = EventLevel.INFO, **params: object) -> None:
        self._emit(BotEvent(level, key, params))


def _soonest(rallies: Sequence[Rally], refused: set[tuple[str, str]]) -> Rally | None:
    """Which to join first. One whose time cannot be read comes last."""
    open_ones = [rally for rally in rallies if rally.join is not None]
    # Better one that did not work before than none at all.
    return min(
        open_ones,
        key=lambda rally: (rally.key in refused, rally.left is None, rally.left or 0),
        default=None,
    )


def _sooner(rallies: Sequence[Rally], current: Rally, refused: set[tuple[str, str]]) -> Rally | None:
    """One that is worth leaving the current mission for."""
    if current.left is None:
        return None
    return min(
        (
            rally for rally in rallies
            if rally.key != current.key and rally.key not in refused and rally.left is not None
            and TIME_TO_JOIN <= rally.left <= current.left - SOONER and (rally.join is not None or rally.free)
        ),
        key=lambda rally: rally.left,
        default=None,
    )


def _near(mine: tuple[int, int], theirs: tuple[int, int] | None, within: int = SAME_PLACE) -> bool:
    return theirs is not None and max(abs(a - b) for a, b in zip(mine, theirs)) <= within


def _top(frame: np.ndarray) -> np.ndarray:
    return cv2.resize(frame[: max(1, int(SAME_TOP * frame.shape[0]))], SAME_CELLS, interpolation=cv2.INTER_AREA)


def _alike(one: np.ndarray, other: np.ndarray) -> bool:
    return float((cv2.absdiff(one, other).max(axis=2) > SAME_COLOR).mean()) < SAME_SHARE
