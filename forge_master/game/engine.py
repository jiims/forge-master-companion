"""The battle engine, which is JavaScript: ``data/engine.js``, made by ``tools/build_engine.py``."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from functools import lru_cache
from importlib import resources
from typing import Any, Iterator

_first = threading.Lock()
_begun = False


@lru_cache(maxsize=1)
def _source() -> str:
    return resources.files("forge_master.game").joinpath("data", "engine.js").read_text(encoding="utf-8")


@contextmanager
def engine() -> Iterator[Any]:
    """An engine of one's own, for one thread."""
    from py_mini_racer import MiniRacer

    global _begun
    # The very first engine of a process has to start alone: on Windows, two at the same moment end the
    # whole app with "Check failed: !IsConfigurablePoolInitialized()", which no except clause catches.
    with _first:
        if not _begun:
            with MiniRacer() as one:
                one.eval("0")
            _begun = True
    with MiniRacer() as made:
        made.eval(_source())
        yield made
