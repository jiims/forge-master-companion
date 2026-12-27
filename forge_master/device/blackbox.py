"""The last pictures and taps, for a report when something goes wrong."""

from __future__ import annotations

import threading
import time
from collections import deque
from datetime import datetime

import cv2
import numpy as np

MOST_PICTURES, MOST_STEPS = 8, 200
# With less in between, the pictures would all show the same second.
SPACING = 1.5
QUALITY = 90


class BlackBox:
    """Fed on every look at the phone. The latest picture is kept as it is, and the ones before it the way
    a photo is stored, since eight whole ones would take fifty megabytes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pictures: deque[tuple[datetime, bytes]] = deque(maxlen=MOST_PICTURES)
        self._steps: deque[tuple[datetime, str]] = deque(maxlen=MOST_STEPS)
        self._latest: tuple[datetime, np.ndarray] | None = None
        self._kept_at = float("-inf")

    def saw(self, frame: np.ndarray) -> None:
        now, at = time.monotonic(), datetime.now()
        with self._lock:
            self._latest = at, frame
            if now - self._kept_at < SPACING:
                return
            self._kept_at = now
        try:
            stored = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])[1].tobytes()
        except (cv2.error, MemoryError):
            return  # a picture less in a report must not stop anything
        with self._lock:
            self._pictures.append((at, stored))

    def did(self, step: str) -> None:
        with self._lock:
            self._steps.append((datetime.now(), step))

    def pictures(self) -> list[tuple[datetime, np.ndarray]]:
        """Oldest first. The last one is always the latest."""
        with self._lock:
            stored, latest = list(self._pictures), self._latest
        kept = []
        for at, picture in stored:
            if latest is None or at != latest[0]:
                kept.append((at, cv2.imdecode(np.frombuffer(picture, np.uint8), cv2.IMREAD_COLOR)))
        return [*kept, latest] if latest is not None else kept

    def steps(self) -> list[tuple[datetime, str]]:
        with self._lock:
            return list(self._steps)


BLACK_BOX = BlackBox()
