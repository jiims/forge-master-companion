"""Restarts, damaged files, second phones and switches at bad moments, as the window meets them."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.device.adb import Device
from forge_master.domain.files import write_whole
from forge_master.domain.progress import Progress
from forge_master.game.amounts import format_amount, parse_amount
from forge_master.ui import app
from forge_master.ui.translations import STRINGS, Translator
from forge_master.vision.card import Stock


class Helper(app.BotWorker):
    def __init__(self) -> None:
        app.QObject.__init__(self)

    def stop(self) -> None: ...


class Idle(app.IdleWorker):
    stopped = 0

    def __init__(self) -> None:
        app.QObject.__init__(self)

    def stop(self) -> None:
        self.stopped += 1


@pytest.fixture
def working(window):
    """Something runs, as far as the window knows."""
    def put(worker):
        window._worker = worker
        return worker

    yield put
    window._worker = None


def again():
    made = app.MainWindow()
    made.close()
    return made


def test_only_advise_is_remembered(window) -> None:
    assert window._mode_box.currentData() is False
    window._mode_box.setCurrentIndex(1)
    assert window._save_timer.isActive()
    window._save_progress()
    assert again()._mode_box.currentData() is True


def test_switches_reach_what_is_running(window, working) -> None:
    window._missions.setChecked(True)
    live = window._go_live()
    working(Helper())
    assert live.missions and not live.wishes.eggs
    window._missions.setChecked(False)
    window._timers_page.load([], frozenset({"eggs"}))
    window._on_chores_changed()
    assert not live.missions and live.wishes.eggs
    from forge_master.domain.dailies import DailyPlan

    window._dailies_page.load(DailyPlan(True))
    window._restart_idle()
    assert live.plan.dungeons


@pytest.mark.parametrize("text", ["{", "[]", '{"version": 1', '{"timers": 5}', '{"extras": {"a": 1e999}}'])
def test_a_damaged_file_is_kept_and_told(window, tmp_path, text) -> None:
    for name in ("progress.json", "profile.json"):
        (tmp_path / name).write_text(text)
    made = again()
    told = [event.key for event in made._events]
    kept = [path.read_text() for path in tmp_path.glob("*.damaged-*")]
    assert len(kept) == told.count("file_damaged") and set(kept) <= {text}
    if text == "{":
        assert len(kept) == 2


def test_a_save_that_breaks_off_leaves_the_old_file(tmp_path, monkeypatch) -> None:
    path = tmp_path / "kept.json"
    write_whole(path, "one")

    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(OSError):
        write_whole(path, "two")
    assert path.read_text() == "one"


def test_the_same_phone_stays_chosen(window, working) -> None:
    phones = [Device("A", "one"), Device("B", "two")]
    window._client.list_devices = lambda: phones
    idle = working(Idle())
    window.refresh_devices()
    window._device_box.setCurrentIndex(1)
    idle.stopped = 0
    window.refresh_devices()
    assert window._selected_serial() == "B" and not idle.stopped
    phones.pop()
    window.refresh_devices()
    assert window._selected_serial() == "A" and idle.stopped == 1


@pytest.mark.parametrize("job", ["missions", "chores", "dailies"])
def test_a_phone_that_comes_later_is_noticed_for_every_job(window, monkeypatch, job) -> None:
    from forge_master.domain.dailies import DailyPlan

    found = []
    monkeypatch.setattr(window, "refresh_devices", lambda: found.append(1))
    monkeypatch.setattr(window, "_sync_idle", lambda: None)
    window._client.list_devices = lambda: [Device("A", "one")]
    window._missions.blockSignals(True)
    window._missions.setChecked(job == "missions")
    window._timers_page.load([], frozenset({"eggs"} if job == "chores" else ()))
    window._dailies_page.load(DailyPlan(job == "dailies"))
    window._check_idle()
    assert found


def test_missions_during_a_scan_are_told_in_the_log(window, working) -> None:
    window._scan_mode = "scan_profile"
    window._scan_events = [BotEvent(EventLevel.INFO, "scan_running")]
    working(app.ScanWorker(window._client, "scan_profile"))
    window._on_scan_event(BotEvent(EventLevel.ACTION, "mission_joined"))
    assert [event.key for event in window._scan_events] == ["scan_running"]
    assert window._events[-1].key == "mission_joined"


def test_locking_follows_the_ticked_substats(window, working) -> None:
    idle = working(Idle())
    window._checkboxes["lifesteal"].setChecked(True)
    assert not idle.stopped
    window._units_page._lock.blockSignals(True)
    window._units_page.locking = True
    window._checkboxes["block_chance"].setChecked(True)
    assert idle.stopped == 1
    window._units_page.locking = False


def test_swaps_cannot_be_changed_under_the_running_helper(window) -> None:
    page = window._advice_page
    page.set_running(False, True)
    assert not page._use.isEnabled()
    page.set_running(False, False)
    assert page._use.isEnabled()


def test_the_look_leaves_what_is_being_typed_and_stopping(window, working) -> None:
    window._settings_page._webhook.setText("https://discord.com/api/web")
    working(Helper())
    window._asked_to_stop = True
    window._choose_look("dark")
    assert window._settings_page._webhook.text() == "https://discord.com/api/web"
    assert window._stop_button.text() == window._translate("stopping_bot")
    window._choose_look("light")


def test_no_hammers_is_a_number(window) -> None:
    window._take_stock(Stock("forge", 1e6, level=17, hammers=500))
    window._take_stock(Stock("forge", 1e6, level=17, hammers=0))
    assert window._forge_page._hammers.value() == 0 == window._progress.hammers


def test_closing_does_not_hang_on_a_phone_that_does_not_answer(window, monkeypatch) -> None:
    left = []
    monkeypatch.setattr(app, "leave_at_once", lambda: left.append(1))
    window._thread = SimpleNamespace(quit=lambda: None, wait=lambda ms: False)
    window.close()
    window._thread = None
    assert left and app.PROGRESS_PATH.exists()


def test_a_second_copy_does_not_open(tmp_path) -> None:
    code = f"""
