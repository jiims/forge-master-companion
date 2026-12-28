from __future__ import annotations

import numpy as np
import pytest

from forge_master.domain.matching import StatMatcher
from forge_master.domain.stats import StatCatalog
from forge_master.game.items import ITEMS
from forge_master.vision.lexicon import UI_TERMS, is_term
from forge_master.vision.ocr import TextLine
from forge_master.vision.screen import (
    OCR_TARGET_WIDTH,
    ScreenReader,
    ScreenState,
)

FRAME_HEIGHT = 2340
FRAME_WIDTH = 1080
FRAME = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
OCR_SCALE = OCR_TARGET_WIDTH / FRAME_WIDTH
RED = (99, 90, 255)
BLUE = (226, 171, 41)
POPUP_BUTTON_Y = 1883
CONFIRM_BUTTON_Y = 1685
START_BUTTON = (540, 1964, 390, 190)


def frame_with(*buttons: tuple[tuple[int, int, int], int, int]) -> np.ndarray:
    frame = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    for colour, x, y in buttons:
        frame[y - 85 : y + 85, x - 180 : x + 180] = colour
    return frame


def popup_frame() -> np.ndarray:
    return frame_with((RED, 330, POPUP_BUTTON_Y), (BLUE, 750, POPUP_BUTTON_Y))


def confirm_frame() -> np.ndarray:
    return frame_with((RED, 330, CONFIRM_BUTTON_Y), (BLUE, 750, CONFIRM_BUTTON_Y))


