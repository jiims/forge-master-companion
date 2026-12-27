"""What goes wrong ends up in one file, and nothing private with it."""

from __future__ import annotations

import subprocess
import sys
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from forge_master import bug_report
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bug_report import CrashWatch, Report, SessionLog, write
from forge_master.device import blackbox
from forge_master.device.blackbox import BlackBox
from forge_master.ui import app
from forge_master.ui.translations import STRINGS

SECRET = "https://discord.com/api/webhooks/123456/abc-DEF_ghi"


def unpack(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as pack:
        return {name: pack.read(name) for name in pack.namelist()}


def reports(window) -> list[Path]:
    if window._writing is not None:
        window._writing.join()
    app.QApplication.processEvents()
    return sorted(app.BUGS_DIRECTORY.glob("*.zip")) if app.BUGS_DIRECTORY.exists() else []


def broken() -> BotEvent:
    try:
        raise ZeroDivisionError("a skill of nothing")
    except ZeroDivisionError as error:
        return app._failure(error)


def test_an_error_becomes_one_report(window, monkeypatch) -> None:
    box = BlackBox()
    box.did("tap 540 1521")
    box.saw(np.zeros((1920, 1080, 3), np.uint8))
    monkeypatch.setattr(app, "BLACK_BOX", box)
    window._settings_page._webhook.setText(SECRET)
    window._progress.webhook = SECRET
    window._note(BotEvent(EventLevel.ACTION, "mission_joined"))
    window._note(BotEvent(EventLevel.INFO, "device_error", {"error": f"{Path.home()} {SECRET}"}))
    assert not reports(window)
    event = broken()
    window._note(event)
    window._note(event)  # the same once more is no news
    (path,) = reports(window)
    files = unpack(path)
    summary = files["report.txt"].decode()
    assert "ZeroDivisionError: a skill of nothing" in summary and "test_bug_report.py" in summary
    assert "tap 540 1521" in summary and "1080x1920" in summary
    assert "mission_joined" in files["log.txt"].decode()
    assert len([name for name in files if name.startswith("screens/")]) == 1
    everything = b"".join(files.values())
    assert SECRET.encode() not in everything and b"abc-DEF" not in everything
    assert b'"webhook": true' in files["settings.json"]
    assert str(Path.home()).encode() + b" " not in files["log.txt"]
    assert not window._trouble.isHidden() and "a skill of nothing" in window._trouble_text.text()
    window._trouble_hide.click()
    assert window._trouble.isHidden()


def test_every_kind_of_trouble_has_words_and_ordinary_ones_give_no_report(window) -> None:
    assert app.BUG_KEYS <= STRINGS.keys()
    for key in ("tap_lost", "mission_no_phone", "scan_need_main", "dungeon_lost", "connection_lost", "device_error"):
        window._note(BotEvent(EventLevel.WARNING, key))
    assert not reports(window)


def test_being_stuck_for_long_gives_a_report(window, monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: now[0])
    for _ in range(3):
        window._on_event(BotEvent(EventLevel.WARNING, "unknown_screen"))
    assert not reports(window)
    now[0] += app.STUCK_SECONDS
    window._on_event(BotEvent(EventLevel.WARNING, "unknown_screen"))
    monkeypatch.undo()
    assert window._writing is not None
    window._writing.join()


def test_what_goes_wrong_right_afterwards_is_not_another_report(window, monkeypatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0], time=time.time))
    for key in ("chores_no_eggs_page", "chores_no_research_page", "dungeon_no_page"):
        window._note(BotEvent(EventLevel.WARNING, key))
        now[0] += 15
    assert len(reports(window)) == 1
    now[0] += app.REPORT_PAUSE
    window._note(BotEvent(EventLevel.WARNING, "dungeon_no_page"))  # still news
    assert len(reports(window)) == 2


def test_there_is_never_a_flood(window, monkeypatch) -> None:
    monkeypatch.setattr(app, "REPORT_PAUSE", -1.0)
    for number in range(app.MOST_REPORTS + 5):
        window._note(BotEvent(EventLevel.ERROR, "unexpected_error", {"error": "x", "trace": str(number)}))
    assert len(reports(window)) == app.MOST_REPORTS


