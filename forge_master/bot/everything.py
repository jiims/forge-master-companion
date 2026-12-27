"""Everything that waits for a press of a button, once, in one go.

Forging is not started. A part that fails does not stop the ones after it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Iterable

from forge_master.bot.chores import AFTER_FAILURE, MARGIN, WITH_NOTHING, Wishes
from forge_master.bot.dailies import (
    DUNGEON_ICON,
    FIGHT_TIMEOUT,
    LEAGUE_ICON,
    MOST_STEPS,
    DailyKeeper,
)
from forge_master.bot.missions import MissionKeeper
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import _Frozen, _StillOpen, _Stopped
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.progress import EVERYTHING
from forge_master.vision.dailies import DailyReader

PARTS = EVERYTHING


@dataclass(frozen=True, slots=True)
class PartBegun:
    part: str


@dataclass(frozen=True, slots=True)
class PartDone:
    part: str
    state: str
    """"done", "nothing" or "failed"."""
    notes: tuple[BotEvent, ...]
    """What it did, or why not, in order."""


class DoEverything(DailyKeeper):
    def __init__(
        self, phone, eye, tech_eye, nest_eye, emit, plan: DailyPlan, daily_eye: DailyReader, wishes: Wishes,
        parts: Iterable[str], pictures=None, missions: MissionKeeper | None = None,
        **profiles,
    ) -> None:
        self._out = emit
        self._said: list[BotEvent] = []
        super().__init__(phone, eye, tech_eye, nest_eye, self._hear, plan, daily_eye, pictures, missions, **profiles)
        self._wishes = replace(wishes, eggs=True, research=True, forge=True)
        self._parts = frozenset(parts)

    def _hear(self, event: object) -> None:
        if isinstance(event, BotEvent):
            self._said.append(event)
        self._out(event)

    def run_everything(self) -> None:
        self._guard(self._everything)

    def _everything(self) -> None:
        if self._notes.fighting:
            # Closing what an earlier stop left open could give the fight up.
            self._see_through(self._is_ours, FIGHT_TIMEOUT, "fight")
        for part in PARTS:
            if part in self._parts:
                self._part(part)
        if not self._go_home():
            raise _StillOpen
        self._say("everything_done")

    def _part(self, part: str) -> None:
        run: Callable[[], bool | None] = {
            "reward": self._take_reward,
            "eggs": lambda: self._chore("eggs"),
            "research": lambda: self._chore("research"),
            "forge": lambda: self._chore("forge"),
            "dungeons": lambda: self._daily(DUNGEON_ICON, self._dungeon),
            "challenges": lambda: self._daily(LEAGUE_ICON, self._challenge),
        }[part]
        self._out(PartBegun(part))
        self._said, self._failed, self._steps, self._waits = [], False, [], []
        failed, frozen = False, False
        try:
            failed = bool(run())
            # Eggs and research are two tabs of one page.
            if not (part == "eggs" and "research" in self._parts and self._may_stay()) and self._go_home():
                self._join()
        except _StillOpen:
            self._steps = []
            self._fail("scan_still_open")
        except _Frozen:
            failed = frozen = True
        failed = failed or self._failed
        if part in ("eggs", "research", "forge"):
            # So that what is always switched on does not open the page again right away.
            wait = min(self._waits, default=WITH_NOTHING) + MARGIN
            self._notes.due[part] = self._now() + (max(wait, AFTER_FAILURE) if failed else wait)
        did = any(event.level is EventLevel.ACTION for event in self._said)
        # A lost dungeon, for one: there was something to do, and it did not work out.
        failed = failed or not did and any(event.level is EventLevel.WARNING for event in self._said)
        state = "failed" if failed else "done" if did else "nothing"
        self._out(PartDone(part, state, tuple(self._said)))
        if frozen:
            raise _Frozen  # the other parts would not get any further

    def _join(self) -> None:
        if self.missions is not None:
            self._see_to_missions(self._last if self._arrived is not None else self._fresh())

    def _take_reward(self) -> None:
        # A window that an earlier stop left open is closed first.
        if not self._go_home() or self._home() is None:
            self._fail("scan_need_main")
            return
        done = self._reward()
        if self._stop.is_set():
            raise _Stopped
        if done:
            # The one who collects has said so to the listener already.
            self._said.append(BotEvent(EventLevel.ACTION, "reward_collecting", {}))
        elif done is False:
            self._fail("reward_not_closing")

    def _chore(self, kind: str) -> None:
        self._begin(kind)
        while self._steps:
            self._steps.pop(0)()
            if not self._steps and kind == "eggs" and self._may_stay():
                break
            if not self._go_home():
                raise _StillOpen
            if self._steps:
                self._join()

    def _daily(self, icon: str, step: Callable[[], bool]) -> bool:
        failed = False
        for _ in range(MOST_STEPS):
            more = self._attempt(icon, step, stay=True)
            failed = failed or self._failed
            if not more:
                break
            if not self._staying:
                self._join()
        return failed
