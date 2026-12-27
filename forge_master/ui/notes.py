"""How the messages to Discord look: an emoji and a colour for each kind, and what is worth knowing besides."""

from __future__ import annotations

import re
from typing import Collection as Ids, Iterable, Sequence

from forge_master import __version__
from forge_master.discord import Field, Note
from forge_master.domain.item import Item
from forge_master.domain.stats import StatCatalog
from forge_master.domain.timers import UNKNOWN, Timer
from forge_master.ui.rolls import share

RED, GREEN, GOLD, YELLOW = 0xE5484D, 0x30A46C, 0xFFC53D, 0xF5E147
PINK, BLUE, ORANGE, PURPLE, TEAL = 0xE93D82, 0x3E8BFF, 0xF76B15, 0x8E4EC6, 0x12A594

LOOKS = {
    "alert_equipped": ("⚔️", GREEN),
    "alert_top_title": ("🌟", GOLD),
    "alert_review": ("🤔", YELLOW),
    "alert_egg_done": ("🥚", PINK),
    "alert_research_done": ("🧪", BLUE),
    "alert_forge_done": ("🔨", ORANGE),
    "alert_dungeon": ("🏰", PURPLE),
    "alert_challenge": ("🏆", TEAL),
    "alert_stopped": ("🛑", RED),
    "alert_stuck": ("⚠️", RED),
    "alert_memory": ("📈", ORANGE),
    "alert_emulator": ("📈", ORANGE),
}
"""By the title of the message."""
KINDS = tuple(title for title in LOOKS if title not in ("alert_stuck", "alert_memory", "alert_emulator"))
"""One message has room for ten of these cards, and the first one says hello."""
RESULTS = {
    "dungeon_swept": "🧹", "dungeon_won": "✅", "dungeon_lost": "💀", "challenge_won": "✅", "challenge_lost": "💀",
}
TIMERS = {"egg": "🥚", "research": "🧪", "forge": "🔨"}
MARKUP = re.compile(r"([\\*_~`|>#\[\]()<:@-])")


def plain(text: str) -> str:
    """For Discord to show as it is, such as the name of a player with stars in it."""
    return MARKUP.sub(r"\\\1", text)


def note(title: str, translate, text: str = "", fields: Iterable[Field] = (), footer: bool = True) -> Note:
    """``title`` is the key of a translation and one of ``LOOKS``. ``text`` may have markup."""
    emoji, color = LOOKS[title]
    return Note(
        f"{emoji} {translate(title)}", text, color, tuple(fields),
        f"{translate('window_title')} {__version__}" if footer else "",
    )


def sample(translate) -> list[Note]:
    """What "Send a test message" sends: every kind in its colour."""
    hello = Note(f"👋 {translate('window_title')}", translate("discord_sample"), BLUE)
    return [hello, *(note(title, translate, footer=False) for title in KINDS)]


def item_text(item: Item, catalog: StatCatalog, wanted: Ids[str]) -> str:
    """The name, and a line for each substat with how close it is to the best roll."""
    lines = [f"**{plain(item.name)}**"]
    for substat in item.substats:
        definition = catalog.get(substat.stat_id)
        dot = _dot(share(substat, catalog, wanted))
        roll = min(100.0, 100 * substat.magnitude / definition.max_value)
        lines.append(f"{dot} {plain(definition.display_name)} **{substat.magnitude:g}%** · {roll:.0f}/100")
    return "\n".join(lines)


def _dot(roll: float) -> str:
    return "🟢" if roll >= 75 else "🟡" if roll >= 50 else "🟠" if roll >= 25 else "🔴"


def running(timers: Sequence[Timer], now: float, describe, translate) -> list[Field]:
    """What else goes on in the game. Discord counts the time down by itself."""
    lines = [
        f"{TIMERS[timer.kind]} {plain(describe(timer))} <t:{int(timer.ends)}:R>"
        for timer in sorted(timers, key=lambda timer: timer.ends) if timer.left(now)
    ]
    return [Field(f"⏳ {translate('discord_running')}", "\n".join(lines))] if lines else []


def with_finished(levels: dict[str, dict[int, int]], name: str, nodes) -> dict[str, dict[int, int]] | None:
    """The levels after the research of that name, such as "Mount Damage I 3". None if it is not known."""
    if name == UNKNOWN:
        return None
    title, _, level = name.rpartition(" ")
    for tree, known in nodes.items():
        for node in known.values():
            if node.name == title and level.isdecimal():
                mine = levels.get(tree, {})
                return levels | {tree: mine | {node.id: max(int(level), mine.get(node.id, 0))}}
    return None
