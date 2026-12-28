from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from forge_master.bot.runner import BotEvent, EventLevel  # noqa: E402
from forge_master.bot.scanner import Scanned  # noqa: E402
from forge_master.device.adb import DeviceError  # noqa: E402
from forge_master.domain.card import Card, rate  # noqa: E402
from forge_master.domain.decision import RejectionReason, Verdict  # noqa: E402
from forge_master.domain.profile import Goal, Judge, Profile  # noqa: E402
from forge_master.domain.item import Substat  # noqa: E402
from forge_master.domain.progress import Progress  # noqa: E402
from forge_master.game.combat import BuildStats  # noqa: E402
from forge_master.game.tech import GOALS, NODES, TREES  # noqa: E402
from forge_master.ui import app as app_module, theme  # noqa: E402
from forge_master.game.amounts import format_amount, parse_amount  # noqa: E402
from forge_master.ui.translations import STRINGS  # noqa: E402

PACKAGE = Path(app_module.__file__).resolve().parents[1]


def test_every_message_the_loop_can_send_has_words() -> None:
    source = (PACKAGE / "bot/runner.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'EventLevel\.\w+,\s*"(\w+)"', source)) - {"decision"}
    assert len(keys) > 15
    assert keys <= set(STRINGS)
    assert {app_module.REASON_KEYS[reason] for reason in RejectionReason} <= set(STRINGS)
    assert {app_module.VERDICT_KEYS[verdict] for verdict in Verdict} <= set(STRINGS)


def test_settings_come_back_after_a_restart(window, tmp_path) -> None:
    profile = Profile(
        frozenset({"lifesteal"}),
        70.0,
        require_all=False,
        locked_slots=frozenset({"Ring"}),
        judge=Judge.BUILD,
        goal=Goal.DAMAGE,
        minimum_gain=2.5,
        build=BuildStats(12.3e6, 98.7e6, True, {"attack_speed": 41.5}),
    )
    profile.save(tmp_path / "profile.json")
    window._load_profile()
    assert window._current_profile() == profile


def test_a_confirmed_equip_updates_the_build_page(window) -> None:
    build = BuildStats(5e6, 6e6, False, {"lifesteal": 12.0})
    window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {"build": build}))
    assert window._build_page.build == build


def test_amounts_read_like_the_game_writes_them() -> None:
    assert parse_amount("437k") == 437_000
    assert parse_amount("3.17m") == pytest.approx(3.17e6)
    assert parse_amount("lots") is None
    assert format_amount(3.17e6) == "3.17m"


def gown(**changes) -> Card:
    values = {
        "substats": (Substat("critical_chance", 12.0), Substat("health", 7.5)),
        "health": 1.9e9, "slot": "Body", "equipped": True, **changes,
    }
    return Card("item", "Holy Gown", "Divine", **values)


def genie(chance: float, equipped: bool = False) -> Card:
    rolls = (Substat("critical_chance", chance), Substat("health", 7.5))
    return Card("pet", "Genie", "Mythic", rolls, 1e6, 2e6, equipped=equipped)


def test_every_page_has_words() -> None:
    keys = {f"page_{name}" for name in app_module.PAGES}
    for source in ("ui/scan_pages.py", "ui/tech_page.py", "bot/scanner.py"):
        text = (PACKAGE / source).read_text(encoding="utf-8")
        keys |= set(re.findall(r'"((?:column|scan|gear|units|tech|kind)_\w+)"', text))
    keys -= {"scan_all", "scan_profile", "scan_list", "scan_tech", "scan_pets", "scan_mounts"}  # what the scanner's methods are called
    keys |= {"scan_pets_done", "scan_mounts_done", "best_pets", "best_mounts"}
    keys |= {f"tree_{tree.lower()}" for tree in TREES} | {f"goal_{goal}" for goal in GOALS}
    assert keys <= set(STRINGS)
    assert all(STRINGS.values())


