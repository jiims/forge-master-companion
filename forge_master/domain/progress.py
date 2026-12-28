"""What the player has: scanned gear, pets and mounts, and researched tech. One JSON file."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping

from forge_master.domain.card import Collection
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.files import write_whole
from forge_master.domain.history import History
from forge_master.domain.intake import Intake
from forge_master.domain.session import Tally
from forge_master.domain.timers import Timer
from forge_master.game.advisor import Advice
from forge_master.game.ascension import KINDS, Holding
from forge_master.game.forge import MAX_ASCENSION, max_level
from forge_master.game.tech import GOALS, NODES, TREES


LOCK_ROLL = 70
THEMES = ("light", "dark")
TEXT_SIZES = (100, 115, 130, 150)
"""In percent of the normal one."""
ALERTS = ("trouble", "top_item", "timers")
DISCORD = ("trouble", "equipped", "review", "egg", "research", "forge", "dungeon", "challenge")
"""What can be sent to Discord."""
FIRST_DISCORD = DISCORD[:6]
"""Those that were there before the file said which ones it knows."""
CHORES = ("eggs", "research", "forge", "reward")
ONLY_EGGS = ("", "Common", "Rare")
"""What to hatch: the highest rarity first, or one alone."""
GEAR_VIEWS = ("perfection", "build")
"""How My profile and Pets & mounts judge: by the rolls alone, or by what the build has a use for."""
REWARD_EVERY = 120
REWARD_SOONEST, REWARD_LATEST = 5, 99 * 60 + 59
"""Minutes from one offline reward to the next."""
WATCH_EVERY = (5, 1)
"""Seconds between two pictures while the app only waits. The first is easier on the emulator."""
MEMORY_LEFT, MEMORY_LEFT_RANGE = 15, (5, 50)
"""In percent."""
MEMORY_USED, MEMORY_USED_RANGE = 10, (2, 128)
"""By the emulator, in GB."""
EVERYTHING = ("reward", "eggs", "research", "forge", "dungeons", "challenges")
"""The parts of "Do everything", in the order they run."""


def _within(value: Any, limits: tuple[int, int]) -> int:
    return max(limits[0], min(limits[1], int(value)))


def no_levels() -> dict[str, dict[int, int]]:
    return {tree: {} for tree in TREES}


@dataclass(slots=True)
class Progress:
    collection: Collection = field(default_factory=Collection)
    tech: dict[str, dict[int, int]] = field(default_factory=no_levels)
    tech_goal: str = GOALS[0]
    tech_by: str = "potions"
    lock_roll: int = LOCK_ROLL
    lock_every: bool = True
    missions: bool = True
    """Join missions whenever the app is open."""
    theme: str = THEMES[0]
    alerts: frozenset[str] = frozenset(ALERTS)
    forge_level: int | None = None
    """None until it is entered or read from the profile card."""
    tally: Tally = field(default_factory=Tally)
    """Of all sessions together."""
    timers: list[Timer] = field(default_factory=list)
    extras: dict[str, float] = field(default_factory=dict)
    """Move speed and the like from the profile card, in percent."""
    advice: Advice | None = None
    holdings: dict[str, Holding] = field(default_factory=dict)
    """For the ascension planner, by its kinds."""
    history: History = field(default_factory=History)
    webhook: str = ""
    """Of the Discord channel that gets the alerts. Whoever has it can post there."""
    discord: frozenset[str] = frozenset(DISCORD)
    chores: frozenset[str] = frozenset()
    """What the helper sees to in the game by itself, of ``CHORES``."""
    everything_parts: frozenset[str] = frozenset(EVERYTHING)
    """What "Do everything" does, of ``EVERYTHING``."""
    dailies: DailyPlan = field(default_factory=DailyPlan)
    hammers: int | None = None
    """On the anvil, when it was last seen."""
    earnings: dict[str, float] = field(default_factory=dict)
    """Coins and hammers that an hour away brings."""
    advise_only: bool = False
    """The equip helper says what to do and leaves the taps to the player."""
    intake: Intake = field(default_factory=Intake)
    reward_every: int = REWARD_EVERY
    reward_at: float = 0.0
    """When the offline reward was last collected, in seconds since the epoch."""
    only_eggs: str = ONLY_EGGS[0]
    gear_view: str = GEAR_VIEWS[0]
    units_view: str = GEAR_VIEWS[1]
    filtered_ages: frozenset[int] | None = None
    """What the Auto Forge window of the game was told not to keep, when it was last read."""

    watch_every: int = WATCH_EVERY[0]
    memory_left: int = MEMORY_LEFT
    memory_used: int = MEMORY_USED
    memory_alerts: frozenset[str] = frozenset({"left"})
    """Which of the two limits to warn of: "left" and "emulator"."""
    find_updates: bool = True
    text_size: int = TEXT_SIZES[0]
    strong_contrast: bool = False
    safe_colors: bool = False
    """Blue and orange for good and poor, which can be told apart without seeing red or green."""

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.collection.to_dict(),
            "tech": {
                tree: {str(node): level for node, level in levels.items() if level}
                for tree, levels in self.tech.items()
            },
            "tech_goal": self.tech_goal,
            "tech_by": self.tech_by,
            "lock_roll": self.lock_roll,
            "lock_every": self.lock_every,
            "missions": self.missions,
            "theme": self.theme,
            "alerts": sorted(self.alerts),
            "forge_level": self.forge_level,
            "tally": self.tally.to_dict(),
            "timers": [timer.to_dict() for timer in self.timers],
            "extras": self.extras,
            "holdings": {kind: asdict(holding) for kind, holding in self.holdings.items()},
            "history": self.history.to_dict(),
            "webhook": self.webhook,
            "discord": sorted(self.discord),
            "discord_known": list(DISCORD),
            "dailies": self.dailies.to_dict(),
            "chores": sorted(self.chores),
            "everything_parts": [part for part in EVERYTHING if part in self.everything_parts],
            "only_when_asked": True,
            "hammers": self.hammers,
            "advise_only": self.advise_only,
            "intake": self.intake.to_dict(),
            "reward_every": self.reward_every,
            "reward_at": self.reward_at,
            "only_eggs": self.only_eggs,
            "gear_view": self.gear_view,
            "units_view": self.units_view,
            "filtered_ages": None if self.filtered_ages is None else sorted(self.filtered_ages),
            "earnings": self.earnings,
            "watch_every": self.watch_every,
            "memory_left": self.memory_left,
            "memory_used": self.memory_used,
            "memory_alerts": sorted(self.memory_alerts),
            "find_updates": self.find_updates,
            "text_size": self.text_size,
            "strong_contrast": self.strong_contrast,
            "safe_colors": self.safe_colors,
            "advice": None if self.advice is None else self.advice.to_dict(),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Progress:
        tech = no_levels()
        for tree, levels in raw.get("tech", {}).items():
            for key, level in levels.items():
                node = NODES.get(tree, {}).get(int(key))
                if node is not None:
                    tech[tree][node.id] = max(0, min(node.max_level, int(level)))
        level = raw.get("forge_level")
        goal, by = raw.get("tech_goal"), raw.get("tech_by")
        return cls(
            Collection.from_dict(raw), tech,
            goal if goal in GOALS else GOALS[0], by if by in ("potions", "hours") else "potions",
            max(0, min(100, int(raw.get("lock_roll", LOCK_ROLL)))),
            bool(raw.get("lock_every", True)),
            bool(raw.get("missions", True)),
            raw["theme"] if raw.get("theme") in THEMES else THEMES[0],
            frozenset(raw.get("alerts", ALERTS)) & frozenset(ALERTS),
            None if level is None else max(1, min(max_level(MAX_ASCENSION), int(level))),
            Tally.from_dict(raw.get("tally", {})),
            [Timer.from_dict(timer) for timer in raw.get("timers", ())],
            {str(name): float(value) for name, value in raw.get("extras", {}).items()},
            Advice.from_dict(raw["advice"]) if raw.get("advice") else None,
            {
                kind: Holding(**entry | {"worn": tuple((str(r), int(n)) for r, n in entry.get("worn", ()))})
                for kind, entry in raw.get("holdings", {}).items() if kind in KINDS
            },
            History.from_dict(raw.get("history", {})),
            str(raw.get("webhook", "")),
            # What has come since the file was written is on, as everything is at first.
            frozenset(DISCORD) - (
                frozenset(raw.get("discord_known", FIRST_DISCORD)) - frozenset(raw["discord"])
            ) if "discord" in raw else frozenset(DISCORD),
            # In files from before version 20 everything that leaves the main screen is off once more.
            frozenset(raw.get("chores", ())) & frozenset(CHORES) if "only_when_asked" in raw else frozenset(),
            frozenset(raw.get("everything_parts", EVERYTHING)) & frozenset(EVERYTHING),
            DailyPlan.from_dict(
                raw.get("dailies", {}) | ({} if "only_when_asked" in raw else {"dungeons": False, "challenges": False})
            ),
            None if raw.get("hammers") is None else int(raw["hammers"]),
            {name: float(raw["earnings"][name]) for name in ("coins", "hammers") if name in raw.get("earnings", {})},
            bool(raw.get("advise_only", False)),
            Intake.from_dict(raw.get("intake", {})),
            max(REWARD_SOONEST, min(REWARD_LATEST, int(raw.get("reward_every", REWARD_EVERY)))),
            float(raw.get("reward_at", 0.0)),
            raw["only_eggs"] if raw.get("only_eggs") in ONLY_EGGS else ONLY_EGGS[0],
            raw["gear_view"] if raw.get("gear_view") in GEAR_VIEWS else GEAR_VIEWS[0],
            raw["units_view"] if raw.get("units_view") in GEAR_VIEWS else GEAR_VIEWS[1],
            None if raw.get("filtered_ages") is None else frozenset(int(age) for age in raw["filtered_ages"]),
            raw["watch_every"] if raw.get("watch_every") in WATCH_EVERY else WATCH_EVERY[0],
            _within(raw.get("memory_left", MEMORY_LEFT), MEMORY_LEFT_RANGE),
            _within(raw.get("memory_used", MEMORY_USED), MEMORY_USED_RANGE),
            # In version 1.1 it went with the alert about trouble.
            frozenset(
                raw.get("memory_alerts", ("left",) if "trouble" in raw.get("alerts", ALERTS) else ())
            ) & {"left", "emulator"},
            bool(raw.get("find_updates", True)),
            raw["text_size"] if raw.get("text_size") in TEXT_SIZES else TEXT_SIZES[0],
            bool(raw.get("strong_contrast", False)),
            bool(raw.get("safe_colors", False)),
        )

    def save(self, path: Path) -> None:
        write_whole(path, json.dumps(self.to_dict(), indent=1))

    @classmethod
    def load(cls, path: Path) -> Progress:
        """Raises OSError, or one of ValueError, KeyError, TypeError, AttributeError."""
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
