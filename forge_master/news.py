"""What changed in each version, for the update log in Settings. Newest first, in the words of a player;
CHANGELOG.md has the longer text."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class News:
    version: str
    date: str
    changes: tuple[tuple[str, str], ...]
    """What it is about, and what is new about it."""


NEWS = (
    News("1.8", "29 December 2026", (
        ("New name", "Forge Master Helper is now Forge Master Companion. Your settings and scans stay."),
    )),
    News("1.7", "29 December 2026", (
        ("New icon", "a white anvil with sparks on bright orange, instead of the blue shield."),
    )),
    News("1.6", "28 December 2026", (
        ("ForgeMaster.exe", "opens the app with its own icon. ForgeMaster.bat is still there and does the same."),
        ("Taskbar", "right-click the app there to pin it, and the pin opens it again."),
    )),
    News("1.5", "28 December 2026", (
        ("Update log", "this list. After an update, What's new at the top of the window brings you here."),
        ("Light and dark", "both now have the same font and layout, so nothing jumps when you switch."),
        ("Dismiss", "the button is light red, so it stands out."),
    )),
    News("1.4", "28 December 2026", (
        ("Progress bar", "shows how far an update has downloaded."),
        ("Text size", "four sizes in Settings, or press Ctrl with + or - on any page."),
        ("Stronger contrast", "an option in Settings."),
        ("Blue and orange", "an option to use them instead of green and red."),
        ("Screen readers", "buttons and fields have names that can be read out."),
    )),
    News("1.3", "28 December 2026", (
        ("Report or idea", "a button on every page that opens GitHub with your text filled in."),
        ("Light and dark", "switching is faster."),
        ("Updates", "no GitHub key needed any more."),
    )),
    News("1.2", "27 December 2026", (
        ("Updates", "the app finds and installs new versions by itself."),
        ("Screenshots while waiting for missions", "every 5 seconds or every second."),
        ("Memory warning", "you choose when it comes."),
        ("Forge odds", "the next level, gems, payments and all 50 levels."),
    )),
    News("1.1", "27 December 2026", (
        ("Fewer screenshots", "so the emulator's memory grows more slowly."),
        ("Memory warning", "in Windows and on Discord, before the PC runs out."),
    )),
    News("1.0", "27 December 2026", (
        ("First release", "equip helper, best build, missions, daily runs, pets and mounts, timers and reports."),
    )),
)
