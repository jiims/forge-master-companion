from __future__ import annotations

import json
from importlib import resources
from typing import Any

# Written by tools/extract_game_data.py.
GAME: dict[str, Any] = json.loads(
    resources.files("forge_master.game").joinpath("data", "game.json").read_text(encoding="utf-8")
)
