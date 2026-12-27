"""The tech tree and the profile card: a player's own screens, and simulated games to swipe in."""

from __future__ import annotations

import math
import random
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import scanner as scanner_module
from forge_master.bot.build_scanner import BuildScanned, BuildScanner
from forge_master.bot.profiles import _same_rows
from forge_master.bot.scanner import StockSeen
from forge_master.bot.tech_scanner import ROW_PITCH, Readings, TechScanned, TechScanner, _agrees
from forge_master.domain.stats import StatCatalog
from forge_master.game.skills import BY_ID, Skill
from forge_master.game.tech import NODES, ROWS, TREES
from forge_master.vision.card import Sight
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.profile_card import ProfileCard, ProfileCardReader, SkillPopup, find_info
from forge_master.vision.techtree import Label, TechReader, TechSight

ROOT = Path(__file__).resolve().parents[1]
CATALOG = StatCatalog.load()
SCALES = [1.0, 1080 / 765]


def load(name: str, scale: float = 1.0) -> np.ndarray:
    image = cv2.imread(str(ROOT / f"tests/data/{name}.png"))
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def shown_percent(done, total):
    """Three digits, and the rest is cut."""
    digits = 10 if 10 * done >= total else 100
    return math.floor(100 * digits * done / total + 1e-9) / digits


@pytest.mark.parametrize("done, total, shown", [
    (130, 265, 49.0), (211, 515, 40.9), (45, 555, 8.1), (46, 555, 8.28), (555, 555, 100.0),
])
def test_the_percentage_has_three_digits_as_in_the_real_game(done, total, shown) -> None:
    assert _agrees(done, total, shown) and shown_percent(done, total) == shown
    assert not _agrees(done - 1, total, shown) and not _agrees(done + 1, total, shown)


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


@pytest.mark.parametrize("scale", SCALES)
def test_the_tech_screens_are_read(ocr, scale) -> None:
    menu = TechReader(ocr).look(load("tech_menu", scale))
    assert set(menu.menu) == set(TREES) and menu.tree is None
    forge = TechReader(ocr).look(load("tech_forge", scale))
    assert (forge.tree, forge.percent, forge.menu) == ("Forge", 49.0, None)
    readings = Readings("Forge", ROW_PITCH * 0.583 * scale)
    # The picture starts at the seventh row: the two offline rewards of the first tier.
    readings.places[6] = min(label.y for label in forge.labels)
    readings.add(forge.labels, 0)
    outcome = readings._finish(0, None)
    assert not outcome.misfits
    assert outcome.levels == {8: 1, 9: 1, 10: 5, 11: 5, 12: 2, 13: 1, 14: 1, 15: 1, 16: 2, 17: 2}


def test_rows_are_drawn_as_the_requirements_say() -> None:
    for tree in TREES:
        assert sorted(node for row in ROWS[tree] for node in row) == sorted(NODES[tree])
        assert {len(row) for row in ROWS[tree]} == {1, 2}


def test_one_level_that_cannot_be_read_follows_from_the_percentage() -> None:
    def seen(levels):
        labels = []
        for row, nodes in enumerate(ROWS["Forge"][:3]):
            for node, column in zip(nodes, (0,) if len(nodes) == 1 else (-1, 1)):
                if levels[node] is not None:
                    labels.append(Label(column, 100 * row, levels[node], 5))
        readings = Readings("Forge", 100)
        readings.add(tuple(labels), 0)
        return readings

    levels = {0: 3, 1: None, 2: 2, 3: 0, 4: 0}
    done = seen(levels).finish(shown_percent(6, 265))
    assert done.levels[1] == 1 and not done.missing and done.agreed and done.levels[56] == 0
    assert seen(levels).finish(50.0).missing == (1,)
    assert seen({**levels, 1: 4}).finish(2.2) is None  # 9 of 265 are 3.3%


UNIT, W, H = 0.583, 765, 1360
PITCH, TOP, BOTTOM = ROW_PITCH * UNIT, 130, 1080


