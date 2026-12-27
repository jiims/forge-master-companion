from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from forge_master.vision.screen import CROP_TOP_RATIO, Observation


def save_snapshot(directory: Path, frame: np.ndarray, observation: Observation, label: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    index = len(list(directory.glob("*.png"))) + 1
    image_path = directory / f"{index:03d}_{label}.png"
    cv2.imwrite(str(image_path), frame[int(frame.shape[0] * CROP_TOP_RATIO) :, :])

    report = [f"state: {observation.state.value}", f"targets: {dict(observation.targets)}", "lines:"]
    report += [
        f"  ({line.left},{line.top})-({line.right},{line.bottom}) "
        f"{line.confidence:.2f} {line.text!r}"
        for line in observation.lines
    ]
    image_path.with_suffix(".txt").write_text("\n".join(report), encoding="utf-8")
    return image_path
