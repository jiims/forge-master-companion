"""What came in of a currency between scans. Prizes count as well, and what was spent in between hides some."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

DAY = 86400.0
SAME_MOMENT = 3600.0
LEAST_DAYS, MOST_DAYS = 3.0, 30.0


@dataclass(frozen=True, slots=True)
class Pace:
    per_day: float
    days: float
    """Over how many days it was seen."""


@dataclass(slots=True)
class Intake:
    readings: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    """Kind -> (seconds since the epoch, amount), oldest first."""

    def note(self, kind: str, now: float, amount: float) -> None:
        seen = self.readings.setdefault(kind, [])
        if len(seen) > 1 and now - seen[-2][0] < SAME_MOMENT and (seen[-1][1] - seen[-2][1]) * (amount - seen[-1][1]) >= 0:
            seen.pop()  # it went on the same way, so the one in the middle tells nothing
        seen.append((now, amount))
        while len(seen) > 2 and now - seen[1][0] > MOST_DAYS * DAY:
            seen.pop(0)

    def pace(self, kind: str) -> Pace | None:
        """None until the scans are a few days apart and something came in."""
        seen = self.readings.get(kind, ())
        days = (seen[-1][0] - seen[0][0]) / DAY if seen else 0.0
        gained = sum(max(0.0, after - before) for (_, before), (_, after) in zip(seen, seen[1:]))
        return Pace(gained / days, days) if days >= LEAST_DAYS and gained > 0 else None

    def to_dict(self) -> dict[str, Any]:
        return {kind: [list(reading) for reading in seen] for kind, seen in self.readings.items()}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Intake:
        return cls({kind: [(float(when), float(amount)) for when, amount in seen] for kind, seen in raw.items()})
