"""The look, the alerts, the session report and the timers, as the window puts them together."""

from __future__ import annotations

import time

import pytest

from forge_master.bot.build_scanner import BuildScanned
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.domain.decision import Decision, RejectionReason, Verdict
from forge_master.domain.item import Item, Substat
from forge_master.domain.progress import Progress
from forge_master.domain.timers import Timer
from forge_master.game.skills import Skill
from forge_master.ui import app as app_module, theme

GUN = Item("[Interstellar] Ray Gun", (Substat("lifesteal", 17.9),), damage=2e6)
RING = Item("[Interstellar] Rarium Ring", (Substat("lifesteal", 7.9),), damage=1e6)
SELL = Decision(Verdict.SELL, RejectionReason.UNSELECTED_SUBSTAT, "lifesteal")


class Running(app_module.BotWorker):
    """The equip helper as the window sees it, without a phone."""

    def __init__(self) -> None:
        app_module.QObject.__init__(self)


@pytest.fixture
def alerts(window, monkeypatch):
    shown = []
    monkeypatch.setattr(window._alerts, "show", lambda *words: shown.append(words))
    window._worker = Running()
    window._running_since = time.monotonic()
    yield shown
    window._worker = None


def decided(item: Item, decision: Decision = SELL) -> BotEvent:
    return BotEvent(EventLevel.DECISION, "decision", {}, decision, item)


def test_the_look_changes_everywhere_and_is_remembered(window, tmp_path) -> None:
    assert not theme.look().dark
    stat = window._checkboxes["lifesteal"]
    stat.setChecked(True)
    assert "\n" not in stat.text()
    window._look_button.click()
    assert theme.look().dark and "\n" in stat.text()
    for page in range(len(app_module.PAGES)):
        window._pages.setCurrentIndex(page)
    window._store_profile()
    assert Progress.load(tmp_path / "progress.json").theme == "dark"
    again = app_module.MainWindow()
    assert theme.look().dark
    again._settings_page.look_chosen.emit("light")
    assert not theme.look().dark
    again.close()


def test_every_look_can_be_read(window) -> None:
    for look in theme.LOOKS.values():
        assert theme.contrast(look.text, look.card) >= 7
        assert theme.contrast(look.muted, look.card) >= 4.5
        for ground, color in look.tags.values():
            assert theme.contrast(color, ground) >= 4.5


def test_the_report_counts_what_happened(window, tmp_path) -> None:
    window._progress.forge_level = 27
    window._on_event(decided(RING))
    window._on_event(BotEvent(EventLevel.WARNING, "tap_lost"))
    window._on_event(decided(RING))  # the same one, judged again
    window._on_event(decided(GUN, Decision(Verdict.EQUIP)))
    window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {}, None, GUN))
    window._on_event(BotEvent(EventLevel.ACTION, "mission_joined"))
    assert dict(window._session.counts) == {"forged": 2, "sold": 1, "equipped": 1, "missions": 1}
    assert sum(window._session.drops[27, None].values()) == 2
    # And what was equipped is on My profile at once.
    assert window._progress.collection.items["Weapon"].name == "Ray Gun"
    window._store_profile()
    assert Progress.load(tmp_path / "progress.json").tally.counts["forged"] == 2


def test_two_equal_items_in_a_row_are_two_items(window) -> None:
    window._on_event(decided(RING))
    window._on_event(decided(RING))
    assert window._session.counts["forged"] == 2


def test_it_calls_when_it_stops_by_itself_only(window, alerts) -> None:
    window._on_event(BotEvent(EventLevel.ERROR, "device_error", {"error": "cable pulled"}))
    window._on_event(BotEvent(EventLevel.INFO, "stopped"))
    assert len(alerts) == 1 and "cable pulled" in alerts[0][1]
    window._asked_to_stop = True
    window._on_event(BotEvent(EventLevel.INFO, "stopped"))
    assert len(alerts) == 1


def test_it_calls_once_when_stuck(window, alerts, monkeypatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(app_module.time, "monotonic", lambda: now[0])
    stuck = BotEvent(EventLevel.WARNING, "unknown_screen")
    for seconds in (0, 30, 31, 40):
        now[0] += seconds
        window._on_event(stuck)
    assert len(alerts) == 1
    window._on_event(decided(RING))
    window._on_event(stuck)
    assert len(alerts) == 1  # it had gone on in between


def test_it_calls_for_the_highest_tier_only(window, alerts) -> None:
    def equip(name: str) -> None:
        item = Item(name, damage=1e6)
        window._on_event(BotEvent(EventLevel.ACTION, "equip_confirmed", {}, None, item))

    equip("[Interstellar] Ray Gun")
    equip("[Interstellar] Rarium Ring")
    assert len(alerts) == 2
    equip("[Space] Space Helmet")
    assert len(alerts) == 2
    window._settings_page.load("light", frozenset())
    equip("[Interstellar] Ray Gun")
    assert len(alerts) == 2


def test_a_timer_calls_once(window, alerts) -> None:
    window._timers_page.load([Timer("egg", "Mythic", time.time() - 1)])
    window._check_timers()
    window._check_timers()
    assert len(alerts) == 1 and "Mythic" in alerts[0][1]


def test_a_build_read_brings_the_skills_and_the_forge_level(window) -> None:
    skills = (Skill("Drone", 6e6),)
    window._on_scan_event(BuildScanned(1e6, 1e7, {}, skills, 27))
    assert window._build_page.skills == skills and window._progress.forge_level == 27
    # A second reading that could not read them all leaves what is there.
    window._on_scan_event(BuildScanned(2e6, 1e7, {}, None, None))
    assert window._build_page.skills == skills and window._progress.forge_level == 27


def test_the_look_button_is_quick_and_keeps_the_webhook(window) -> None:
    address = "https://discord.com/api/webhooks/1/abc"
    window._settings_page.load("light", frozenset({"trouble"}), address, frozenset({"egg"}))
    window.show()
    app_module.QApplication.processEvents()
    started = time.monotonic()
    window._switch_look()
    app_module.QApplication.processEvents()
    assert time.monotonic() - started < 0.9
    # Only the page that shows is gone through, and the others when they are opened.
    assert window._undressed == set(app_module.PAGES) - {"equip"}
    assert not window.styleSheet()
    for index, name in enumerate(app_module.PAGES):
        window._menu.setCurrentRow(index)
        assert name not in window._undressed
        assert theme.look().card in window._pages.widget(index).styleSheet()
    window._menu.setCurrentRow(0)
    window._switch_look()
    page = window._settings_page
    assert window._progress.webhook == window._alerts.webhook == address
    assert page.discord == {"egg"} and page.alerts == {"trouble"}
