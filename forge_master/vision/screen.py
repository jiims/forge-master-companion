from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Mapping, Sequence

import cv2
import numpy as np

from forge_master.domain.item import MAX_SUBSTATS_PER_ITEM, Item, Substat
from forge_master.domain.matching import StatMatcher, parse_main_stat
from forge_master.game.items import expected_substats, find_item
from forge_master.game.units import find_unit
from forge_master.vision.buttons import ButtonSet, find_buttons
from forge_master.vision.lexicon import contains_term, is_term
from forge_master.vision.ocr import OcrEngine, TextLine
from forge_master.vision.pile import find_pile

CROP_TOP_RATIO = 0.40
# Substat text is around 45 px tall on a 1080-wide frame, so working at well under half of
# that still leaves the recogniser more than it needs and costs a fifth of the pixels.
OCR_TARGET_WIDTH = 480
# For a second opinion on a popup, when a digit or a missing line matters.
DETAIL_TARGET_WIDTH = 960
AUTO_BUTTON_MIN_X_RATIO = 0.70
AUTO_BUTTON_OFFSET_RATIO = 0.176
CONFIRM_BUTTON_MAX_Y_RATIO = 0.76
BUTTON_MARGIN_RATIO = 0.06
SAME_ROW_RATIO = 0.03
FILTER_LABELS_FOR_DIALOG = 3
# "[Multiverse] Mobius Ring", with either bracket allowed to come back as something else.
NAME_PATTERN = re.compile(r"^\s*(?:[\[(\{].{3,}|[^\W\d].{2,20}[\])}]\s*\w.*)$")


class ScreenState(Enum):
    MAIN = "main"
    AUTO_FORGE_DIALOG = "auto_forge_dialog"
    ITEM_POPUP = "item_popup"
    SELL_CONFIRM = "sell_confirm"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Observation:
    state: ScreenState
    targets: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    equipped: Item | None = None
    candidate: Item | None = None
    lines: tuple[TextLine, ...] = ()

    def target(self, name: str) -> tuple[int, int]:
        try:
            return self.targets[name]
        except KeyError as error:
            raise LookupError(f"{name!r} is not visible on the current screen") from error

    @property
    def text(self) -> str:
        return " | ".join(line.text for line in self.lines)


