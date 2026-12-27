"""Makes forge_master/vision/model_files from the models that come with RapidOCR.

    pip install onnx rapidocr
    python tools/make_models.py [folder of the models]

Two things change. The model that reads tells the best letter of each column instead of how likely
each of its 18,710 letters is, which saves copying a hundred megabytes a time. And the numbers lose the
last eight of their 32 bits, which changes them by less than one part in 60,000, and are stored byte by
byte: first all first bytes, then all second ones. That is what makes them small once they are zipped.
``forge_master.vision.models.load`` puts them together again.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

sys.path.insert(0, str(Path(__file__).parents[1]))

from forge_master.vision import models  # noqa: E402

SMALLEST = 256


def answer_best(model: onnx.ModelProto) -> None:
    graph = model.graph
    (shares,) = graph.output
    graph.node.append(helper.make_node("ArgMax", [shares.name], ["best"], axis=2, keepdims=0))
    graph.node.append(helper.make_node("ReduceMax", [shares.name], ["sure"], axes=[2], keepdims=0))
    del graph.output[:]
    graph.output.append(helper.make_tensor_value_info("best", TensorProto.INT64, [None, None]))
    graph.output.append(helper.make_tensor_value_info("sure", TensorProto.FLOAT, [None, None]))


def shorten(model: onnx.ModelProto) -> list[bytes]:
    """The numbers of each big table, with their last byte empty."""
    made = []
    for weights in model.graph.initializer:
        values = numpy_helper.to_array(weights)
        if values.dtype != np.float32 or values.size < SMALLEST:
            continue
        bits = values.view(np.uint32)
        # Rounded, not cut off. Carrying over into the exponent is what rounding up does there.
        short = (bits + np.uint32(0x80)) & np.uint32(0xFFFFFF00)
        weights.raw_data = short.astype("<u4").tobytes()
        made.append(weights.raw_data)
    return made


def main() -> None:
    if len(sys.argv) > 1:
        source = Path(sys.argv[1])
    else:
        import rapidocr

        source = Path(rapidocr.__file__).parent / "models"
    models.FOLDER.mkdir(exist_ok=True)
    for name, made in (("PP-OCRv6_det_small.onnx", "find"), ("PP-OCRv6_rec_small.onnx", "read")):
        model = onnx.load(source / name)
        if made == "read":
            answer_best(model)
        tables = shorten(model)
        onnx.checker.check_model(model)
        whole = model.SerializeToString()
        target = models.FOLDER / f"{made}.model"
        models.save(target, whole, tables)
        assert models.load(target) == whole
        print(target.name, target.stat().st_size)


if __name__ == "__main__":
    main()
