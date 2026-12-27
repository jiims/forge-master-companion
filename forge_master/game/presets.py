"""Preset builds published by the fan site (https://1vcian.me/fm/#/presets).

The site computed them for maxed accounts: every item, tech tree, pet, mount, skill, skin and
ascension at its top level and every substat at its highest roll. Their numbers and places say
nothing about a smaller account; which substats they stack is a direction to roll towards.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from typing import Any, Mapping

# Written by tools/extract_presets_units.py.
_DATA: dict[str, Any] = json.loads(
    resources.files("forge_master.game").joinpath("data", "presets.json").read_text(encoding="utf-8")
)


@dataclass(frozen=True, slots=True)
class PresetTag:
    kind: str
    """One of TAG_KINDS."""
    label: str
    """The site's own English label, such as "DPS Melee #2"."""
    rank: int
    """Place within its category, 1 is the best."""


@dataclass(frozen=True, slots=True)
class Preset:
    key: str
    name: str
    tags: tuple[PresetTag, ...]
    description: str
    is_ranged: bool
    attack: str
    """Weapon skins whose attack the build uses, or the weapon when any skin works. Variants of
    one build often differ in nothing else."""
    rolls: Mapping[str, int]
    """Stat id -> number of items, pets and mount that roll it, most rolled first."""
    pets: tuple[str, ...]
    mount: str
    skills: tuple[str, ...]
    fairy: str | None
    arena_win_rate: float | None
    """0..1, against the other presets."""
    arena_rank: int | None
    """Builds too close to tell apart share a place."""
    dps: float
    hps: float
    """Per second over the site's 24 h test run."""
    quest: str
    """Furthest main quest battle the build clears."""


def _preset(row: Mapping[str, Any]) -> Preset:
    return Preset(
        **{
            **row,
            "tags": tuple(PresetTag(*tag) for tag in row["tags"]),
            "pets": tuple(row["pets"]),
            "skills": tuple(row["skills"]),
        }
    )


PRESETS: tuple[Preset, ...] = tuple(_preset(row) for row in _DATA["builds"])
TAG_KINDS: tuple[str, ...] = tuple(dict.fromkeys(tag.kind for preset in PRESETS for tag in preset.tags))


def compare(preset: Preset, rolls: Mapping[str, int]) -> list[tuple[str, int, int]]:
    """(stat id, rolls in the preset, rolls the player has), the preset's own stats first.

    Stats the player rolled that the preset does not use follow, most rolled first.
    """
    own = [(stat_id, count, rolls.get(stat_id, 0)) for stat_id, count in preset.rolls.items()]
    extra = [(stat_id, 0, count) for stat_id, count in rolls.items() if count and stat_id not in preset.rolls]
    return own + sorted(extra, key=lambda row: (-row[2], row[0]))
