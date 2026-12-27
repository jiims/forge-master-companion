from __future__ import annotations

import cv2
import numpy as np

from forge_master.vision.buttons import BLUE_RANGES

SAMPLE_HALF_WIDTH_RATIO = 0.035
COVERAGE_THRESHOLD = 0.20


class ForgeIndicator:
    def is_forging(self, frame: np.ndarray, auto_point: tuple[int, int]) -> bool:
        return blue_coverage(frame, auto_point) < COVERAGE_THRESHOLD


def blue_coverage(frame: np.ndarray, point: tuple[int, int]) -> float:
    half = int(frame.shape[1] * SAMPLE_HALF_WIDTH_RATIO)
    x, y = point
    box = frame[max(0, y - half) : y + half, max(0, x - half) : x + half]
    if box.size == 0:
        return 0.0

    hsv = cv2.cvtColor(box, cv2.COLOR_BGR2HSV)
    mask = np.zeros(box.shape[:2], dtype=np.uint8)
    for lower, upper in BLUE_RANGES:
        mask |= cv2.inRange(hsv, lower, upper)
    return float(mask.mean()) / 255.0
