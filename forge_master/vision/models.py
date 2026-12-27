"""The files with the models that read text. ``tools/make_models.py`` makes them.

One such file is the model with its big tables of numbers cut out, and behind it those tables, byte by byte:
in that order they take up a third less in the zip than the models that they were made from.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

import numpy as np

FOLDER = Path(__file__).with_name("model_files")
BYTES = 3
"""Of each number, the highest ones. The fourth is always zero."""


def save(path: Path, whole: bytes, tables: Sequence[bytes]) -> None:
    """``tables`` are parts of ``whole``, in their order."""
    places, rest, at = [], [], 0
    for table in tables:
        start = whole.index(table, at)
        places.append((start, len(table)))
        rest.append(whole[at:start])
        at = start + len(table)
    rest.append(whole[at:])
    numbers = np.frombuffer(b"".join(tables), np.uint8).reshape(-1, 4)
    if numbers[:, 0].any():
        raise ValueError("The last byte of a number would be lost.")
    head = json.dumps(places).encode("ascii")
    path.write_bytes(len(head).to_bytes(4, "little") + head + numbers[:, 1:].T.tobytes() + b"".join(rest))


def load(path: Path) -> bytes:
    """The model, as onnxruntime takes it."""
    packed = path.read_bytes()
    begin = 4 + int.from_bytes(packed[:4], "little")
    places = json.loads(packed[4:begin])
    count = sum(length for _, length in places) // 4
    numbers = np.zeros((count, 4), np.uint8)
    numbers[:, 1:] = np.frombuffer(packed, np.uint8, count * BYTES, begin).reshape(BYTES, count).T
    tables, rest = memoryview(numbers.reshape(-1)), memoryview(packed)[begin + count * BYTES :]
    parts, at, used, taken = [], 0, 0, 0
    for start, length in places:
        parts += (rest[used : used + start - at], tables[taken : taken + length])
        used, taken, at = used + start - at, taken + length, start + length
    return b"".join((*parts, rest[used:]))