import sys, pathlib
from PySide6.QtCore import QLockFile
from forge_master.ui import app
app.STORAGE_DIRECTORY = pathlib.Path({str(tmp_path)!r})
app.QMessageBox = type("Box", (), {{"information": staticmethod(lambda *a: print("TOLD", a[2]))}})
class Opened(Exception): ...
def opening(*a): raise Opened
app.carry_over = opening
try:
    app.run(); print("REFUSED")
except Opened:
    print("OPENED", flush=True)
    if len(sys.argv) > 1: sys.stdin.read()
"""
    # The lock lives as long as run() does, so the first copy is held open inside it.
    code = code.replace("def opening(*a): raise Opened", """def opening(*a):
    print("OPENED", flush=True)
    if len(sys.argv) > 1: sys.stdin.read()
    raise Opened""")
    command = [sys.executable, "-c", code]
    first = subprocess.Popen([*command, "stay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert first.stdout.readline().strip() == "OPENED"
        second = subprocess.run(command, capture_output=True, text=True, timeout=60)
        assert "REFUSED" in second.stdout and "already open" in second.stdout
    finally:
        first.kill()
        first.wait()
    # A copy that was ended by force leaves nothing in the way.
    assert "OPENED" in subprocess.run(command, capture_output=True, text=True, timeout=60).stdout


@pytest.mark.parametrize("text, value", [
    ("25,000", 25e3), ("1,250,000", 125e4), ("1.250.000", 125e4), ("1.250", 1.25), ("1,25", 1.25),
    ("3.17m", 3.17e6), ("12,5k", 12.5e3), ("437k", 437e3), ("0", 0.0), ("x", None),
])
def test_amounts_as_people_type_them(text, value) -> None:
    assert parse_amount(text) == pytest.approx(value) if value is not None else parse_amount(text) is None


def test_every_amount_that_is_shown_can_be_read_again() -> None:
    for power in range(0, 24):
        for lead in (1.0, 2.345, 9.999, 9.99996):
            value = lead * 10**power
            assert "e" not in format_amount(value)
            assert parse_amount(format_amount(value)) == pytest.approx(value, rel=1e-3)


def test_no_word_of_the_app_is_given_twice() -> None:
    """The second one of two equal keys wins without a sound."""
    import ast
    from pathlib import Path

    from forge_master.ui import translations

    for node in ast.walk(ast.parse(Path(translations.__file__).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Dict):
            names = [key.value for key in node.keys if isinstance(key, ast.Constant)]
            assert len(names) == len(set(names)), sorted({name for name in names if names.count(name) > 1})
    assert "of 4" in Translator()("tech_done", read=3, total=4) and STRINGS["tech_tier_done"]


def test_progress_of_before_has_no_mode() -> None:
    kept = Progress().to_dict()
    del kept["advise_only"]
    assert Progress.from_dict(json.loads(json.dumps(kept))).advise_only is False
