"""Regenerate units.json and presets.json of forge_master/game/data from a checkout of
https://github.com/1vcian/fm.

Usage: python tools/extract_presets_units.py PATH_TO_FM [CONFIG_VERSION]

CONFIG_VERSION is a folder of public/parsed_configs; the newest one is used by default.
Grouping, names and arena places follow src/presets/presetList.ts and src/pages/PresetBuilds.tsx.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from math import sqrt
from pathlib import Path

from extract_game_data import OUTPUT, read

DATA = OUTPUT.parent

STAT_IDS = {
    "CriticalChance": "critical_chance",
    "CriticalMulti": "critical_damage",
    "BlockChance": "block_chance",
    "HealthRegen": "health_regen",
    "LifeSteal": "lifesteal",
    "DoubleDamageChance": "double_chance",
    "DamageMulti": "damage",
    "MeleeDamageMulti": "melee_damage",
    "RangedDamageMulti": "ranged_damage",
    "AttackSpeed": "attack_speed",
    "SkillDamageMulti": "skill_damage",
    "SkillCooldownMulti": "skill_cooldown",
    "HealthMulti": "health",
}

# Category in the presets file -> tag kind and label, as in presetList.ts.
CATEGORIES = {
    "power": ("power", "Most Power"),
    "dpsMelee": ("dps", "DPS Melee"),
    "dpsRanged": ("dps", "DPS Ranged"),
    "hpsMelee": ("hps", "HPS Melee"),
    "hpsRanged": ("hps", "HPS Ranged"),
    "quest": ("quest", "Main Quest"),
    "lab": ("lab", "PvP lab"),
}
UNRANKED_LABELS = {"power", "lab"}


def extract_units(configs: Path, version: str) -> dict:
    names = read(configs / "Localization.json")
    counts = read(configs / version / "SecondaryStatPetUnlockLibrary.json")
    units = []
    for kind, library in (("pet", "PetLibrary"), ("mount", "MountLibrary")):
        for row in read(configs / version / f"{library}.json").values():
            unit = row[f"{kind.title()}Id"]
            name = names[f"{kind}s"][f"{unit['Rarity']}_{unit['Id']}"]["en"]
            units.append([kind, unit["Rarity"], name, row.get("Type")])
    return {
        "version": version,
        "substats_by_rarity": {rarity: row["NumberOfSecondStats"] for rarity, row in counts.items()},
        "units": units,
    }


def presets_file(folder: Path) -> Path:
    """The 100% perfection file; a fairy season's own file replaces the plain one."""
    files = [path for path in folder.glob("ProfilePresets*.json") if not re.search(r"\.p\d+\.json$", path.name)]
    if not files:
        raise SystemExit(f"no preset builds in {folder}")
    return max(files, key=lambda path: (path.name != "ProfilePresets.json", path.name))


def stat_names(fm: Path) -> dict[str, str]:
    source = (fm / "src" / "utils" / "statNames.ts").read_text(encoding="utf-8")
    return dict(re.findall(r"^\s*'(\w+)': '([^']+)',", source, re.MULTILINE))


def roll_counts(profile: dict) -> list[tuple[str, int]]:
    bodies = [*profile["items"].values(), *profile["pets"]["active"], profile["mount"]["active"]]
    counts = Counter(stat["statId"] for body in bodies if body for stat in body.get("secondaryStats") or ())
    return sorted(counts.items(), key=lambda entry: (-entry[1], entry[0]))


def arena_places(standings: list[dict]) -> dict[str, tuple[int, int, float]]:
    """Build key -> (position, shared place, win rate). Builds closer than the noise share a place."""
    noise = 0.5 / sqrt(standings[0]["battles"]) if standings else 0
    places: dict[str, tuple[int, int, float]] = {}
    lead, place = 0, 0
    for index, row in enumerate(standings):
        if index == 0 or standings[lead]["winRate"] - row["winRate"] > noise:
            lead, place = index, place + 1
        for key in (row["key"], *row.get("same", ())):
            places[key] = (index, place, row["winRate"])
    return places


def group_builds(presets: list[dict]) -> list[tuple[dict, list[dict]]]:
    """Presets that fight the same are one build: (first preset, all of them)."""
    groups: dict[str, list[dict]] = {}
    for preset in presets:
        profile = {k: v for k, v in preset["profile"].items() if k not in ("id", "name", "isShared")}
        groups.setdefault(preset.get("fightKey") or json.dumps(profile), []).append(preset)
    return [(group[0], group) for group in groups.values()]


