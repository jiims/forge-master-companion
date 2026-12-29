"""Messages to a Discord channel, through a webhook that the player made there.

https://docs.discord.com/developers/resources/webhook: whoever has the address can post in the channel,
so it is never written to the log or shown in an error.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

ADDRESS = re.compile(
    r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+/?", re.ASCII
)
TIMEOUT = 10
MOST_TITLE, MOST_TEXT, MOST_FIELD, MOST_FOOTER = 256, 4000, 1000, 2000
LONGEST_PAUSE = 30


@dataclass(frozen=True, slots=True)
class Field:
    title: str
    text: str


@dataclass(frozen=True, slots=True)
class Note:
    """A card with a coloured edge. The texts may have the markup of Discord."""

    title: str
    text: str
    color: int
    fields: tuple[Field, ...] = ()
    footer: str = ""
    """With one, the time stands beside it."""

    def to_dict(self) -> dict[str, Any]:
        card: dict[str, Any] = {"title": self.title[:MOST_TITLE], "color": self.color}
        if self.text:
            card["description"] = self.text[:MOST_TEXT]
        if self.fields:
            card["fields"] = [
                {"name": field.title[:MOST_TITLE], "value": field.text[:MOST_FIELD]} for field in self.fields
            ]
        if self.footer:
            card["footer"] = {"text": self.footer[:MOST_FOOTER]}
            card["timestamp"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return card


class DiscordError(Exception):
    """``key`` is that of a translation."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def is_address(text: str) -> bool:
    return ADDRESS.fullmatch(text.strip()) is not None


def post(address: str, notes: Sequence[Note]) -> None:
    """All in one message, ten at most. Returns once Discord has taken the message, or raises ``DiscordError``."""
    if not is_address(address):
        raise DiscordError("discord_bad_address")
    message = {
        "username": "Forge Companion",
        "embeds": [note.to_dict() for note in notes],
        "allowed_mentions": {"parse": []},
    }
    import requests  # with all that belongs to it, a fifth of the time that the app takes to open

    for last in (False, True):
        try:
            answer = requests.post(address.strip(), json=message, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException:
            # Its text has the address in it.
            raise DiscordError("discord_no_connection") from None
        if answer.status_code != 429 or last:
            break
        time.sleep(min(LONGEST_PAUSE, _pause(answer)))
    if answer.status_code in (401, 403, 404):
        raise DiscordError("discord_gone")
    if not answer.ok or answer.is_redirect:
        raise DiscordError("discord_refused")


def _pause(answer: Any) -> float:
    try:
        return max(0.0, float(answer.json()["retry_after"]))
    except (ValueError, KeyError, TypeError):
        return 1.0


def post_later(address: str, notes: Sequence[Note], done: Callable[[str], None]) -> None:
    """In the background. ``done`` gets the key of what went wrong, or "", in that thread."""

    def work() -> None:
        try:
            post(address, notes)
        except DiscordError as error:
            done(error.key)
        else:
            done("")

    threading.Thread(target=work, name="discord", daemon=True).start()
