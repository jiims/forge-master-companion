"""Eggs and research in a simulated game made of a player's pictures. Any tap that is not expected fails."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from picture_game import DATA, HUB, H, Pictures, W, alive, near, window, words
from test_tech_scanner import BOTTOM, PITCH, TOP, TechGame, a_player

from forge_master.bot import scanner as scanner_module
from forge_master.bot.chores import ChoreKeeper, Errands, TimersSeen, Wishes
from forge_master.bot.scanner import StockSeen
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.game.tech import NODES, ROWS, TREES, recommend
from forge_master.vision.card import CardReader
from forge_master.vision.hatchery import HatcheryReader, shows_catch
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.span import Span, read_span
from forge_master.vision.techtree import TechReader

LAMPS, LAMP_WORDS = (292, 420), 1067
MENU = {"Forge": (241, 265), "Power": (532, 263), "SkillsPetTech": (241, 513)}
EGG_COLUMNS, EGG_ROWS = [150, 266, 383, 500, 615], [258, 374, 491]
GO, SKIP, CLOSE = (520, 700), (240, 700), (W // 2, 900)
EGG_BAR = (382, 771)
EGG_GO, EGG_CLOSE, NODE_GO, NODE_CLOSE = (382, 875), (382, 994), (382, 787), (382, 904)


@pytest.fixture(scope="module")
def ocr():
    return OcrEngine()


def real(name, width=W):
    image = cv2.imread(str(DATA / f"real_{name}.jpg"))
    return cv2.resize(image, None, fx=width / 1080, fy=width / 1080, interpolation=cv2.INTER_AREA)


def cutting(name):
    """A cutting of the player's screen, which is as wide as the pictures of this game."""
    return cv2.imread(str(DATA / f"real_{name}.jpg"))


def put(frame, piece, x, y):
    frame[y : y + piece.shape[0], x : x + piece.shape[1]] = piece
    return frame


def switched_on(name, warning):
    """A window of the real game as it is when its button can be pressed: blue, and without the red line."""
    frame = real(name)
    top, bottom = warning
    frame[top:bottom, 110:660] = 255
    part = frame[bottom:bottom + 125, 250:515]
    grey = np.abs(part.astype(int) - (163, 163, 163)).max(axis=2) < 25
    part[grey] = (255, 96, 0)
    return frame


@pytest.fixture(scope="module")
def pictures():
    made = Pictures()
    made.egg = switched_on("egg_window", (785, 818))
    made.node = switched_on("node_window", (705, 732))
    return made


