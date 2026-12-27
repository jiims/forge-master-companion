"""Walks through the game's screens and keeps a picture of each, with the words on it and where they are.

For finding out what a screen looks like without asking the player for it. It opens pages and
windows and closes them again. Buttons that do something are never tapped: only the known ways in,
red X buttons, the back arrow, and single tiles that open a window about themselves.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from forge_master import __version__
from forge_master.bot.profiles import INFO_PLACE, INFO_WITHIN
from forge_master.bot.chores import BAR, FORGE_PLACE, NODE_ABOVE_LABEL, ChoreKeeper, NestEye, Wishes
from forge_master.bot.runner import EventLevel
from forge_master.bot.scanner import (
    CLOSE_TIMEOUT,
    MOUNT_PLACE,
    OPEN_TIMEOUT,
    SLOT_PLACES,
    _StillOpen,
    _Stopped,
)
from forge_master.bot.tech_scanner import STILL, SWIPE_MS, SWIPE_ROWS
from forge_master.device.tools import DeviceError
from forge_master.game.tech import TREES
from forge_master.vision.card import MAXED, SUMMON_LEVEL, find_close
from forge_master.vision.hatchery import READY, is_covered, letters
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.profile_card import find_info
from forge_master.vision.span import read_span
from forge_master.vision.techtree import MAX, SOME_TREE

QUALITY = 94
INFO_ABOVE_LEVEL = 42
MOST_TREE_PAGES = 25
KEPT = 5


class Explorer(ChoreKeeper):
    def __init__(self, phone, eye, tech_eye, nest_eye: NestEye, ocr: OcrEngine, emit, directory: Path) -> None:
        super().__init__(phone, eye, tech_eye, nest_eye, emit, Wishes())
        self._ocr = ocr
        self._directory = directory
        self._folder = directory / f"ForgeMaster-screens-{datetime.now():%Y%m%d-%H%M%S}"
        self._log: list[dict[str, object]] = []
        self._tapped: tuple[str, tuple[int, int]] | None = None

    def explore(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        visits: tuple[tuple[str, Callable[[], None]], ...] = (
            ("main", self._main), ("forge", self._forge), ("profile", self._profile_card),
            ("item", self._item), ("mounts", self._mount_list), ("skills", self._skill_page),
            ("pets", self._pet_page), ("tech", self._tech_pages),
            *((name, lambda name=name: self._bar(name)) for name in BAR),
        )
        try:
            for number, (name, visit) in enumerate(visits, 1):
                self._say("explore_at", number=number, total=len(visits))
                if not self._go_home():
                    self._note(f"{name}: not back on the main screen, so it ends here")
                    self._shot("lost")
                    self._say("explore_lost", EventLevel.WARNING)
                    break
                self._home()  # which sees to a mission first
                try:
                    visit()
                except _StillOpen:
                    self._note(f"{name}: a window did not close")
            else:
                self._go_home()
        except _Stopped:
            self._note("stopped")
        except DeviceError as error:
            self._note(f"device: {error}")
            self._say("device_error", EventLevel.ERROR, error=str(error))
        finally:
            self._pack()

    # Visits

    def _main(self) -> None:
        self._shot("main")

    def _forge(self) -> None:
        home = self._home_sight()
        if self._open("forge button", self._from_auto(home.auto, FORGE_PLACE)):
            self._shot("forge_window")

    def _profile_card(self) -> None:
        home = self._home_sight()
        unit = self._canvas_unit()
        near = self._from_auto(home.auto, INFO_PLACE)
        info = find_info(self._phone.screenshot(), near, int(INFO_WITHIN * unit), unit)
        if info is None:
            self._note("no info button found on the main screen")
        elif self._open("profile card", info):
            self._shot("profile_card")

    def _item(self) -> None:
        if self._open("worn weapon", self._from_auto(self._home_sight().auto, SLOT_PLACES["Weapon"])):
            self._shot("worn_item")
            self._clear(self._see(self._phone.screenshot()))

    def _mount_list(self) -> None:
        if self._open("mount", self._from_auto(self._home_sight().auto, MOUNT_PLACE)):
            self._shot("mounts")
            self._summon_info("mounts")

    def _skill_page(self) -> None:
        if self._hub("skills") is None:
            return
        lines = self._shot("skills")
        levels = [line for line in lines if SUMMON_LEVEL.match(line.text)]
        if levels and self._open("first skill", min(levels, key=lambda line: (line.top // 40, line.left)).center):
            self._shot("skill_window")
            self._shut()
        self._summon_info("skills")

    def _pet_page(self) -> None:
        if self._hub("pets") is None:
            return
        self._shot("pets")
        nest = self._nest()
        if nest is None:
            self._note("the lamps and eggs could not be read")
            return
        self._note(f"lamps {nest.lamps}")
        self._note(f"eggs {nest.eggs}")
        if nest.eggs and self._open("first egg of the list", nest.eggs[0].point):
            self._shot("egg_window")
            self._shut()
        running = next((lamp for lamp in nest.lamps if lamp.left is not None), None)
        if running is not None:
            text = next((line for line in self._lines() if read_span(line.text) and abs(line.center[0] - running.x) < 60), None)
            if text is not None:
                up = int(120 * self._canvas_unit())
                if self._open("hatching egg", (running.x, text.center[1] - up)):
                    self._shot("hatching_egg_window")
                    self._shut()
        self._summon_info("pets")

    def _tech_pages(self) -> None:
        menu = self._tech_menu()
        if menu is None:
            self._shot("tech_missed")
            return
        self._shot("tech_menu")
        for tree in TREES:
            menu = self._tech_menu()
            if menu is None or menu.menu is None or tree not in menu.menu:
                self._note(f"no way into {tree}")
                continue
            self._remember(f"tree {tree}", menu.menu[tree])
            if self._until(self._tap(menu.menu[tree]), lambda seen: seen.tree in (tree, SOME_TREE)) is None:
                self._shot(f"tech_{tree.lower()}_missed")
                continue
            self._explore_tree(tree, busy=tree in menu.running)

    def _explore_tree(self, tree: str, busy: bool) -> None:
        """The first node that is not finished, and the one that is researched or done."""
        frame, opened, found = self._to_the_top(), False, not busy
        for _ in range(MOST_TREE_PAGES):
            sight = self._look(frame)
            special = next(
                (line for line in self._lines(frame) if self._in_tree(line, frame)
                 and (read_span(line.text) or letters(line.text) in READY)), None,
            )
            if special is not None and not found:
                found = True
                self._shot(f"tech_{tree.lower()}_busy")
                if read_span(special.text):
                    self._node(tree, "busy", special.center)
            begun = next((label for label in sight.labels if label.level != MAX and self._is_whole(label.y, frame)), None)
            if begun is not None and not opened:
                opened = True
                self._shot(f"tech_{tree.lower()}")
                self._node(tree, "next", (begun.x, begun.y))
            if opened and found:
                return
            following = self._swipe(*SWIPE_ROWS, SWIPE_MS)
            moved = self._tech_eye.moved(frame, following)
            if moved is not None and moved <= STILL:
                return
            frame = following

    def _node(self, tree: str, which: str, words: tuple[int, int]) -> None:
        point = words[0], words[1] - int(NODE_ABOVE_LABEL * self._canvas_unit())
        if self._open(f"{which} node of {tree}", point):
            self._shot(f"tech_{tree.lower()}_{which}_window")
            self._shut()

    def _in_tree(self, line: TextLine, frame: np.ndarray) -> bool:
        width = frame.shape[1]
        return abs(line.center[0] - width / 2) < 0.3 * width and self._is_whole(line.center[1], frame)

    def _is_whole(self, y: int, frame: np.ndarray) -> bool:
        """The node above these words is in view as well."""
        return 0.24 * frame.shape[0] < y < 0.76 * frame.shape[0]

    def _bar(self, name: str) -> None:
        home = self._home_sight()
        if home.hub is None:
            self._note("the bottom bar was not found")
            return
        # Pages behind these are only looked at.
        self._remember(name, (int(BAR[name] * self._size[0]), home.hub[1]))
        self._tap(self._tapped[1])
        self._shot(name)

    # Moving about

    def _hub(self, tab: str):
        """Skills, Pets or Tech Tree, by its tab."""
        home = self._home_sight()
        if home.hub is None:
            self._note("the icon at the bottom was not found")
            return None
        self._remember("hub", home.hub)
        sight = self._wait(self._tap(home.hub), OPEN_TIMEOUT, lambda seen: seen.pets_tab is not None)
        line = next(
            (line for line in self._lines() if letters(line.text) == tab and line.center[1] > 0.8 * self._size[1]), None
        )
        if sight is None or line is None:
            self._shot(f"{tab}_missed")
            return None
        self._remember(f"tab {tab}", line.center)
        self._tap(line.center)
        self._settled()
        return sight

    def _summon_info(self, name: str) -> None:
        lines = self._lines()
        button = next((line for line in lines if "summon" in line.text.casefold()), None)
        if button is None:
            return
        level = next(
            (line for line in lines if line.left > button.right and 0 < line.top - button.top < 5 * button.height
             and (SUMMON_LEVEL.match(line.text) or MAXED.match(line.text))), None,
        )
        if level is None:
            self._note(f"no summon level found on {name}")
            return
        point = level.center[0], level.center[1] - int(INFO_ABOVE_LEVEL * self._canvas_unit())
        if self._open(f"summon info of {name}", point):
            self._shot(f"{name}_summon_info")
            self._shut()

    def _open(self, what: str, point: tuple[int, int]) -> bool:
        """Tap, and see whether anything came of it."""
        before = self._settled()
        self._remember(what, point)
        self._tap(point)
        if not self._eye.same_picture(before, self._settled()):
            return True
        self._note(f"{what}: nothing opened")
        return False

    def _shut(self) -> None:
        """Close a window that lies over a page, and only that."""
        for _ in range(3):
            frame = self._settled()
            if not is_covered(frame) or self._see(frame).auto is not None:
                return
            point = find_close(frame, int(0.3 * frame.shape[0]))
            if point is None:
                self._note("no red X on this window, tapping beside it")
                point = frame.shape[1] // 2, int(0.03 * frame.shape[0])
            self._tap(point)
            deadline = self._now() + CLOSE_TIMEOUT
            while self._now() < deadline and is_covered(self._fresh()):
                pass
        if is_covered(self._settled()):
            self._shot("does_not_close")
            raise _StillOpen

    def _home_sight(self):
        sight = self._see(self._phone.screenshot())
        if sight.auto is None:
            raise _StillOpen
        return sight

    # Writing down

    def _lines(self, frame: np.ndarray | None = None) -> list[TextLine]:
        return self._ocr.read(self._fresh() if frame is None else frame)

    def _remember(self, what: str, point: tuple[int, int]) -> None:
        self._tapped = what, (int(point[0]), int(point[1]))

    def _note(self, text: str) -> None:
        self._log.append({"note": text})

    def _shot(self, name: str) -> list[TextLine]:
        frame = self._settled()
        lines = self._lines(frame)
        shots = sum("file" in entry for entry in self._log)
        file = f"{shots + 1:02d}_{re.sub(r'[^a-z0-9_]', '', name)}.jpg"
        (self._folder / file).write_bytes(
            cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, QUALITY])[1].tobytes()
        )
        self._log.append({
            "file": file, "size": [frame.shape[1], frame.shape[0]],
            "after_tapping": None if self._tapped is None else [self._tapped[0], *self._tapped[1]],
            "words": [[line.text, line.left, line.top, line.right, line.bottom] for line in lines],
        })
        return lines

    def _pack(self) -> None:
        shots = sum("file" in entry for entry in self._log)
        content = {"app": __version__, "screens": self._log}
        (self._folder / "log.json").write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
        path = shutil.make_archive(str(self._folder), "zip", self._folder)
        shutil.rmtree(self._folder, ignore_errors=True)
        for old in sorted(self._directory.glob("ForgeMaster-screens-*.zip"))[:-KEPT]:
            old.unlink(missing_ok=True)
        self._say("explore_done", EventLevel.ACTION, count=shots, name=Path(path).name)
