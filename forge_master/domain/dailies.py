"""What to do every day in the dungeons and the league, as the player chose it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

SWEEP, ENTER, SKIP = ACTIONS = "sweep", "enter", "skip"
DUNGEON_NAMES = {
    "hammerthief": "Hammer Thief", "ghosttown": "Ghost Town", "invasion": "Invasion", "zombierush": "Zombie Rush",
}
"""From top to bottom, with the names that the game shows."""
DUNGEONS = tuple(DUNGEON_NAMES)
MOST_BELOW = 50
STAGES = 10
"""Of each chapter: 15-1 to 15-10, and then 16-1."""
MOST_CHAPTER = 99

Level = tuple[int, int]
"""18-7 as (18, 7)."""


def read_level(text: str) -> Level | None:
    first, dash, second = text.partition("-")
    return (int(first), int(second)) if dash and first.isdigit() and second.isdigit() else None


def level_number(level: Level) -> int:
    """Counted from 1-1, so that the difference of two is how many taps lie between them."""
    return STAGES * (level[0] - 1) + level[1]


def level_at(number: int) -> Level:
    chapter, stage = divmod(max(1, number) - 1, STAGES)
    return chapter + 1, stage + 1


@dataclass(frozen=True, slots=True)
class Choice:
    """What to do in one dungeon."""

    action: str = SWEEP
    below: int = 0
    """How many levels under the highest one that is open."""
    level: Level | None = None
    """This one instead, or the closest that is open."""


@dataclass(frozen=True, slots=True)
class DailyPlan:
    dungeons: bool = False
    challenges: bool = False
    choices: Mapping[str, Choice] = field(default_factory=dict)

    @property
    def any(self) -> bool:
        return self.dungeons or self.challenges

    def to_dict(self) -> dict[str, Any]:
        return {
            "dungeons": self.dungeons, "challenges": self.challenges,
            "choices": {
                name: [choice.action, choice.below, choice.level] for name, choice in self.choices.items()
            },
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> DailyPlan:
        return cls(
            bool(raw.get("dungeons")), bool(raw.get("challenges")),
            {
                name: Choice(
                    action, max(0, min(MOST_BELOW, int(below))), (int(level[0][0]), max(1, min(STAGES, int(level[0][1])))) if level and level[0] else None
                )
                for name, (action, below, *level) in raw.get("choices", {}).items()
                if name in DUNGEONS and action in ACTIONS
            },
        )
