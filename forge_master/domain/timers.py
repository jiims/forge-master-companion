"""Reminders for what the game does by itself: eggs, research and the forge upgrade."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

KINDS = ("egg", "research", "forge")
UNKNOWN = "?"
# Readings of the same thing can be this far apart: the game was looked at a moment ago.
SLOW = 90.0


@dataclass(slots=True)
class Timer:
    kind: str
    name: str
    """An egg's rarity, or what is being researched."""
    ends: float
    """Seconds since the epoch, so that it goes on while the app is closed."""
    told: bool = False
    slack: float = 0.0
    """It may be over this much earlier: the game shows days without the minutes."""

    def left(self, now: float) -> float:
        return max(0.0, self.ends - now)

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "ends": self.ends, "told": self.told, "slack": self.slack}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Timer:
        if raw["kind"] not in KINDS:
            raise ValueError(f"unknown timer {raw['kind']!r}")
        return cls(
            raw["kind"], str(raw["name"]), float(raw["ends"]), bool(raw.get("told", False)),
            float(raw.get("slack", 0.0)),
        )


class Shown(Protocol):
    seconds: int
    step: int


def merge(timers: Sequence[Timer], kind: str, shown: Sequence[tuple[str, Shown]], now: float) -> list[Timer]:
    """What the game shows of one kind takes the place of what was known of it.

    A timer that is still the same one keeps its name, and that it was told. One that is gone from
    the game and could just have run out is kept as over, so that it is still told.
    """
    rest = [timer for timer in timers if timer.kind != kind]
    old = [timer for timer in timers if timer.kind == kind]
    for name, span in shown:
        soonest, latest = now + span.seconds, now + span.seconds + span.step
        over = not span.seconds
        same = next(
            (
                timer for timer in old
                if timer.ends - timer.slack <= latest + SLOW and (over or timer.ends >= soonest - SLOW)
                and (name == timer.name or UNKNOWN in (name, timer.name) or kind == "research")
            ),
            None,
        )
        if same is None:
            rest.append(Timer(kind, name, now if over else latest, slack=0.0 if over else span.step))
            continue
        old.remove(same)
        if same.name == UNKNOWN:
            same.name = name
        if over:
            same.ends, same.slack = min(same.ends, now), 0.0
        else:
            first = max(same.ends - same.slack, soonest)
            same.ends = min(max(same.ends, soonest), latest)
            same.slack = max(0.0, same.ends - first)
        rest.append(same)
    for timer in old:
        if not timer.told and timer.ends - timer.slack <= now + SLOW:
            timer.ends, timer.slack = min(timer.ends, now), 0.0
            rest.append(timer)
    return rest


def duration(seconds: float) -> str:
    """Rounded up, so that something that still runs never reads 0m."""
    minutes = -(-int(seconds) // 60)
    days, rest = divmod(minutes, 1440)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}d {hours}h"
    return f"{hours}h {minutes}m" if hours else f"{minutes}m"
