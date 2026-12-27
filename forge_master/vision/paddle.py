"""Finds and reads the lines of text in a picture, with the models of PaddleOCR.

The steps and their numbers are those of RapidOCR (Apache License 2.0), which the app used before, cut
down to what it needs: upright text, one picture at a time, on the processor.
"""

from __future__ import annotations

import math
from typing import NamedTuple, Sequence

import cv2
import numpy as np
import onnxruntime
import pyclipper

from forge_master.vision import models

# Of the whole picture. A network halves its picture five times over, so sides go by 32.
SHORTEST, LONGEST, STEP = 30, 2000, 32
WIDEST = 8
"""A picture that is wider than this many times its height gets black above and below."""

SURE_PIXEL, SURE_BOX, GROWTH = 0.3, 0.5, 1.6
MOST_BOXES, SMALLEST_BOX = 1000, 3
SAME_ROW = 10

LINE_HEIGHT, LINE_WIDTH = 48, 320
BATCH = 16


class Found(NamedTuple):
    box: np.ndarray
    """Its corners, clockwise from the upper left."""
    text: str
    confidence: float


def session(name: str, threads: int) -> onnxruntime.InferenceSession:
    options = onnxruntime.SessionOptions()
    options.log_severity_level = 4
    options.intra_op_num_threads, options.inter_op_num_threads = threads, 1
    # Pictures of many sizes would make it keep hundreds of megabytes that it seldom needs.
    options.enable_cpu_mem_arena = options.enable_mem_pattern = False
    # Numbers next to nothing are fifty times as slow as others, and these models are full of them.
    options.add_session_config_entry("session.set_denormal_as_zero", "1")
    # Threads that have nothing to do would otherwise keep a whole core busy with waiting.
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return onnxruntime.InferenceSession(models.load(models.FOLDER / name), options, ["CPUExecutionProvider"])


