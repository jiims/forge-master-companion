from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

Range = tuple[np.ndarray, np.ndarray]

BLUE_RANGES: tuple[Range, ...] = (
    (np.array([95, 120, 150], dtype=np.uint8), np.array([110, 255, 255], dtype=np.uint8)),
)
RED_RANGES: tuple[Range, ...] = (
    (np.array([0, 120, 170], dtype=np.uint8), np.array([8, 255, 255], dtype=np.uint8)),
    (np.array([170, 120, 170], dtype=np.uint8), np.array([179, 255, 255], dtype=np.uint8)),
)
MINIMUM_AREA_RATIO = 0.005
MINIMUM_FILL_RATIO = 0.80
ASPECT_RATIO_RANGE = (1.4, 3.4)


@dataclass(frozen=True, slots=True)
class ButtonSet:
    red: tuple[int, int] | None = None
    blue: tuple[int, int] | None = None

    @property
    def is_pair(self) -> bool:
        return self.red is not None and self.blue is not None


def find_buttons(region: np.ndarray) -> ButtonSet:
    hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
    return ButtonSet(
        red=_largest_button(hsv, RED_RANGES),
        blue=_largest_button(hsv, BLUE_RANGES),
    )


def _largest_button(hsv: np.ndarray, ranges: tuple[Range, ...]) -> tuple[int, int] | None:
    height, width = hsv.shape[:2]
    mask = np.zeros((height, width), dtype=np.uint8)
    for lower, upper in ranges:
        mask |= cv2.inRange(hsv, lower, upper)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best: tuple[int, tuple[int, int]] | None = None
    for contour in contours:
        x, y, box_width, box_height = cv2.boundingRect(contour)
        area = box_width * box_height
        if box_height == 0 or area < height * width * MINIMUM_AREA_RATIO:
            continue
        if not ASPECT_RATIO_RANGE[0] <= box_width / box_height <= ASPECT_RATIO_RANGE[1]:
            continue
        if cv2.contourArea(contour) / area < MINIMUM_FILL_RATIO:
            continue
        if best is None or area > best[0]:
            best = (area, (x + box_width // 2, y + box_height // 2))
    return best[1] if best is not None else None
