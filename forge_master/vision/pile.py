from __future__ import annotations

import cv2
import numpy as np

# Everything is measured in screen widths, around the row of the Auto button.
SEARCH_LEFT_RATIO = 0.15
SEARCH_RIGHT_RATIO = 0.62
SEARCH_ABOVE_RATIO = 0.13
SEARCH_BELOW_RATIO = 0.15
CARD_HEIGHT_RATIOS = (0.09, 0.24)
OUTLINE_BRIGHTNESS = 70
OUTLINE_WIDTH_RATIO = 0.02
# The card is square, and its corners are rounded: the straight part of its outline is a
# little shorter than the card.
CARD_SIZE_TO_OUTLINE = 1.09
EDGE_TOLERANCE = 0.1


def find_pile(frame: np.ndarray, auto_point: tuple[int, int]) -> tuple[int, int] | None:
    """The centre of the front card of the forged items waiting to be looked at, if any wait.

    Items that were forged but not judged sit in a fanned pile left of the Forge button. Only
    the front card opens them. The middle of the screen, which is where one would expect the
    forge, falls on the fanned edges behind it.

    The card is found by its black outline rather than its colour, because the colour is that
    of the item's age and every one of them occurs.
    """
    height, width = frame.shape[:2]
    left, right = int(width * SEARCH_LEFT_RATIO), int(width * SEARCH_RIGHT_RATIO)
    top = max(0, auto_point[1] - int(width * SEARCH_ABOVE_RATIO))
    bottom = min(height, auto_point[1] + int(width * SEARCH_BELOW_RATIO))
    region = frame[top:bottom, left:right]
    if region.size == 0:
        return None

    # At full size: the outline is a few pixels wide, and shrinking washes it out.
    dark = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY) < OUTLINE_BRIGHTNESS

    shortest, tallest = (int(ratio * width) for ratio in CARD_HEIGHT_RATIOS)
    edges = [
        (x, start, end)
        for x in range(dark.shape[1])
        for start, end in [_longest_run(dark[:, x])]
        if shortest * 0.7 <= end - start <= tallest
    ]
    if not edges:
        return None

    # The left outline comes first. It is a few pixels wide and longest at its outer side.
    first = edges[0][0]
    outline = [edge for offset, edge in enumerate(edges) if edge[0] == first + offset]
    _, start, end = max(outline, key=lambda edge: edge[2] - edge[1])
    if len(outline) > width * OUTLINE_WIDTH_RATIO:
        return None  # something solid, such as a dimmed screen

    card = int((end - start) * CARD_SIZE_TO_OUTLINE)
    right_edge = (first + card * (1 - EDGE_TOLERANCE), first + card * (1 + EDGE_TOLERANCE))
    if not any(right_edge[0] <= x <= right_edge[1] for x, _, _ in edges):
        return None
    return left + first + card // 2, top + (start + end) // 2


def _longest_run(column: np.ndarray) -> tuple[int, int]:
    padded = np.concatenate(([0], column.astype(np.int8), [0]))
    steps = np.diff(padded)
    starts, ends = np.flatnonzero(steps == 1), np.flatnonzero(steps == -1)
    if not len(starts):
        return 0, 0
    longest = int(np.argmax(ends - starts))
    return int(starts[longest]), int(ends[longest])