class ScreenReader:
    """Reads the game screen. The game has to be in English."""

    def __init__(self, ocr: OcrEngine, matcher: StatMatcher) -> None:
        self._ocr = ocr
        self._matcher = matcher

    def _find(self, lines: Sequence[TextLine], term: str, minimum_x: int | None = None):
        for line in lines:
            if not is_term(line.text, term):
                continue
            if minimum_x is not None and line.center[0] < minimum_x:
                continue
            return line
        return None

    def _contains(self, lines: Sequence[TextLine], term: str) -> bool:
        return any(contains_term(line.text, term) for line in lines)

    def analyze(
        self, frame: np.ndarray, read_text: bool = True, detail: bool = False
    ) -> Observation:
        height, width = frame.shape[:2]
        origin = int(height * CROP_TOP_RATIO)
        region, scale = _prepare(frame, origin, DETAIL_TARGET_WIDTH if detail else OCR_TARGET_WIDTH)
        buttons = find_buttons(region)

        if buttons.is_pair:
            observation = self._read_popup(region, buttons, scale, origin, height, read_text)
            if read_text and not detail and _deserves_a_closer_look(observation):
                closer = self.analyze(frame, detail=True)
                if closer.candidate is not None or closer.state is not observation.state:
                    return closer
            return observation
        if not read_text:
            return Observation(ScreenState.UNKNOWN)

        lines = self._read_lines(region, scale, origin)
        observation = self._read_navigation(region, buttons, lines, scale, origin, width)
        if observation.state is ScreenState.MAIN:
            pile = find_pile(frame, observation.target("auto"))
            if pile is not None:
                return replace(observation, targets={**observation.targets, "pile": pile})
        return observation

    def _read_popup(
        self,
        region: np.ndarray,
        buttons: ButtonSet,
        scale: float,
        origin: int,
        height: int,
        read_text: bool,
    ) -> Observation:
        red = _restore(buttons.red, scale, origin)
        blue = _restore(buttons.blue, scale, origin)
        targets = {"sell": red, "equip": blue}
        if not _side_by_side(red, blue, height):
            # Skip and Cancel under a running research, for one, stand the other way around.
            return Observation(ScreenState.UNKNOWN, lines=self._read_lines(region, scale, origin) if read_text else ())
        if not read_text:
            return Observation(ScreenState.ITEM_POPUP, targets)

        lines = self._read_lines(_above_buttons(region, buttons), scale, origin)
        # The popup stays visible, dimmed, behind the confirmation, so the question comes first.
        # Where the buttons sit says nothing certain: it changes with the shape of the screen.
        if self._contains(lines, "sure") or self._find(lines, "confirm") is not None:
            targets = {"confirm": red}
            cancel = self._find(lines, "cancel")
            if cancel is not None and abs(cancel.center[1] - blue[1]) < height * SAME_ROW_RATIO:
                targets["cancel"] = blue
            return Observation(ScreenState.SELL_CONFIRM, targets, lines=lines)
        # The card of a pet, a mount or a skin has a red and a blue button as well, and its red
        # one takes the thing off.
        if any(self._find(lines, term) for term in ("upgrade", "remove")) or any(
            NAME_PATTERN.match(line.text) and find_unit(line.text) for line in lines
        ):
            return Observation(ScreenState.UNKNOWN, lines=lines)
        equipped, candidate = self._read_items(lines)
        if candidate is None and red[1] < height * CONFIRM_BUTTON_MAX_Y_RATIO:
            return Observation(ScreenState.UNKNOWN, lines=lines)
        return Observation(ScreenState.ITEM_POPUP, targets, equipped, candidate, lines)

    def _read_navigation(
        self,
        region: np.ndarray,
        buttons: ButtonSet,
        lines: Sequence[TextLine],
        scale: float,
        origin: int,
        width: int,
    ) -> Observation:
        lines = tuple(lines)
        if self._looks_like_auto_forge_dialog(lines):
            start = self._locate_start_button(buttons, lines, scale, origin)
            if start is not None:
                return Observation(ScreenState.AUTO_FORGE_DIALOG, {"start": start}, lines=lines)

        auto = self._find(lines, "auto", minimum_x=int(width * AUTO_BUTTON_MIN_X_RATIO))
        if auto is not None:
            return Observation(ScreenState.MAIN, {"auto": auto.center}, lines=lines)

        forge = self._find(lines, "forge")
        if forge is not None:
            x, y = forge.center
            return Observation(
                ScreenState.MAIN, {"auto": (x + int(width * AUTO_BUTTON_OFFSET_RATIO), y)}, lines=lines
            )

        return Observation(ScreenState.UNKNOWN, lines=lines)

    def _read_lines(self, region: np.ndarray, scale: float, origin: int) -> tuple[TextLine, ...]:
        return tuple(line.restore(scale, origin) for line in self._ocr.read(region))

    def _looks_like_auto_forge_dialog(self, lines: Sequence[TextLine]) -> bool:
        if self._find(lines, "start") is not None:
            return True
        if self._contains(lines, "hammers"):
            return True
        labels = sum(
            1
            for line in lines
            if "%" not in line.text and self._matcher.match(line.text) is not None
        )
        return labels >= FILTER_LABELS_FOR_DIALOG

    def _locate_start_button(
        self, buttons: ButtonSet, lines: Sequence[TextLine], scale: float, origin: int
    ) -> tuple[int, int] | None:
        if buttons.blue is not None:
            return _restore(buttons.blue, scale, origin)
        start = self._find(lines, "start")
        return start.center if start is not None else None

    def _read_items(self, lines: Sequence[TextLine]) -> tuple[Item | None, Item | None]:
        """(equipped, candidate), split where the popup splits them: at each item's own header.

        Counting substats instead would only work while every item has exactly two. Early ages
        roll one or none, and the two items on screen need not be of the same age.
        """
        headers = self._find_headers(lines)
        if not 1 <= len(headers) <= 2:
            return None, None

        ends = [header.top for header in headers[1:]] + [None]
        items = [self._build_item(header, end, lines) for header, end in zip(headers, ends)]
        if len(items) == 2:
            return _cross_check(*items)
        if self._find(lines, "equipped") is not None:
            # The popup shows an item that is worn, so there have to be two headers.
            return None, None
        return None, items[0]

    def _find_headers(self, lines: Sequence[TextLine]) -> list[TextLine]:
        """Item names, by their brackets, or failing that by the main stat printed below them."""
        named = [line for line in lines if NAME_PATTERN.match(line.text)]
        mains = [line for line in lines if parse_main_stat(line.text, self._matcher) is not None]
        # A weapon with a shield prints two, one right below the other.
        mains = [
            main
            for main in mains
            if not any(
                0 < main.top - other.top < main.height * 2
                and abs(main.left - other.left) < main.height
                for other in mains
            )
        ]
        if len(named) >= len(mains):
            return named
        headers = []
        for main in mains:
            above = [
                line
                for line in lines
                if line.bottom <= main.top + main.height // 2
                and main.top - line.top < main.height * 3
                and abs(line.left - main.left) < main.height
            ]
            if not above:
                return named
            headers.append(max(above, key=lambda line: line.top))
        return headers

    def _build_item(self, header: TextLine, end: int | None, lines: Sequence[TextLine]) -> Item:
        block = [line for line in lines if line.top > header.top and (end is None or line.top < end)]
        substats: list[Substat] = []
        main = {"damage": 0.0, "health": 0.0}
        ranged, complete = False, True
        for line in block:
            if "%" in line.text:
                substat = self._matcher.parse_substat(line.text)
                if substat is None:
                    complete = False
                else:
                    substats.append(substat)
                continue
            parsed = parse_main_stat(line.text, self._matcher)
            if parsed is not None and not main[parsed[0]]:
                main[parsed[0]] = parsed[1]
                ranged = ranged or self._contains([line], "ranged")
        info = find_item(header.text)
        if info is not None and info.has_shield and not all(main.values()):
            complete = False
        ranged = ranged or info is not None and info.is_ranged
        return Item(header.text, tuple(substats), ranged, main["damage"], main["health"], complete)


