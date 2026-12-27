from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from forge_master.domain.swaps import Swap  # noqa: E402
from forge_master.ui import app as app_module  # noqa: E402


def settle() -> None:
    for _ in range(5):
        QtWidgets.QApplication.processEvents()


def area_of(window):
    return window._criteria_group.parentWidget().parentWidget()


def wheel(widget) -> None:
    at = QPointF(5, 5)
    for delta in (-120, 120, -120):
        QtWidgets.QApplication.sendEvent(widget, QWheelEvent(
            at, widget.mapToGlobal(at), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
        ))


@pytest.mark.parametrize("look", ["dark", "light"])
def test_nothing_is_cut_off_at_the_smallest_window(window, look) -> None:
    window.show()
    window._choose_look(look)
    for box in window._checkboxes.values():
        box.setChecked(True)
    window.resize(window.minimumSize())
    for smart in (True, False):
        window._ways[smart].setChecked(True)
        settle()
        area = area_of(window)
        assert window._criteria_group.width() <= area.viewport().width()
        for made in window._checkboxes.values():
            assert made.width() >= made.sizeHint().width()
            assert made.mapTo(area.viewport(), QPoint(made.width(), 0)).x() <= area.viewport().width()


def test_the_wheel_changes_no_number_that_was_not_clicked(window) -> None:
    window.show()
    settle()
    boxes = window.findChildren(QtWidgets.QAbstractSpinBox) + window.findChildren(QtWidgets.QComboBox)
    assert len(boxes) > 50
    for box in boxes:
        read = box.currentIndex if isinstance(box, QtWidgets.QComboBox) else box.value
        before = read()
        wheel(box)
        assert read() == before, (type(box).__name__, box.parentWidget())
        assert box.focusPolicy() != Qt.FocusPolicy.WheelFocus


def test_the_wheel_over_a_box_scrolls_the_page(window) -> None:
    window.show()
    window._menu.setCurrentRow(app_module.PAGES.index("build"))
    settle()
    page = window._pages.currentWidget()
    box = page.findChildren(QtWidgets.QDoubleSpinBox)[-1]
    bar = page.findChildren(QtWidgets.QScrollArea)[0].verticalScrollBar()
    assert bar.maximum() > 0
    before = box.value()
    # Only an event as from a real mouse is passed on to what is behind the box.
    QTest.wheelEvent(window.windowHandle(), QPointF(box.mapTo(window, QPoint(5, 5))), QPoint(0, -120))
    settle()
    assert box.value() == before
    assert bar.value() > 0


def tab_order(window) -> list:
    found, widget = [], window.nextInFocusChain()
    while widget is not window:
        found.append(widget)
        widget = widget.nextInFocusChain()
    return found


@pytest.mark.parametrize("look", ["dark", "light"])
def test_tab_goes_down_the_page(window, look) -> None:
    window.show()
    window._choose_look(look)
    window._set_swaps([Swap("Body", "health", "damage")])
    stat = next(iter(window._checkboxes))
    chain = tab_order(window)
    expected = [
        window._smart, window._checkboxes[stat], window._targets[stat],
        window._weapon_buttons[app_module.WeaponPreference.ANY], next(iter(window._swaps.values())),
        window._start_button, window._mode_box,
    ]
    places = [chain.index(widget) for widget in expected]
    assert places == sorted(places)


def test_no_heading_for_swaps_that_are_not_there(window) -> None:
    window.show()
    settle()
    assert not window._swaps_title.isVisible()
    window._set_swaps([Swap("Body", "health", "damage")])
    assert window._swaps_title.isVisible()


def test_controls_without_words_have_a_name(window) -> None:
    for widget in (window._perfection, window._mode_box, window._device_box):
        assert widget.accessibleName()