class ChoreGame:
    """``lamps`` hold a time, "Hatch" or None. ``research`` is a tree with a time or a finished node."""

    def __init__(self, pictures, levels, lamps, running=None, done=None, egg_button="Hatch", said="Hatched", told=True, by_word=True, real_done=False, slow=0, catch=None):
        self.real_done, self.slow = real_done, slow
        self.catch = catch
        """How many taps it takes until the picture of what hatched goes away; None for a page that says so."""
        """The pictures of finished research that a player sent, and for how many looks a press shows nothing."""
        self.clock = SimpleNamespace(now=100.0)
        self.pictures, self.lamps = pictures, list(lamps)
        self.running, self.done = running, done
        self.egg_button, self.said, self.told, self.by_word = egg_button, said, told, by_word
        self.trees = TechGame(levels, self.clock)
        self.at, self.under, self.log, self.chosen = "main", None, [], None
        self.scroll = self.drags_to_eggs = 0

    # What it shows

    def page(self):
        if self.at == "main":
            return self.pictures.main
        if self.at == "pets":
            frame = self.pictures.pets.copy()
            if self.drags_to_eggs:
                frame[215:560] = 255
                for x in EGG_COLUMNS:  # pets, in other rows after each drag
                    frame[230 + 50 * self.drags_to_eggs :][:80, x - 40 : x + 40] = (200, 30, 160)
            for x, state in zip(LAMPS, self.lamps):
                cv2.rectangle(frame, (x - 50, 1045), (x + 50, 1090), (61, 32, 26), -1)
                if state is None:
                    put(frame, cutting("lamp_empty")[20:235, 150:265], x - 59, 874)
                else:
                    words(frame, state, (x, LAMP_WORDS), 0.8, (255, 255, 255))
            return frame
        if self.at == "menu":
            frame = self.pictures.menu.copy()
            for tree, (x, y) in MENU.items():
                cv2.rectangle(frame, (x - 110, y + 55), (x + 110, y + 95), (250, 250, 250), -1)
                note = {tree: ""} | ({self.running[0]: f" ({self.running[1]})"} if self.running else {})
                if self.done and self.done[0] == tree and self.told:
                    note[tree] = f" ({self.said})"
                words(frame, f"{self.trees.percent(tree):g}%{note[tree]}", (x, y + 76), 0.7)
            return frame
        if self.at in TREES:
            frame = np.full((H, W, 3), 255, np.uint8)
            part = self.trees.sheets[self.at][self.scroll : self.scroll + BOTTOM - TOP]
            frame[TOP : TOP + len(part)] = part
            if self.done and self.done[0] == self.at:
                x, y = self.place(*self.done)
                if TOP < y < BOTTOM - 80:
                    if self.real_done:
                        put(frame, cutting("node_complete"), x - 66, y - 68)
                    else:
                        cv2.rectangle(frame, (x - 58, y + 71), (x + 58, y + 91), (60, 60, 60), -1)
                        words(frame, self.said, (x, y + 81), 0.6, (0, 255, 0))
            words(frame, self.at.replace("SkillsPetTech", "Skills, Pets & Tech"), (W // 2, 35), 1.1)
            words(frame, f"{self.trees.percent(self.at):g}%", (W // 2, 85), 1.0)
            cv2.rectangle(frame, (18, 1090), (70, 1132), (28, 24, 243), -1)
            return frame
        if self.at == "ready":
            return put(real("egg_window"), cutting("egg_finished"), 79, 542)
        if self.at == "hatched" and self.catch is not None:
            return real("egg_hatched")
        if self.at == "node" or self.at == "egg" and self.egg_button == "Hatch":
            if self.at == "node" and (self.done or self.running):
                return real("node_window")
            return getattr(self.pictures, self.at)
        if self.at == "collect" and self.real_done:
            return put(real("node_window"), cutting("node_done"), 60, 439)
        if self.at == "collected":
            if self.slow:
                self.slow -= 1
                return put(real("node_window"), cutting("node_done"), 60, 439)
            return put(real("node_window"), cutting("node_collected"), 50, 195)
        buttons = {
            "egg": (("Skip", SKIP), (self.egg_button, GO)), "collect": (("Collect", GO),), "hatched": (),
        }[self.at]
        frame = window(self.pictures.pets if self.under == "pets" else self.pictures.menu, "Something", *buttons)
        if self.at == "hatched":
            words(frame, "Tap to continue", (W // 2, 1000), 0.9, (255, 255, 255))
        return frame

    def place(self, tree, node):
        row = next(i for i, ids in enumerate(ROWS[tree]) if node in ids)
        ids = ROWS[tree][row]
        x = W // 2 if len(ids) == 1 else (266, 499)[ids.index(node)]
        return x, int(80 + row * PITCH) - self.scroll + TOP

    def screenshot(self):
        self.clock.now += 0.3
        page = self.page()
        return alive(page, self.clock.now) if self.at == "main" else page.copy()

    # What a tap does

    def tap_and_capture(self, x, y, settle=0.0):
        before = self.at
        self.at = self.follow((x, y))
        assert self.at is not None, f"tapped {x, y} on {before}"
        return self.screenshot()

    def follow(self, point):
        at = self.at
        if at == "main":
            return "pets" if near(point, HUB) else None
        if at in ("pets", "menu"):
            for spot, page in ((HUB, "main"), ((383, 1192), "pets"), ((616, 1192), "menu")):
                if near(point, spot):
                    return page
        if at == "pets":
            for index, x in enumerate(LAMPS):
                spot = (x, LAMP_WORDS if self.by_word else 1000)
                if near(point, spot, 40) and self.lamps[index] == self.said:
                    self.chosen, self.under = index, "pets"
                    return "ready"
                if near(point, (x, LAMP_WORDS), 40):
                    return at  # nothing happens
            for row, y in enumerate(EGG_ROWS if not self.drags_to_eggs else ()):
                for column, x in enumerate(EGG_COLUMNS):
                    if near(point, (x, y)):
                        self.chosen, self.under = row * 5 + column, "pets"
                        return "egg"
        if at == "menu":
            self.scroll = 0
            return next((tree for tree, spot in MENU.items() if near(point, spot)), None)
        if at in TREES:
            if near(point, (44, 1111)):
                return "menu"
            self.under = at
            if self.done and self.done[0] == at and near(point, np.add(self.place(*self.done), (0, 81 if self.by_word else 0)), 40):
                return "collect"
            for node in NODES[at]:
                if near(point, self.place(at, node)):
                    self.chosen = (at, node)
                    return "node"
            return at
        if at == "ready":
            if near(point, EGG_GO):
                self.lamps[self.chosen] = None
                self.log.append("opened")
                return "hatched"
            return self.under if near(point, EGG_CLOSE) else at if near(point, EGG_BAR) else None
        if at == "hatched":
            self.catch = self.catch and self.catch - 1
            return at if self.catch else self.under
        if at == "collected":
            # The next level of this node is offered right where Complete was.
            assert not near(point, NODE_GO), "started the next level instead of the best research"
            return self.under if near(point, NODE_CLOSE) else None
        if at in ("egg", "node", "collect"):
            real_one = at == "node" or at == "collect" and self.real_done or at == "egg" and self.egg_button == "Hatch"
            close, go = ((EGG_CLOSE, EGG_GO) if at == "egg" else (NODE_CLOSE, NODE_GO)) if real_one else (CLOSE, GO)
            if near(point, close):
                return self.under
            if near(point, go):
                return self.press()
        return None

    def press(self):
        assert not (self.at == "node" and (self.done or self.running)), "the button is grey"
        if self.at == "egg":
            self.lamps[self.lamps.index(None)] = "15h 59m"
            self.log.append(("egg", self.chosen))
        elif self.at == "node":
            self.running = (self.chosen[0], "2h 30m")
            self.log.append(("research", self.chosen))
        else:
            tree, node = self.done
            self.done = None
            self.trees.levels[tree][node] += 1
            self.trees.sheets[tree] = self.trees.paint(tree)
            self.log.append("collected")
            if self.real_done:
                return "collected"
        return self.under

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        if self.at == "pets":
            self.drags_to_eggs = max(0, self.drags_to_eggs - 1)
            return self.screenshot()
        assert self.at in TREES
        most = max(0, len(self.trees.sheets[self.at]) - (BOTTOM - TOP))
        self.scroll = min(max(0, self.scroll + start[1] - end[1]), most)
        return self.screenshot()


def keeper_of(monkeypatch, ocr, game, wishes, pictures=None):
    heard = []
    monkeypatch.setattr(scanner_module, "time", SimpleNamespace(monotonic=lambda: game.clock.now))
    keeper = ChoreKeeper(
        game, CardReader(ocr, StatMatcher(StatCatalog.load())), TechReader(ocr), HatcheryReader(ocr),
        heard.append, wishes, pictures,
    )

    def wait(seconds):
        game.clock.now += seconds
        return False

    monkeypatch.setattr(keeper, "_stop", SimpleNamespace(wait=wait, is_set=lambda: False, set=lambda: None))
    return keeper, heard


def a_round(keeper, game) -> bool:
    """Every step of one visit. Each ends on the main screen, where a mission may come first."""
    came = keeper.look(game.screenshot())
    while keeper._steps:
        assert keeper._see(game.screenshot()).auto is not None
        assert keeper.look(game.screenshot())
    return came


def keys(heard):
    return [event.key for event in heard if hasattr(event, "key")]


def shown(heard, kind):
    return [event.entries for event in heard if isinstance(event, TimersSeen) and event.kind == kind]


def test_times_are_read_as_the_game_writes_them() -> None:
    assert [read_span(text) for text in ("44s", "14h 29m", "1d 5h", "Hatch")] == [
        Span(44, 1), Span(52140, 60), Span(104400, 3600), None,
    ]


def test_reading_the_timers_touches_nothing(monkeypatch, ocr, pictures) -> None:
    game = ChoreGame(pictures, a_player(1), ["44s", "Hatched"], running=("Power", "1d 5h"))
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True, research=True))
    keeper.scan_timers()
    assert not game.log and game.at == "main", keys(heard)
    assert shown(heard, "egg") == [(("Mythic", Span(44, 1)), ("Mythic", Span(0)))]
    assert shown(heard, "research") == [(("?", Span(104400, 3600)),)]
    forge = [event.stock for event in heard if isinstance(event, StockSeen) and event.stock.kind == "forge"]
    assert forge and keys(heard)[-1] == "chores_done"


@pytest.mark.parametrize("said, by_word", [("Hatch", True), ("Hatched", False), ("Finished", True)])
def test_ready_eggs_are_opened_and_the_highest_go_next(monkeypatch, ocr, pictures, said, by_word) -> None:
    running = ("Power", "1d 5h")
    game = ChoreGame(pictures, a_player(1), [said, None], running=running, said=said, by_word=by_word)
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    assert a_round(keeper, game)
    # The picture keeps its eggs, so the first one of the list is taken each time.
    assert game.log == ["opened", ("egg", 0), ("egg", 0)], keys(heard)
    assert shown(heard, "egg")[-1] == (("Mythic", Span(57540, 60)),) * 2 and game.at == "main"
    assert not keeper.look(game.screenshot())  # nothing to do until the first of them is over
    game.clock.now += 57700
    assert a_round(keeper, game)


@pytest.mark.parametrize("taps", [1, 2])
def test_what_hatched_is_tapped_away_without_a_warning(monkeypatch, ocr, pictures, tmp_path, taps) -> None:
    """The report of version 28: the picture of the new pet was taken for a window with an unknown button."""
    game = ChoreGame(pictures, a_player(1), ["Hatched", None], running=("Power", "1d 5h"), catch=taps)
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True), tmp_path)
    assert a_round(keeper, game)
    assert game.log == ["opened", ("egg", 0), ("egg", 0)] and game.at == "main"
    assert "chores_unknown_window" not in keys(heard) and not list(tmp_path.iterdir())


def test_only_the_picture_of_what_hatched_is_taken_for_it(pictures) -> None:
    assert shows_catch(real("egg_hatched", 1080)) and shows_catch(real("egg_hatched"))
    for other in (real("egg_window"), real("node_window"), pictures.pets, pictures.main, pictures.menu):
        assert not shows_catch(other)


def test_the_windows_of_eggs_and_research_as_a_player_sent_them(ocr) -> None:
    reader = HatcheryReader(ocr)
    finished = reader.window(put(real("egg_window"), cutting("egg_finished"), 79, 542), "egg")
    assert finished.start and near(finished.start, EGG_GO) and finished.collect is None
    begin = reader.window(put(real("egg_window"), cutting("egg_start"), 57, 509), "egg")
    assert begin.start and near(begin.start, EGG_GO) and near(begin.close, EGG_CLOSE)
    waiting = reader.window(put(real("node_window"), cutting("node_waiting"), 81, 400), "research")
    assert waiting.start is waiting.collect is waiting.price is None and waiting.close


def test_a_bar_is_no_button_when_the_button_has_an_unknown_word(ocr) -> None:
    frame = put(real("egg_window"), cutting("egg_finished"), 79, 542)
    cv2.rectangle(frame, (300, 845), (460, 895), (255, 96, 0), -1)
    window = HatcheryReader(ocr).window(frame, "egg")
    assert window.start is window.collect is None and window.close


def test_eggs_below_a_long_list_of_pets_are_found(monkeypatch, ocr, pictures) -> None:
    game = ChoreGame(pictures, a_player(1), ["44s", None], running=("Power", "1d 5h"))
    game.drags_to_eggs = 2
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    a_round(keeper, game)
    assert game.log == [("egg", 0)], keys(heard)


def test_a_window_without_a_known_button_is_closed_and_kept(monkeypatch, ocr, pictures, tmp_path) -> None:
    game = ChoreGame(pictures, a_player(1), [None, "44s"], running=("Power", "1d 5h"), egg_button="Buy")
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True), tmp_path)
    a_round(keeper, game)
    assert not game.log and game.at == "main"
    assert {"chores_unknown_window", "chores_egg_not_started"} <= set(keys(heard))
    assert len(list(tmp_path.iterdir())) == 1


