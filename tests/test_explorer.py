"""The explorer walks through a game of pictures, where any tap that is not a known way in or out fails."""

from __future__ import annotations

import json
import zipfile
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from picture_game import BACK, HUB, W, PictureGame, Pictures, close_button, window, words

from forge_master.bot import scanner as scanner_module
from forge_master.bot.explorer import Explorer
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.vision.card import CardReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.techtree import TechReader


def tree_page(name):
    frame = np.full((1342, W, 3), 255, np.uint8)
    words(frame, name, (W // 2, 35), 1.1)
    words(frame, "49%", (W // 2, 85), 1.0)
    for row, text in enumerate(("Max", "2/5", "0/5", "0/5", "0/5")):
        y = 200 + 146 * row
        cv2.circle(frame, (W // 2, y), 43, (40, 80, 190), -1)
        words(frame, text, (W // 2, y + 58), 0.9)
    cv2.rectangle(frame, (18, 1066), (70, 1108), (28, 24, 243), -1)
    return frame


@pytest.fixture(scope="module")
def frames():
    p = Pictures()
    page = np.full((1342, W, 3), 200, np.uint8)
    words(page, "Dungeons", (W // 2, 60))
    close_button(page, (72, 1290))
    trees = {f"tree_{n}": tree_page(n) for n in ("Forge", "Power")}
    trees["tree_Skills"] = tree_page("Skills, Pets & Tech")
    return {
        "main": p.main, "forge": p.forge, "skills": p.skills, "pets": p.pets, "menu": p.menu, "bar": page,
        "skill_window": window(p.skills, "[Rare] Meat", ("Upgrade", (240, 700)), ("Equip", (520, 700))),
        "info": window(p.skills, "Probability Information", ("Skip", (383, 700))),
        "egg_window": window(p.pets, "Egg", ("Hatch", (383, 700))),
        "pet_info": window(p.pets, "Probability Information"),
        **trees,
        **{f"node_{n}": window(f, "Coin bonus", ("Upgrade", (383, 700))) for n, f in trees.items()},
    }


def test_it_opens_and_closes_everything_and_touches_nothing_else(monkeypatch, tmp_path, frames) -> None:
    x = (W // 2, 900)
    ways = {
        "main": [((535, 1080), "forge"), (HUB, "skills"), ((72, 1290), "bar"), ((228, 1290), "bar"),
                 ((540, 1290), "bar"), ((696, 1290), "bar"), ((554, 955), "main"),
                 ((118, 1024), "main"), ((151, 955), "main")],
        "forge": [((381, 1206), "main")],
        "skills": [((383, 1192), "pets"), ((616, 1192), "menu"), ((151, 1192), "skills"), (HUB, "main"),
                   *(((143 + 119 * k, y), "skill_window") for k in range(5) for y in (194, 330)), ((565, 1037), "info")],
        "pets": [((150, 1192), "skills"), ((616, 1192), "menu"), ((383, 1192), "pets"), (HUB, "main"),
                 ((149, 258), "egg_window"), ((290, 1010), "pets"), ((560, 760), "pet_info")],
        "menu": [(HUB, "main"), (BACK, "menu"), ((241, 265), "tree_Forge"), ((532, 263), "tree_Power"),
                 ((241, 513), "tree_Skills")],
        "bar": [((72, 1290), "main")],
        "skill_window": [(x, "skills")], "info": [(x, "skills")], "egg_window": [(x, "pets")],
        "pet_info": [(x, "pets")],
    }
    for name in ("tree_Forge", "tree_Power", "tree_Skills"):
        ways[name] = [(BACK, "menu"), *(((W // 2, y), f"node_{name}") for y in (346, 492, 638))]
        ways[f"node_{name}"] = [(x, name)]
    game, heard, ocr = PictureGame(frames, ways), [], OcrEngine()
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: game.clock.now))
    explorer = Explorer(
        game, CardReader(ocr, StatMatcher(StatCatalog.load())), TechReader(ocr), HatcheryReader(ocr), ocr,
        heard.append, tmp_path,
    )
    def wait(seconds):
        game.clock.now += seconds
        return False
    monkeypatch.setattr(explorer, "_stop", SimpleNamespace(wait=wait, is_set=lambda: False, set=lambda: None))
    explorer.explore()
    (made,) = tmp_path.iterdir()
    with zipfile.ZipFile(made) as packed:
        log = json.loads(packed.read("log.json"))
        names = [entry["file"][3:-4] for entry in log["screens"] if "file" in entry]
        print(names, [entry for entry in log["screens"] if "note" in entry], [e.key for e in heard])
        assert len(packed.namelist()) == len(names) + 1
    assert {"main", "forge_window", "skills", "skill_window", "skills_summon_info", "pets", "egg_window",
            "tech_menu", "tech_forge_next_window", "tech_power_next_window",
            "tech_skillspetstech_next_window", "bar_1", "bar_5"} <= {n.replace("skillspettech", "skillspetstech") for n in names}
    assert heard[-1].key == "explore_done" and game.at == "main"
