from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from forge_master.domain.item import Substat
from forge_master.domain.stats import StatCatalog, normalize_text

SUBSTAT_PATTERN = re.compile(
    r"^\s*(?P<sign>[+\-−])?\s*(?P<value>\d{1,3}(?:[.,]\d{1,3})?)\s*%\s*(?P<name>.+?)\s*$"
)
MAIN_STAT_PATTERN = re.compile(
    r"^\s*(?P<value>\d{1,3}(?:[.,]\d{1,3})?)\s*(?P<suffix>[kmbt]|q[ai])?\s+(?P<name>[^\W\d]\D*)$",
    re.IGNORECASE,
)
MAGNITUDES = {"": 1.0, "k": 1e3, "m": 1e6, "b": 1e9, "t": 1e12, "qa": 1e15, "qi": 1e18}
FUZZY_THRESHOLD = 0.80


@dataclass(frozen=True, slots=True)
class StatMatch:
    stat_id: str
    score: float


class StatMatcher:
    def __init__(self, catalog: StatCatalog) -> None:
        self._catalog = catalog
        aliases = catalog.aliases()
        self._aliases = dict(sorted(aliases.items(), key=lambda pair: len(pair[0]), reverse=True))

    def match(self, text: str) -> StatMatch | None:
        needle = normalize_text(text)
        if not needle:
            return None

        exact = self._aliases.get(needle)
        if exact is not None:
            return StatMatch(exact, 1.0)

        for alias, stat_id in self._aliases.items():
            if _contains_words(needle, alias):
                return StatMatch(stat_id, 0.95)

        best: StatMatch | None = None
        for alias, stat_id in self._aliases.items():
            score = SequenceMatcher(None, needle, alias).ratio()
            if score >= FUZZY_THRESHOLD and (best is None or score > best.score):
                best = StatMatch(stat_id, score)
        return best

    def parse_substat(self, line: str) -> Substat | None:
        matched = SUBSTAT_PATTERN.match(line.replace(" ", " "))
        if matched is None:
            return None

        stat = self.match(matched.group("name"))
        if stat is None:
            return None

        definition = self._catalog.get(stat.stat_id)
        magnitude = float(matched.group("value").replace(",", "."))
        if not definition.is_within_range(magnitude):
            return None
        return Substat(stat.stat_id, definition.signed(magnitude))


def parse_main_stat(line: str, matcher: StatMatcher) -> tuple[str, float] | None:
    """("damage" or "health", amount) from a line such as "437k Damage (ranged)"."""
    matched = MAIN_STAT_PATTERN.match(line)
    if matched is None:
        return None
    words = normalize_text(matched.group("name")).split()
    stat = matcher.match(words[0]) if words else None
    if stat is None or stat.stat_id not in ("damage", "health"):
        return None
    amount = float(matched.group("value").replace(",", "."))
    return stat.stat_id, amount * MAGNITUDES[(matched.group("suffix") or "").lower()]


def _contains_words(haystack: str, needle: str) -> bool:
    return f" {needle} " in f" {haystack} "