def significant(value: float) -> int:
    # The 24 h test of a build without healing can end slightly below zero.
    return max(0, int(float(f"{value:.4g}")))


def extract_presets(fm: Path, configs: Path, version: str) -> dict:
    file = read(presets_file(configs / version))
    localization = read(configs / "Localization.json")
    labels = stat_names(fm)
    weapons = {
        (row["Age"], row["Idx"]): localization["items"][str(row["LocalizationId"])]["en"]
        for row in read(configs / "AutoItemMapping.json").values()
        if row["TypeName"] == "Weapon"
    }

    def unit(kind: str, row: dict) -> str:
        return localization[kind][f"{row['rarity']}_{row['id']}"]["en"]

    def attack(preset: dict) -> str:
        """The weapon skins the build can attack with, or the weapon whose own attack it uses."""
        looks = [preset["animation"], *preset.get("equivalents", {}).get("animations", ())]
        own = next((look for look in looks if look["source"] == "weapon"), None)
        if own:
            weapon = weapons[preset["profile"]["items"]["Weapon"]["age"], own["weaponIdx"]]
            return f"{weapon}, any skin"
        sets = (re.sub(r"Set$", "", look["setId"]) for look in looks)
        return " / ".join(re.sub(r"([a-z])([A-Z])", r"\1 \2", name) for name in sets) + " skin"

    def fairy(preset: dict) -> str | None:
        return (preset["profile"]["misc"].get("fairy") or {}).get("name")

    def base_name(preset: dict) -> tuple[str, str | None]:
        top = [labels.get(stat, stat) for stat, _ in roll_counts(preset["profile"])[:3]]
        return " + ".join(top) or "No substats", fairy(preset)

    places = arena_places(file.get("tournament", {}).get("standings", []))
    groups = group_builds(file["presets"])
    totals = Counter(base_name(first) for first, _ in groups)
    seen: Counter = Counter()
    names = {}
    for first, _ in sorted(groups, key=lambda group: places.get(group[0]["key"], (10**9,))[0]):
        base = base_name(first)
        seen[base] += 1
        variant = f", Variant {seen[base]}" if totals[base] > 1 else ""
        names[first["key"]] = f"{base[0]}{variant}, {base[1] or 'no fairy'}"

    builds = []
    for first, group in groups:
        profile, metrics = first["profile"], first["metrics"]
        tags = []
        for preset in group:
            kind, label = CATEGORIES[preset["category"]]
            suffix = "" if kind in UNRANKED_LABELS else f" #{preset['rank']}"
            tags.append([kind, label + suffix, preset["rank"]])
        _, place, win_rate = places.get(first["key"], (None, None, None))
        builds.append(
            {
                "key": first["key"],
                "name": names[first["key"]],
                "tags": tags,
                "description": first["description"],
                "is_ranged": first["weapons"] == "ranged",
                "attack": attack(first),
                "rolls": {STAT_IDS[stat]: count for stat, count in roll_counts(profile)},
                "pets": [unit("pets", pet) for pet in profile["pets"]["active"] if pet],
                "mount": unit("mounts", profile["mount"]["active"]),
                "skills": [localization["skills"][skill["id"]]["en"] for skill in profile["skills"]["equipped"]],
                "fairy": fairy(first),
                "arena_win_rate": None if win_rate is None else round(win_rate, 4),
                "arena_rank": place,
                "dps": significant(metrics["testedDps"]),
                "hps": significant(metrics["testedHps"]),
                "quest": metrics["quest"]["label"],
            }
        )
    return {"version": version, "builds": builds}


def write(name: str, data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
    (DATA / name).write_text(text, encoding="utf-8", newline="\n")
    print(f"{DATA / name}: config {data['version']}, {len(text) // 1024 + 1} KB")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    checkout = Path(sys.argv[1])
    parsed = checkout / "public" / "parsed_configs"
    config = sys.argv[2] if len(sys.argv) == 3 else max(read(parsed / "versions.json"))
    write("units.json", extract_units(parsed, config))
    write("presets.json", extract_presets(checkout, parsed, config))
