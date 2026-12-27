"""A computer without any memory left: one report in plain words, and the app goes on by itself."""

from __future__ import annotations

import errno
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from test_bug_report import reports, unpack
from test_loop_against_a_game import Clock
from test_runner_mishaps import Phone, follow

from forge_master import memory
from forge_master.bot.runner import EventLevel
from forge_master.device import adb
from forge_master.device.adb import AdbClient, DeviceError, DeviceShortOfMemory
from forge_master.ui import app, notes
from forge_master.vision.screen import Observation, ScreenState

ONNX = "[ONNXRuntimeError] : 6 : RUNTIME_EXCEPTION : Exception during initialization: bad allocation"


@pytest.mark.parametrize(
    ("error", "short"),
    [
        (MemoryError(), True), (RuntimeError(ONNX), True), (OSError(errno.ENOMEM, "x"), True),
        (cv2.error("OpenCV(5.1.0) alloc.cpp:73: error: (-4:Insufficient memory) Failed to allocate 2672880 bytes"), True),
        (DeviceShortOfMemory("x"), True), (DeviceError("device not found"), False),
        (cv2.error("(-215:Assertion failed) !_src.empty()"), False), (OSError(errno.ENOSPC, "disk full"), False),
        (ZeroDivisionError(), False),
    ],
)
def test_what_counts(error, short) -> None:
    assert memory.is_short(error) is short


@pytest.mark.parametrize("code", [0xC000012D, 0xC000012D - (1 << 32)])
def test_an_adb_that_windows_cannot_start(monkeypatch, tmp_path, code) -> None:
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=code, stdout=b"", stderr=b""))
    with pytest.raises(DeviceShortOfMemory, match="no memory left"):
        AdbClient(tmp_path).list_devices()


def test_a_program_that_cannot_be_made_is_an_error_of_the_phone(monkeypatch, tmp_path) -> None:
    def run(*_, **__):
        raise OSError(errno.ENOMEM, "The paging file is too small")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(DeviceShortOfMemory):
        AdbClient(tmp_path).list_devices()


@pytest.mark.parametrize("serial, asked", [("127.0.0.1:5555", True), ("emulator-5554", False)])
def test_an_emulator_that_was_started_anew_is_found_again(monkeypatch, tmp_path, serial, asked) -> None:
    client, calls = AdbClient(tmp_path, serial), []
    picture, found = np.zeros((4, 3, 3), np.uint8), []

    def look(prelude):
        calls.append(prelude)
        if not found:
            raise DeviceError(f"device '{serial}' not found")
        return picture

    def run(arguments, **_):
        calls.append(arguments[0])
        found.append(True)
        return b""

    monkeypatch.setattr(client, "_capture_once", look)
    monkeypatch.setattr(client, "_run", run)
    if asked:
        assert client.tap_and_capture(1, 2) is picture
        assert calls == ["input tap 1 2; ", "disconnect", "connect", ""]  # the tap is not repeated
    else:
        with pytest.raises(DeviceError):
            client.screenshot()
        assert len(calls) == 1


def test_forging_goes_on_when_there_is_memory_again(monkeypatch) -> None:
    clock = Clock()
    begun, seen = clock.now, []

    def analyze(_):
        if clock.now - begun < 200:
            raise RuntimeError(ONNX)
        seen.append(clock.now)
        return Observation(ScreenState.UNKNOWN)

    phone = Phone(clock)
    _, keys = follow(monkeypatch, phone, analyze, seconds=400)
    assert keys.count("out_of_memory") == 1 and "unexpected_error" not in keys
    assert seen and not phone.taps


def test_it_is_one_report_and_one_pause(window, monkeypatch) -> None:
    now = [5000.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0], time=app.time.time))
    monkeypatch.setattr(memory, "use", lambda: memory.Use(2 << 30, 16 << 30, 300 << 20, (("HD-Player.exe", 9 << 30),)))
    for error in (MemoryError(), RuntimeError(ONNX), RuntimeError(f"{ONNX} elsewhere")):
        try:
            raise error
        except Exception as caught:  # noqa: BLE001
            event = app._failure(caught)
        assert (event.key, event.level) == ("out_of_memory", EventLevel.ERROR)
        window._note(event)
        now[0] += app.REPORT_PAUSE + 1
    (path,) = reports(window)
    summary = unpack(path)["report.txt"].decode()
    assert "2.0 of 16.0 GB left, this app 300 MB, biggest: HD-Player.exe 9.0 GB" in summary
    assert "HD-Player.exe 9.0 GB" in window._trouble_text.text()

    started = []
    monkeypatch.setattr(window, "_run", lambda worker, on_event: started.append(worker))
    monkeypatch.setattr(window._client, "bind", lambda serial: None, raising=False)
    monkeypatch.setattr(window, "_selected_serial", lambda: "x")
    window._missions.setChecked(True)
    window._note(event)
    started.clear()
    window._check_idle()
    assert not started
    now[0] += app.MEMORY_PAUSE
    window._check_idle()
    assert len(started) == 1


