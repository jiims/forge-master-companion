from __future__ import annotations

import re

SUFFIXES = (("qi", 1e18), ("qa", 1e15), ("t", 1e12), ("b", 1e9), ("m", 1e6), ("k", 1e3))
# 1,250,000. A single group may be a fraction, 1.250, only behind a point.
THOUSANDS = re.compile(r"^\s*(?:\d{1,3}(?:,\d{3})+|\d{1,3}(?:\.\d{3}){2,})\s*$")
AMOUNT_PATTERN = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s*(qi|qa|[kmbt])?\s*$", re.IGNORECASE)


def parse_amount(text: str) -> float | None:
    """A number the way the game writes it: 437k, 3.17m, 1.2b."""
    if THOUSANDS.match(text):
        return float(re.sub(r"[.,\s]", "", text))
    matched = AMOUNT_PATTERN.match(text)
    if matched is None:
        return None
    factor = dict(SUFFIXES).get((matched.group(2) or "").lower(), 1.0)
    return float(matched.group(1).replace(",", ".")) * factor


def format_amount(value: float) -> str:
    for suffix, factor in SUFFIXES:
        if value >= factor:
            shown = value / factor
            return f"{shown:.4g}{suffix}" if shown < 9999.5 else f"{shown:.0f}{suffix}"
    return f"{value:.4g}"
