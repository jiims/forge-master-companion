"""Substats to replace on one part of the gear, as the Best build page advises them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Collection, Iterable, Sequence


@dataclass(frozen=True, slots=True)
class Swap:
    slot: str
    old: str
    new: str
    """Stat ids."""

    def is_done(self, stats: Collection[str]) -> bool:
        return self.new in stats and self.old not in stats


def from_steps(steps: Iterable[Any]) -> tuple[Swap, ...]:
    """From the ``Step``s of a ``game.advisor.Plan``."""
    return tuple(dict.fromkeys(Swap(step.piece, step.old, step.new) for step in steps))


def missing(swaps: Sequence[Swap], offered: Collection[str], worn: Collection[str]) -> Swap | None:
    """The swap of a slot that speaks against an item, or None if it may go on.

    An item has to bring one of the swaps about, and must not undo one that has been made.
    """
    undone = next((swap for swap in swaps if swap.is_done(worn) and not swap.is_done(offered)), None)
    if undone is not None:
        return undone
    waiting = [swap for swap in swaps if not swap.is_done(worn)]
    if not waiting or any(swap.is_done(offered) for swap in waiting):
        return None
    if len(waiting) < len(swaps):
        return None  # as far as the worn one already, so it is judged like any other
    return waiting[0]
