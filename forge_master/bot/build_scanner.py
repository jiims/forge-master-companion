"""Copies the totals from the player's profile card, behind the small "i" on the main screen."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from forge_master.bot.profiles import CardPages, ProfileEye
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import OPEN_TIMEOUT, Eye, Phone, Scanned, Scanner
from forge_master.game.skills import Skill
from forge_master.vision.profile_card import ProfileCard

POPUP_TIMEOUT = 3.0


@dataclass(frozen=True, slots=True)
class BuildScanned:
    damage: float
    health: float
    substats: dict[str, float]
    skills: tuple[Skill, ...] | None = None
    """None when they could not all be read."""
    forge_level: int | None = None
    extras: dict[str, float] = field(default_factory=dict)
    """"move_speed" and "nth_attack", in percent, where the card has them."""
    power: float | None = None


class BuildScanner(CardPages, Scanner):
    def __init__(
        self, phone: Phone, eye: Eye, card_eye: ProfileEye,
        emit: Callable[[BotEvent | Scanned | BuildScanned], None], pictures: Path | None = None,
    ) -> None:
        super().__init__(phone, eye, emit)
        self._card_eye, self._pictures = card_eye, pictures
        self._seen: np.ndarray | None = None
        """The last frame that was searched for a skill."""

    def scan_build(self) -> None:
        self._guard(self._build)

    def _build(self) -> None:
        home = self._home()
        if home is None or home.auto is None:
            self._say("scan_need_main", EventLevel.WARNING)
            return
        self._tell_stock(home)
        card = self._open_own(home.auto)
        if card is None:
            self._say("build_missed", EventLevel.WARNING)
            return
        skills, forge_level, power = self._skills(card), card.forge_level, card.power
        read = self._walk(card)
        self._close(self._last_card)
        if read is None:
            self._say("build_missed", EventLevel.WARNING)
            return
        self._emit(BuildScanned(read.damage, read.health, read.substats, skills, forge_level, read.extras, power))
        self._say("build_done", count=len(read.substats))
        if skills is None:
            self._say("build_skills_missed", EventLevel.WARNING)

    def _skills(self, card: ProfileCard) -> tuple[Skill, ...] | None:
        """Opens the popup of every equipped skill. None unless each of them is understood."""
        found, missed = [], False
        for icon in card.skills:
            popup = self._until(self._tap(icon), lambda frame: self._card_eye.skill(frame))
            if popup is None:
                # An empty place, a pet where fewer skills are worn, or a popup unlike the others.
                missed = missed or not found
                if missed:
                    self._keep_picture()
                break
            if popup.skill is None and not missed:
                self._keep_picture()
            missed = missed or popup.skill is None
            if popup.skill is not None:
                found.append(popup.skill)
            if not self._dismiss(card):
                missed = True
                break
        else:
            return None if missed or not found else tuple(found)
        self._dismiss(card)
        return None if missed else tuple(found)

    def _keep_picture(self) -> None:
        if self._pictures is None or self._seen is None:
            return
        path = self._pictures / f"skill_window_{datetime.now():%Y%m%d_%H%M%S}.png"
        try:
            self._pictures.mkdir(parents=True, exist_ok=True)
            path.write_bytes(cv2.imencode(".png", self._seen)[1].tobytes())
        except OSError:
            return
        self._say("chores_unknown_window", EventLevel.WARNING, path=str(path))

    def _dismiss(self, card: ProfileCard) -> bool:
        """Taps the list of substats, which is beside the popup and does nothing by itself."""
        for _ in range(2):
            frame = self._tap(card.first)
            if self._until(frame, lambda seen: self._card_eye.skill(seen) is None
                           and self._card_eye.look(seen) is not None):
                return True
        return False

    def _until(self, frame: np.ndarray, found: Callable[[np.ndarray], object]):
        deadline = self._now() + POPUP_TIMEOUT
        while True:
            if self._stop.is_set():
                raise self.Stopped
            self._seen = frame
            if answer := found(frame):
                return answer
            if self._now() >= deadline:
                return None
            frame = self._phone.screenshot()

    def _close(self, card: ProfileCard) -> None:
        if card.close is not None:
            self._wait(self._tap(card.close), OPEN_TIMEOUT, lambda seen: seen.auto is not None)