def test_nothing_is_opened_unless_it_is_switched_on(monkeypatch, ocr, pictures) -> None:
    """The game fails on any tap that leaves the main screen for a page that was not asked for."""
    game = ChoreGame(pictures, a_player(1), ["Hatched", None], running=("Power", "1d 5h"))
    game.follow = lambda point: None
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes())
    for _ in range(4):
        game.clock.now += 6 * 3600
        assert not keeper.look(game.screenshot())
    assert not heard


def test_eggs_open_the_pets_page_only_and_a_new_worker_waits_as_well(monkeypatch, ocr, pictures) -> None:
    game = ChoreGame(pictures, a_player(1), ["2h 30m", "5h 10m"], running=("Power", "1d 5h"))
    visits, follow = [], game.follow
    game.follow = lambda point: visits.append(follow(point)) or visits[-1]
    keeper, _ = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    assert a_round(keeper, game)
    assert "pets" in visits and "menu" not in visits
    keeper, _ = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True))
    game.clock.now += 2 * 3600
    assert not keeper.look(game.screenshot())
    game.clock.now += 3600
    assert a_round(keeper, game)


def wishes_for(levels, **options):
    known = {tree: dict(found) for tree, found in levels.items()}
    return Wishes(research=True, levels=known, choose=lambda now: recommend(now, "damage", None), **options)