def test_the_rating_counts_only_what_is_wanted() -> None:
    catalog = app_module.StatCatalog.load()
    rating = rate(gown(), catalog, {"critical_chance"})
    assert rating.rolls == (100.0, 50.0)
    assert (rating.quality, rating.fit) == (75.0, 50.0)
    # A Divine item rolls two substats: one that is missing counts against it.
    single = rate(gown(substats=(Substat("health", 15.0),)), catalog, {"health"})
    assert single.quality == single.fit == 50.0
    # A Primitive item has none to roll, which is not the same as rolling badly.
    assert rate(Card("item", "Beard", "Primitive"), catalog, {"health"}).fit is None


def test_a_scan_reaches_every_page_and_survives_a_restart(window, tmp_path) -> None:
    window._checkboxes["critical_chance"].setChecked(True)
    for card in (gown(), genie(6.0, equipped=True), genie(12.0)):
        window._on_scan_event(Scanned(card))
    window._on_scan_event(BotEvent(EventLevel.WARNING, "scan_slot_missed", {"slot": "Ring"}))

    def body():
        return next(tile for tile in window._gear_page.tiles if tile.place == "Body")

    assert (body().name, body().quality, body().score) == ("Holy Gown", "75%", "75%")
    window._gear_page.view = "build"
    assert (body().quality, body().score) == ("75%", "50%")
    assert "Pet 1" in window._gear_page._summary.text()
    assert "Ring" in window._gear_page._status.text()
    pets = window._units_page.tiles
    assert [tile.place for tile in pets["pet"]] == ["1  equip this", "2  worn"]
    assert window._presets_page._rolls == {"critical_chance": 2, "health": 2}

    window._store_profile()
    again = Progress.load(tmp_path / "progress.json")
    assert again.collection == window._progress.collection
    window._forget_units()
    assert not pets["pet"] and body().quality == "75%"


def test_a_preset_sets_what_to_look_for(window) -> None:
    window._judges[Judge.BUILD].setChecked(True)
    window._choose_target(frozenset({"lifesteal", "attack_speed"}))
    profile = window._current_profile()
    assert profile.selected_stat_ids == {"lifesteal", "attack_speed"}
    assert profile.judge is Judge.RULES


def test_researching_a_recommendation_moves_on_and_is_saved(window, tmp_path) -> None:
    page = window._tech_page
    first = page._upgrades[0]
    page._ranking.selectRow(0)
    page._researched.click()
    assert page.levels[first.node.tree][first.node.id] == 1
    page._tree.setCurrentIndex(TREES.index("Power"))
    page._tier.setCurrentIndex(1)
    page._done.click()
    assert all(
        page.levels["Power"][node.id] == node.max_level
        for node in NODES["Power"].values()
        if node.tier <= 2
    )
    page._goal.setCurrentIndex(GOALS.index("forging"))
    window._store_profile()
    saved = Progress.load(tmp_path / "progress.json")
    assert saved.tech_goal == "forging" and saved.tech["Power"] == page.levels["Power"]


def test_a_damaged_progress_file_is_not_fatal(window, tmp_path) -> None:
    for text in ("", "[]", '{"cards": [{"kind": "boat", "tier": "x"}]}', '{"tech": {"Power": {"a": 1}}}'):
        (tmp_path / "progress.json").write_text(text)
        window._load_progress()


def test_a_scan_runs_in_the_background_and_gives_the_buttons_back(window, monkeypatch) -> None:
    class Cable:
        def bind(self, serial):
            pass

        def ensure_device(self):
            raise DeviceError("cable pulled")

    monkeypatch.setattr(app_module.OcrEngine, "warm_up", lambda self: None)
    window._client = Cable()
    window._device_box.addItem("Phone", "phone")
    window._device_box.setCurrentIndex(window._device_box.count() - 1)
    window.start_scan("scan_profile")
    assert not window._start_button.isEnabled()
    deadline = time.monotonic() + 10
    while window._worker is not None and time.monotonic() < deadline:
        QtWidgets.QApplication.processEvents()
    assert window._worker is None and window._start_button.isEnabled()
    assert window._gear_page._status.text() == "cable pulled"


