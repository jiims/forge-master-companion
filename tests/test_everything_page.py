from __future__ import annotations


from types import SimpleNamespace

from forge_master.bot import everything
from forge_master.bot.everything import PartBegun, PartDone
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.domain.card import Card
from forge_master.domain.progress import EVERYTHING, Progress
from forge_master.ui import app as app_module
from forge_master.ui.translations import STRINGS

from PySide6 import QtWidgets


def _words(page) -> str:
    return " ".join(made.text() for made in page._summary.findChildren(QtWidgets.QLabel))


def test_the_parts_are_the_same_everywhere() -> None:
    assert everything.PARTS == EVERYTHING


def test_the_ticks_are_kept(window, tmp_path) -> None:
    page = window._dailies_page
    assert page.parts == set(EVERYTHING) and window._go_live().parts == set(EVERYTHING)
    page._ticks["forge"].setChecked(False)
    window._store_profile()
    kept = Progress.load(tmp_path / "progress.json")
    assert kept.everything_parts == set(EVERYTHING) - {"forge"}
    page.load_parts(frozenset({"eggs"}))
    assert page.parts == {"eggs"} and window._go_live().parts == {"eggs"}


def test_unknown_and_missing_parts() -> None:
    assert Progress.from_dict({}).everything_parts == set(EVERYTHING)
    assert Progress.from_dict({"everything_parts": ["eggs", "gems"]}).everything_parts == {"eggs"}
    assert Progress.from_dict({"everything_parts": []}).everything_parts == set()


def test_the_buttons_need_a_phone_and_a_tick(window) -> None:
    assert not window._everything.isEnabled()  # no phone
    window._device_box.addItem("Phone", "phone")
    window._device_box.setCurrentIndex(window._device_box.count() - 1)
    window._show_device()
    assert window._everything.isEnabled()
    for made in window._dailies_page._ticks.values():
        made.setChecked(False)
    assert not window._everything.isEnabled()
    assert not window._dailies_page.scan_bar.buttons["everything_now"].isEnabled()


def test_a_run_is_shown_and_stopped(window, monkeypatch) -> None:
    class Phone:
        def bind(self, serial):
            pass

    class Worker(app_module.ScanWorker):
        def start(self) -> None:
            pass

        def stop(self) -> None:
            self.stopped = True

    monkeypatch.setattr(app_module, "ScanWorker", Worker)
    sent = []
    monkeypatch.setattr(window._alerts, "send", lambda note: sent.append((note.title, note.text)))
    window._client = Phone()
    window._device_box.addItem("Phone", "phone")
    window._device_box.setCurrentIndex(window._device_box.count() - 1)
    window._show_device()
    window._missions.setChecked(False)
    page = window._dailies_page
    page._ticks["forge"].setChecked(False)
    window._everything.click()
    assert window._pages.currentWidget() is page
    assert window._everything.text() == "Stop" and window._everything.isEnabled()
    assert not page._ticks["eggs"].isEnabled() and not page._summary.isHidden()
    window._on_scan_event(PartBegun("eggs"))
    assert "Now: Eggs." in page.scan_bar.status.text()
    opened = BotEvent(EventLevel.ACTION, "chores_egg_opened", {"name": "Rare"})
    won = BotEvent(EventLevel.ACTION, "dungeon_won", {"dungeon": "Invasion", "to": "18-7"})
    window._on_scan_event(opened)
    window._on_scan_event(won)
    window._on_scan_event(PartDone("eggs", "done", (opened, opened)))
    assert sent == [("🏰 Dungeon", r"✅ Won Invasion 18\-7.")]
    assert window._events[-1] == won
    assert "(×2)" in _words(page) and "Done" in _words(page)
    window._everything.click()
    assert window._worker.stopped
    window._on_finished()
    assert window._everything.text() == "Do everything" and page._ticks["eggs"].isEnabled()
    assert "Not run" in _words(page) and "Forge upgrade" not in _words(page)
    page.retranslate()
    assert "Not run" in _words(page)


def test_what_to_improve_next_is_left_out_without_anything_to_say(window) -> None:
    page = window._dailies_page
    page.begin_run()
    page.part_done(PartDone("eggs", "nothing", ()))
    page.finish_run()
    assert window._next_lines() == [] and page._next_title.isHidden()
    window._tech_page._set_tree(1)
    page.show_summary()
    assert not page._next_title.isHidden() and len(window._next_lines()) == 1


def test_a_run_that_never_began_leaves_no_summary(window) -> None:
    window._dailies_page.begin_run()
    window._dailies_page.finish_run()
    assert window._dailies_page._summary.isHidden()


def test_the_worker_runs_it(window, monkeypatch) -> None:
    class Phone:
        def bind(self, serial):
            pass

        def ensure_device(self):
            pass

    built = []

    class Fake:
        def __init__(self, *args, **profiles) -> None:
            built.append((self, args))
            assert {"card_eye", "loadout_eye", "skill_tech"} == set(profiles)

        def run_everything(self) -> None:
            built.append("ran")

        def stop(self) -> None:
            pass

    monkeypatch.setattr(app_module.OcrEngine, "warm_up", lambda self: None)
    monkeypatch.setattr(app_module, "DoEverything", Fake)
    live = app_module.Live(False, app_module.Wishes(), app_module.DailyPlan(), frozenset({"eggs"}))
    worker = app_module.ScanWorker(Phone(), "run_everything", live)
    worker.start()
    fake, args = built[0]
    assert built[1] == "ran" and args[7] is live.wishes and args[8] == {"eggs"} and args[10] is not None
    assert fake.collect_reward == worker._reconnector.collect and fake.missions is args[10]


def test_it_all_has_words() -> None:
    assert all(f"everything_part_{part}" in STRINGS for part in EVERYTHING)


def test_the_advice_and_short_targets_are_named_at_most_three_lines(window) -> None:
    step = SimpleNamespace(piece="Weapon", old="lifesteal", new="damage")
    window._progress.advice = SimpleNamespace(plan=SimpleNamespace(steps=[step]))
    window._tech_page._set_tree(1)
    window._progress.collection.add(Card("item", "Bow", "Stone", (), slot="Weapon", equipped=True))
    window._gear = lambda: {"Weapon": {"lifesteal": 3.0}}
    window._smart.setChecked(True)
    window._wanted = lambda: frozenset({"lifesteal"})
    window._targets["lifesteal"].setValue(20)
    lines = window._next_lines()
    assert len(lines) == 3 and lines[0].startswith("Weapon: replace")
    assert "3 of 20%" in lines[2]
    window._progress.advice = None
