from __future__ import annotations

from difflib import SequenceMatcher
from typing import Mapping

from forge_master.domain.stats import normalize_text

FUZZY_THRESHOLD = 0.78
MINIMUM_FUZZY_LENGTH = 4

UI_TERMS: Mapping[str, str] = {
    "sell": "Sell",
    "equip": "Equip",
    "confirm": "Confirm",
    "cancel": "Cancel",
    "auto": "Auto",
    "forge": "Forge",
    "start": "Start",
    "hammers": "hammers",
    "sure": "sure",
    "equipped": "Equipped",
    # The cards of pets and mounts, and the lists that open them.
    "upgrade": "Upgrade",
    "remove": "Remove",
    "locked": "Locked",
    "pets": "Pets",
    "mounts": "Mounts",
    "ranged": "ranged",
}

_NORMALIZED = {term: normalize_text(name) for term, name in UI_TERMS.items()}


def is_term(text: str, term: str) -> bool:
    needle, value = normalize_text(text), _NORMALIZED[term]
    if needle == value:
        return True
    if min(len(needle), len(value)) < MINIMUM_FUZZY_LENGTH:
        return False
    return SequenceMatcher(None, needle, value).ratio() >= FUZZY_THRESHOLD


def contains_term(text: str, term: str) -> bool:
    return f" {_NORMALIZED[term]} " in f" {normalize_text(text)} "
