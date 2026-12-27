from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Mapping

from forge_master.domain.stats import StatCatalog
from forge_master.domain.files import write_whole
from forge_master.domain.swaps import Swap
from forge_master.game.combat import DEFAULT_WINDUP, BuildStats
from forge_master.game.skills import BY_ID, Skill

DEFAULT_PERFECTION = 80.0
# Less than this is within what the calculation can be off by.
DEFAULT_MINIMUM_GAIN, FORMER_MINIMUM_GAIN = 3.0, 1.0
UNITS = "units"
SLOTS = ("Weapon", "Helmet", "Body", "Gloves", "Belt", "Necklace", "Ring", "Shoe")


class WeaponPreference(Enum):
    ANY = "any"
    MELEE = "melee"
    RANGED = "ranged"


class Judge(Enum):
    """What decides whether an item is worth wearing."""

    RULES = "rules"
    BUILD = "build"


class Goal(Enum):
    DAMAGE = "damage"
    BALANCED = "balanced"
    SURVIVAL = "survival"


class ProfileError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Profile:
    selected_stat_ids: frozenset[str]
    perfection: float = DEFAULT_PERFECTION
    weapon_preference: WeaponPreference = WeaponPreference.ANY
    # With two substats on an item, whether both have to be wanted or one is enough.
    require_all: bool = True
    # Of the new and the worn item the better one, by all wanted rolls together, however low each is.
    smart: bool = False
    locked_slots: frozenset[str] = frozenset()
    judge: Judge = Judge.RULES
    goal: Goal = Goal.BALANCED
    minimum_gain: float = DEFAULT_MINIMUM_GAIN
    build: BuildStats | None = None
    # A higher age beats any substats.
    rarity_first: bool = True
    targets: Mapping[str, float] = field(default_factory=dict)
    """With smart mode: percent of a wanted substat on the whole build after which more of it counts for nothing."""
    gear: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    """Percent of each substat by slot, and of the pets and the mount together under ``UNITS``. Not saved with this."""
    swaps: tuple[Swap, ...] = ()
    """A part named here is only replaced by one with the new substat instead of the old one."""

    def validate(self, catalog: StatCatalog) -> None:
        if self.judge is Judge.BUILD:
            if self.build is None or self.build.total_damage <= 0 or self.build.total_health <= 0:
                raise ProfileError("enter your total damage and total health first")
        elif not self.selected_stat_ids:
            raise ProfileError("select at least one substat")
        if not self.locked_slots | {swap.slot for swap in self.swaps} <= set(SLOTS):
            raise ProfileError("unknown item slot")
        swapped = {stat for swap in self.swaps for stat in (swap.old, swap.new)}
        unknown = sorted((self.selected_stat_ids | swapped | self.targets.keys()) - set(catalog.ids))
        if unknown:
            raise ProfileError(f"unknown substats: {', '.join(unknown)}")
        if not 0.0 <= self.perfection <= 100.0:
            raise ProfileError("perfection must be between 0 and 100")

    def to_dict(self) -> dict[str, Any]:
        return {
            "selected_stat_ids": sorted(self.selected_stat_ids),
            "perfection": self.perfection,
            "weapon_preference": self.weapon_preference.value,
            "require_all": self.require_all,
            "smart": self.smart,
            "locked_slots": sorted(self.locked_slots),
            "judge": self.judge.value,
            "goal": self.goal.value,
            "minimum_gain": self.minimum_gain,
            "rarity_first": self.rarity_first,
            "targets": dict(self.targets),
            "targets_are_ceilings": True,
            "swaps": [[swap.slot, swap.old, swap.new] for swap in self.swaps],
            "build": None if self.build is None else {
                "total_damage": self.build.total_damage,
                "total_health": self.build.total_health,
                "is_ranged": self.build.is_ranged,
                "windup": self.build.windup,
                "substats": dict(self.build.substats),
                "skills": [[s.id, s.damage, s.health] for s in self.build.skills],
            },
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> Profile:
        try:
            made = cls(
                selected_stat_ids=frozenset(str(value) for value in payload["selected_stat_ids"]),
                perfection=float(payload.get("perfection", DEFAULT_PERFECTION)),
                weapon_preference=WeaponPreference(str(payload.get("weapon_preference", "any"))),
                require_all=bool(payload.get("require_all", True)),
                smart=bool(payload.get("smart", True)),  # asked for by the player when it came
                locked_slots=frozenset(str(slot) for slot in payload.get("locked_slots", ())),
                # Up to version 19 there was a third way, by targets. Its ticked substats go on as rules.
                judge=Judge("build" if payload.get("judge") == "build" else "rules"),
                goal=Goal(str(payload.get("goal", "balanced"))),
                minimum_gain=DEFAULT_MINIMUM_GAIN
                if payload.get("minimum_gain") == FORMER_MINIMUM_GAIN and "targets_are_ceilings" not in payload
                else float(payload.get("minimum_gain", DEFAULT_MINIMUM_GAIN)),
                build=_build_from_dict(payload.get("build")),
                rarity_first=bool(payload.get("rarity_first", True)),
                # Up to version 20 they were minimums and maximums of another kind.
                targets={str(stat): float(most) for stat, most in payload["targets"].items()}
                if "targets_are_ceilings" in payload else {},
                swaps=tuple(
                    Swap(str(slot), str(old), str(new)) for slot, old, new in payload.get("swaps", ())
                ),
            )
            # Infinity and the like read as numbers, and the window cannot show them.
            if not 0.0 <= made.perfection <= 100.0 or (made.build and not 0.0 <= made.build.windup < 60.0):
                raise ValueError("out of range")
            return made
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as error:
            raise ProfileError(f"malformed profile: {payload!r}") from error

    def save(self, path: Path) -> None:
        write_whole(path, json.dumps(self.to_dict(), indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path) -> Profile:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _build_from_dict(payload: Mapping[str, Any] | None) -> BuildStats | None:
    if payload is None:
        return None
    return BuildStats(
        float(payload["total_damage"]),
        float(payload["total_health"]),
        bool(payload["is_ranged"]),
        {str(stat_id): float(value) for stat_id, value in payload["substats"].items()},
        float(payload.get("windup", DEFAULT_WINDUP)),
        tuple(
            Skill(str(name), float(damage), float(health))
            for name, damage, health in payload.get("skills", ()) if name in BY_ID
        ),
    )
