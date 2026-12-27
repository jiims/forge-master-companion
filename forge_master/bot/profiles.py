"""Reads a profile card that is open: one's own, or that of an opponent. The list of substats is
longer than the room it has, so it is swiped through."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from forge_master.bot.scanner import CANVAS, OPEN_TIMEOUT
from forge_master.vision.profile_card import ProfileCard, SkillPopup, find_info

INFO_PLACE, INFO_WITHIN = (-460, -65), 50
SWIPE_MS, SETTLE = 900, 0.6
MOST_SWIPES = 10
LEAST_LOOKS = 4


class ProfileEye(Protocol):
    def look(self, frame: np.ndarray) -> ProfileCard | None: ...

    def skill(self, frame: np.ndarray) -> SkillPopup | None: ...


@dataclass(frozen=True, slots=True)
class CardRead:
    damage: float
    health: float
    substats: dict[str, float]
    extras: dict[str, float] = field(default_factory=dict)


class CardPages:
    """What a ``Scanner`` needs for that, besides its own."""

    _card_eye: ProfileEye
    _card_frame: np.ndarray
    """The picture that the last card was read from."""
    _last_card: ProfileCard

    def _open_own(self, auto: tuple[int, int]) -> ProfileCard | None:
        """Behind the small "i" on the main screen."""
        width, height = self._size
        unit = min(width / CANVAS[0], height / CANVAS[1])
        info = find_info(self._phone.screenshot(), self._from_auto(auto, INFO_PLACE), int(INFO_WITHIN * unit), unit)
        return self._card(self._tap(info)) if info is not None else None

    def _walk(self, card: ProfileCard) -> CardRead | None:
        """From the top of the list to its end; None if that was not reached. ``_last_card`` is what is open then."""
        unit = min(self._size[0] / CANVAS[0], self._size[1] / CANVAS[1])
        votes: dict[str, Counter] = {}
        totals: dict[str, Counter] = {"damage": Counter(), "health": Counter()}
        ended, extras = False, {}
        for _ in range(MOST_SWIPES):
            for stat, value in card.stats:
                votes.setdefault(stat, Counter())[value] += 1
            extras |= card.extras
            for name, value in (("damage", card.damage), ("health", card.health)):
                if value is not None:
                    totals[name][value] += 1
            # By less than the list is high, so that every line is fully in view once.
            (x, top), (_, bottom) = card.first, card.last
            if bottom - top < 40 * unit:
                ended = True
                break
            if self._stop.is_set():
                raise self.Stopped
            frame = self._phone.swipe_and_capture(
                (x, bottom), (x, top + (bottom - top) // 3), SWIPE_MS, SETTLE
            )
            following = self._card(frame)
            if following is None:
                break
            if _same_rows(following.rows, card.rows):
                ended = True
                break
            card = following
        if not ended or not all(totals.values()):
            return None
        damage, health = (totals[name].most_common(1)[0][0] for name in ("damage", "health"))
        return CardRead(damage, health, {stat: seen.most_common(1)[0][0] for stat, seen in votes.items()}, extras)

    def _card(self, frame: np.ndarray) -> ProfileCard | None:
        """The card once two looks agree on it: it may be sliding in, or its list gliding."""
        deadline, previous, looks = self._now() + OPEN_TIMEOUT, None, 0
        # A slow computer gets a few looks as well.
        while self._now() < deadline or looks < LEAST_LOOKS:
            looks += 1
            if self._stop.is_set():
                raise self.Stopped
            card = self._card_eye.look(frame)
            if card is not None and previous is not None and _same_rows(card.rows, previous.rows):
                self._card_frame, self._last_card = frame, card
                return card
            previous = card
            frame = self._phone.screenshot()
        return None


def _same_rows(mine: Sequence[str], theirs: Sequence[str]) -> bool:
    """The same lines of the list. "Move Speed" is read as "MoveSpeed" or "Move Sneed" now and then, and
    a line that is cut off at the edge is seen at one time and not at the other."""
    figures = [[re.sub(r"[^\d.%]", "", row.split("%")[0]) for row in rows] for rows in (mine, theirs)]
    if figures[0] == figures[1]:
        return True
    longer, shorter = sorted(figures, key=len, reverse=True)
    return len(shorter) >= 2 and len(longer) == len(shorter) + 1 and shorter in (longer[1:], longer[:-1])
