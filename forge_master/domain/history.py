"""How the account grew: what scans read, and what changed in between."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Mapping

# As the game counts them: https://github.com/1vcian/fm, src/utils/difficulty.ts.
DIFFICULTIES = (
    "Normal", "Hard", "Extreme", "Hell", "Nightmare", "Chaos", "Void", "Abyss", "Eternal", "Inferno",
)
FIRST_CHAPTER, CHAPTER, CHAPTERS = 10, 20, 11
"""Battles of the first chapter and of the others, and how many chapters a difficulty has."""
_ROUND = FIRST_CHAPTER + CHAPTER * (CHAPTERS - 1)
SAME_MOMENT = timedelta(hours=1)
MOST_MOMENTS, MOST_UPGRADES = 2000, 300
FIGURES = ("power", "stage", "damage", "health")
UPGRADES = ("equipped", "forge", "ascended")


@dataclass(frozen=True, slots=True)
class Moment:
    when: str
    """ISO, local time."""
    power: float | None = None
    damage: float | None = None
    health: float | None = None
    stage: str | None = None


@dataclass(frozen=True, slots=True)
class Upgrade:
    when: str
    kind: str
    """One of ``UPGRADES``."""
    what: str
    """An item's name, a forge level, or the kind that was ascended."""


@dataclass(slots=True)
class History:
    moments: list[Moment] = field(default_factory=list)
    upgrades: list[Upgrade] = field(default_factory=list)

    def note(self, now: datetime, **figures: float | str | None) -> None:
        """What was read close together is one moment, with the newest numbers."""
        known = {name: value for name, value in figures.items() if value is not None}
        if not known:
            return
        when = now.isoformat(timespec="seconds")
        if self.moments and abs(now - datetime.fromisoformat(self.moments[-1].when)) < SAME_MOMENT:
            self.moments[-1] = replace(self.moments[-1], **known)
            return
        self.moments.append(Moment(when, **known))
        if len(self.moments) > MOST_MOMENTS:
            # Every other one of the older half: the shape stays, and so does the first one.
            half = MOST_MOMENTS // 2
            self.moments[:half] = self.moments[:half:2]

    def upgraded(self, now: datetime, kind: str, what: str) -> None:
        self.upgrades.append(Upgrade(now.isoformat(timespec="seconds"), kind, what))
        del self.upgrades[:-MOST_UPGRADES]

    def line(self, name: str) -> list[tuple[float, float]]:
        """(seconds since the epoch, value) of one of ``FIGURES``. Stages are counted through."""
        found = []
        for moment in self.moments:
            value = getattr(moment, name)
            if name == "stage":
                value = None if value is None else stage_number(value)
            if value is not None:
                found.append((datetime.fromisoformat(moment.when).timestamp(), float(value)))
        return found

    def to_dict(self) -> dict[str, Any]:
        return {
            "moments": [
                {name: value for name, value in asdict(moment).items() if value is not None}
                for moment in self.moments
            ],
            "upgrades": [asdict(upgrade) for upgrade in self.upgrades],
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> History:
        moments = [Moment(**moment) for moment in raw.get("moments", ())]
        upgrades = [Upgrade(**upgrade) for upgrade in raw.get("upgrades", ())]
        for entry in (*moments, *upgrades):
            datetime.fromisoformat(entry.when)
        return cls(moments, [upgrade for upgrade in upgrades if upgrade.kind in UPGRADES])


def stage_number(stage: str) -> int | None:
    """Battles from the very first one to "Hard 3-17"; None when that is no battle."""
    read = re.fullmatch(r"(\w+) (\d+)-(\d+)", stage)
    if read is None or read[1] not in DIFFICULTIES:
        return None
    chapter, battle = int(read[2]), int(read[3])
    if not (1 <= chapter <= CHAPTERS and 1 <= battle <= (FIRST_CHAPTER if chapter == 1 else CHAPTER)):
        return None
    before = 0 if chapter == 1 else FIRST_CHAPTER + CHAPTER * (chapter - 2)
    return DIFFICULTIES.index(read[1]) * _ROUND + before + battle


def stage_name(number: int) -> str:
    difficulty, battle = divmod(max(1, number) - 1, _ROUND)
    if battle < FIRST_CHAPTER:
        chapter = 1
    else:
        chapter, battle = divmod(battle - FIRST_CHAPTER, CHAPTER)
        chapter += 2
    return f"{DIFFICULTIES[min(difficulty, len(DIFFICULTIES) - 1)]} {chapter}-{battle + 1}"
