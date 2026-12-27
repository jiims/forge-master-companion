"""Best for my build: the items judged by what they do for damage and survival."""

from __future__ import annotations

from forge_master.domain.decision import DecisionEngine, RejectionReason
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Goal, Judge, Profile
from forge_master.domain.stats import StatCatalog
from forge_master.game.combat import BuildStats

CATALOG = StatCatalog.load()


def ring(damage: float) -> Item:
    rolls = (Substat("lifesteal", 10.0), Substat("critical_chance", 6.0))
    return Item("[Interstellar] Rarium Ring", rolls, damage=damage)


def test_the_same_rolls_on_a_stronger_item_are_an_upgrade() -> None:
    build = BuildStats(1e7, 1e8, True, {"lifesteal": 10, "critical_chance": 6})
    engine = DecisionEngine(CATALOG, Profile(frozenset(), judge=Judge.BUILD, goal=Goal.DAMAGE, build=build))
    assert engine.evaluate(ring(2e6), ring(1e6)).is_equip
    assert engine.evaluate(ring(1e6), ring(2e6)).reason is RejectionReason.NOT_AN_UPGRADE
    assert engine.evaluate(ring(1e6), ring(1e6)).reason is RejectionReason.NOT_AN_UPGRADE
