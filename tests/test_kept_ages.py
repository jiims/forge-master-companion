"""The game sells the ages that Auto Forge does not keep, so the odds are only compared with the others."""

from __future__ import annotations


import cv2
import numpy as np
import pytest
from test_ui_extras import decided

from forge_master.bot.runner import BotEvent, BotRunner, EventLevel
from forge_master.domain.item import Item
from forge_master.domain.session import Tally
from forge_master.game.items import AGES
from forge_master.vision.keep import KeepReader
from forge_master.vision.ocr import OcrEngine

MODERN, SPACE, INTERSTELLAR, MULTIVERSE = 3, 4, 5, 6


@pytest.fixture(scope="module")
def reader():
    return KeepReader(OcrEngine())


def window_with(*untick, tick=(), size=(1080, 1920)):
    """The window that a player sent, on a whole screen, with other ticks."""
    piece = cv2.imread("tests/data/real_auto_forge_keep.png")
    empty, full = piece[122:154, 14:48].copy(), piece[179:211, 14:48].copy()
    for row, box in [(row, empty) for row in untick] + [(row, full) for row in tick]:
        top = 122 + 57 * row
        piece[top : top + 32, 14:48] = box
    width, height = size
    frame = np.full((round(765 * height / width), 765, 3), 12, np.uint8)
    top = int(0.3 * len(frame))
    frame[top : top + len(piece), 99 : 99 + piece.shape[1]] = piece
    return cv2.resize(frame, size)


@pytest.mark.parametrize("size", [(1080, 1920), (1080, 2340), (720, 1280)])
def test_the_ticks_are_read(reader, size) -> None:
    assert reader.filtered(window_with(size=size)) == {MODERN}
    assert reader.filtered(window_with(1, 2, size=size)) == {MODERN, SPACE, INTERSTELLAR}
    assert reader.filtered(window_with(tick=(0,), size=size)) == frozenset()


def test_what_is_no_such_window_says_nothing(reader) -> None:
    assert reader.filtered(np.full((1920, 1080, 3), 30, np.uint8)) is None
    covered = window_with()
    covered[700:780, 150:240] = 255  # a box that cannot be made out
    assert reader.filtered(covered) is None


def test_the_helper_says_so_when_it_changes(reader) -> None:
    heard = []
    runner = BotRunner(None, None, None, listener=heard.append, keep=reader)
    for frame in (window_with(), window_with(), np.zeros((1920, 1080, 3), np.uint8), window_with(tick=(0,))):
        runner._read_filter(frame)
    assert [(event.key, event.params["filtered"]) for event in heard] == [
        ("ages_kept", {MODERN}), ("all_ages_kept", frozenset()),
    ]
    assert heard[0].params["ages"] == "Modern"


def cells(page, age):
    table = page._drops
    row = next(row for row in range(table.rowCount()) if table.item(row, 0).text() == age)
    return [table.item(row, column).text() for column in range(1, 5)]


def test_the_numbers_of_the_report_that_was_wrong(window) -> None:
    tally = Tally()
    for age, count in ((SPACE, 652), (INTERSTELLAR, 42), (MULTIVERSE, 5)):
        for _ in range(count):
            tally.drop(18, age, frozenset({MODERN}))
    page = window._report_page
    page.show_tallies(tally, tally)
    assert cells(page, "Modern") == ["not kept", "-", "65.8%", "-"]
    assert cells(page, "Space") == ["652", "31.9%", "32%", "653"]
    assert cells(page, "Interstellar") == ["42", "2.06%", "2%", "40.8"]
    assert cells(page, "Multiverse")[::3] == ["5", "5.1"]


def test_each_item_goes_by_the_ticks_of_its_own_time() -> None:
    tally = Tally()
    for _ in range(100):  # all kept: a hundred hammers
        tally.drop(18, MODERN, frozenset())
    for _ in range(9):  # only Multiverse: 3600 hammers
        tally.drop(18, MULTIVERSE, frozenset({MODERN, SPACE, INTERSTELLAR}))
    tally.drop(18, SPACE)  # from before the ticks were read
    seen = tally.compared()
    assert seen.promised[MODERN] == pytest.approx(65.75, abs=0.1) and seen.rates[MODERN] == pytest.approx(1.0)
    assert seen.promised[MULTIVERSE] == pytest.approx(9.25, abs=0.01)
    assert seen.odds[MULTIVERSE] == pytest.approx(0.0025) and seen.odds[SPACE] == pytest.approx(0.32)
    assert seen.left_out == 1 and SPACE not in seen.dropped


def test_the_window_counts_with_the_ticks_and_believes_its_eyes(window) -> None:
    window._progress.forge_level = 18
    items = [Item(name, ()) for name in ("Ray Gun", "Ray Gun")]
    assert window._report_page._note.text()
    window._on_event(decided(items[0]))
    assert "started a forge batch" in window._report_page._note.text()
    window._on_event(BotEvent(EventLevel.INFO, "ages_kept", {"ages": "x", "filtered": frozenset(range(len(AGES)))}))
    window._on_event(BotEvent(EventLevel.WARNING, "none"))
    window._on_event(decided(Item("Space Pistol", ())))
    level, filtered = list(window._session.drops)[-1]
    assert level == 18 and SPACE not in filtered and MODERN in filtered
    assert window._progress.filtered_ages == filtered
    assert "1 items" in window._report_page._note.text()
