"""What the helper did: a tally of one session, and one of all of them."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping

from forge_master.game.forge import age_chances
from forge_master.game.items import AGES

COUNTED = ("forged", "sold", "equipped", "missions")


Under = tuple[int, frozenset[int] | None]
"""The forge level, 0 for an unknown one, and the ages that the Auto Forge window of the game was told not
to keep, None for unknown. The game sells those by itself, and nobody sees them drop."""


def _key(under: Under) -> str:
    level, filtered = under
    return str(level) if filtered is None else f"{level}|{','.join(map(str, sorted(filtered)))}"


def _under(key: str) -> Under:
    level, known, ages = key.partition("|")
    return int(level), frozenset(int(age) for age in ages.split(",") if age) if known else None


@dataclass(frozen=True, slots=True)
class Compared:
    """By age index."""

    dropped: Counter
    promised: dict[int, float]
    """How many the odds promise. Ages that were never kept are missing here."""
    rates: dict[int, float]
    odds: dict[int, float]
    left_out: int
    """Items that cannot be compared."""


@dataclass(slots=True)
class Tally:
    counts: Counter = field(default_factory=Counter)
    """By the names in ``COUNTED``."""
    drops: dict[Under, Counter] = field(default_factory=dict)
    """What it was forged under -> age index -> items."""
    seconds: float = 0.0
    """How long the equip helper has been running."""
    since: str = ""

    def drop(self, level: int, age: int, filtered: frozenset[int] | None = None) -> None:
        self.drops.setdefault((level, filtered), Counter())[age] += 1

    def by_age(self) -> Counter:
        return sum(self.drops.values(), Counter())

    def compared(self) -> Compared:
        """With the odds, as far as both the level and the ages that the game keeps were known.

        An item that is seen stands for all that were forged for it: with only a third of the ages kept,
        three. That way the rates are of all hammers, like the odds in the game.
        """
        dropped, promised, forged = Counter(), {}, 0.0
        among: dict[int, float] = {}
        """Age -> how many were forged while it was kept."""
        chances: dict[int, float] = {}
        left_out = 0
        for (level, filtered), row in self.drops.items():
            odds = age_chances(level) if level and filtered is not None else ()
            kept = sum(chance for age, chance in enumerate(odds) if age not in filtered)
            if not kept:
                left_out += row.total()
                continue
            hammers = row.total() / kept
            dropped += row
            forged += hammers
            for age, chance in enumerate(odds):
                chances[age] = chances.get(age, 0.0) + chance * hammers
                if chance and age not in filtered:
                    promised[age] = promised.get(age, 0.0) + chance * hammers
                    among[age] = among.get(age, 0.0) + hammers
        return Compared(
            dropped, promised, {age: dropped[age] / count for age, count in among.items()},
            {age: (promised[age] / among[age] if age in among else chance / forged) for age, chance in chances.items() if chance},
            left_out,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "counts": dict(self.counts),
            # Apart, so that a version from before the ages were known can still read the file.
            **{
                name: {
                    _key(under): {str(a): n for a, n in row.items()}
                    for under, row in self.drops.items() if (under[1] is None) == (name == "drops")
                }
                for name in ("drops", "drops_kept")
            },
            "seconds": round(self.seconds),
            "since": self.since,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Tally:
        drops = {}
        for key, row in (*raw.get("drops", {}).items(), *raw.get("drops_kept", {}).items()):
            under = _under(key)
            if under[0]:
                age_chances(under[0])  # rejects a level that does not exist
            drops[under] = Counter(
                {int(age): max(0, int(n)) for age, n in row.items() if 0 <= int(age) < len(AGES)}
            )
        return cls(
            Counter({name: max(0, int(raw.get("counts", {}).get(name, 0))) for name in COUNTED}),
            drops, max(0.0, float(raw.get("seconds", 0))), str(raw.get("since", "")),
        )


def started_now() -> Tally:
    return Tally(since=datetime.now().isoformat(timespec="minutes"))
