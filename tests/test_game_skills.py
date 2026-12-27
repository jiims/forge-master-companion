from __future__ import annotations

import json
from pathlib import Path

import pytest

from forge_master.domain.profile import Profile
from forge_master.game.combat import BuildStats, estimate, swap
from forge_master.game.skills import BY_ID, SKILLS, Skill, find_skill, read_skill

MORALE = "Be inspired and increase your Damage by 10.1m and Health by 81.1m for 10.0 seconds"


def test_every_skill_is_found_by_its_name_and_pets_are_not() -> None:
    assert len(SKILLS) == 27
    assert all(find_skill(f"[{skill.rarity}] {skill.name}") is skill for skill in SKILLS)
    assert find_skill("[Mythic] Spectral Tiger") is None and find_skill("[Mythic] Genie") is None


def test_the_popup_jim_sent_is_read_with_or_without_its_level() -> None:
    morale = find_skill("[Legendary]Morale")
    assert read_skill(morale, 13, MORALE) == Skill("Morale", 10.1e6, 81.1e6)
    assert read_skill(morale, None, MORALE) == Skill("Morale", 10.1e6, 81.1e6)
    assert read_skill(morale, 13, "Be inspired for 10.0 seconds") is None


def test_the_damage_of_one_hit_is_told_from_that_of_all_of_them() -> None:
    meteor, base = BY_ID["Meteorite"], BY_ID["Meteorite"].damage[13]
    whole, each = f"deals {base * 50 / 1e6:.4g}m damage", f"5 meteors dealing {base * 10 / 1e6:.4g}m each"
    for text in (whole, each):
        assert read_skill(meteor, 14, text).damage == pytest.approx(base * 50, rel=0.01)


def test_damage_skills_add_their_own_damage() -> None:
    build = BuildStats(1e6, 1e7, False, {"critical_chance": 100.0}, skills=(Skill("Bomb", 6e6),))
    without = estimate(BuildStats(1e6, 1e7, False, {"critical_chance": 100.0}))
    # A cast every 61 + 1 ticks, and no critical hits.
    assert estimate(build).dps - without.dps == pytest.approx(6e6 / 6.2)
    assert estimate(build).skill_dps == pytest.approx(6e6 / 6.2)
    assert estimate(build).hps == without.hps


def test_a_buff_raises_every_weapon_hit_while_it_lasts() -> None:
    plain = BuildStats(1e6, 1e7, False)
    buffed = BuildStats(1e6, 1e7, False, skills=(Skill("Morale", 1e6, 1e7),))
    share = 100 / (101 + 81)
    assert estimate(buffed).dps / estimate(plain).dps == pytest.approx(1 + share)
    assert estimate(buffed).hps == pytest.approx(1e7 / 18.2)


def test_skill_substats_count_once_there_are_skills() -> None:
    skills = (Skill("Lightning", 5e6),)
    base = BuildStats(1e6, 1e7, False, skills=skills)
    better = swap(base, (0, 0), {}, (0, 0), {"skill_damage": 30.0, "skill_cooldown": 7.0})
    assert better.skills == skills
    assert estimate(better).skill_dps > 1.3 * estimate(base).skill_dps
    alone = swap(BuildStats(1e6, 1e7, False), (0, 0), {}, (0, 0), {"skill_damage": 30.0})
    assert estimate(alone).dps == estimate(BuildStats(1e6, 1e7, False)).dps


def test_skills_are_saved_and_older_files_still_open(tmp_path: Path) -> None:
    profile = Profile(
        frozenset({"health"}), build=BuildStats(1.0, 2.0, True, skills=(Skill("Bomb", 6e6),))
    )
    profile.save(tmp_path / "profile.json")
    assert Profile.load(tmp_path / "profile.json") == profile
    old = json.loads((tmp_path / "profile.json").read_text())
    del old["build"]["skills"]
    assert Profile.from_dict(old).build.skills == ()
