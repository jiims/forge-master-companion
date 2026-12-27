"""Settings written by earlier versions, and files that are damaged."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6.QtWidgets")

from forge_master.ui import app as app_module  # noqa: E402

# As version 21 wrote them: a substat for a few items only, which version 22 replaced by targets.
PROFILE_21 = {
    "selected_stat_ids": ["attack_speed", "lifesteal"], "perfection": 72.0, "weapon_preference": "melee",
    "locale": "tr", "require_all": False, "smart": False, "locked_slots": ["Ring"], "judge": "rules",
    "goal": "damage", "minimum_gain": 1.5, "rarity_first": False, "carried": "lifesteal", "carriers": ["Ring"],
    "swaps": [["Ring", "health", "lifesteal"]], "build": None,
}
# As version 16 wrote them: judged by targets with a least and a most, and nothing said about smart mode.
PROFILE_16 = {
    "selected_stat_ids": ["lifesteal"], "perfection": 80.0, "weapon_preference": "any", "locale": "en",
    "require_all": True, "locked_slots": [], "judge": "targets", "goal": "balanced", "minimum_gain": 1.0,
    "rarity_first": True, "targets": {"lifesteal": [20.0, 45.0]}, "build": None,
}
# As version 13 wrote them: no word yet on which Discord messages it knows, or on who asked for what.
PROGRESS_13 = {
    "cards": [], "tech": {}, "missions": False, "theme": "dark", "alerts": ["timers"], "lock_roll": 55,
    "lock_every": False, "webhook": "", "discord": ["egg"], "chores": ["eggs", "research", "timers"],
}


def files(window):
    return tuple(json.loads(path.read_text("utf-8")) for path in (app_module.PROFILE_PATH, app_module.PROGRESS_PATH))


def reopen(window, profile=None, progress=None):
    """The window over files of the test, saved and closed again."""
    if profile is not None:
        app_module.PROFILE_PATH.write_text(profile if isinstance(profile, str) else json.dumps(profile), "utf-8")
    if progress is not None:
        app_module.PROGRESS_PATH.write_text(progress if isinstance(progress, str) else json.dumps(progress), "utf-8")
    made = app_module.MainWindow()
    made.close()
    return made


def kept(name: str) -> list:
    return list(app_module.PROFILE_PATH.parent.glob(f"{name}.damaged-*"))


def test_settings_of_version_21_stay_and_stay_the_same(window) -> None:
    reopen(window, profile=PROFILE_21)
    first = files(window)
    for name, value in PROFILE_21.items():
        if name not in ("carried", "carriers", "locale"):
            assert first[0][name] == value, name
    assert "locale" not in first[0]
    reopen(window)
    assert files(window)[0] == first[0]


def test_settings_of_version_16_load_without_the_old_targets(window) -> None:
    reopen(window, profile=PROFILE_16)
    profile, _ = files(window)
    assert (profile["judge"], profile["targets"], profile["minimum_gain"]) == ("rules", {}, 3.0)
    assert profile["selected_stat_ids"] == ["lifesteal"]


def test_an_old_progress_file_switches_nothing_on_that_acts_in_the_game(window) -> None:
    reopen(window, progress=PROGRESS_13)
    first = files(window)
    progress = first[1]
    assert progress["chores"] == [] and not progress["dailies"]["dungeons"] and not progress["dailies"]["challenges"]
    assert (progress["missions"], progress["theme"], progress["alerts"]) == (False, "dark", ["timers"])
    assert (progress["lock_roll"], progress["lock_every"]) == (55, False)
    reopen(window)
    assert files(window) == first


@pytest.mark.parametrize("text", [
    "", "\0" * 64, '{"selected_stat_ids": ["lifes', "[]", "null",
    json.dumps(PROFILE_21 | {"perfection": float("inf")}),
    json.dumps(PROFILE_21 | {"perfection": float("nan")}),
    json.dumps(PROFILE_21 | {"build": {
        "total_damage": 1.0, "total_health": 1.0, "is_ranged": True, "substats": {}, "windup": float("inf"),
    }}),
])
def test_a_damaged_profile_is_set_aside(window, text) -> None:
    reopen(window, profile=text)
    assert len(kept("profile")) == 1
    assert kept("profile")[0].read_text("utf-8") == text


@pytest.mark.parametrize("damage", [
    {"cards": [{
        "kind": "item", "name": "Holy Gown", "tier": "Divine", "slot": "x", "substats": [], "damage": 0.0,
        "health": 1.0, "equipped": True, "locked": False, "complete": True,
    }]},
    {"holdings": {"pet": {"ascension": "x"}}},
    {"holdings": {"pet": {"level": 1e308}}},
    {"holdings": {"pet": {"amount": "lots"}}},
    {"history": {"moments": [{"when": "2026-10-01T00:00:00", "power": "x"}]}},
    {"history": {"moments": [{"when": "2026-10-01T00:00:00", "stage": 3}]}},
    {"hammers": 10**30},
])
def test_progress_that_no_page_can_show_is_set_aside(window, damage) -> None:
    build = {"total_damage": 5e6, "total_health": 6e6, "is_ranged": False, "substats": {}}
    reopen(window, profile=PROFILE_21 | {"build": build}, progress=PROGRESS_13 | damage)
    assert len(kept("progress")) == 1
    assert files(window)[1]["chores"] == []
    reopen(window)
    assert len(kept("progress")) == 1
