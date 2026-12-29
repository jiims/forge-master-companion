"""What a player wants to tell: a page on GitHub with it filled in, ready to be sent from there.

The app sends nothing itself. That would take a key that may write to the repository, and one of those
does not belong in an app that anybody can download.
"""

from __future__ import annotations

import platform
from urllib.parse import quote

from forge_master import __version__
from forge_master.bug_report import clean
from forge_master.update import REPOSITORY

KINDS = {"bug": "Bug", "idea": "Idea", "report": "Report"}
LIST = f"https://github.com/{REPOSITORY}/issues"
LONGEST = 2000
"""Windows does not hand longer addresses than about 2080 characters to the browser."""


def text(words: str) -> str:
    """With what is needed to look into it. Nothing in it says who the player is."""
    system = f"{platform.system()} {platform.release()}".strip()
    return f"{clean(words.strip())}\n\n---\nForge Master Companion {__version__}, {system}".lstrip()


def page(kind: str, title: str, words: str) -> str:
    # No label goes along: for whoever may not set one, GitHub would show "not found" instead.
    named = quote(f"{KINDS[kind]}: {clean(title.strip())}", safe="")
    return f"https://github.com/{REPOSITORY}/issues/new?title={named}&body={quote(words, safe='')}"
