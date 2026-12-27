"""One rarity of eggs alone, for the achievements that count them."""

from __future__ import annotations

import cv2
import numpy as np
import pytest
from test_chores import ChoreGame, a_player, a_round, keeper_of, keys, ocr, pictures, put, real  # noqa: F401 - fixtures

from forge_master.bot.chores import Wishes
from forge_master.domain.progress import Progress
from forge_master.ui import app
from forge_master.vision.hatchery import HatcheryReader

SHOWN = ["Ultimate"] * 2 + ["Legendary"] * 2 + ["Epic"] * 4 + ["Rare"] * 2 + ["Common"] * 2


def full(rarity):
    """The window that a player sent, with every place taken."""
    piece = cv2.imread(f"tests/data/real_egg_full_{rarity.lower()}.png")
    return put(real("egg_window"), piece, *((77, 533) if rarity == "Common" else (121, 553)))


def startable(rarity):
    frame = full(rarity)
    frame[785:813, 250:515] = 255
    part = frame[813:950, 250:515]
    part[np.abs(part.astype(int) - 163).max(axis=2) < 25] = (255, 96, 0)
    return frame


class Eggs(ChoreGame):
    """Says what egg its window is about, which can be ``mistaken`` for one of another colour."""

    taken = False
    mistaken = None
    gone = ()

    def page(self):
        if self.at == "egg":
            rarity = self.mistaken or SHOWN[self.chosen]
            if rarity in ("Common", "Rare"):
                return full(rarity) if self.taken else startable(rarity)
        frame = super().page()
        if self.at == "pets":
            for index, rarity in enumerate(SHOWN):
                if rarity in self.gone:
                    y, x = 258 + 116 * (index // 5), 150 + 116 * (index % 5)
                    frame[y - 55 : y + 60, x - 55 : x + 55] = 255
        return frame


def played(monkeypatch, ocr, pictures, only, **changes):  # noqa: F811
    game = Eggs(pictures, a_player(1), [None, "1d 5h"], running=("Power", "1d 5h"))
    for name, value in changes.items():
        setattr(game, name, value)
    keeper, heard = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True, only_eggs=only))
    a_round(keeper, game)
    assert game.at == "main"
    return game, keys(heard)


@pytest.mark.parametrize("only, index", [("Rare", 8), ("Common", 10), ("", 0)])
def test_only_the_rarity_that_was_chosen_is_started(monkeypatch, ocr, pictures, only, index) -> None:  # noqa: F811
    game, heard = played(monkeypatch, ocr, pictures, only)
    assert game.log == [("egg", index)] and "chores_egg_started" in heard


def test_without_such_eggs_the_place_stays_empty(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    game, heard = played(monkeypatch, ocr, pictures, "Rare", gone=("Rare",))
    assert not game.log and "chores_no_such_eggs" in heard and "chores_egg_not_started" not in heard


def test_the_window_has_to_name_that_rarity(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    game, _ = played(monkeypatch, ocr, pictures, "Rare", mistaken="Common")
    assert not game.log


def test_what_hatches_already_is_opened_whatever_it_is(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    game = Eggs(pictures, a_player(1), ["Hatched", "1d 5h"], running=("Power", "1d 5h"))
    keeper, _ = keeper_of(monkeypatch, ocr, game, Wishes(eggs=True, only_eggs="Common"))
    a_round(keeper, game)
    assert game.log == ["opened", ("egg", 10)]


def test_when_every_place_is_taken_the_window_is_just_closed(monkeypatch, ocr, pictures) -> None:  # noqa: F811
    reader = HatcheryReader(ocr)
    for rarity in ("Common", "Rare"):
        seen = reader.window(full(rarity), "egg")
        assert seen.full and seen.rarity == rarity and seen.start is None and seen.close is not None
        free = reader.window(startable(rarity), "egg")
        assert not free.full and free.rarity == rarity and free.start is not None
    game, heard = played(monkeypatch, ocr, pictures, "Common", taken=True)
    assert not game.log and "chores_eggs_full" in heard
    assert not {"chores_unknown_window", "chores_egg_not_started"} & set(heard)


def test_the_choice_is_kept_and_goes_to_every_run(window, monkeypatch) -> None:
    started = []
    monkeypatch.setattr(window, "_restart_idle", lambda: started.append(window._wishes().only_eggs))
    page = window._timers_page
    assert page.only_eggs == "" == window._wishes().only_eggs
    page._eggs.setCurrentIndex(2)
    assert not started and window._go_live().wishes.only_eggs == "Rare"
    page._chores["eggs"].setChecked(True)
    page._eggs.setCurrentIndex(1)
    assert started == ["Rare", "Common"]
    window._save_progress()
    window._progress = Progress.load(app.PROGRESS_PATH)
    page.load_eggs("")
    window._show_loaded()
    assert page.only_eggs == "Common" and Progress.from_dict({"only_eggs": "Epic"}).only_eggs == ""
