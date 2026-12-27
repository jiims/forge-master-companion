"""Regenerate forge_master/ui/pictures from a checkout of https://github.com/1vcian/fm.

Usage: python tools/extract_pictures.py PATH_TO_FM [CONFIG_VERSION]

Small copies of the game's own pictures of items, pets, mounts and skills, on two sheets, and an index
that says where each is. The pictures belong to the makers of the game, see NOTICE.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_game_data import read  # noqa: E402

OUTPUT = Path(__file__).resolve().parent.parent / "forge_master" / "ui" / "pictures"
CELL, COLUMNS = 96, 24
PREFIXES = ("", "Mega", "Ultra", "Apex")
"""Of the sheets, by the number of ascensions: https://github.com/1vcian/fm, src/utils/unitIcons.ts."""


def small(picture: np.ndarray) -> np.ndarray:
    """With the colours weighted by how solid they are, or the edges would turn dark."""
    height, width = picture.shape[:2]
    side = max(height, width)
    square = np.zeros((side, side, 4), np.float32)
    top, left = (side - height) // 2, (side - width) // 2
    square[top : top + height, left : left + width] = picture
    alpha = square[..., 3:] / 255
    square[..., :3] *= alpha
    made = cv2.resize(square, (CELL, CELL), interpolation=cv2.INTER_AREA)
    made[..., :3] /= np.maximum(made[..., 3:] / 255, 1e-3)
    return np.clip(made, 0, 255).round().astype(np.uint8)


def sheet(cells: list[np.ndarray]) -> np.ndarray:
    rows = -(-len(cells) // COLUMNS)
    made = np.zeros((rows * CELL, COLUMNS * CELL, 4), np.uint8)
    for index, cell in enumerate(cells):
        y, x = divmod(index, COLUMNS)
        made[y * CELL : (y + 1) * CELL, x * CELL : (x + 1) * CELL] = cell
    return made


def load(path: Path) -> np.ndarray:
    return cv2.imread(str(path), cv2.IMREAD_UNCHANGED)


def extract(fm: Path, version: str | None = None) -> None:
    configs = fm / "public" / "parsed_configs"
    version = version or max(read(configs / "versions.json"))
    textures = fm / "public" / "Texture2D" / version
    names = read(configs / "Localization.json")
    items, item_cells = {}, []
    for row in read(configs / "AutoItemMapping.json").values():
        items[names["items"][str(row["LocalizationId"])]["en"]] = len(item_cells)
        item_cells.append(small(load(textures / f"{row['SpriteName']}.png")))

    skills = {row["id"]: row["name"] for row in read(OUTPUT.parents[1] / "game" / "data" / "skills.json")["skills"]}
    index, cells, loaded = {"item": items}, [], {}
    for section, kind in (("pets", "pet"), ("mounts", "mount"), ("skills", "skill")):
        about = read(configs / "ManualSpriteMapping.json")[section]
        index[kind] = {}
        for key, entry in about["mapping"].items():
            name = skills.get(entry["name"]) if kind == "skill" else names[section][f"{entry['rarity']}_{entry['id']}"]["en"]
            if name is None:
                raise SystemExit(f"no skill {entry['name']}")
            own = entry.get("icons") or [{"texture": prefix + about["texture"], "cell": int(key)} for prefix in PREFIXES]
            # With fewer ascensions than it has a picture for: the nearest one, as the game does it.
            shown = [next(icon for icon in (*reversed(own[: n + 1]), *own[n + 1 :]) if icon) for n in range(len(PREFIXES))]
            places = []
            for icon in shown:
                spot = icon["texture"], icon["cell"]
                if spot not in loaded:
                    texture = load(textures / icon["texture"])
                    side = about["sprite_size"]["width"]
                    y, x = divmod(icon["cell"], texture.shape[1] // side)
                    loaded[spot] = len(cells)
                    cells.append(small(texture[y * side : (y + 1) * side, x * side : (x + 1) * side]))
                places.append(loaded[spot])
            index[kind][name] = places
    OUTPUT.mkdir(exist_ok=True)
    for name, drawn in (("items", item_cells), ("units", cells)):
        cv2.imwrite(str(OUTPUT / f"{name}.png"), sheet(drawn), [cv2.IMWRITE_PNG_COMPRESSION, 9])
        print(f"{name}: {len(drawn)} pictures, {(OUTPUT / f'{name}.png').stat().st_size // 1024} KB")
    (OUTPUT / "index.json").write_text(
        json.dumps({"version": version, "cell": CELL, "columns": COLUMNS, **index}, ensure_ascii=False), encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    extract(Path(sys.argv[1]).resolve(), *sys.argv[2:])
