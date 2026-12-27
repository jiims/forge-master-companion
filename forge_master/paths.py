"""Where the app keeps things.

Settings and scans live in the player's own data folder, so that every version finds the same ones.
Versions up to the ninth kept them beside the application; ``carry_over`` fetches those once.
Diagnostics stay beside the application, where someone who is asked to send them will look.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

APPLICATION_NAME = "ForgeMaster"
PROBE_NAME = ".write-test"
# File name -> something that only our own file of that name has.
KEPT = {"profile.json": "selected_stat_ids", "progress.json": "tech"}


def application_directory() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def user_data_directory() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / APPLICATION_NAME
    return Path.home() / f".{APPLICATION_NAME.lower()}"


def _first_writable(*directories: Path) -> Path:
    return next(filter(_is_writable, directories), directories[0])


def storage_directory() -> Path:
    return _first_writable(user_data_directory(), application_directory())


def reports_directory() -> Path:
    """For what is written to be looked at: diagnostics and the self-test."""
    return _first_writable(application_directory(), user_data_directory())


def _is_writable(directory: Path) -> bool:
    probe = directory / PROBE_NAME
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe.touch()
        probe.unlink()
    except OSError:
        return False
    return True


def carry_over(storage: Path, application: Path) -> list[str]:
    """Copy the newest settings and scans of an earlier version, if there are none yet.

    Looks beside the application and in the folders next to it, the way unpacked downloads end up:
    Downloads/fm5/ForgeMaster beside Downloads/fm4/ForgeMaster. Nothing is changed there.
    """
    copied = []
    around = application.parent
    for name, mark in KEPT.items():
        if (storage / name).exists():
            continue
        found = [application / name]
        for folder, pattern in ((around, "*"), (around.parent, "*"), (around.parent, f"*/{application.name}")):
            try:
                found += folder.glob(f"{pattern}/{name}")
            except OSError:
                continue
        dated = []
        for path in {*found}:
            try:
                if _is_ours(path, mark):
                    dated.append((path.stat().st_mtime, str(path)))
            except OSError:
                continue
        if not dated:
            continue
        try:
            storage.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(max(dated)[1], storage / name)
        except OSError:
            continue
        copied.append(name)
    return copied


def _is_ours(path: Path, mark: str) -> bool:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    return isinstance(content, dict) and mark in content


STORAGE_DIRECTORY = storage_directory()
REPORTS_DIRECTORY = reports_directory()
PROFILE_PATH = STORAGE_DIRECTORY / "profile.json"
PROGRESS_PATH = STORAGE_DIRECTORY / "progress.json"
DIAGNOSTICS_DIRECTORY = REPORTS_DIRECTORY / "diagnostics"
EXPLORER_DIRECTORY = REPORTS_DIRECTORY / "explorer"
BUGS_DIRECTORY = REPORTS_DIRECTORY / "bug reports"
LOG_PATH = STORAGE_DIRECTORY / "session.log"
CRASH_PATH = STORAGE_DIRECTORY / "crash.log"