@pytest.mark.parametrize("known", [True, False])
def test_research_goes_on_with_the_best_upgrade(monkeypatch, ocr, pictures, known) -> None:
    levels = a_player(2)
    best = next(u for u in recommend(levels, "damage", None) if u.potions <= 33500)
    game = ChoreGame(pictures, levels, ["44s", "45s"])
    wishes = wishes_for(levels if known else {tree: {} for tree in TREES})
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes)
    a_round(keeper, game)
    assert game.log == [("research", (best.node.tree, best.node.id))], keys(heard)
    ((name, span),) = shown(heard, "research")[-1]
    assert name == f"{best.node.name} {best.to_level}" and span == Span(9000, 60)
    assert game.at == "main"


@pytest.mark.parametrize("told, by_word", [(True, True), (True, False), (False, True)])
def test_finished_research_is_collected_first(monkeypatch, ocr, pictures, told, by_word) -> None:
    """Also if the menu does not say that something is done, and only the greyed out button tells."""
    levels = a_player(3)
    tree = "Forge"
    node = next(n for n in NODES[tree] if 0 < levels[tree][n] < NODES[tree][n].max_level)
    game = ChoreGame(pictures, levels, ["44s", "45s"], done=(tree, node), told=told, by_word=by_word, said="Finished")
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes_for(levels))
    before = levels[tree][node]
    a_round(keeper, game)
    assert game.log[0] == "collected" and game.log[1][0] == "research", keys(heard)
    assert levels[tree][node] == before + 1 == keeper._wishes.levels[tree][node]


