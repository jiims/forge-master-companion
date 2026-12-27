"""Brings the game back after it lost its connection.

Taps the "Connection Lost" page, waits for the game to load, collects the offline reward and closes
it. Nothing else is tapped.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Protocol

import numpy as np

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.vision.connection import Lost, OfflineReward

LOOK_PAUSE = 0.7
SETTLE = 0.3
# Between two taps on the page of a lost connection. The internet may be gone for hours.
FIRST_RETRY = 8.0
LONGEST_RETRY = 60.0
# After this long the player is told that it does not work.
ALARM = 120.0
LOAD_TIMEOUT = 90.0
# The offline reward comes up a moment after the main screen.
REWARD_GRACE = 5.0
AFTER_COLLECT = 2.0
RETAP = 4.0
MOST_TAPS = 3
# What is left to collect, as a share of what there was, for a tap to count as lost.
STILL_THERE = 0.9
GIVE_UP_PAUSE = 60.0
SAME_PLACE = 8


@dataclass(frozen=True, slots=True)
class EarningsSeen:
    """What an hour away brings, from the Offline Reward window."""

    coins: float | None
    hammers: float | None


class Phone(Protocol):
    def screenshot(self) -> np.ndarray: ...

    def tap_and_capture(self, x: int, y: int, settle: float = 0.0) -> np.ndarray: ...


class Eye(Protocol):
    def read(self, frame: np.ndarray) -> Lost | OfflineReward | None: ...


class _Stopped(Exception):
    pass


class Reconnector:
    def __init__(
        self,
        phone: Phone,
        eye: Eye,
        is_main: Callable[[np.ndarray], bool],
        emit: Callable[[BotEvent | EarningsSeen], None],
    ) -> None:
        self._phone = phone
        self._eye = eye
        self._is_main = is_main
        self._emit = emit
        self._stop = threading.Event()
        self._not_before = 0.0

    def stop(self) -> None:
        self._stop.set()

    def look(self, frame: np.ndarray) -> bool:
        """True if the game was not there and this has seen to it, so that the caller looks again."""
        seen = self._eye.read(frame)
        if seen is None or isinstance(seen, OfflineReward) and time.monotonic() < self._not_before:
            return False
        try:
            self._bring_back(seen)
        except _Stopped:
            pass
        return True

    def collect(self, frame: np.ndarray) -> bool | None:
        """Collect the offline reward and close it. None if that is not what is open."""
        seen = self._eye.read(frame)
        if not isinstance(seen, OfflineReward):
            return None
        try:
            return self._collect(seen)
        except _Stopped:
            return False

    def _bring_back(self, seen: Lost | OfflineReward | None) -> None:
        lost_at: float | None = None
        warned = rewarded = False
        while True:
            if isinstance(seen, Lost):
                if lost_at is None:
                    lost_at = time.monotonic()
                    self._say("connection_lost", EventLevel.WARNING)
                if not warned and time.monotonic() - lost_at >= ALARM:
                    warned = True
                    self._say("connection_still_lost", EventLevel.WARNING)
                seen = self._reconnect(seen, lost_at, warned)
            elif isinstance(seen, OfflineReward):
                rewarded = True
                if not self._collect(seen):
                    self._not_before = time.monotonic() + GIVE_UP_PAUSE
                    self._say("reward_not_closing", EventLevel.WARNING)
                    return
                seen = self._eye.read(self._again(LOOK_PAUSE))
            else:
                # Loading, or back already.
                seen, loaded = self._wait_for_the_game(0.0 if rewarded else REWARD_GRACE)
                if seen is None:
                    if loaded:
                        self._say("connection_back")
                    else:
                        self._say("connection_not_loading", EventLevel.WARNING)
                    return

    def _reconnect(self, page: Lost, lost_at: float, warned: bool) -> Lost | OfflineReward | None:
        """Tap until the page is gone, or until it is time to tell the player."""
        pause = FIRST_RETRY
        while True:
            self._tap(page.tap)
            again_at = time.monotonic() + pause
            pause = min(LONGEST_RETRY, pause * 2)
            while time.monotonic() < again_at:
                seen = self._eye.read(self._again(LOOK_PAUSE))
                if not isinstance(seen, Lost):
                    return seen
            if not warned and time.monotonic() - lost_at >= ALARM:
                return page

    def _wait_for_the_game(self, grace: float) -> tuple[Lost | OfflineReward | None, bool]:
        """Until one of the two pages shows, or the main screen has been there for a while."""
        started = time.monotonic()
        main_since: float | None = None
        while True:
            frame = self._again(LOOK_PAUSE)
            seen = self._eye.read(frame)
            now = time.monotonic()
            if seen is not None:
                return seen, False
            if self._is_main(frame):
                main_since = now if main_since is None else main_since
                if now - main_since >= grace:
                    return None, True
            else:
                main_since = None
                if now - started >= LOAD_TIMEOUT:
                    return None, False

    def _collect(self, reward: OfflineReward) -> bool:
        """Collect, then close. False if it stays whatever is tapped."""
        reward = self._steady(reward)
        if reward is None:
            return True
        if reward.coins is not None or reward.hammers is not None:
            self._emit(EarningsSeen(reward.coins, reward.hammers))
        self._say("reward_collecting", EventLevel.ACTION)
        offered = reward.amount
        for _ in range(MOST_TAPS):
            if reward.collect is None:
                break
            self._tap(reward.collect)
            seen = self._eye.read(self._again(AFTER_COLLECT))
            if not isinstance(seen, OfflineReward):
                return True
            reward = seen
            if offered is None or seen.amount is None or seen.amount < offered * STILL_THERE:
                break
        for _ in range(MOST_TAPS):
            self._tap(reward.close)
            deadline = time.monotonic() + RETAP
            while time.monotonic() < deadline:
                seen = self._eye.read(self._again(LOOK_PAUSE))
                if not isinstance(seen, OfflineReward):
                    return True
                reward = seen
        return False

    def _steady(self, reward: OfflineReward) -> OfflineReward | None:
        """The window once it has stopped sliding in, or None if it has gone."""
        while True:
            seen = self._eye.read(self._again(LOOK_PAUSE))
            if not isinstance(seen, OfflineReward):
                return None
            if max(abs(a - b) for a, b in zip(seen.close, reward.close)) <= SAME_PLACE:
                return seen
            reward = seen

    def _again(self, seconds: float) -> np.ndarray:
        if self._stop.wait(seconds):
            raise _Stopped
        return self._phone.screenshot()

    def _tap(self, point: tuple[int, int]) -> None:
        if self._stop.is_set():
            raise _Stopped
        self._phone.tap_and_capture(*point, settle=SETTLE)

    def _say(self, key: str, level: EventLevel = EventLevel.INFO) -> None:
        self._emit(BotEvent(level, key, {}))