class Finder:
    """Where there is text."""

    def __init__(self, threads: int) -> None:
        self._session = session("find.model", threads)

    def __call__(self, image: np.ndarray) -> np.ndarray:
        """The corners of each line: from top to bottom, and from left to right in one row."""
        height, width = image.shape[:2]
        rows, columns = (int(round(side / STEP) * STEP) for side in (height, width))
        if not rows or not columns:
            return np.empty((0, 4, 2), np.float32)
        scaled = cv2.resize(image, (columns, rows)).astype(np.float32)
        scaled *= 1 / 127.5
        scaled -= 1
        shares = self._session.run(None, {"x": scaled.transpose(2, 0, 1)[None]})[0][0, 0]
        sure = cv2.dilate((shares > SURE_PIXEL).astype(np.uint8), np.ones((2, 2), np.uint8))
        contours = cv2.findContours(sure * 255, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[0]
        boxes = [
            box for contour in contours[:MOST_BOXES]
            if (box := _box(contour, shares, width, height)) is not None
        ]
        return _in_order(np.array(boxes, np.float32).reshape(-1, 4, 2))


def _box(contour: np.ndarray, shares: np.ndarray, width: int, height: int) -> np.ndarray | None:
    corners, side = _around(contour)
    if side < SMALLEST_BOX or _share_inside(shares, corners) < SURE_BOX:
        return None
    # The network marks the middle of a line, so the box has to grow to hold the whole letters.
    x, y = corners.astype(np.float64).T
    area = abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1))) / 2
    length = np.hypot(x - np.roll(x, 1), y - np.roll(y, 1)).sum()
    offset = pyclipper.PyclipperOffset()
    offset.AddPath(corners, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    corners, side = _around(np.array(offset.Execute(area * GROWTH / length)).reshape(-1, 1, 2))
    if side < SMALLEST_BOX + 2:
        return None
    rows, columns = shares.shape
    corners[:, 0] = np.clip(np.round(corners[:, 0] / columns * width), 0, width)
    corners[:, 1] = np.clip(np.round(corners[:, 1] / rows * height), 0, height)
    corners = _clockwise(corners.astype(np.int32)).astype(np.float32)
    corners = np.clip(corners, 0, (width - 1, height - 1)).astype(np.float32)
    across, down = np.linalg.norm(corners[0] - corners[1]), np.linalg.norm(corners[0] - corners[3])
    return corners if int(across) > 3 and int(down) > 3 else None


def _around(points: np.ndarray) -> tuple[np.ndarray, float]:
    """The smallest rectangle around them, clockwise from the upper left, and its shorter side."""
    rectangle = cv2.minAreaRect(points)
    a, b, c, d = sorted(cv2.boxPoints(rectangle), key=lambda point: point[0])
    left = (a, b) if b[1] > a[1] else (b, a)
    right = (c, d) if d[1] > c[1] else (d, c)
    return np.array([left[0], right[0], right[1], left[1]]), min(rectangle[1])


def _clockwise(corners: np.ndarray) -> np.ndarray:
    corners = corners[np.argsort(corners[:, 0])]
    left, right = (side[np.argsort(side[:, 1])] for side in (corners[:2], corners[2:]))
    return np.array([left[0], right[0], right[1], left[1]])


def _share_inside(shares: np.ndarray, corners: np.ndarray) -> float:
    rows, columns = shares.shape
    left, top = np.clip(np.floor(corners.min(axis=0)).astype(int), 0, (columns - 1, rows - 1))
    right, bottom = np.clip(np.ceil(corners.max(axis=0)).astype(int), 0, (columns - 1, rows - 1))
    mask = np.zeros((bottom - top + 1, right - left + 1), np.uint8)
    cv2.fillPoly(mask, [(corners - np.array((left, top), corners.dtype)).astype(np.int32)], 1)
    return cv2.mean(shares[top : bottom + 1, left : right + 1], mask)[0]


def _in_order(boxes: np.ndarray) -> np.ndarray:
    boxes = boxes[np.argsort(boxes[:, 0, 1], kind="stable")]
    rows = np.cumsum(np.diff(boxes[:, 0, 1], prepend=boxes[:1, 0, 1]) >= SAME_ROW)
    return boxes[np.lexsort((boxes[:, 0, 0], rows))]


class Recogniser:
    """What a line says."""

    def __init__(self, threads: int) -> None:
        self._session = session("read.model", threads)
        letters = self._session.get_modelmeta().custom_metadata_map["character"].splitlines()
        # The first answer stands for no letter at all, and the last for a space.
        self._letters = ["", *letters, " "]

    def __call__(self, images: Sequence[np.ndarray]) -> list[tuple[str, float]]:
        found: dict[int, tuple[str, float]] = {}
        order = np.argsort([image.shape[1] / image.shape[0] for image in images])
        for start in range(0, len(order), BATCH):
            batch = order[start : start + BATCH]
            widest = max(images[number].shape[1] / images[number].shape[0] for number in batch)
            width = int(LINE_HEIGHT * max(LINE_WIDTH / LINE_HEIGHT, widest))
            lines = np.stack([_line(images[number], width) for number in batch])
            best, sure = self._session.run(None, {"x": lines})
            for number, letters, shares in zip(batch, best, sure):
                found[int(number)] = self._words(letters, shares)
        return [found[number] for number in range(len(images))]

    def _words(self, letters: np.ndarray, shares: np.ndarray) -> tuple[str, float]:
        """A letter goes on over several columns, and a real double letter has a gap in between."""
        new = np.ones(len(letters), bool)
        new[1:] = letters[1:] != letters[:-1]
        new &= letters != 0
        if not new.any():
            return "", 0.0
        return "".join(self._letters[letter] for letter in letters[new]), float(shares[new].mean())


def _line(image: np.ndarray, width: int) -> np.ndarray:
    across = min(width, math.ceil(LINE_HEIGHT * (image.shape[1] / image.shape[0])))
    line = np.zeros((3, LINE_HEIGHT, width), np.float32)
    scaled = cv2.resize(image, (across, LINE_HEIGHT)).astype(np.float32).transpose(2, 0, 1)
    line[:, :, :across] = scaled / 127.5 - 1
    return line


class Paddle:
    def __init__(self, threads: int) -> None:
        self.find, self.recognise = Finder(threads), Recogniser(threads)

    def __call__(self, picture: np.ndarray) -> list[Found]:
        image = _within_bounds(picture)
        height, width = image.shape[:2]
        above = 0
        if height <= SHORTEST or width / height > WIDEST:
            above = int(abs(max(int(width / WIDEST), SHORTEST) * 2 - height) / 2)
            image = cv2.copyMakeBorder(image, above, above, 0, 0, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        boxes = self.find(image)
        if not len(boxes):
            return []
        answers = self.recognise([_cut(image, box) for box in boxes])
        boxes[:, :, 1] -= above
        boxes *= np.array((picture.shape[1] / width, picture.shape[0] / height), np.float32)
        boxes = np.clip(boxes, 0, picture.shape[1::-1])
        return [Found(box, *answer) for box, answer in zip(boxes, answers) if answer[0].strip()]


def _within_bounds(picture: np.ndarray) -> np.ndarray:
    for reach, limit, wrong in ((max, LONGEST, np.greater), (min, SHORTEST, np.less)):
        height, width = picture.shape[:2]
        side = reach(height, width)
        if wrong(side, limit):
            rows, columns = (
                max(STEP, int(round(int(length * (limit / side)) / STEP) * STEP)) for length in (height, width)
            )
            picture = cv2.resize(picture, (columns, rows))
    return picture


def _cut(image: np.ndarray, corners: np.ndarray) -> np.ndarray:
    """The line on its own, straightened."""
    a, b, c, d = corners
    width = int(max(np.linalg.norm(a - b), np.linalg.norm(c - d)))
    height = int(max(np.linalg.norm(a - d), np.linalg.norm(b - c)))
    target = np.array(((0, 0), (width, 0), (width, height), (0, height)), np.float32)
    line = cv2.warpPerspective(
        image, cv2.getPerspectiveTransform(corners, target), (width, height),
        borderMode=cv2.BORDER_REPLICATE, flags=cv2.INTER_CUBIC,
    )
    return np.rot90(line) if height / width >= 1.5 else line