@pytest.mark.parametrize("slow", [0, 3])
def test_finished_research_as_a_player_sent_it(monkeypatch, ocr, pictures, slow, tmp_path) -> None:
    """Complete stands on the bar and on the button, and then the next level is offered in its place."""
    levels = a_player(3)
    node = next(n for n in NODES["Forge"] if 0 < levels["Forge"][n] < NODES["Forge"][n].max_level)
    game = ChoreGame(
        pictures, levels, ["44s", "45s"], done=("Forge", node), said="Complete", real_done=True, slow=slow,
    )
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes_for(levels), tmp_path)
    before = levels["Forge"][node]
    a_round(keeper, game)
    assert game.log[0] == "collected" and game.log[1][0] == "research" and len(game.log) == 2, keys(heard)
    assert levels["Forge"][node] == before + 1 and keys(heard).count("chores_research_collected") == 1
    assert not list(tmp_path.iterdir())  # every window was known


def test_the_account_of_the_report_of_version_27(monkeypatch, ocr, pictures) -> None:
    """Mount Damage I went from 1 to 2, and Power from 8.1% to 8.28%, which was taken for a misreading."""
    known = {
        "Forge": "55555155555552111512555111131155211122111511111",
        "Power": "5522231211111111115510101",
        "SkillsPetTech": "555555555535155525111511555111521151115115551111111511151122411111115111511111111111111",
    }
    levels = {tree: {n: int(known[tree].ljust(len(NODES[tree]), "0")[n]) for n in NODES[tree]} for tree in known}
    game = ChoreGame(pictures, levels, ["44s", "45s"], done=("Power", 8), said="Complete", real_done=True)
    assert game.trees.percent("Power") == 8.1
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes_for({tree: dict(now) for tree, now in levels.items()}))
    a_round(keeper, game)
    assert game.trees.percent("Power") == 8.28 and "tech_mismatch" not in keys(heard)
    assert game.log[0] == "collected" and game.log[1][0] == "research" and keeper._wishes.levels["Power"][8] == 2
    page = TechReader(ocr).look(real("tree_power", 1080))
    assert (page.tree, page.percent, len(page.labels)) == ("Power", 8.28, 10)


def test_research_goes_on_as_soon_as_its_time_is_over(monkeypatch, ocr, pictures) -> None:
    levels = a_player(3)
    node = next(n for n in NODES["Forge"] if 0 < levels["Forge"][n] < NODES["Forge"][n].max_level)
    game = ChoreGame(pictures, levels, ["44s", "45s"], running=("Forge", "2h 30m"), said="Complete", real_done=True)
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes_for(levels))
    a_round(keeper, game)
    start = game.clock.now
    game.clock.now = start + 9000 - 60
    assert not keeper.look(game.screenshot()) and not game.log
    game.running, game.done, game.clock.now = None, ("Forge", node), start + 9000 + 65
    assert a_round(keeper, game) and game.at == "main"
    assert game.log[0] == "collected" and game.log[1][0] == "research" and game.running, keys(heard)


