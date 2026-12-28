"""Looks for a new version and fetches it, beside whatever else the app does."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal, Slot

from forge_master import update
from forge_master.update import Cancelled, Release, UpdateError

MEGABYTE = 1 << 20


class Updater(QObject):
    changed = Signal()
    _done = Signal(object)
    """What is to happen in the thread of the window."""

    def __init__(self, application: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._application = application
        self.key = ""
        self.state = ""
        """"", "checking", "newest", "found", "fetching", "ready" or "failed"."""
        self.release: Release | None = None
        self.percent = 0
        self.problem = ""
        """The key of what went wrong, in the state "failed"."""
        self.can_install = update.can_install(application)
        self._stop = threading.Event()
        self._done.connect(self._act)

    @property
    def figures(self) -> dict[str, int]:
        """How far the download is, in percent and in MB."""
        total = round(self.release.size / MEGABYTE) if self.release is not None else 0
        return {"percent": self.percent, "done": round(total * self.percent / 100), "total": total}

    @property
    def words(self) -> str:
        """The key of how it stands."""
        if self.state == "failed":
            return self.problem
        if self.state == "fetching" and self.percent == 100:
            return "update_is_unpacking"
        return f"update_is_{self.state or 'unknown'}"

    @property
    def busy(self) -> bool:
        return self.state in ("checking", "fetching", "ready")

    def look(self) -> None:
        if self.busy:
            return
        self._become("checking")
        key = self.key

        def work() -> None:
            release = update.latest(key)
            newer = release is not None and update.is_newer(release.version)
            self._later(lambda: self._become("found" if newer else "newest", release if newer else None))

        self._start(work)

    def fetch(self) -> None:
        if self.busy or self.release is None:
            return
        self.percent, self._stop = 0, threading.Event()
        self._become("fetching", self.release)
        release, key, stop = self.release, self.key, self._stop

        def work() -> None:
            update.fetch(release, key, self._application, lambda p: self._later(lambda: self._advance(p)), stop.is_set)
            self._later(lambda: self._become("ready", release))

        self._start(work)

    def cancel(self) -> None:
        self._stop.set()

    def fail(self, problem: str) -> None:
        self.problem = problem
        self._become("failed", self.release)

    def _start(self, work: Callable[[], None]) -> None:
        def guarded() -> None:
            try:
                work()
            except UpdateError as error:
                key = error.key
                self._later(lambda: self.fail(key))
            except Cancelled:
                self._later(lambda: self._become("found", self.release))
            except Exception:
                self._later(lambda: self.fail("update_refused"))
                raise  # for a bug report

        threading.Thread(target=guarded, name="update", daemon=True).start()

    def _later(self, action: Callable[[], None]) -> None:
        try:
            self._done.emit(action)
        except RuntimeError:
            pass  # the app was closed in the meantime

    @Slot(object)
    def _act(self, action: Callable[[], None]) -> None:
        action()

    def _advance(self, percent: int) -> None:
        self.percent = percent
        self.changed.emit()

    def _become(self, state: str, release: Release | None = None) -> None:
        self.state = state
        if state != "checking":
            self.release = release
        self.changed.emit()
