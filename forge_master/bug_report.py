"""One zip file about something that went wrong, for whoever is to fix it.

Nothing is sent anywhere: the player decides who gets the file. The Discord address, which is as good
as a password, and the name of the Windows account are taken out.
"""

from __future__ import annotations

import faulthandler
import json
import platform
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import cv2
import numpy as np

from forge_master import __version__
from forge_master.discord import ADDRESS

KEPT = 15
QUALITY = 85
MOST_LOG = 1_000_000
PREFIX = "ForgeMaster-report-"


class SessionLog:
    """What the app did, line by line, on disk at once so that a crash cannot take it along."""

    def __init__(self, path: Path) -> None:
        self.path, self.before = path, path.with_name(f"{path.name}.before")
        try:
            if path.exists():
                path.replace(self.before)
        except OSError:
            pass
        self.write(f"Forge Companion {__version__} opened, {datetime.now():%Y-%m-%d}")

    def write(self, line: str) -> None:
        line = clean(line.replace("\n", " / "))
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self.path.exists() and self.path.stat().st_size > MOST_LOG:
                self.path.replace(self.before)
            with open(self.path, "a", encoding="utf-8") as file:
                file.write(f"{datetime.now():%H:%M:%S} {line}\n")
        except OSError:
            pass  # a full disk is no reason to stop

    def files(self) -> dict[str, str]:
        found = {}
        for name, path in (("log_before.txt", self.before), ("log.txt", self.path)):
            try:
                found[name] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
        return found


class CrashWatch:
    """A file that is empty while all is well and gone after a normal end.

    When Python itself goes down, ``faulthandler`` still gets to write there where that was.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self.last = ""
        """Where the app went down the last time, if it did."""
        self._file = None
        try:
            if path.exists():
                self.last = path.read_text(encoding="utf-8", errors="replace").strip()
            path.parent.mkdir(parents=True, exist_ok=True)
            self._file = open(path, "w", encoding="utf-8")
            faulthandler.enable(self._file)
        except (OSError, RuntimeError):
            pass

    def close(self) -> None:
        if self._file is None:
            return
        faulthandler.disable()
        self._file.close()
        self._file = None
        try:
            self._path.unlink(missing_ok=True)
        except OSError:
            pass


@dataclass(frozen=True, slots=True)
class Report:
    what: str
    """In one line, what went wrong."""
    trace: str = ""
    note: str = ""
    """What the player wrote."""
    state: Mapping[str, Any] = field(default_factory=dict)
    settings: Mapping[str, Any] = field(default_factory=dict)
    logs: Mapping[str, str] = field(default_factory=dict)
    steps: Sequence[tuple[datetime, str]] = ()
    pictures: Sequence[tuple[datetime, np.ndarray]] = ()


def clean(text: str) -> str:
    text = ADDRESS.sub("(Discord address)", text)
    home = str(Path.home())
    if len(home) > 3:
        for written in (home, home.replace("\\", "\\\\"), home.replace("\\", "/")):
            text = text.replace(written, "~")
    return text


def write(directory: Path, report: Report) -> Path:
    """The path of the finished file. A half-written one is never left under that name."""
    now = datetime.now()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{PREFIX}{now:%Y%m%d-%H%M%S-%f}.zip"
    draft = path.with_suffix(".part")
    try:
        with zipfile.ZipFile(draft, "w", zipfile.ZIP_DEFLATED) as pack:
            pack.writestr("report.txt", clean(_summary(report, now)))
            pack.writestr("settings.json", clean(json.dumps(_open(report.settings), indent=1, ensure_ascii=False)))
            for name, text in report.logs.items():
                pack.writestr(name, clean(text))
            for number, (at, frame) in enumerate(report.pictures, 1):
                try:
                    done, coded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])
                except (cv2.error, MemoryError):
                    break  # out of memory, and the words matter more
                if done:
                    pack.writestr(f"screens/{number:02d}_{at:%H%M%S}.jpg", coded.tobytes(), zipfile.ZIP_STORED)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)
    for old in sorted(directory.glob(f"{PREFIX}*.zip"))[:-KEPT]:
        try:
            old.unlink()
        except OSError:
            continue  # open in another program
    return path


def _open(settings: Mapping[str, Any]) -> dict[str, Any]:
    return {
        name: _open(value) if isinstance(value, Mapping) else bool(value) if name == "webhook" else value
        for name, value in settings.items()
    }


def _summary(report: Report, now: datetime) -> str:
    size = f"{report.pictures[-1][1].shape[1]}x{report.pictures[-1][1].shape[0]}" if report.pictures else "no picture"
    lines = [
        f"What    : {report.what}",
        f"When    : {now:%Y-%m-%d %H:%M:%S}",
        f"App     : {__version__}",
        f"System  : {platform.platform()}, Python {platform.python_version()}",
        f"Screen  : {size}",
        *(f"{name:<8}: {value}" for name, value in report.state.items()),
    ]
    if report.note:
        lines += ["", "What the player wrote", report.note]
    if report.trace:
        lines += ["", "Where in the app", report.trace.strip()]
    lines += ["", "Last taps", *(f"{at:%H:%M:%S.%f}"[:-3] + f" {step}" for at, step in report.steps)]
    return "\n".join(lines) + "\n"
