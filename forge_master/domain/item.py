from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher

MAX_SUBSTATS_PER_ITEM = 2
VALUE_TOLERANCE = 0.011
SAME_NAME_RATIO = 0.6
MAIN_STAT_TOLERANCE = 0.02


@dataclass(frozen=True, slots=True)
class Substat:
    stat_id: str
    value: float

    @property
    def magnitude(self) -> float:
        return abs(self.value)


@dataclass(frozen=True, slots=True)
class Item:
    name: str
    substats: tuple[Substat, ...] = field(default=())
    ranged_marked: bool = False
    # The main stat as the popup prints it. A weapon with a shield has both, any other item one.
    damage: float = 0.0
    health: float = 0.0
    # False when the popup showed a line that belongs to this item and could not be read.
    complete: bool = True

    @property
    def stat_ids(self) -> frozenset[str]:
        return frozenset(substat.stat_id for substat in self.substats)

    @property
    def is_readable(self) -> bool:
        """Early ages roll one substat or none, so a short list is not a failed reading."""
        return (
            self.complete
            and len(self.substats) <= MAX_SUBSTATS_PER_ITEM
            and len(self.stat_ids) == len(self.substats)
        )

    def is_same_as(self, other: Item | None) -> bool:
        """Whether two readings, possibly of different frames, are of one and the same item.

        Names come back from OCR a letter apart from one frame to the next, so they only have
        to be close. The rolls are what tells two items with the same name apart.
        """
        if other is None or self.stat_ids != other.stat_ids:
            return False
        rolls = {substat.stat_id: substat.value for substat in other.substats}
        if any(abs(s.value - rolls[s.stat_id]) > VALUE_TOLERANCE for s in self.substats):
            return False
        for mine, theirs in ((self.damage, other.damage), (self.health, other.health)):
            if mine and theirs and abs(mine - theirs) > MAIN_STAT_TOLERANCE * max(mine, theirs):
                return False
        names = SequenceMatcher(None, self.name.casefold(), other.name.casefold())
        return names.ratio() >= SAME_NAME_RATIO
