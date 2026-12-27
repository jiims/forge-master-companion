"""The colours of the rolls, and the Skills page of a player."""

from __future__ import annotations

import cv2
import pytest
from PySide6.QtGui import QColor

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import Scanned, StockSeen
from forge_master.domain.card import Card
from forge_master.domain.decision import Decision, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.domain.swaps import Swap
from forge_master.game.advisor import Advice, Plan, Step
from forge_master.game.skills import BY_ID, Skill
from forge_master.game.tech import NODES, bonuses
from forge_master.ui import app, rolls, theme
from forge_master.vision.card import CardReader, Stock, WornSkill
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.profile_card import ProfileCardReader
from forge_master.vision.skill_icons import find_skill_icon

CATALOG = StatCatalog.load()
WORN = tuple(
    WornSkill("Legendary", level, skill) for skill, level in (("Bomb", 17), ("Meteorite", 14), ("Morale", 13))
)


@pytest.mark.parametrize("look", [theme.LIGHT, theme.DARK])
def test_the_colours_run_from_red_to_green_and_can_be_read(look) -> None:
    hues = [QColor(look.shade(value)).hue() for value in range(0, 101, 10)]
    hues = [hue - 360 if hue > 300 else hue for hue in hues]
    assert hues == sorted(hues) and hues[0] < 20 and hues[-1] > 120
    ground = theme.INK if look.dark else look.card
    assert all(theme.contrast(look.shade(value), ground) >= 4.5 for value in range(0, 101, 5))


def test_what_the_build_has_no_use_for_is_red() -> None:
    best = Substat("block_chance", CATALOG.get("block_chance").max_value)
    assert rolls.share(best, CATALOG, {"lifesteal"}) == 0
    assert rolls.share(best, CATALOG, ()) == 100


@pytest.mark.parametrize("name", ["real_skills.png", "tab_skills_open.png", "real_skills_full.jpg"])
@pytest.mark.parametrize("scale", [1.0, 1.41])
def test_the_skills_page_tells_the_star_and_the_worn_skills(name, scale) -> None:
    frame = cv2.imread(f"tests/data/{name}")
    frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    stock = CardReader(OcrEngine(), StatMatcher(CATALOG)).look(frame).stock
    assert (stock.kind, stock.level, stock.stars) == ("skill", 40, 1)
    assert stock.worn == WORN


@pytest.mark.parametrize("scale", [0.7, 1.0, 1.3])
def test_a_popup_that_prints_one_hit_of_several_needs_the_level_on_the_icon(scale) -> None:
    frame = cv2.imread("tests/data/real_skill_window.jpg")
    popup = ProfileCardReader(OcrEngine(), CATALOG).skill(cv2.resize(frame, None, fx=scale, fy=scale))
    assert popup.skill == Skill("Shuriken", 5 * 30_100)


def test_every_drawing_in_the_list_is_told_apart() -> None:
    frame = cv2.imread("tests/data/real_skills_full.jpg")
    places = {
        "Meat": (206, 263), "Arrows": (371, 263), "Shout": (536, 263), "Shuriken": (700, 263), "Berserk": (865, 263),
        "CannonBarrage": (206, 453), "Thorns": (371, 453), "Buff": (536, 453), "RainOfArrows": (700, 453),
    }
    for skill, (x, y) in places.items():
        assert find_skill_icon(frame[y - 52 : y + 52, x - 52 : x + 52], BY_ID[skill].rarity, 1) == skill


def test_the_skills_page_fills_in_my_skills(window) -> None:
    window._tech_page.take_scan("SkillsPetTech", {
        node.id: 5 for node in list(n for n in NODES["SkillsPetTech"].values() if n.type == "SkillDamage")[:1]
    })
    window._on_scan_event(StockSeen(Stock("skill", 87_700, level=40, stars=1, worn=WORN)))
    bomb, meteorite, morale = window._build_page.skills
    assert [s.id for s in (bomb, meteorite, morale)] == ["Bomb", "Meteorite", "Morale"]
    tech = bonuses(window._tech_page.levels)["SkillDamage"]
    assert morale.damage == pytest.approx(50 * BY_ID["Morale"].damage[12] * (1 + tech), rel=0.01)
    # What its popup printed is exact, and stays for as long as the level fits.
    exact = (bomb, meteorite, Skill("Morale", 10.1e6, 81.1e6))
    window._build_page.set_skills(exact)
    window._on_scan_event(StockSeen(Stock("skill", 87_700, level=40, stars=1, worn=WORN)))
    assert window._build_page.skills[2] == exact[2]


def test_the_advice_puts_its_swaps_on_the_equip_helper(window) -> None:
    step = Step("Body", "block_chance", "critical_chance", 9.0, 1.1)
    window._progress.advice = Advice(True, None, Plan(1.0, (step,)), Plan(0.5, ()), {"block_chance": 1, "lifesteal": 5})
    body = Swap("Body", "block_chance", "critical_chance")
    window._choose_advice(window._progress.advice.wanted())
    assert window._current_profile().swaps == (body,)
    chip = window._swaps[body]
    assert "Block Chance" in chip.text() and not chip.text().endswith("✓")
    worn = Card("item", "HoloArmor", "Multiverse", (Substat("critical_chance", 9.0),), 0, 9e6, "Body", True)
    window._on_scan_event(Scanned(worn))
    assert chip.text().endswith("✓")
    chip.setChecked(False)
    assert window._current_profile().swaps == ()
    chip.setChecked(True)
    window._store_profile()
    again = app.MainWindow()
    try:
        assert again._current_profile().swaps == (body,)
        why = again._why(Decision(Verdict.SELL, RejectionReason.NOT_THE_SWAP, swap=body))
        assert why == "Body waits for Critical Chance instead of Block Chance"
    finally:
        again.close()
    window._choose_target(frozenset({"lifesteal"}))  # a preset is another plan
    assert window._current_profile().swaps == ()


def test_lists_and_tables_colour_the_rolls(window) -> None:
    item = Item("HoloArmor", (Substat("lifesteal", 19.7),))
    window._on_event(BotEvent(EventLevel.DECISION, "decision", {}, Decision(Verdict.SELL, RejectionReason.NO_SUBSTATS), item))
    cell = window._report_page.sold.item(0, 2)
    assert cell.text() == "Lifesteal 19.7%" and "color" in cell.data(rolls.RICH)


def test_waiting_for_a_list_is_only_told_on_the_page_of_the_pets(window) -> None:
    window._scan_events, window._scan_mode = [BotEvent(EventLevel.INFO, "lock_waiting")], "lock_good"
    window._show_scan_status()
    assert window._units_page._status.text() and not window._gear_page._status.text()