def test_the_menu_and_the_pages_stay_together(window) -> None:
    for index, name in enumerate(app_module.PAGES):
        window._menu.setCurrentRow(index)
        assert window._pages.currentIndex() == index
        assert window._page_title.text() == STRINGS[f"page_{name}"]
    window._choose_target(frozenset({"lifesteal"}))
    assert window._menu.currentRow() == 0


def test_only_the_button_that_can_be_used_is_shown(window) -> None:
    assert not window._start_button.isHidden() and window._stop_button.isHidden()
    window._worker = object()
    window._set_running(True)
    assert window._start_button.isHidden() and not window._stop_button.isHidden()
    window._worker = None
    window._set_running(False)
    assert not window._start_button.isHidden() and window._stop_button.isHidden()


def test_every_icon_the_theme_uses_exists() -> None:
    icons = re.findall(r'url\("([^"]+)"\)', "".join(theme.stylesheet(look, look.accents) for look in theme.LOOKS.values()))
    assert icons and all(Path(icon).is_file() for icon in icons)


def test_the_loops_outside_the_main_one_have_words() -> None:
    keys = set()
    for name in ("missions", "scanner", "tech_scanner", "build_scanner"):
        text = (PACKAGE / f"bot/{name}.py").read_text(encoding="utf-8")
        keys |= set(re.findall(r'"((?:mission|lock|tech|build)_\w+)"', text))
    assert len(keys) > 12
    assert keys - {"lock_good"} <= set(STRINGS)


def test_the_switches_come_back_after_a_restart(window, tmp_path) -> None:
    assert window._missions.isChecked() and not window._units_page.locking
    window._missions.setChecked(False)
    window._units_page._roll.setValue(85)
    window._units_page._every.setCurrentIndex(1)
    window._store_profile()
    again = app_module.MainWindow()
    page = again._units_page
    assert (again._missions.isChecked(), page.minimum_roll, page.every) == (False, 85, False)
    again.close()


def test_locking_needs_to_know_what_is_good(window, monkeypatch) -> None:
    asked = []
    monkeypatch.setattr(app_module.QMessageBox, "warning", lambda *words: asked.append(words[2]))
    window._units_page._lock.setChecked(True)
    assert not window._units_page.locking and "Tick the substats" in asked[0]


class MissionPhone:
    """Jim-sized screens: the icon, a mission to join, a mission joined, one that is over."""

    def __init__(self):
        import cv2

        data = Path(__file__).parent / "data"
        self.screens = {n: cv2.imread(str(data / f"{n}.png")) for n in
                        ("mission_icon", "rally_join", "rally_leave", "rally_done", "list_pets")}
        self.now, self.taps, self.looks = "mission_icon", [], 0

    def list_devices(self):
        return [app_module_device()]

    def bind(self, serial):
        pass

    def ensure_device(self):
        return app_module_device()

    def screenshot(self):
        self.looks += self.now == "rally_leave"
        if self.looks > 2:
            self.now, self.looks = "rally_done", 0
        return self.screens[self.now]

    def tap_and_capture(self, x, y, settle=0.0):
        self.taps.append((self.now, x, y))
        after = {"mission_icon": "rally_join", "rally_join": "rally_leave", "rally_done": "list_pets"}
        if not (abs(x - 674) < 4 and abs(y - 34) < 4):  # Collect All
            self.now = after[self.now]
        return self.screenshot()


def app_module_device():
    from forge_master.device.adb import Device

    return Device("serial", "phone")


def test_missions_run_by_themselves_and_make_way_for_a_scan(tmp_path, monkeypatch) -> None:
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    phone = MissionPhone()
    monkeypatch.setattr(app_module, "PROFILE_PATH", tmp_path / "profile.json")
    monkeypatch.setattr(app_module, "PROGRESS_PATH", tmp_path / "progress.json")
    monkeypatch.setattr(app_module, "AdbClient", lambda: phone)
    scanned = []
    monkeypatch.setattr(app_module.Scanner, "scan_list", lambda self: scanned.append(phone.now))
    window = app_module.MainWindow()

    def until(done):
        deadline = time.monotonic() + 40
        while not done() and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.01)
        assert done(), (phone.now, phone.taps)

    try:
        until(lambda: phone.now == "list_pets")
        pressed = [(screen, x, y) for screen, x, y in phone.taps if y > 100]
        assert [screen for screen, *_ in pressed] == ["mission_icon", "rally_join", "rally_done"]
        assert window._start_button.isEnabled()  # it blocks nothing
        window.start_scan("scan_list")
        until(lambda: scanned)
        until(lambda: isinstance(window._worker, app_module.IdleWorker))
    finally:
        window.close()
        application.processEvents()


