"""The ascension planner, the progress charts and the Discord field, in the window."""

from __future__ import annotations

from datetime import datetime, timedelta

from test_ascension import BUILD, ITEMS, MOUNT, PETS

from forge_master import discord
from forge_master.ui import notes
from forge_master.bot.build_scanner import BuildScanned
from forge_master.bot.runner import BotEvent, EventLevel
from forge_master.bot.scanner import Scanned, StockSeen
from forge_master.domain.progress import Progress
from forge_master.ui import app
from forge_master.vision.card import Stock, WornSkill

ADDRESS = "https://discord.com/api/webhooks/1/abc"


def scan(window, monkeypatch, *events):
    monkeypatch.setattr(window, "_bind_device", lambda: True)
    monkeypatch.setattr(window, "_run", lambda worker, on_event: setattr(window, "_worker", worker))
    window._worker = None
    window.start_scan("scan_ascension")
    for event in events:
        window._on_scan_event(event)
    window._on_finished()
    window._worker = None


FULL = (
    StockSeen(Stock("forge", 1.25e6, level=17, stage="Hard 2-14")),
    *(Scanned(app.replace(card, equipped=True)) for card in (*ITEMS, MOUNT, *PETS)),
    StockSeen(Stock("mount", 6_160, maxed=True)),
    StockSeen(Stock("pet", 73_100, 100, maxed=True)),
    BuildScanned(BUILD.total_damage, BUILD.total_health, dict(BUILD.substats), BUILD.skills, 17, {}, 1.51e9),
)


def test_a_scan_fills_the_planner_and_the_charts(window, monkeypatch):
    scan(window, monkeypatch, *FULL)
    page = window._ascension_page
    holdings = page.holdings
    assert (holdings["forge"].ascension, holdings["forge"].level) == (1, 17)
    assert (holdings["pet"].ascension, holdings["pet"].level, holdings["pet"].amount) == (0, 100, 73_100)
    assert holdings["skill"].ascension == 1
    assert page.plans()["pet"].state == "ready"
    assert page._headline.text() == "Ready to ascend: Pets"
    (moment,) = window._progress.history.moments
    assert (moment.power, moment.stage) == (1.51e9, "Hard 2-14")
    # The first look at the stars is not an ascension.
    assert not window._progress.history.upgrades
    window._save_progress()
    again = Progress.load(app.PROGRESS_PATH)
    assert again.holdings == window._progress.holdings
    assert again.history == window._progress.history


def test_ascending_is_noticed_by_the_next_scan(window, monkeypatch):
    scan(window, monkeypatch, *FULL)
    stronger = [app.replace(pet, equipped=True, damage=50 * pet.damage) for pet in PETS]
    scan(window, monkeypatch, *(Scanned(pet) for pet in stronger), StockSeen(Stock("pet", 100, level=3)))
    assert window._ascension_page.holdings["pet"].ascension == 1
    assert [(u.kind, u.what) for u in window._progress.history.upgrades] == [("ascended", "pet")]


def test_what_is_typed_in_counts(window, monkeypatch):
    scan(window, monkeypatch, *FULL)
    card = window._ascension_page.cards["forge"]
    card._per_day.setText("1k")
    assert "days" in card._why.text() and "Prizes" in card._why.text()
    assert window._progress.holdings["forge"].per_day == 1000


def test_the_pace_of_the_rest_comes_from_the_scans(window, monkeypatch):
    scan(window, monkeypatch, *FULL)
    card = window._ascension_page.cards["mount"]
    assert "days" not in card._why.text() and "day" not in card._names and "more clock winders" in card._verdict.text()
    kept = window._progress.intake.readings["mount"]
    kept[:] = [(when - 4 * 86400, amount - 800) for when, amount in kept]
    amount = window._progress.holdings["mount"].amount
    window._take_stock(Stock("mount", amount))
    assert "at least 200 a day" in card._why.text() and "last 4 days" in card._why.text()
    window._change_holding("mount", amount=amount)  # it is not taken for what was typed in
    assert window._progress.holdings["mount"].per_day == 0
    assert Progress.from_dict(window._progress.to_dict()).intake == window._progress.intake


def test_what_was_not_read_is_named(window, monkeypatch):
    scan(window, monkeypatch, *(entry for entry in FULL if getattr(getattr(entry, "card", None), "kind", "") != "mount"))
    text = window._ascension_page.cards["mount"]._verdict.text()
    assert text == "Not read yet: your equipped mount. Press Scan my account."


def test_the_charts_show_a_line_from_two_readings_on(window):
    history, now = window._progress.history, datetime.now()
    page = window._history_page
    page.refresh()
    assert page._places["power"].currentIndex() == 1
    history.note(now - timedelta(days=2), power=1e9, stage="Hard 2-10")
    history.note(now, power=1.5e9, stage="Hard 2-14")
    page.show_history(history)
    assert page._places["power"].currentIndex() == 0
    assert page._headline.text() == "Power +50%, +4 battles in the main quest"
    page._charts["power"].resize(300, 160)
    assert not page._charts["power"].grab().isNull()


def test_alerts_go_to_the_webhook(window, monkeypatch):
    sent = []
    monkeypatch.setattr(discord, "post_later", lambda *a: (sent.append(a[:2]), a[2]("")))
    page = window._settings_page
    window._try_alert()
    assert not sent
    page._webhook.setText("https://example.org/x")
    assert not page._webhook_try.isEnabled() and window._alerts.webhook == ""
    assert "not a Discord webhook" in page._discord_state.text()
    page._webhook.setText(ADDRESS)
    page._webhook_try.click()
    assert sent[0][0] == ADDRESS and "Sent" in page._discord_state.text()
    window._watch(BotEvent(EventLevel.WARNING, "mission_cannot_leave"))
    assert len(sent[0][1]) == 10  # every kind in its look, and as many as fit in a message
    assert sent[1][1][0].color == notes.RED
    window._on_discord("discord_gone")
    log = window._report_page.log.toPlainText()
    assert "does not know this webhook" in log and "abc" not in log
    assert Progress.from_dict(window._progress.to_dict()).webhook == ADDRESS


def test_the_skills_page_alone_is_enough_for_the_skills(window, monkeypatch):
    """The popups of the skills could not be read on Jim's phone, and the card asked for another scan."""
    seen = Stock("skill", 87_700, level=40, stars=1, worn=tuple(WornSkill("Legendary", n) for n in (17, 14, 13)))
    scan(window, monkeypatch, StockSeen(seen))
    page = window._ascension_page
    found = page.plans()["skill"]
    assert page.holdings["skill"].ascension == 1 and found.state != "unknown" and found.goal
    assert not window._progress.history.upgrades
    window._save_progress()
    assert Progress.load(app.PROGRESS_PATH).holdings == window._progress.holdings
    # Stars that were not seen do not undo an ascension.
    scan(window, monkeypatch, StockSeen(Stock("skill", 80_000, level=41)))
    assert page.holdings["skill"].ascension == 1 and page.holdings["skill"].worn == (("Legendary", 17), ("Legendary", 14), ("Legendary", 13))
