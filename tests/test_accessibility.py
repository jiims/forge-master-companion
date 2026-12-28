from __future__ import annotations

import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSize, Qt  # noqa: E402
from PySide6.QtGui import QAccessible  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QAbstractSpinBox, QComboBox, QLabel, QLineEdit, QScrollArea, QSlider, QWidget,
)

from forge_master.domain.progress import TEXT_SIZES, Progress  # noqa: E402
from forge_master.ui import app as app_module, theme  # noqa: E402


@pytest.fixture(autouse=True)
def as_it_was():
    yield
    theme.use("light")


def show(window, page: str = "settings") -> QWidget:
    window.show()
    window._menu.setCurrentRow(app_module.PAGES.index(page))
    app_module.QApplication.processEvents()
    return window._pages.currentWidget()


def text_height(widget: QWidget) -> int:
    widget.ensurePolished()
    return widget.fontInfo().pixelSize()


def test_a_larger_text_size_is_worn_at_once_and_remembered(window, tmp_path) -> None:
    page = show(window)
    before, title = text_height(page._alerts_hint), text_height(window._page_title)
    page._text_sizes[150].click()
    assert text_height(page._alerts_hint) == round(before * 1.5)
    assert text_height(window._page_title) == round(title * 1.5)
    window._store_profile()
    assert Progress.load(tmp_path / "progress.json").text_size == 150
    again = app_module.MainWindow()
    assert theme.px(100) == 150 and again._settings_page._text_sizes[150].isChecked()
    again.close()
    page._text_sizes[100].click()
    assert text_height(page._alerts_hint) == before


def test_the_text_size_goes_with_the_usual_keys(window) -> None:
    show(window)
    window._text_larger.activated.emit()
    assert window._progress.text_size == TEXT_SIZES[1] and window._settings_page._text_sizes[TEXT_SIZES[1]].isChecked()
    window._text_smaller.activated.emit()
    window._text_smaller.activated.emit()
    assert window._progress.text_size == TEXT_SIZES[0]
    for _ in range(10):
        window._text_larger.activated.emit()
    assert window._progress.text_size == TEXT_SIZES[-1]
    window._text_normal.activated.emit()
    assert window._progress.text_size == 100


def test_no_text_keeps_its_size(window) -> None:
    """Whatever has a size of its own has to ask theme.px for it."""
    theme.use("light", text=150)
    sizes = {int(size) for size in re.findall(r"font-size: (\d+)px", theme.stylesheet(theme.look(), ["equip"]))}
    normal = {theme.px(size) for size in (12, 13, 14, 15, 17, 19, 22, 28, 30)}
    assert sizes <= normal and theme.px(14) in sizes


@pytest.mark.parametrize("look", ["light", "dark"])
@pytest.mark.parametrize("size", TEXT_SIZES)
def test_words_fit_at_every_size(window, look, size, monkeypatch) -> None:
    """No button, field or label is narrower or lower than its text, in the smallest window."""
    monkeypatch.setattr(window, "_screen_size", lambda: QSize(1920, 1000))
    window._progress.text_size = size
    window._choose_look(look)
    window.resize(window.minimumSize())
    cut = []
    for name in app_module.PAGES:
        page = show(window, name)
        app_module.QApplication.processEvents()
        for part in (page, *window._shell):
            for widget in part.findChildren(QWidget):
                if not widget.isVisible() or not isinstance(widget, (QAbstractButton, QLabel, QComboBox)):
                    continue
                if isinstance(widget, QLabel) and (widget.wordWrap() or not widget.text()):
                    if widget.wordWrap() and widget.height() < widget.heightForWidth(widget.width()) - 1:
                        cut.append((name, "low", widget.text()[:40]))
                    continue
                if isinstance(widget, QLabel) and widget.sizePolicy().horizontalPolicy().name == "Ignored":
                    continue  # the names on tiles give way
                need = widget.minimumSizeHint()
                if widget.width() < need.width() - 1 or widget.height() < need.height() - 1:
                    words = widget.currentText() if isinstance(widget, QComboBox) else widget.text()
                    cut.append((name, widget.size().toTuple(), need.toTuple(), words[:40]))
            if part.width() > window.width():
                cut.append((name, "wider than the window"))
        area = page.findChild(QScrollArea)
        if area is not None and area.widget().width() > area.viewport().width() + 1:
            cut.append((name, "wider than what shows", area.widget().width(), area.viewport().width()))
    assert not cut