def test_a_report_by_hand_has_the_words_of_the_player(window) -> None:
    window._settings_page._bugs_note.setText("the mission was missed")
    window._settings_page._bugs_make.click()
    (path,) = reports(window)
    assert "the mission was missed" in unpack(path)["report.txt"].decode()
    assert path.name in window._settings_page._bugs_state.text()
    assert not window._settings_page._bugs_note.text() and window._trouble.isHidden()


def test_a_report_that_cannot_be_written_is_said(window, monkeypatch) -> None:
    def full(*_):
        raise OSError("disk full")

    monkeypatch.setattr(bug_report, "write", full)
    window._settings_page._bugs_make.click()
    assert not reports(window)
    assert "could not be written" in window._settings_page._bugs_state.text()


@pytest.mark.parametrize("elsewhere", [False, True])
def test_an_error_that_nobody_caught_is_reported(window, monkeypatch, elsewhere) -> None:
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    app._hear_failures(window)

    def fail():
        raise RuntimeError("a page fell over")

    if elsewhere:
        thread = threading.Thread(target=fail)
        thread.start()
        thread.join()
    else:
        try:
            fail()
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
    app.QApplication.processEvents()
    (path,) = reports(window)
    assert "a page fell over" in unpack(path)["report.txt"].decode()
    assert window._events[-1].key == "window_error"


def test_a_crash_is_told_at_the_next_start(tmp_path) -> None:
    code = "import sys, pathlib, faulthandler\nfrom forge_master.bug_report import CrashWatch\n" \
        "watch = CrashWatch(pathlib.Path(sys.argv[1]))\n"
    path = tmp_path / "crash.log"
    subprocess.run([sys.executable, "-c", code + "watch.close()", str(path)], check=True)
    assert not path.exists()
    subprocess.run([sys.executable, "-c", code + "import os; os._exit(1)", str(path)], check=False)
    watch = CrashWatch(path)  # ended from outside, which is no crash
    assert not watch.last
    watch.close()
    subprocess.run([sys.executable, "-c", code + "faulthandler._sigsegv()", str(path)], check=False)
    watch = CrashWatch(path)
    assert "Fatal Python error" in watch.last or "Windows fatal" in watch.last
    watch.close()


def test_the_log_of_the_last_time_is_kept(tmp_path) -> None:
    SessionLog(tmp_path / "session.log").write("before\nthe crash")
    log = SessionLog(tmp_path / "session.log")
    log.write("now")
    files = log.files()
    assert "before / the crash" in files["log_before.txt"] and files["log.txt"].endswith("now\n")


def test_only_the_newest_reports_stay(tmp_path) -> None:
    made = [write(tmp_path, Report("x")) for _ in range(bug_report.KEPT + 3)]
    assert sorted(tmp_path.iterdir()) == made[3:]


def test_the_black_box_spreads_its_pictures(monkeypatch) -> None:
    now, box = [0.0], BlackBox()
    monkeypatch.setattr(blackbox.time, "monotonic", lambda: now[0])
    frames = [np.full((2, 2, 3), number, np.uint8) for number in range(100)]
    for frame in frames:
        box.saw(frame)
        now[0] += 0.3
    kept = [int(frame[0, 0, 0]) for _, frame in box.pictures()]
    assert kept[-1] == 99 and len(kept) <= blackbox.MOST_PICTURES + 1 and kept[-2] - kept[0] >= 30
    assert all(isinstance(at, datetime) for at, _ in box.pictures())


def test_what_the_phone_shows_and_every_tap_get_into_the_black_box(monkeypatch) -> None:
    from forge_master.device import adb

    box, frame = BlackBox(), np.zeros((4, 4, 3), np.uint8)
    monkeypatch.setattr(adb, "BLACK_BOX", box)
    client = adb.AdbClient(Path("adb"), "phone")
    monkeypatch.setattr(client, "_capture_once", lambda prelude: frame)
    client.tap_and_capture(5, 6)
    client.swipe_and_capture((1, 2), (3, 4), 500)
    assert [step for _, step in box.steps()] == ["tap 5 6", "swipe 1 2 3 4 500"]
    assert box.pictures()[-1][1] is frame