class TechGame:
    """The pages behind the bottom icon. A tree glides on for a while after a swipe."""

    def __init__(self, levels, clock, start=0, hide=()):
        self.levels, self.clock, self.hide = levels, clock, set(hide)
        self.where, self.scroll, self.goal, self.start = "main", 0.0, 0.0, start
        self.sheets = {tree: self.paint(tree) for tree in TREES}
        self.tapped = []

    def paint(self, tree):
        rows = ROWS[tree]
        sheet = np.full((int(PITCH * len(rows)) + 200, W, 3), 255, np.uint8)
        for row, nodes in enumerate(rows):
            y = int(80 + row * PITCH)
            for node, x in zip(nodes, (W // 2,) if len(nodes) == 1 else (266, 499)):
                kind = random.Random(NODES[tree][node].type)
                cv2.line(sheet, (x, y), (x, int(y + PITCH)), (0, 0, 0), 3)
                cv2.circle(sheet, (x, y), 43, (0, 0, 0), -1)
                cv2.circle(sheet, (x, y), 38, (50, 90, 190), -1)
                for _ in range(4):
                    a, b = ((x + kind.randint(-20, 20), y + kind.randint(-20, 20)) for _ in "ab")
                    cv2.line(sheet, a, b, tuple(kind.randint(0, 255) for _ in "bgr"), 7)
                level, most = self.levels[tree].get(node, 0), NODES[tree][node].max_level
                if (tree, node) not in self.hide:
                    words = "Max" if level == most else f"{level}/{most}"
                    size = cv2.getTextSize(words, 0, 0.8, 2)[0][0]
                    cv2.rectangle(sheet, (x - 25, y + 46), (x + 25, y + 70), (255, 255, 255), -1)
                    cv2.putText(sheet, words, (x - size // 2, y + 66), 0, 0.8, (0, 0, 0), 2, cv2.LINE_AA)
        return sheet

    def percent(self, tree):
        total = sum(node.max_level for node in NODES[tree].values())
        return shown_percent(sum(self.levels[tree].values()), total)

    def screenshot(self):
        self.clock.now += 0.4
        self.scroll += (self.goal - self.scroll) * 0.8
        if abs(self.goal - self.scroll) < 2:
            self.scroll = self.goal
        if self.where not in TREES:
            return np.full((H, W, 3), {"main": 1, "skills": 2, "menu": 3}[self.where], np.uint8)
        frame = np.full((H, W, 3), 255, np.uint8)
        part = self.sheets[self.where][int(self.scroll) : int(self.scroll) + BOTTOM - TOP]
        frame[TOP : TOP + len(part)] = part
        title = self.where.replace("SkillsPetTech", "Skills, Pets & Tech")
        for words, y in ((title, 45), (f"{self.percent(self.where):g}%", 95)):
            size = cv2.getTextSize(words, 0, 1.1, 2)[0][0]
            cv2.putText(frame, words, (W // 2 - size // 2, y), 0, 1.1, (0, 0, 0), 2, cv2.LINE_AA)
        frame[0, 0] = 9
        return frame

    def tap_and_capture(self, x, y, settle=0.0):
        self.tapped.append((self.where, x, y))
        before = self.where
        if before == "main":
            self.where = {(5, 5): "skills"}[(x, y)]
        elif before == "skills":
            self.where = {(6, 6): "menu", (9, 9): "main"}[(x, y)]
        elif before == "menu":
            self.where = {(9, 9): "main"}.get((x, y)) or TREES[x - 100]
            self.scroll = self.goal = min(self.start, self.most()) if self.where in TREES else 0
        else:
            assert (x, y) == (7, 7), f"tapped {x, y} in a tree"
            self.where = "menu"
        return self.screenshot()

    def most(self):
        return max(0, len(self.sheets[self.where]) - (BOTTOM - TOP))

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        assert self.where in TREES and start[0] == end[0] and not 215 < start[0] < 550
        dragged = start[1] - end[1]
        self.goal = min(max(0, self.goal + dragged * (1.3 if milliseconds > 1000 else 2.5)), self.most())
        return self.screenshot()


def scan_trees(monkeypatch, ocr, levels, **options):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    game, heard, reader = TechGame(levels, clock, **options), [], TechReader(ocr)

    def look(frame):
        kind = int(frame[0, 0, 0])
        if kind == 9:
            sight = reader.look(frame)
            return TechSight(None, None, sight.tree, sight.percent, sight.labels, (7, 7))
        menu = {tree: (100 + i, 400) for i, tree in enumerate(TREES)} if kind == 3 else None
        return TechSight((6, 6) if kind > 1 else None, menu)

    def cards(frame):
        kind = int(frame[0, 0, 0])
        return Sight(auto=(1, 1), hub=(5, 5)) if kind == 1 else Sight(close=(9, 9), pets_tab=(8, 8))

    eye = SimpleNamespace(look=cards, same_picture=lambda *_: False)
    scanner = TechScanner(game, eye, SimpleNamespace(look=look, moved=TechReader.moved), heard.append)
    scanner.scan_tech()
    got = {e.tree: e.levels for e in heard if isinstance(e, TechScanned)}
    return game, got, [e for e in heard if not isinstance(e, (TechScanned, StockSeen))]


def a_player(seed):
    """Finished tiers, then some rows at random levels, then nothing."""
    chance, levels = random.Random(seed), {}
    for tree, rows in ROWS.items():
        full, begun = chance.randint(0, len(rows) - 6), chance.randint(1, 5)
        levels[tree] = {node: 0 for node in NODES[tree]}
        for index, row in enumerate(rows[: full + begun]):
            for node in row:
                most = NODES[tree][node].max_level
                levels[tree][node] = most if index < full else chance.randint(1, most)
    return levels


@pytest.mark.parametrize("seed, start", [(1, 0), (2, 3000), (3, 10**6)])
def test_all_trees_are_read_from_wherever_they_were_left(monkeypatch, ocr, seed, start) -> None:
    levels = a_player(seed)
    game, got, said = scan_trees(monkeypatch, ocr, levels, start=start)
    assert got == levels, [e.key for e in said]
    assert said[-1].params == {"read": 3, "total": 3} and game.where == "main"


def test_finished_trees_are_read_to_the_end(monkeypatch, ocr) -> None:
    levels = {tree: {n.id: n.max_level for n in nodes.values()} for tree, nodes in NODES.items()}
    _, got, said = scan_trees(monkeypatch, ocr, levels)
    assert got == levels, [e.key for e in said]


def test_levels_that_cannot_be_read_are_named_and_not_made_up(monkeypatch, ocr) -> None:
    levels = a_player(1)
    gone = [("Forge", 0), ("Power", 0), ("Power", 1), ("SkillsPetTech", 5), ("SkillsPetTech", 4)]
    _, got, said = scan_trees(monkeypatch, ocr, levels, hide=gone)
    assert got["Forge"] == levels["Forge"]
    # Without its whole first row, every other row of Power still has to be in its place.
    for tree, nodes in (("Power", {0, 1}), ("SkillsPetTech", {4, 5})):
        assert got[tree] == {n: level for n, level in levels[tree].items() if n not in nodes}
    names = {e.params["tree"]: e.params["names"] for e in said if e.key == "tech_unread"}
    assert names["Power"] == "Weapon Bonus I, Helmet Bonus I"


@pytest.mark.parametrize("scale", SCALES)
def test_the_profile_card_is_read(ocr, scale) -> None:
    card = ProfileCardReader(ocr, CATALOG).look(load("profile_card", scale))
    assert card.power == 1.51e9
    assert (card.damage, card.health) == (pytest.approx(30.4e6), pytest.approx(276e6))
    assert dict(card.stats) == {
        "ranged_damage": 6.15, "critical_chance": 22, "critical_damage": 261,
        "health_regen": 3.62, "lifesteal": 66.3, "double_chance": 47,
    }  # and not Attack Speed, which is cut off
    assert card.forge_level == 17
    for point, icon in zip(card.skills, ((184, 798), (242, 798), (300, 798)), strict=True):
        assert point == pytest.approx([value * scale for value in icon], abs=9 * scale)


@pytest.mark.parametrize("scale", SCALES)
def test_a_skill_popup_is_read(ocr, scale) -> None:
    reader = ProfileCardReader(ocr, CATALOG)
    popup = reader.skill(load("skill_popup", scale))
    assert popup.skill == Skill("Morale", 10.1e6, 81.1e6)
    assert reader.skill(load("profile_card", scale)) is None


def test_lines_that_are_not_substats_do_not_count(ocr) -> None:
    reader = ProfileCardReader(ocr, CATALOG)
    assert reader._name("Damage on every 5th Attack") is None and reader._name("Move Speed") is None
    assert reader._name("Damage") == "damage" and reader._name("AttackSpeed") == "attack_speed"


def test_the_small_i_is_found() -> None:
    main = cv2.imread(str(ROOT / "captures/en_screen_main.jpg"))
    unit = 1280 / 2331
    near = int(591 / 2 - 460 * unit), int(1014 - 65 * unit)
    assert find_info(main, near, int(50 * unit), unit) == pytest.approx((43, 973), abs=2)


class CardGame:
    """A profile card whose list shows five lines at a time."""

    LINES = (
        ("ranged_damage", 6.15), ("critical_chance", 22.0), ("critical_damage", 261.0),
        ("health_regen", 3.62), ("lifesteal", 66.3), ("double_chance", 47.0), ("attack_speed", 155.0),
        (None, 55.0), (None, 220.0),
    )

    ICONS = ((100, 850), (140, 850), (180, 850))
    SKILLS = [Skill("Meteorite", 1.4e8), Skill("Bomb", 8e7), Skill("Morale", 10.1e6, 81.1e6)]

    def __init__(self):
        self.where, self.top, self.now = "main", 0, 0.0
        self.main = cv2.imread(str(ROOT / "captures/en_screen_main.jpg"))

    def screenshot(self):
        self.now += 0.4
        return self.main

    def tap_and_capture(self, x, y, settle=0.0):
        if self.where == "main":
            assert (x, y) == pytest.approx((43, 973), abs=3)
            self.where = "card"
        elif (x, y) in self.ICONS:
            self.where = self.ICONS.index((x, y))
        elif isinstance(self.where, int):
            assert (x, y) == (150, 900)
            self.where = "card"
        else:
            assert (x, y) == (295, 1200)
            self.where = "main"
        return self.main

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        assert self.where == "card" and start[1] > end[1]
        self.top = min(self.top + (start[1] - end[1]) // 25, len(self.LINES) - 5)
        return self.main

    def skill(self, frame):
        if not isinstance(self.where, int):
            return None
        skill = self.SKILLS[self.where]
        return SkillPopup(BY_ID["Bomb"], skill)

    def look(self, frame):
        if self.where != "card":
            return None
        rows = self.LINES[self.top : self.top + 5]
        return ProfileCard(
            30.4e6, 276e6, tuple(row for row in rows if row[0]), tuple(map(str, rows)),
            (150, 900), (150, 1000), (295, 1200), self.ICONS, 17,
        )


def test_the_build_is_read_with_the_whole_list(monkeypatch) -> None:
    game, heard = CardGame(), []
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: game.now))
    eye = SimpleNamespace(
        look=lambda frame: Sight(auto=(536, 1014)) if game.where == "main" else Sight(),
        same_picture=lambda *_: False,
    )
    BuildScanner(game, eye, game, heard.append).scan_build()
    build = next(e for e in heard if isinstance(e, BuildScanned))
    lines = {k: v for k, v in CardGame.LINES if k}
    assert build == BuildScanned(30.4e6, 276e6, lines, tuple(CardGame.SKILLS), 17)
    assert game.where == "main" and heard[-1].key == "build_done"

    # One that makes no sense does not pass for no skills at all.
    game, heard = CardGame(), []
    game.SKILLS = [Skill("Bomb", 8e7), None, Skill("Bomb", 8e7)]
    BuildScanner(game, eye, game, heard.append).scan_build()
    build = next(e for e in heard if isinstance(e, BuildScanned))
    assert build.skills is None and build.substats == lines
    assert game.where == "main" and heard[-1].key == "build_skills_missed"


def test_a_space_that_is_missed_does_not_spoil_the_profile_card() -> None:
    """As in the report of a player: the same list, read with and without a space, looked like one that moves."""
    rows = ("+2.9% Block Chance", "+120% Attack Speed", "+55% Move Speed", "+220% Damage on every 5th Attack")
    assert _same_rows(rows, (*rows[:2], "+55% MoveSpeed", rows[3]))
    assert _same_rows(rows, rows[1:]) and _same_rows(rows[:-1], rows)
    assert not _same_rows(rows, (*rows[1:], "+1% Health"))
    assert not _same_rows(rows, ("+3.9% Block Chance", *rows[1:]))
