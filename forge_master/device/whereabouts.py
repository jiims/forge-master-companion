"""What has to outlive the workers that take turns with one phone."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class Whereabouts:
    away: bool = False
    """The app itself has left the main screen and was not seen to return. A worker may have been
    stopped, or the cable may have come loose, in the middle of something. Nobody but the app would
    leave that page again, and missions only show on the main screen."""
    tapped_at: float = 0.0
    """The last time that it tapped its way through the game. For a moment after that, pictures may
    still show the page of before."""
    fighting: bool = False
    """What was left is a fight or its result, which closing the page would give up."""
    due: dict[str, float] = field(default_factory=dict)
    """When each thing that is switched on is looked at next, on the clock that only goes forward.
    A new worker goes on with it, instead of opening every page again."""


def whereabouts(phone: object) -> Whereabouts:
    notes = getattr(phone, "whereabouts", None)
    if notes is None:
        notes = phone.whereabouts = Whereabouts()
    return notes