def test_a_scan_fills_in_the_tech_tree_and_the_build(window) -> None:
    from forge_master.bot.build_scanner import BuildScanned
    from forge_master.bot.tech_scanner import TechScanned

    window._on_scan_event(TechScanned("Forge", {0: 5, 1: 3}))
    assert window._tech_page.levels["Forge"] == {0: 5, 1: 3}
    window._on_scan_event(BuildScanned(30.4e6, 276e6, {"attack_speed": 155.0}))
    assert window._build_page.build.total_health == pytest.approx(276e6)
    assert window._build_page.build.substats == {"attack_speed": 155.0}
    window._scan_mode = "scan_tech"
    window._on_scan_event(BotEvent(EventLevel.WARNING, "tech_lost", {"tree": "Power"}))
    assert "Power" in window._tech_page.scan_bar.status.text()
    assert not window._units_page._status.text() and not window._build_page.scan_bar.status.text()


class SlowPhone:
    """A phone that shows nothing of the game, and an app that needs a while to load."""

    def list_devices(self):
        return [app_module_device()]

    def bind(self, serial):
        pass

    def ensure_device(self):
        return app_module_device()

    def screenshot(self):
        import numpy as np

        time.sleep(0.05)
        return np.zeros((1920, 1080, 3), np.uint8)

    def tap_and_capture(self, x, y, settle=0.0):
        return self.screenshot()


@pytest.mark.parametrize("pauses", [(0, 0), (0, 0.3, 0, 0), (0.05, 0, 0.6, 0.1), (0.7, 0.01, 0.01)])
@pytest.mark.parametrize("missions", [True, False])
def test_start_and_stop_in_a_hurry_always_end_stopped(tmp_path, monkeypatch, pauses, missions) -> None:
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_module, "PROFILE_PATH", tmp_path / "profile.json")
    monkeypatch.setattr(app_module, "PROGRESS_PATH", tmp_path / "progress.json")
    monkeypatch.setattr(app_module, "AdbClient", SlowPhone)
    monkeypatch.setattr(app_module.OcrEngine, "warm_up", lambda self: time.sleep(0.5))
    monkeypatch.setattr(app_module.OcrEngine, "read", lambda self, image: [])
    window = app_module.MainWindow()

    def turn(seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.005)

    try:
        window._choose_target(frozenset({"lifesteal"}))
        window._missions.setChecked(missions)
        turn(0.1)
        for pause in pauses:
            shown = window._stop_button if not window._stop_button.isHidden() else window._start_button
            shown.click()
            turn(pause)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            turn(0.05)
            if not window._stop_button.isHidden() and window._stop_button.isEnabled():
                window._stop_button.click()
            if not window._start_button.isHidden() and window._start_button.isEnabled():
                turn(0.3)
                if not window._start_button.isHidden():
                    break
        assert not window._start_button.isHidden() and window._start_button.isEnabled()
        assert not isinstance(window._worker, app_module.BotWorker)
    finally:
        window.close()
        application.processEvents()


def test_smart_mode_hides_the_minimum_roll_and_reaches_the_helper(window) -> None:
    assert window._current_profile().smart and window._perfection.isHidden() and not window._require_all.isHidden()
    window._by_minimum.click()
    assert not window._current_profile().smart and not window._perfection.isHidden()
    assert not window._require_all.isHidden() and window._goals.isHidden()
    window._perfection.setValue(70)
    window._store_profile()
    window._smart.click()
    assert window._perfection.isHidden() and not window._goals.isHidden()
    window._load_profile()
    assert window._by_minimum.isChecked() and not window._smart.isChecked()
    assert window._current_profile().perfection == 70 and not window._perfection.isHidden()
