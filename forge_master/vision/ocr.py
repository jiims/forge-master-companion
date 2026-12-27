from __future__ import annotations

import os
import threading
from collections import OrderedDict
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Any, Callable, Hashable, Sequence

import numpy as np

if TYPE_CHECKING:
    from forge_master.vision.paddle import Paddle

MAXIMUM_THREADS = 4
# Pictures and lines of text that are remembered. A picture is a megabyte at most.
KNOWN_PICTURES, KNOWN_LINES = 6, 512


_BLANK = np.full((64, 192, 3), 255, dtype=np.uint8)


@dataclass(frozen=True, slots=True)
class TextLine:
    text: str
    left: int
    top: int
    right: int
    bottom: int
    confidence: float

    @property
    def center(self) -> tuple[int, int]:
        return (self.left + self.right) // 2, (self.top + self.bottom) // 2

    @property
    def height(self) -> int:
        return self.bottom - self.top

    def restore(self, scale: float, dy: int) -> TextLine:
        return TextLine(
            self.text,
            int(self.left / scale),
            int(self.top / scale) + dy,
            int(self.right / scale),
            int(self.bottom / scale) + dy,
            self.confidence,
        )


class _Memory:
    """The most recently used answers. Scans, missions and forging may ask at the same time."""

    def __init__(self, size: int) -> None:
        self._size = size
        self._known: OrderedDict[Hashable, Any] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Any:
        with self._lock:
            if key in self._known:
                self._known.move_to_end(key)
            return self._known.get(key)

    def put(self, key: Hashable, value: Any) -> None:
        with self._lock:
            self._known[key] = value
            self._known.move_to_end(key)
            while len(self._known) > self._size:
                self._known.popitem(last=False)


class _RememberingRecogniser:
    """The recogniser, asked only about lines that it has not read before.

    Most of a popup is the same as on the one before: the worn item, the buttons, the tags. Only
    a line that is the same to the last pixel counts as known, so nothing old passes for new.
    """

    def __init__(self, recogniser: Callable[[Sequence[np.ndarray]], list[tuple[str, float]]]) -> None:
        self._recogniser = recogniser
        self._known = _Memory(KNOWN_LINES)

    def __call__(self, images: Sequence[np.ndarray]) -> list[tuple[str, float]]:
        keys = [_key(image) for image in images]
        found = {key: self._known.get(key) for key in keys}
        new = {key: image for key, image in zip(keys, images) if found[key] is None}
        if new:
            for key, answer in zip(new, self._recogniser(list(new.values()))):
                found[key] = answer
                self._known.put(key, answer)
        return [found[key] for key in keys]


def _key(image: np.ndarray) -> Hashable:
    return image.shape, image.tobytes()


class OcrEngine:
    def __init__(self, minimum_confidence: float = 0.5, threads: int | None = None) -> None:
        self._known = _Memory(KNOWN_PICTURES)
        self._minimum_confidence = minimum_confidence
        self._threads = threads or min(MAXIMUM_THREADS, os.cpu_count() or 1)

    @cached_property
    def _engine(self) -> Paddle:
        from forge_master.vision.paddle import Paddle  # it takes a while, and the window should not wait

        engine = Paddle(self._threads)
        engine.recognise = _RememberingRecogniser(engine.recognise)
        return engine

    def warm_up(self) -> None:
        self.read(_BLANK)

    def read(self, image: np.ndarray) -> list[TextLine]:
        """The text in a picture. The same picture again, to the last pixel, costs nothing."""
        key = _key(image)
        lines = self._known.get(key)
        if lines is None:
            lines = tuple(self._read(image))
            self._known.put(key, lines)
        return list(lines)

    def _read(self, image: np.ndarray) -> list[TextLine]:
        lines = [
            TextLine(
                found.text.strip(),
                *(int(side) for side in (*found.box.min(axis=0), *found.box.max(axis=0))),
                found.confidence,
            )
            for found in self._engine(image) if found.confidence >= self._minimum_confidence
        ]
        return sorted(lines, key=lambda line: (line.top, line.left))
