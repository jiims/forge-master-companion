from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from forge_master.domain.history import MOST_MOMENTS, History, stage_name, stage_number

NOW = datetime(2026, 12, 24, 18, 0)


@pytest.mark.parametrize("stage, number", [
    ("Normal 1-1", 1), ("Normal 1-10", 10), ("Normal 2-1", 11), ("Normal 11-20", 210),
    ("Hard 1-1", 211), ("Hard 2-14", 234),
])
def test_battles_are_counted_through(stage, number):
    assert stage_number(stage) == number
    assert stage_name(number) == stage


@pytest.mark.parametrize("stage", ["Hard 1-11", "Hard 12-1", "Hord 2-3", "Hard 2-0", "2-3"])
def test_what_is_no_battle(stage):
    assert stage_number(stage) is None


def test_readings_close_together_are_one_moment():
    history = History()
    history.note(NOW, stage="Hard 2-14")
    history.note(NOW + timedelta(minutes=5), power=1.51e9, damage=None)
    history.note(NOW + timedelta(minutes=6))
    history.note(NOW + timedelta(hours=3), stage="Hard 2-16")
    assert len(history.moments) == 2
    assert [value for _, value in history.line("power")] == [1.51e9]
    assert [value for _, value in history.line("stage")] == [234, 236]
    history.upgraded(NOW, "forge", "18")
    assert History.from_dict(json.loads(json.dumps(history.to_dict()))) == history


def test_it_does_not_grow_for_ever_and_keeps_its_beginning():
    history = History()
    for hour in range(0, 2 * (MOST_MOMENTS + 700), 2):
        history.note(NOW + timedelta(hours=hour), power=float(hour))
    assert len(history.moments) <= MOST_MOMENTS
    assert history.moments[0].power == 0.0
    whens = [moment.when for moment in history.moments]
    assert whens == sorted(whens)
