"""The whole helper but the cable: real screenshots of the game in, real OCR, taps out.

The popups are put together from recorded item panels, so every pixel the reader sees was drawn
by the game. Taps only count where the game's own buttons are.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from forge_master.bot import runner as runner_module
from forge_master.bot.runner import BotRunner, BotSettings
from forge_master.device.adb import Device
from forge_master.domain.decision import DecisionEngine
from forge_master.domain.matching import StatMatcher
from forge_master.domain.profile import Profile
from forge_master.domain.stats import StatCatalog
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.screen import ScreenReader

CAPTURES = Path(__file__).resolve().parents[1] / "captures"
PANEL_TOPS = {"worn": 625, "offered": 796}
PANEL_HEIGHT, PANEL_SIDES = 150, (72, 522)
SELL, EQUIP = (80, 988, 280, 1080), (312, 988, 510, 1080)
CONFIRM = (82, 878, 280, 972)
FRONT_CARD = (183, 980, 272, 1070)


def load(name: str):
    image = cv2.imread(str(CAPTURES / f"{name}.jpg"))
    assert image is not None, name
    return image


@pytest.fixture(scope="module")
def screens():
    rings, weapons = load("en_screen_item_popup"), load("en_screen_item_popup_ranged")

    def panel(image, place):
        top = PANEL_TOPS[place]
        return image[top : top + PANEL_HEIGHT, slice(*PANEL_SIDES)].copy()

    return SimpleNamespace(
        popup=rings,
        main=load("en_screen_main"),
        confirm=load("en_screen_sell_confirm"),
        panels={
            "Mobius Ring": panel(rings, "worn"),  # double 18.4, attack speed 39.5
            "Rarium Ring": panel(rings, "offered"),  # double 17.3, lifesteal 7.93
            "Ray Gun": panel(weapons, "worn"),  # double 19, critical chance 7.86
            "Isobaric Cutter": panel(weapons, "offered"),  # lifesteal 7.4, critical chance 12
        },
    )


@pytest.fixture(scope="module")
def reader():
    return ScreenReader(OcrEngine(), StatMatcher(StatCatalog.load()))


class Phone:
    def __init__(self, screens, clock, worn, queue, lag, asks=()):
        self.screens, self.clock, self.lag = screens, clock, lag
        self.worn, self.queue, self.asks = worn, list(queue), set(asks)
        self.equipped, self.sold = [], []
        self.opened = self.asking = False
        self.old, self.changes_at = None, 0.0

    def ensure_device(self):
        return Device("phone", "Phone")

    def draw(self):
        if not self.opened or not self.queue:
            return self.screens.main
        if self.asking:
            return self.screens.confirm
        frame = self.screens.popup.copy()
        for place, item in (("worn", self.worn), ("offered", self.queue[0])):
            top = PANEL_TOPS[place]
            frame[top : top + PANEL_HEIGHT, slice(*PANEL_SIDES)] = self.screens.panels[item]
        return frame

    def screenshot(self):
        frame = self.old if self.clock.now < self.changes_at else self.draw()
        self.clock.now += 0.4
        return frame.copy()

    def tap_and_capture(self, x, y, settle=0.0):
        old = self.draw()

        def hits(box):
            return box[0] <= x <= box[2] and box[1] <= y <= box[3]

        if not self.opened:
            self.opened = hits(FRONT_CARD)
        elif self.asking:
            if hits(CONFIRM):
                self.asking = False
                self.sold.append(self.queue.pop(0))
        elif hits(SELL):
            if self.queue[0] in self.asks:
                self.asking = True
                self.asks.discard(self.queue[0])
            else:
                self.sold.append(self.queue.pop(0))
        elif hits(EQUIP):
            self.equipped.append(self.queue[0])
            self.worn, self.queue[0] = self.queue[0], self.worn
        self.old, self.changes_at = old, self.clock.now + self.lag
        self.clock.now += settle
        return self.screenshot()


@pytest.mark.parametrize("lag", [0.0, 0.6, 1.5])
def test_a_pile_of_real_items(monkeypatch, screens, reader, lag) -> None:
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(runner_module, "time", SimpleNamespace(monotonic=lambda: clock.now))
    phone = Phone(
        screens, clock, "Rarium Ring", ["Mobius Ring", "Isobaric Cutter", "Ray Gun"], lag,
        asks=["Isobaric Cutter"],
    )
    events = []
    profile = Profile(frozenset({"double_chance", "attack_speed"}), 90.0)
    bot = BotRunner(
        phone, reader, DecisionEngine(StatCatalog.load(), profile), BotSettings(), events.append
    )

    def sleep(seconds: float) -> None:
        clock.now += seconds
        if not phone.queue:
            bot.stop()

    bot._sleep = sleep
    monkeypatch.setattr(bot, "_emit", _stop_after(bot, bot._emit, 60))
    bot.run()

    keys = [event.key for event in events]
    assert phone.equipped == ["Mobius Ring"], keys
    assert phone.sold == ["Rarium Ring", "Isobaric Cutter", "Ray Gun"], keys
    assert keys.count("opening_pile") == 1
    assert keys.count("confirming_sale") == 1


def _stop_after(bot, emit, limit):
    count = 0

    def counted(*arguments, **parameters):
        nonlocal count
        count += 1
        if count > limit:
            bot.stop()
        emit(*arguments, **parameters)

    return counted


@pytest.mark.parametrize("width", [720, 860])
def test_the_popup_of_a_weapon_with_a_shield(reader, width):
    """Two main stats on one item, on a popup from a real game."""
    popup = cv2.imread(str(CAPTURES.parent / "tests" / "data" / "popup_shield.png"))
    popup = cv2.resize(popup, None, fx=width / popup.shape[1], fy=width / popup.shape[1])
    left, top = (1080 - width) // 2, 1650 - popup.shape[0]
    frame = np.full((1920, 1080, 3), 40, np.uint8)
    frame[top : top + popup.shape[0], left : left + width] = popup
    observation = reader.analyze(frame)
    worn, offered = observation.equipped, observation.candidate
    assert worn.is_readable and offered.is_readable
    assert (worn.damage, worn.health, worn.ranged_marked) == (453e3, 0, True)
    assert (offered.damage, offered.health, offered.ranged_marked) == (392e3, 1.96e6, False)
    assert {s.stat_id: s.value for s in worn.substats} == {"skill_cooldown": -1.25, "critical_damage": 59.8}
    assert {s.stat_id: s.value for s in offered.substats} == {"lifesteal": 11.6, "attack_speed": 18.4}


def test_what_was_read_before_is_not_read_again_and_nothing_old_passes_for_new(screens) -> None:
    ocr = OcrEngine()
    popup = screens.popup[600:, :]
    first = ocr.read(popup)
    recogniser, asked = ocr._engine.recognise, []
    inner = recogniser._recogniser
    recogniser._recogniser = lambda images: asked.append(len(images)) or inner(images)
    assert ocr.read(popup) == first and not asked

    changed = popup.copy()
    changed[-1, -1] ^= 1  # another picture with the same text
    assert [line.text for line in ocr.read(changed)] == [line.text for line in first] and not asked

    line = next(line for line in first if "%" in line.text)
    x = line.left + line.height
    changed[line.top : line.bottom, x : x + line.height] = changed[line.top, line.left - 4]
    other = ocr.read(changed)
    assert asked and [entry.text for entry in other] == [entry.text for entry in OcrEngine().read(changed)]
    assert line.text not in [entry.text for entry in other]