def test_on_a_small_screen_the_window_fits_and_the_page_scrolls_sideways(window, monkeypatch) -> None:
    monkeypatch.setattr(window, "_screen_size", lambda: QSize(1366, 700))
    page = show(window, "build")
    window._settings_page._text_sizes[150].click()
    assert window.minimumSize() == QSize(1366, 780)
    window.resize(window.minimumSize())
    app_module.QApplication.processEvents()
    assert page.findChild(QScrollArea).horizontalScrollBar().maximum() > 0


@pytest.mark.parametrize("name", ["light", "dark"])
@pytest.mark.parametrize("safe", [False, True])
def test_strong_contrast_reaches_seven_to_one(name, safe) -> None:
    look = theme.use(name, strong=True, safe=safe)
    for color in (look.text, look.muted, look.faint, look.good, look.fair, look.poor):
        assert theme.contrast(color, look.card) >= 7
    for ground, color in (*look.tags.values(), *((tint, accent) for accent, tint in look.accents.values())):
        assert theme.contrast(color, ground) >= 7
    assert theme.contrast(look.line, look.card) >= 3, "the edges of cards and fields can be seen"


@pytest.mark.parametrize("name", ["light", "dark"])
@pytest.mark.parametrize("strong", [False, True])
def test_the_other_colors_are_told_apart_without_red_and_green(name, strong) -> None:
    """Good is blue and poor is orange: what is left of them without red or green still differs."""
    look = theme.use(name, safe=True, strong=strong)
    red, _, blue, _ = theme.QColor(look.good).getRgb()
    assert blue > red + 60
    red, _, blue, _ = theme.QColor(look.poor).getRgb()
    assert red > blue + 60
    for color in (look.good, look.fair, look.poor):
        assert theme.contrast(color, look.card) >= 4.5
    for ground, color in look.tags.values():
        assert theme.contrast(color, ground) >= 4.5


def test_the_switches_are_worn_and_remembered(window, tmp_path) -> None:
    page = show(window)
    plain = theme.look()
    page._strong.click()
    assert theme.look().muted != plain.muted
    page._safe.click()
    assert theme.look().good != plain.good
    window._look_button.click()
    assert theme.look().dark and theme.look().line != theme.DARK.line, "the other look has them too"
    window._store_profile()
    kept = Progress.load(tmp_path / "progress.json")
    assert kept.strong_contrast and kept.safe_colors
    page._strong.click()
    page._safe.click()
    assert theme.look() == theme.DARK


def test_a_strange_text_size_in_the_file_is_the_normal_one() -> None:
    assert Progress.from_dict({"text_size": 900}).text_size == 100
    assert Progress.from_dict({}).text_size == 100


def test_a_screen_reader_has_a_name_for_everything(window) -> None:
    nameless = []
    for name in app_module.PAGES:
        page = show(window, name)
        for part in (page, *window._shell):
            for widget in part.findChildren(QWidget):
                if widget.focusPolicy() == Qt.FocusPolicy.NoFocus or widget.objectName().startswith("qt_"):
                    continue
                if not isinstance(widget, (QAbstractButton, QComboBox, QSlider, QLineEdit, QAbstractSpinBox)):
                    continue
                named = QAccessible.queryAccessibleInterface(widget).text(QAccessible.Text.Name)
                if not named.strip():
                    nameless.append((name, next((f'{k}' for k, v in vars(page).items() if v is widget), type(widget).__name__)))
    assert not nameless, sorted(set(nameless))
