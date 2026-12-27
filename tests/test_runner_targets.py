"""An answer counts only when the screen bears it out."""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_runner import EQUIP, FAST, SELL, item, popup, run

from forge_master.domain.item import Item
from forge_master.domain.profile import Profile, WeaponPreference
from forge_master.vision.screen import Observation, ScreenState

# The picture that comes with a tap is always too old to judge it by, so scripts repeat what follows one.
SETTLED = replace(FAST, answer_timeout=0.0, batch_idle_timeout=60.0)
WORN = item("Old Ring", ("lifesteal", 5.0), ("attack_speed", 6.0))
NEW = item("New Ring", ("lifesteal", 19.0), ("attack_speed", 38.0))
HALF_READ = Item("Old Ring", WORN.substats[:1], complete=False)
# A covered popup: a window or a fade, for one look.
AWAY = Observation(ScreenState.UNKNOWN)


@pytest.fixture
def profile() -> Profile:
    return Profile(frozenset({"lifesteal", "attack_speed"}), 90.0, WeaponPreference.ANY)


def confirmed(events) -> list:
    return [event.item for event in events if event.key == "equip_confirmed"]


@pytest.mark.parametrize("worn", [WORN, None])
def test_an_equip_lost_behind_a_window_is_not_counted(profile: Profile, worn) -> None:
    offered = popup(NEW, worn)
    client, runner, events = run([offered, offered, AWAY, offered, offered], profile, SETTLED)
    assert confirmed(events) == []
    assert runner.statistics.items_equipped == 0
    assert client.taps == [EQUIP, EQUIP]


def test_an_equip_is_not_counted_while_the_old_item_is_still_worn(profile: Profile) -> None:
    other = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    client, runner, events = run([popup(NEW, WORN), popup(NEW, WORN), popup(other, WORN), popup(other, WORN)], profile, SETTLED)
    assert confirmed(events) == []
    assert runner.statistics.items_equipped == 0
    assert client.taps == [EQUIP, SELL]


def test_the_next_item_of_the_pile_confirms_the_equip(profile: Profile) -> None:
    other = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    _, _, events = run([popup(NEW, WORN), popup(NEW, WORN), popup(other, NEW), popup(other, NEW)], profile, SETTLED)
    assert confirmed(events) == [NEW]


def test_a_worn_item_half_read_is_read_again(profile: Profile) -> None:
    script = [popup(NEW, HALF_READ), popup(NEW, WORN), popup(NEW, WORN)]
    client, _, events = run(script, profile, SETTLED)
    assert client.taps == [EQUIP]
    assert not [event for event in events if event.key == "holding"]


def test_a_worn_item_never_read_still_holds(profile: Profile) -> None:
    client, _, events = run([popup(NEW, HALF_READ)] * 4, profile, SETTLED)
    assert client.taps == []
    assert [event.key for event in events].count("holding") == 1


def test_advice_follows_an_equip_the_player_made(profile: Profile) -> None:
    other = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    settings = replace(SETTLED, advise_only=True)
    client, _, events = run([popup(NEW, WORN), popup(other, NEW)], profile, settings)
    assert confirmed(events) == [NEW]
    assert client.taps == []
