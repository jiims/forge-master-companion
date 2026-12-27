"""What the player owns, as the game's own detail cards describe it, and how good its rolls are."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from statistics import fmean
from typing import Any, Collection as Ids, Iterable, Mapping

from forge_master.domain.item import MAIN_STAT_TOLERANCE, VALUE_TOLERANCE, Substat
from forge_master.domain.stats import StatCatalog
from forge_master.game.items import AGES, expected_substats
from forge_master.game.units import RARITIES, expected_unit_substats

ACTIVE_PETS = 3
KINDS = ("item", "pet", "mount")
_AGE_INDEX = {age.name: age.index for age in AGES}


@dataclass(frozen=True, slots=True)
class Card:
    kind: str
    """"item", "pet" or "mount"."""
    name: str
    tier: str
    """The word in brackets: an age for items, a rarity for pets and mounts."""
    substats: tuple[Substat, ...] = ()
    damage: float = 0.0
    health: float = 0.0
    slot: str | None = None
    """Items only."""
    equipped: bool = False
    locked: bool = False
    """Seen with a closed padlock, or closed by the helper."""
    complete: bool = True
    """False when a line of the card could not be read, or one is missing."""

    @property
    def expected_substats(self) -> int:
        """How many substats this tier rolls without ascension, or has, if that is more."""
        if self.kind == "item":
            expected = expected_substats(_AGE_INDEX[self.tier], False)
        else:
            expected = expected_unit_substats(self.tier, False)
        return max(expected, len(self.substats))

    def is_same_as(self, other: Card) -> bool:
        """One and the same thing, seen twice. Levels change the main stats, never the rolls."""
        mine = {substat.stat_id: substat.value for substat in self.substats}
        theirs = {substat.stat_id: substat.value for substat in other.substats}
        return (
            (self.kind, self.name, self.tier) == (other.kind, other.name, other.tier)
            and mine.keys() == theirs.keys()
            and all(abs(mine[stat] - theirs[stat]) <= VALUE_TOLERANCE for stat in mine)
        )

    def reads_like(self, other: Card | None) -> bool:
        """Two looks at the same card that agree on everything printed on it."""
        return (
            other is not None
            and self.is_same_as(other)
            and self.complete == other.complete
            and _close(self.damage, other.damage)
            and _close(self.health, other.health)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind, "name": self.name, "tier": self.tier, "slot": self.slot,
            "substats": [[substat.stat_id, substat.value] for substat in self.substats],
            "damage": self.damage, "health": self.health,
            "equipped": self.equipped, "locked": self.locked, "complete": self.complete,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Card:
        kind, tier = raw["kind"], raw["tier"]
        if kind not in KINDS or tier not in (_AGE_INDEX if kind == "item" else RARITIES):
            raise ValueError(f"not a card: {kind!r} {tier!r}")
        return cls(
            kind=kind, name=str(raw["name"]), tier=tier, slot=raw.get("slot"),
            substats=tuple(Substat(str(stat), float(value)) for stat, value in raw["substats"]),
            damage=float(raw["damage"]), health=float(raw["health"]),
            equipped=bool(raw["equipped"]), locked=bool(raw.get("locked")), complete=bool(raw["complete"]),
        )


@dataclass(slots=True)
class Collection:
    """Everything scanned so far. The newest reading of a thing replaces the older ones."""

    items: dict[str, Card] = field(default_factory=dict)
    """Worn items by slot."""
    pets: list[Card] = field(default_factory=list)
    mounts: list[Card] = field(default_factory=list)

    def add(self, card: Card) -> None:
        if card.kind == "item":
            if card.slot is not None:
                self.items[card.slot] = card
            return
        owned, active = (self.pets, ACTIVE_PETS) if card.kind == "pet" else (self.mounts, 1)
        owned[:] = [other for other in owned if not other.is_same_as(card)] + [card]
        # More worn than the game allows: the ones seen longest ago have been taken off since.
        worn = [index for index, other in enumerate(owned) if other.equipped]
        for index in worn[:-active]:
            owned[index] = replace(owned[index], equipped=False)

    def keep_only(self, kind: str, cards: Iterable[Card]) -> None:
        """All that there is of a kind now. Whatever else was known of it is gone."""
        owned = self.pets if kind == "pet" else self.mounts
        owned.clear()
        for card in cards:
            self.add(card)

    @property
    def active_pets(self) -> list[Card]:
        return [pet for pet in self.pets if pet.equipped]

    @property
    def active_mount(self) -> Card | None:
        return next((mount for mount in self.mounts if mount.equipped), None)

    @property
    def worn(self) -> list[Card]:
        mount = self.active_mount
        return [*self.items.values(), *self.active_pets, *([mount] if mount else [])]

    @property
    def rolls(self) -> dict[str, int] | None:
        """How many of each substat are worn; None while nothing has been scanned."""
        worn = self.worn
        return dict(Counter(s.stat_id for card in worn for s in card.substats)) if worn else None

    def to_dict(self) -> dict[str, Any]:
        return {"cards": [c.to_dict() for c in (*self.items.values(), *self.pets, *self.mounts)]}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Collection:
        made = cls()
        for entry in raw.get("cards", ()):
            made.add(Card.from_dict(entry))
        return made


@dataclass(frozen=True, slots=True)
class Rating:
    rolls: tuple[float, ...]
    """Each substat as a percentage of the highest it can roll, in the card's order."""
    quality: float | None
    """Their average. None when this tier has no substats to roll."""
    fit: float | None
    """The same average with unwanted substats counted as nothing."""


def rate(card: Card, catalog: StatCatalog, wanted: Ids[str]) -> Rating:
    rolls = tuple(
        min(100.0, 100.0 * substat.magnitude / catalog.get(substat.stat_id).max_value)
        for substat in card.substats
    )
    count = card.expected_substats
    if not count:
        return Rating((), None, None)
    useful = sum(roll for roll, s in zip(rolls, card.substats) if s.stat_id in wanted)
    return Rating(rolls, sum(rolls) / count, useful / count)


@dataclass(frozen=True, slots=True)
class KeepRule:
    """Which pets and mounts are worth locking."""

    catalog: StatCatalog
    wanted: Ids[str]
    minimum_roll: float
    """In percent of the maximum."""
    every: bool
    """All substats have to be wanted ones that rolled high enough, rather than one of them."""

    def __call__(self, card: Card) -> bool:
        if not card.complete or not card.substats:
            return False
        good = sum(
            substat.stat_id in self.wanted and roll + 1e-6 >= self.minimum_roll
            for substat, roll in zip(card.substats, rate(card, self.catalog, self.wanted).rolls)
        )
        return good == card.expected_substats if self.every else good > 0


def average(ratings: Iterable[Rating]) -> tuple[float, float] | None:
    """(quality, fit) over everything that rolls substats at all."""
    known = [rating for rating in ratings if rating.quality is not None]
    if not known:
        return None
    return fmean(r.quality for r in known), fmean(r.fit for r in known)


def best_first(cards: Iterable[Card], catalog: StatCatalog, wanted: Ids[str]) -> list[Card]:
    """By rarity, then by what is useful to the build, then by the rolls themselves."""

    def merit(card: Card) -> tuple[int, float, float]:
        rating = rate(card, catalog, wanted)
        return RARITIES.index(card.tier), rating.fit or 0.0, rating.quality or 0.0

    return sorted(cards, key=merit, reverse=True)


def _close(mine: float, theirs: float) -> bool:
    return abs(mine - theirs) <= MAIN_STAT_TOLERANCE * max(mine, theirs)