def test_a_worker_without_memory_says_so_once_in_a_while(window, monkeypatch) -> None:
    now = [5000.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0], time=app.time.time))
    monkeypatch.setattr(window, "_worker", app.IdleWorker(None, None, None))
    event = app.BotEvent(EventLevel.ERROR, "out_of_memory", {"error": "", "biggest": "?"})
    before = len(window._events)
    for _ in range(5):
        window._on_idle_event(event)
        now[0] += 60
    assert len(window._events) == before + 1
    monkeypatch.setattr(window, "_worker", None)


def test_the_player_is_warned_before_memory_runs_out(window, monkeypatch) -> None:
    now, left, told = [5000.0], [40], []
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0], time=app.time.time))
    monkeypatch.setattr(memory, "use", lambda: memory.Use(left[0] << 30, 80 << 30, 0, (("HD-Player.exe", 33 << 30),)))
    monkeypatch.setattr(window, "_call", lambda *given, **_: told.append(given))
    for gigabytes, calls in ((40, 0), (13, 0), (11, 1), (5, 1), (13, 1), (11, 1), (40, 1), (11, 2)):
        left[0] = gigabytes
        window._check_memory()
        assert len(told) == calls, gigabytes
    alert, event, title, text, trouble = told[0]
    assert (alert, event, title, trouble) == ("memory", "trouble", "alert_memory", True)
    assert "11.0 of 80 GB" in text and "HD-Player.exe 33.0 GB" in text
    assert notes.note(title, window._translate, text).title.endswith("low on memory")


def test_the_player_chooses_when_to_be_warned(window, monkeypatch) -> None:
    used, told = [6.0], []
    monkeypatch.setattr(memory, "use", lambda: memory.Use(12 << 30, 80 << 30, 0, (), int(used[0] * (1 << 30))))
    monkeypatch.setattr(window, "_call", lambda *given, **_: told.append(given[2:4]))
    page = window._settings_page
    window._check_memory()
    assert not told and page.memory_alerts == {"left"}  # exactly 15% is left
    assert "uses 6.0 GB" in page._memory_now.text() and "(15%)" in page._memory_now.text()
    page._limits["left"].setValue(20)
    window._check_memory()
    assert [title for title, _ in told] == ["alert_memory"]
    page._warns["left"].setChecked(False)
    page._warns["emulator"].setChecked(True)
    page._limits["emulator"].setValue(8)
    for now, calls in ((8, 1), (8.1, 2), (30, 2), (7, 2), (9, 2), (6, 2), (9, 3)):
        used[0] = now
        window._check_memory()
        assert len(told) == calls, now
    assert told[1][0] == "alert_emulator" and "8.1 GB" in told[1][1]
    page._limits["emulator"].setValue(5)  # another limit is asked for, so it is news again
    window._check_memory()
    assert len(told) == 4
    window._store_profile()
    kept = app.Progress.load(app.PROGRESS_PATH)
    assert (kept.memory_left, kept.memory_used, kept.memory_alerts) == (20, 5, {"emulator"})


def test_the_choices_of_version_1_1_are_kept() -> None:
    read = app.Progress.from_dict
    assert read({}).memory_alerts == read({"alerts": ["trouble"]}).memory_alerts == {"left"}
    assert read({"alerts": ["timers"]}).memory_alerts == frozenset()
    assert read({"memory_left": 900, "memory_used": 0, "watch_every": 3}).to_dict().items() >= {
        "memory_left": 50, "memory_used": 2, "watch_every": 5}.items()


@pytest.mark.parametrize("name, known", [
    ("HD-Player.exe", True), ("dnplayer.exe", True), ("Ld9BoxHeadless.exe", True), ("MuMuVMHeadless.exe", True),
    ("chrome.exe", False), ("pythonw.exe", False),
])
def test_emulators_are_known_by_name(name, known) -> None:
    assert memory.is_emulator(name) is known


def test_the_log_tells_when_a_program_began_to_grow(window, monkeypatch) -> None:
    now = [5000.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0], time=app.time.time))
    monkeypatch.setattr(memory, "use", lambda: memory.Use(40 << 30, 80 << 30, 0, (("HD-Player.exe", 6 << 30),)))
    for _ in range(81):  # twenty minutes
        window._check_memory()
        now[0] += app.TIMER_CHECK_MS / 1000
    lines = [line for line in window._log.path.read_text().splitlines() if "memory | " in line]
    assert len(lines) == 3 and "HD-Player.exe 6.0 GB" in lines[0]
    monkeypatch.setattr(memory, "use", lambda: None)
    window._check_memory()


def test_nothing_is_asked_of_other_systems() -> None:
    memory.spare_the_player_error_boxes()
    assert memory.use() is None
