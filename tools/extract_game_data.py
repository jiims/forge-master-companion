"""Regenerate forge_master/game/data/game.json from a checkout of https://github.com/1vcian/fm.

Usage: python tools/extract_game_data.py PATH_TO_FM [CONFIG_VERSION]

CONFIG_VERSION is a folder of public/parsed_configs; the newest one is used by default.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent.parent / "forge_master" / "game" / "data" / "game.json"

# Item type in the game files -> slot name used by the helper.
SLOTS = {
    "Weapon": "Weapon",
    "Helmet": "Helmet",
    "Armour": "Body",
    "Gloves": "Gloves",
    "Belt": "Belt",
    "Necklace": "Necklace",
    "Ring": "Ring",
    "Shoes": "Shoe",
}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def extract(fm: Path, version: str | None = None) -> dict:
    configs = fm / "public" / "parsed_configs"
    version = version or max(read(configs / "versions.json"))
    config = {
        name: read(configs / version / f"{name}.json")
        for name in (
            "GameTiers",
            "WeaponLibrary",
            "SecondaryStatItemUnlockLibrary",
            "ItemAgeDropChancesLibrary",
            "ForgeUpgradeLibrary",
            "AscensionConfigsLibrary",
            "ItemBalancingConfig",
            "ItemBalancingLibrary",
        )
    }
    ages = sorted(config["GameTiers"]["ages"], key=lambda age: age["index"])
    substats = config["SecondaryStatItemUnlockLibrary"]
    weapons = {
        (row["ItemId"]["Age"], row["ItemId"]["Idx"]): row for row in config["WeaponLibrary"].values()
    }
    shields = {
        (row["ItemId"]["Age"], row["ItemId"]["Idx"])
        for row in config["ItemBalancingLibrary"].values()
        if row["ItemId"]["Type"] == "Weapon"
        and any(
            (stat["FixedValue"] or stat["MinValue"] or stat["MaxValue"])
            and stat["StatNodes"][0]["UniqueStat"]["StatType"] == "Health"
            for stat in row["EquipmentStats"]
        )
    }
    durations = {row["AttackDuration"] for (age, _), row in weapons.items() if 0 <= age < len(ages)}
    if len(durations) != 1:
        raise SystemExit(f"weapons no longer share one attack duration: {sorted(durations)}")

    # The mapping's ItemName is only the asset name; the text shown in game is the localized one.
    names = read(configs / "Localization.json")["items"]
    items = []
    for row in read(configs / "AutoItemMapping.json").values():
        entry = [row["Age"], SLOTS[row["TypeName"]], names[str(row["LocalizationId"])]["en"]]
        if row["TypeName"] == "Weapon":
            weapon = weapons[row["Age"], row["Idx"]]
            entry += [weapon["IsRanged"], weapon["WindupTime"], (row["Age"], row["Idx"]) in shields]
        items.append(entry)

    chances = sorted(config["ItemAgeDropChancesLibrary"].values(), key=lambda row: row["Level"])
    upgrades: list[list[int]] = []
    top_levels: list[int] = []
    for row in sorted(config["ForgeUpgradeLibrary"].values(), key=lambda row: row["AscensionLevel"]):
        # An ascension without its own row keeps the cap reached so far.
        while len(top_levels) < row["AscensionLevel"]:
            top_levels.append(len(upgrades) + 1)
        upgrades += [[c["Cost"], c["Tiers"], c["Duration"]] for c in row["ForgeLevelConfigs"]]
        top_levels.append(len(upgrades) + 1)

    ascension_costs = []
    for row in config["AscensionConfigsLibrary"]["Forge"]["AscensionConfigPerLevel"]:
        if row["Cost"]["Currency"] != "Coins":
            raise SystemExit("a forge ascension is no longer paid in coins")
        ascension_costs.append(row["Cost"]["Amount"])

    return {
        "version": version,
        "ages": [[age["label"], age["color"]] for age in ages],
        "substats_by_age": [substats[str(age["index"])]["NumberOfSecondStats"] for age in ages],
        "items": items,
        "forge": {
            # Stored as Q32.32 fractions in the game, so 0.01 comes out as 0.010000000009.
            "chances": [[round(value, 6) for value in row["Ages"]] for row in chances],
            "upgrades": upgrades,
            "top_level_by_ascension": top_levels,
            "ascension_costs": ascension_costs,
        },
        "combat": {
            "attack_duration": durations.pop(),
            "base_critical_damage": config["ItemBalancingConfig"]["PlayerBaseCritDamage"],
        },
    }


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    data = extract(Path(sys.argv[1]), *sys.argv[2:])
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{OUTPUT}: config {data['version']}, {len(data['items'])} items")
