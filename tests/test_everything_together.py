"""Everything switched on at once, with lost cables, lost connections, slow pictures and stops at bad moments."""

from __future__ import annotations

import random
from types import SimpleNamespace

import pytest
import whole_game
from test_chores import a_player, pictures, wishes_for  # noqa: F401 - fixture
from test_dailies import pages  # noqa: F401 - fixture
from test_end_to_end import screens  # noqa: F401 - fixture

from forge_master.bot import chores, missions, reconnect, runner, scanner
from forge_master.bot.chores import Live, Wishes
from forge_master.bot.runner import BotEvent, BotSettings
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.profile import Profile
from forge_master.ui import app


@pytest.fixture(scope="module")
def art(pages, pictures, screens):  # noqa: F811
    return whole_game.Art(pages, pictures, screens)


@pytest.mark.parametrize("seed, faults, lag", [(9, 0.02, 1.2), (12, 0.004, 0.5), (2, 0.0, 0.0)])
def test_no_part_gets_in_the_way_of_another(monkeypatch, art, seed, faults, lag) -> None:
    dice = random.Random(seed)
    game = whole_game.World(art, seed, faults, lag, minutes=6)
    for module in (runner, missions, scanner, chores, reconnect):
        if hasattr(module, "time"):
            monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=game.clock.monotonic))
        monkeypatch.setattr(module, "threading", SimpleNamespace(Event=whole_game.Event))
    monkeypatch.setattr(app, "DIAGNOSTICS_DIRECTORY", None)
    levels = a_player(3)
    live = Live(True, Wishes(True, True, levels, wishes_for(levels).choose, True, 150.0), DailyPlan(True, True, {}))
    heard = []
    while game.clock.now < game.end:
        if dice.random() < 0.6:
            profile = Profile(frozenset({"double_chance", "attack_speed"}), 90.0)
            worker = app.BotWorker(game, profile, BotSettings(), live)
        else:
            worker = app.IdleWorker(game, live, (lambda card: False) if dice.random() < 0.5 else None)
        worker.event.connect(heard.append)
        game.stop_at, game.stopper = game.clock.now + dice.uniform(20, 200), worker.stop
        worker.start()
        game.stopper, game.clock.now = None, game.clock.now + 2
    keys = [event.key for event in heard if isinstance(event, BotEvent)]
    assert not game.wrong and not {"unexpected_error", "taps_ignored"} & set(keys)
    assert game.count["joined"] and not game.count["missed"], game.log
    equipped = [entry[1:] for entry in game.log if entry[0] == "equipped"]
    assert equipped in ([], [("Rarium Ring", "Mobius Ring")])
    assert ("sold", "Rarium Ring", "Mobius Ring") not in game.log
    assert game.daily.log and keys.count("unknown_screen") < 20
