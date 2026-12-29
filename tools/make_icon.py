"""Draws packaging/starter/ForgeMaster.ico, the icon of ForgeMaster.exe, from the one of the window (forge_master/ui/icons/app.svg).

    python tools/make_icon.py                       (needs Pillow)
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from forge_master.ui import theme  # noqa: E402

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)

application = QApplication([])
pictures = []
for size in SIZES:
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    theme.app_picture(size).save(buffer, "PNG")
    pictures.append(Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA"))
pictures[-1].save(
    ROOT / "packaging/starter/ForgeMaster.ico", sizes=[(size, size) for size in SIZES], append_images=pictures[:-1],
)
