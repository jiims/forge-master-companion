from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import Enum
from importlib import resources
from pathlib import Path
from typing import Iterator, Mapping

import yaml


class Direction(Enum):
    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"


class StatCatalogError(RuntimeError):
    pass


def normalize_text(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value.casefold())
    ascii_only = "".join(ch for ch in folded if not unicodedata.combining(ch))
    kept = "".join(ch if ch.isalnum() else " " for ch in ascii_only)
    return " ".join(kept.split())


@dataclass(frozen=True, slots=True)
class StatDefinition:
    id: str
    min_value: float
    max_value: float
    direction: Direction
    names: tuple[str, ...]
    """How the game writes it; the first one is shown."""

    @property
    def display_name(self) -> str:
        return self.names[0]

    def threshold(self, perfection: float) -> float:
        if not 0.0 <= perfection <= 100.0:
            raise ValueError("perfection must be between 0 and 100")
        return self.max_value * perfection / 100.0

    def magnitude(self, value: float) -> float:
        return abs(value)

    def is_within_range(self, value: float, tolerance: float = 0.05) -> bool:
        magnitude = self.magnitude(value)
        return self.min_value - tolerance <= magnitude <= self.max_value + tolerance

    def meets(self, value: float, perfection: float) -> bool:
        return self.magnitude(value) + 1e-9 >= self.threshold(perfection)

    def signed(self, magnitude: float) -> float:
        if self.direction is Direction.LOWER_IS_BETTER:
            return -abs(magnitude)
        return abs(magnitude)


@dataclass(frozen=True, slots=True)
class StatCatalog:
    definitions: tuple[StatDefinition, ...]

    def __post_init__(self) -> None:
        seen: set[str] = set()
        for definition in self.definitions:
            if definition.id in seen:
                raise StatCatalogError(f"duplicate stat id {definition.id!r}")
            seen.add(definition.id)

    def __iter__(self) -> Iterator[StatDefinition]:
        return iter(self.definitions)

    def __len__(self) -> int:
        return len(self.definitions)

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(definition.id for definition in self.definitions)

    def get(self, stat_id: str) -> StatDefinition:
        for definition in self.definitions:
            if definition.id == stat_id:
                return definition
        raise KeyError(stat_id)

    def aliases(self) -> dict[str, str]:
        return {normalize_text(name): definition.id for definition in self.definitions for name in definition.names}

    @classmethod
    def load(cls, path: Path | None = None) -> StatCatalog:
        raw = _read_config(path)
        entries = raw.get("stats")
        if not isinstance(entries, list) or not entries:
            raise StatCatalogError("config must define a non-empty 'stats' list")
        return cls(tuple(_parse_definition(entry) for entry in entries))


def _read_config(path: Path | None) -> Mapping[str, object]:
    if path is not None:
        text = Path(path).read_text(encoding="utf-8")
    else:
        text = resources.files("forge_master.config").joinpath("stats.yaml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(text)
    if not isinstance(parsed, dict):
        raise StatCatalogError("config root must be a mapping")
    return parsed


def _parse_definition(entry: object) -> StatDefinition:
    if not isinstance(entry, dict):
        raise StatCatalogError("each stat entry must be a mapping")
    try:
        stat_id = str(entry["id"])
        min_value = float(entry["min"])
        max_value = float(entry["max"])
        direction = Direction(str(entry["direction"]))
        raw_names = entry["names"]
    except (KeyError, ValueError) as error:
        raise StatCatalogError(f"invalid stat entry: {entry!r}") from error

    if min_value <= 0 or max_value < min_value:
        raise StatCatalogError(f"stat {stat_id!r} has an invalid range")
    if not isinstance(raw_names, list) or not raw_names:
        raise StatCatalogError(f"stat {stat_id!r} has no names")

    return StatDefinition(
        id=stat_id,
        min_value=min_value,
        max_value=max_value,
        direction=direction,
        names=tuple(str(name) for name in raw_names),
    )