def dialog_frame() -> np.ndarray:
    x, y, width, height = START_BUTTON
    frame = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
    frame[y - height // 2 : y + height // 2, x - width // 2 : x + width // 2] = BLUE
    return frame


class StubOcr:
    def __init__(self, lines: list[TextLine]) -> None:
        self._lines = lines

    def read(self, image: np.ndarray) -> list[TextLine]:
        return list(self._lines)


def line(text: str, top: int, left: int = 200, width: int = 400) -> TextLine:
    return TextLine(text, left, top, left + width, top + 40, 0.99)


def reader(lines: list[TextLine]) -> ScreenReader:
    return ScreenReader(StubOcr(lines), StatMatcher(StatCatalog.load()))


def item_popup_lines(
    equipped_headline: str = "3.17m Damage",
    candidate_headline: str = "746k Damage",
) -> list[TextLine]:
    return [
        line("Equipped", 120),
        line("[Multiverse] Mobius Ring", 200),
        line(equipped_headline, 260),
        line("+18.4% Double Chance", 320),
        line("+39.5% Attack Speed", 370),
        line("[Interstellar] Rarium Ring", 520),
        line(candidate_headline, 580),
        line("+17.3% Double Chance", 640),
        line("+7.93% Lifesteal", 690),
        line("Sell", 820, left=140),
        line("Equip", 820, left=620),
    ]


def test_detects_item_popup_and_splits_the_two_items() -> None:
    observation = reader(item_popup_lines()).analyze(popup_frame())
    assert observation.state is ScreenState.ITEM_POPUP
    assert observation.equipped is not None and observation.candidate is not None
    assert observation.equipped.name == "[Multiverse] Mobius Ring"
    assert observation.candidate.name == "[Interstellar] Rarium Ring"
    assert [substat.stat_id for substat in observation.candidate.substats] == [
        "double_chance",
        "lifesteal",
    ]
    assert observation.candidate.substats[1].value == pytest.approx(7.93)


def shield_popup_lines(health: str = "1.96m Health") -> list[TextLine]:
    return [
        line("Equipped", 120),
        line("[Interstellar] Ray Gun", 200),
        line("453k Damage (ranged)", 260),
        line("-1.25% Skill Cooldown", 320),
        line("+59.8% Critical Damage", 370),
        line("[Interstellar] Light & Shield", 520),
        line("392k Damage", 580),
        line(health, 630),
        line("+11.6% Lifesteal", 690),
        line("+18.4% Attack Speed", 740),
    ]


def test_a_weapon_with_a_shield_has_two_main_stats() -> None:
    observation = reader(shield_popup_lines()).analyze(popup_frame())
    worn, offered = observation.equipped, observation.candidate
    assert (worn.damage, worn.health, worn.ranged_marked) == (453e3, 0, True)
    assert (offered.damage, offered.health, offered.ranged_marked) == (392e3, 1.96e6, False)
    assert worn.is_readable and offered.is_readable
    # A figure that is missing is not a weapon without health.
    candidate = reader(shield_popup_lines(health="1.9?m")).analyze(popup_frame()).candidate
    assert candidate is not None and not candidate.is_readable


def test_targets_are_reported_in_full_frame_coordinates() -> None:
    observation = reader(item_popup_lines()).analyze(popup_frame())
    assert observation.target("sell") == pytest.approx((330, POPUP_BUTTON_Y), abs=3)
    assert observation.target("equip") == pytest.approx((750, POPUP_BUTTON_Y), abs=3)


def test_ranged_marker_is_attached_to_the_right_item() -> None:
    observation = reader(item_popup_lines(candidate_headline="437k Damage (ranged)")).analyze(popup_frame())
    assert observation.equipped is not None and observation.candidate is not None
    assert observation.candidate.ranged_marked
    assert not observation.equipped.ranged_marked


def test_sell_confirmation_wins_over_the_dimmed_popup_buttons() -> None:
    lines = [line("Are you sure you want to sell?", 400), line("Confirm", 500), line("Cancel", 500)]
    observation = reader(lines + item_popup_lines()).analyze(confirm_frame())
    assert observation.state is ScreenState.SELL_CONFIRM
    assert observation.target("confirm") == pytest.approx((330, CONFIRM_BUTTON_Y), abs=3)


@pytest.mark.parametrize(
    ("text", "term"),
    [
        ("Equlp", "equip"),
        ("Confrm", "confirm"),
        ("Forge", "forge"),
    ],
)
def test_button_labels_survive_ocr_noise(text: str, term: str) -> None:
    assert is_term(text, term)


@pytest.mark.parametrize(
    "text",
    [
        "Level 21",
        "Block Chance",
        "Number of hammers used",
        "Continue forging when target",
    ],
)
def test_unrelated_text_never_matches_a_button(text: str) -> None:
    assert not any(is_term(text, term) for term in UI_TERMS)


def test_main_screen_falls_back_to_the_forge_button_when_auto_is_unlabelled() -> None:
    forge_center = int(0.733 * FRAME.shape[1] * OCR_SCALE)
    lines = [
        line("Forge", 900, left=forge_center - 70, width=140),
        line("Level 21", 930, left=forge_center - 70, width=140),
    ]
    observation = reader(lines).analyze(FRAME)
    assert observation.state is ScreenState.MAIN
    auto_x, _ = observation.target("auto")
    assert auto_x == pytest.approx(0.909 * FRAME.shape[1], abs=20)


def test_main_screen_ignores_the_auto_battle_toggle() -> None:
    lines = [line("AUTO", 900, left=340, width=80), line("Auto", 1000, left=620, width=75)]
    observation = reader(lines).analyze(FRAME)
    assert observation.state is ScreenState.MAIN
    assert observation.target("auto")[0] > FRAME.shape[1] * 0.70


def test_auto_forge_dialog_is_detected_by_the_start_button() -> None:
    lines = [line("Number of hammers used", 700), line("Start", 900, left=400)]
    assert reader(lines).analyze(dialog_frame()).state is ScreenState.AUTO_FORGE_DIALOG


def test_auto_forge_dialog_survives_a_completely_misread_start_button() -> None:
    lines = [
        line("Critical Chance", 100),
        line("Critical Damage", 160),
        line("Block ChanceI", 220),
        line("Number of hammers used", 400),
        line("ešela", 640, left=300),
    ]
    frame = dialog_frame()
    observation = reader(lines).analyze(frame)
    assert observation.state is ScreenState.AUTO_FORGE_DIALOG
    assert observation.target("start") == pytest.approx(START_BUTTON[:2], abs=3)


def test_auto_forge_dialog_is_recognised_by_the_hammer_line_alone() -> None:
    lines = [line("Number of hammers used", 400), line("Startt", 640, left=300)]
    frame = dialog_frame()
    assert reader(lines).analyze(frame).state is ScreenState.AUTO_FORGE_DIALOG


def test_auto_forge_dialog_is_recognised_by_the_filter_labels_alone() -> None:
    lines = [
        line("Critical Chance", 100),
        line("Critical Damage", 160),
        line("Block Chance", 220),
        line("Health Regen", 280),
    ]
    frame = dialog_frame()
    assert reader(lines).analyze(frame).state is ScreenState.AUTO_FORGE_DIALOG


def test_substat_lines_with_values_do_not_look_like_the_filter_list() -> None:
    lines = [
        line("+18.4% Double Chance", 320),
        line("+39.5% Attack Speed", 370),
        line("+17.3% Double Chance", 640),
        line("+7.93% Lifesteal", 690),
    ]
    frame = dialog_frame()
    assert reader(lines).analyze(frame).state is ScreenState.UNKNOWN


def test_unknown_screen_reports_no_targets() -> None:
    observation = reader([line("Someone shared a battle!", 900)]).analyze(FRAME)
    assert observation.state is ScreenState.UNKNOWN
    assert not observation.targets


def test_items_of_early_ages_may_have_one_substat_or_none() -> None:
    lines = [
        line("Equipped", 120),
        line("[Modern] Dice Necklace", 200),
        line("12.5k Damage", 260),
        line("+8.4% Double Chance", 320),
        line("[Medieval] Amulet", 520),
        line("9.1k Damage", 580),
        line("Sell", 820, left=140),
        line("Equip", 820, left=620),
    ]
    observation = reader(lines).analyze(popup_frame())
    assert [s.stat_id for s in observation.equipped.substats] == ["double_chance"]
    assert observation.candidate.substats == ()
    assert observation.candidate.is_readable
    assert observation.candidate.damage == pytest.approx(9100)


def test_a_substat_that_was_there_but_misread_makes_the_item_unreadable() -> None:
    lines = item_popup_lines()
    lines[8] = line("+7.93% L1f€", 690)
    observation = reader(lines).analyze(popup_frame())
    assert observation.equipped.is_readable
    assert not observation.candidate.is_readable


def test_a_substat_line_ocr_dropped_is_noticed() -> None:
    """Both items carry two, as they do after an ascension; losing one line must not pass."""
    lines = item_popup_lines()
    del lines[8]
    assert not reader(lines).analyze(popup_frame()).candidate.is_readable


def test_an_item_for_an_empty_slot_stands_alone() -> None:
    lines = item_popup_lines()[5:]
    observation = reader(lines).analyze(popup_frame())
    assert observation.equipped is None
    assert observation.candidate.name == "[Interstellar] Rarium Ring"


def test_items_are_split_even_when_a_bracket_is_misread() -> None:
    lines = item_popup_lines()
    lines[5] = line("IInterstellar Rarium Ring", 520)
    observation = reader(lines).analyze(popup_frame())
    assert observation.equipped.name == "[Multiverse] Mobius Ring"
    assert len(observation.candidate.substats) == 2


def test_out_of_range_values_are_rejected() -> None:
    matcher = StatMatcher(StatCatalog.load())
    assert matcher.parse_substat("+11% Critical Chance") is not None
    assert matcher.parse_substat("+31% Critical Chance") is None


def test_longest_alias_wins_over_a_shared_suffix() -> None:
    matcher = StatMatcher(StatCatalog.load())
    assert matcher.parse_substat("+40% Melee Damage").stat_id == "melee_damage"
    assert matcher.parse_substat("+12% Damage").stat_id == "damage"
    assert matcher.parse_substat("+3% Health Regen").stat_id == "health_regen"
    assert matcher.parse_substat("+12% Health").stat_id == "health"


def test_misread_characters_still_resolve() -> None:
    matcher = StatMatcher(StatCatalog.load())
    assert matcher.parse_substat("+7.4% Lifestea1").stat_id == "lifesteal"
    assert matcher.parse_substat("+19% Doub1e Chance").stat_id == "double_chance"


@pytest.mark.parametrize("term", sorted(UI_TERMS))
def test_a_word_of_the_game_is_known_and_never_taken_for_another(term: str) -> None:
    assert [other for other in UI_TERMS if is_term(UI_TERMS[term], other)] == [term]


def test_the_game_knows_which_weapons_have_a_shield() -> None:
    assert {item.name for item in ITEMS if item.has_shield} == {
        "Sword & Shield", "Spear & Shield", "Riot Shield", "Light & Shield", "Spearsh",
        "Black Sword & Shield",
    }
