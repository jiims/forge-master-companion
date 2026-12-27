from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from forge_master.domain.stats import StatCatalog  # noqa: E402
from forge_master.game.presets import PRESETS, TAG_KINDS  # noqa: E402
from forge_master.ui import presets_page  # noqa: E402
from forge_master.ui.presets_page import PresetsPage  # noqa: E402
from forge_master.ui.translations import STRINGS, Translator  # noqa: E402


@pytest.fixture
def page():
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = PresetsPage(StatCatalog.load(), Translator())
    made.retranslate()
    yield made
    made.deleteLater()
    application.processEvents()


def select(page: PresetsPage, key: str) -> None:
    for row in range(page._list.count()):
        page._list.setCurrentRow(row)
        if page.preset.key == key:
            return
    raise AssertionError(f"{key} is not listed")


def cells(page: PresetsPage) -> list[list[str]]:
    table = page._table
    return [[table.item(row, column).text() for column in range(3)] for row in range(table.rowCount())]


def test_every_text_has_words() -> None:
    source = Path(presets_page.__file__).read_text(encoding="utf-8")
    keys = set(re.findall(r'"(preset_[a-z_]+)"', source))
    keys |= {f"preset_{fact}" for fact in presets_page.FACTS}
    keys |= {f"preset_{part}_{kind}" for part in ("tag", "about") for kind in TAG_KINDS}
    assert keys <= set(STRINGS)


def test_the_filter_keeps_one_tag(page) -> None:
    assert page._list.count() == len(PRESETS)
    page._filter.setCurrentIndex(page._filter.findData("quest"))
    assert page._list.count() == 5
    assert any(tag.kind == "quest" for tag in page.preset.tags)
    page._filter.setCurrentIndex(0)
    assert page._list.count() == len(PRESETS)


def test_the_table_compares_with_the_scanned_rolls(page) -> None:
    select(page, "lab1")
    assert cells(page) == [["Health", "12", "-"], ["Block Chance", "8", "-"], ["Skill Damage", "4", "-"]]
    assert not page._not_scanned.isHidden()

    page.set_rolls({"health": 12, "lifesteal": 1})
    assert cells(page) == [
        ["Health", "12", "12"],
        ["Block Chance", "8", "0"],
        ["Skill Damage", "4", "0"],
        ["Lifesteal", "0", "1"],
    ]
    assert page._not_scanned.isHidden()

    page.set_rolls(None)
    assert cells(page)[0] == ["Health", "12", "-"]


def test_the_button_hands_over_the_substats(page) -> None:
    chosen = []
    page.target_chosen.connect(chosen.append)
    select(page, "lab1")
    page._target_button.click()
    assert chosen == [frozenset({"health", "block_chance", "skill_damage"})]
