from __future__ import annotations

import pytest

from forge_master.domain.progress import Progress
from forge_master.domain.session import Tally
from forge_master.domain.timers import Timer, duration
from forge_master.game.forge import age_chances, max_level, upgrade
from forge_master.game.tech import NODES


def test_the_odds_follow_the_level_each_item_was_forged_at() -> None:
    tally = Tally()
    for level, count in ((10, 3), (20, 1), (0, 5)):
        for _ in range(count):
            tally.drop(level, 4, frozenset())
    compared = tally.compared()
    expected = compared.promised
    assert expected[4] == pytest.approx(3 * age_chances(10)[4] + age_chances(20)[4])
    assert sum(expected.values()) == pytest.approx(4, abs=0.01)
    assert tally.by_age() == {4: 9} and compared.left_out == 5 and compared.dropped == {4: 4}
    assert not Tally().compared().promised


def test_everything_new_survives_a_restart(tmp_path) -> None:
    progress = Progress(theme="dark", alerts=frozenset({"timers"}), forge_level=17)
    progress.tally.drop(17, 6)
    progress.tally.drop(17, 6, frozenset())
    progress.tally.drop(17, 6, frozenset({3, 4}))
    progress.filtered_ages = frozenset({3, 4})
    progress.tally.counts["sold"] = 4
    progress.tally.seconds, progress.tally.since = 90.0, "2026-12-24T10:00"
    progress.timers = [Timer("egg", "Mythic", 5e9), Timer("forge", "18", 6e9, True)]
    progress.save(tmp_path / "p.json")
    assert list(progress.to_dict()["tally"]["drops"]) == ["17"]  # all that older versions can read
    again = Progress.load(tmp_path / "p.json")
    assert (again.theme, again.alerts, again.forge_level) == ("dark", {"timers"}, 17)
    assert again.filtered_ages == {3, 4} and again.tally == progress.tally and again.timers == progress.timers


def test_an_older_file_gets_the_defaults() -> None:
    old = Progress.from_dict({"missions": False})
    assert old.theme == "light" and old.forge_level is None and not old.timers
    assert old.alerts == {"trouble", "top_item", "timers"}


def test_waits_are_written_shortly() -> None:
    assert [duration(s) for s in (0, 1, 61, 3600, 7300, 90061)] == ["0m", "1m", "2m", "1h 0m", "2h 2m", "1d 1h"]
