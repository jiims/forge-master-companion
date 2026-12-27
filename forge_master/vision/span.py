"""Reads how long something still takes."""

from __future__ import annotations

import re
from dataclasses import dataclass

UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
SPAN = re.compile(r"(?:\d{1,3}\s*[dhms]\s*){1,3}")
PART = re.compile(r"(\d{1,3})\s*([dhms])")


@dataclass(frozen=True, slots=True)
class Span:
    """A time as the game shows it, which leaves out everything below its smallest unit."""

    seconds: int
    step: int = 1
    """That unit: up to this much longer it may really take."""


def read_span(text: str) -> Span | None:
    """14h 29m, 1d 5h or 44s. None if there is anything else."""
    text = text.strip().casefold()
    if SPAN.fullmatch(text) is None:
        return None
    parts = [(int(number), UNITS[unit]) for number, unit in PART.findall(text)]
    units = [unit for _, unit in parts]
    if units != sorted(set(units), reverse=True):
        return None
    return Span(sum(number * unit for number, unit in parts), units[-1])