def _cross_check(equipped: Item, candidate: Item) -> tuple[Item, Item]:
    """Mark an item incomplete when it shows fewer substats than its age is known to roll."""
    ages = [find_item(item.name) for item in (equipped, candidate)]
    # An item with more substats than its age rolls comes from an ascended forge, and
    # everything forged after that rolls the full number.
    ascended = any(
        info is not None and len(item.substats) > expected_substats(info.age_index, False)
        for item, info in zip((equipped, candidate), ages)
    )
    checked = []
    for item, info, may_be_ascended in zip((equipped, candidate), ages, (False, ascended)):
        if info is not None and len(item.substats) < expected_substats(
            info.age_index, may_be_ascended
        ):
            item = replace(item, complete=False)
        checked.append(item)
    return checked[0], checked[1]


def _deserves_a_closer_look(observation: Observation) -> bool:
    """A missing substat looks the same as one that OCR dropped, until it is read again."""
    if observation.state is not ScreenState.ITEM_POPUP:
        return False
    return observation.candidate is None or any(
        item is not None
        and (not item.is_readable or len(item.substats) < MAX_SUBSTATS_PER_ITEM)
        for item in (observation.equipped, observation.candidate)
    )


def _side_by_side(red: tuple[int, int], blue: tuple[int, int], height: int) -> bool:
    """The way Sell and Equip stand, and what confirms a sale and what does not."""
    return red[0] < blue[0] and abs(red[1] - blue[1]) < height * SAME_ROW_RATIO


def _above_buttons(region: np.ndarray, buttons: ButtonSet) -> np.ndarray:
    """The popup says everything it has to say above its own buttons.

    What is underneath them is the game's chat overlay: several of the longest lines on screen,
    recognised in full, every single time an item is judged.
    """
    cut = buttons.red[1] + int(region.shape[0] * BUTTON_MARGIN_RATIO)
    return region[: max(1, min(region.shape[0], cut))]


def _prepare(frame: np.ndarray, origin: int, target_width: int) -> tuple[np.ndarray, float]:
    region = frame[origin:, :]
    scale = min(1.0, target_width / frame.shape[1])
    if scale < 1.0:
        region = cv2.resize(region, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return region, scale


def _restore(point: tuple[int, int], scale: float, origin: int) -> tuple[int, int]:
    return int(point[0] / scale), int(point[1] / scale) + origin