@pytest.mark.parametrize("deaf", [True, False])
def test_finished_research_that_cannot_be_collected_ends_the_visit(monkeypatch, ocr, pictures, deaf) -> None:
    """Complete does nothing, or no node says that it is done. The app went through all trees then."""
    levels = a_player(3)
    node = next(n for n in NODES["Forge"] if 0 < levels["Forge"][n] < NODES["Forge"][n].max_level)
    game = ChoreGame(pictures, levels, ["44s", "45s"], done=("Forge", node), said="Complete", real_done=True)
    if deaf:
        monkeypatch.setattr(game, "press", lambda: "collect")
    else:
        monkeypatch.setattr(game, "place", lambda tree, node: (W // 2, -500))
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes_for(levels))
    start = game.clock.now
    a_round(keeper, game)
    assert not game.log and game.at == "main" and game.clock.now - start < 90
    assert keys(heard).count("chores_research_stuck") == 1 and keys(heard).count("tech_reading") == 1
    assert "chores_research_collected" not in keys(heard)
    # And it is left alone for an hour.
    game.clock.now += 3000
    assert not keeper.look(game.screenshot())


def test_the_pictures_of_finished_research_are_read(ocr) -> None:
    reader = HatcheryReader(ocr)
    done = reader.window(put(real("node_window"), cutting("node_done"), 60, 439), "research")
    assert near(done.collect, NODE_GO) and done.start is done.price is None and near(done.close, NODE_CLOSE)
    after = reader.window(put(real("node_window"), cutting("node_collected"), 50, 195), "research")
    assert after.collect is after.start is None and near(after.price, NODE_GO) and near(after.close, NODE_CLOSE)
    menu = TechReader(ocr).look(cutting("tech_menu_done"))
    assert menu.running == {"SkillsPetTech": None} and menu.percents["SkillsPetTech"] == 40.9


def test_nothing_is_started_without_the_potions(monkeypatch, ocr, pictures) -> None:
    levels = a_player(2)
    game = ChoreGame(pictures, levels, ["44s", "45s"])
    wishes = wishes_for(levels)
    wishes.choose = lambda now: [replace(u, potions=1e9) for u in recommend(now, "damage", None)]
    keeper, heard = keeper_of(monkeypatch, ocr, game, wishes)
    a_round(keeper, game)
    assert not game.log and "chores_too_dear" in keys(heard)


def test_the_windows_of_the_real_game_are_understood(ocr, pictures) -> None:
    reader = HatcheryReader(ocr)
    nest = reader.look(real("pets", 1080))
    assert [lamp.left for lamp in nest.lamps] == [Span(8820, 60)] * 2 and not any(l.ready for l in nest.lamps)
    # Its white gloss once hid the Mythic one, and an Ultimate would have gone first.
    assert [egg.rarity for egg in nest.eggs] == ["Mythic", *["Ultimate"] * 2, *["Legendary"] * 3, *["Epic"] * 7]
    assert reader.window(pictures.egg, "egg").start is not None
    assert reader.window(pictures.node, "research").price is not None
    # Greyed out, or offering to finish at once for gems.
    for name, kind in (("egg_window", "egg"), ("egg_busy", "egg"), ("node_window", "research"), ("node_busy", "research")):
        seen = reader.window(real(name, 1080), kind)
        assert (seen.start, seen.price, seen.collect) == (None, None, None) and seen.close is not None, name
    menu = TechReader(ocr).look(real("tech_menu", 1080))
    assert menu.running == {"SkillsPetTech": Span(66780, 60)} and menu.potions == 33900


def test_missions_come_first_and_an_item_on_screen_is_left_alone() -> None:
    asked = []
    part = lambda name, busy: SimpleNamespace(look=lambda *_: asked.append(name) or busy, stop=lambda: None)
    Errands(None, None, part("missions", True), part("chores", True)).look(None)
    assert asked == ["missions"]
    errands = Errands(None, None, part("missions", False), part("chores", True))
    assert not errands.look(None, over_item=True) and errands.look(None)
    assert asked == ["missions"] * 3 + ["chores"]
