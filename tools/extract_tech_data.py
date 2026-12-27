"""Regenerate forge_master/game/data/tech.json from a checkout of https://github.com/1vcian/fm.

Usage: python tools/extract_tech_data.py PATH_TO_FM [CONFIG_VERSION]

CONFIG_VERSION is a folder of public/parsed_configs in the 2026_12_21_11_23 format or newer; the
newest one is used by default. The clan tree is left out.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent.parent / "forge_master" / "game" / "data" / "tech.json"

TREES = ("Forge", "Power", "SkillsPetTech")
# ItemType numbers of the game -> slot name used by the helper.
SLOTS = ("Helmet", "Body", "Gloves", "Necklace", "Ring", "Weapon", "Shoe", "Belt")

# What one level does; {} is the step from the config. Types missing here are worded in `effect`.
EFFECTS = {
    "ForgeTimerSpeed": "+{}% forge upgrade speed",
    "ForgeUpgradeCost": "-{}% coins for forge upgrades",
    "EquipmentSellPrice": "+{}% coins from selling items",
    "HammerThiefHammerReward": "+{}% hammers from the Hammer Thief dungeon",
    "HammerThiefCoinReward": "+{}% coins from the Hammer Thief dungeon",
    "AutoForge": "+{} to the auto forge count",
    "FreeForgeChance": "+{}% chance that a forge costs no hammer",
    "MaxOfflineReward": "+{}% longer offline time that still earns rewards",
    "CoinOfflineReward": "+{}% coins earned offline",
    "HammerOfflineReward": "+{}% hammers earned offline",
    "MountSummonCost": "-{}% cost of summoning mounts",
    "ExtraMountChance": "+{}% chance of an extra mount per summon",
    "TechResearchTimer": "+{}% tech research speed",
    "TechNodeUpgradeCost": "-{}% potions for tech research",
    "SkillDamage": "+{}% damage and healing of active skills",
    "SkillSummonCost": "-{}% cost of summoning skills",
    "ExtraEggChance": "+{}% chance of an extra egg",
    "GhostTownSkillBonus": "+{}% skill tickets from the Ghost Town dungeon",
    "ZombieRushTechPotions": "+{}% tech potions from the Zombie Rush dungeon",
}


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def display_name(node_type: str) -> str:
    """The site's getTechNodeName (src/utils/techUtils.ts)."""
    return re.sub(r"([A-Z])", r" \1", node_type).strip()


def stat_nodes(definition: dict) -> list[dict]:
    return [stat for node in definition["Nodes"] for stat in node["StatNodes"]]


def boost(definition: dict) -> list | None:
    """[source, [stats]] for a node that multiplies a main stat that is part of the totals."""
    sources, stats = set(), []
    for node in stat_nodes(definition):
        stat, target = node["UniqueStat"], node["Target"]
        source = {"Pet": "Pets", "Mount": "Mount", "PassiveSkill": "Skill passives"}.get(target["Kind"])
        if target["Kind"] == "Equipment" and target["Qualifiers"]:
            source = SLOTS[target["Qualifiers"][0]["Value"]]
        if source is None or stat["StatType"] not in ("Damage", "Health"):
            return None
        if stat["StatNature"] != "Multiplier":
            raise SystemExit(f"{definition['Type']} is no longer a multiplier")
        sources.add(source)
        stats.append(stat["StatType"].lower())
    return [sources.pop(), stats]


def effect(node_type: str, boosts: list | None) -> str:
    if boosts:
        source = {"Pets": "pet", "Mount": "mount", "Skill passives": "passive skill"}.get(boosts[0], boosts[0].lower())
        return f"+{{}}% {source} {' and '.join(boosts[1])}"
    if node_type.endswith("LevelUp"):
        items = {"Body": "body armour", "Glove": "gloves"}.get(node_type[:-7], node_type[:-7].lower() + "s")
        return f"+{{}} max level for newly forged {items}"
    if node_type.endswith("EggTimer"):
        return f"+{{}}% hatching speed of {node_type[:-8]} eggs"
    return EFFECTS[node_type]


def extract(fm: Path, version: str | None = None) -> dict:
    configs = fm / "public" / "parsed_configs"
    version = version or max(read(configs / "versions.json"))
    position, tiers, values, definitions = (
        read(configs / version / f"{name}.json")
        for name in (
            "PlayerTechTreePositionLibrary",
            "PlayerTechTreeTierLibrary",
            "PlayerTechTreeNodeValuesLibrary",
            "TechNodesLibrary",
        )
    )
    trees = {
        tree: [[node["Id"], node["Tier"], node["Type"], node["Requirements"]] for node in position[tree]["Nodes"]]
        for tree in TREES
    }
    types = {}
    for node_type in dict.fromkeys(node[2] for nodes in trees.values() for node in nodes):
        boosts = boost(definitions[node_type])
        types[node_type] = {
            "name": display_name(node_type),
            "effect": effect(node_type, boosts),
            # Bonus of a node by tier, then by its level; not a running sum over tiers.
            "values": [tier["StatValuePerLevel"] for tier in values[node_type]["Tiers"]],
        }
        if boosts:
            types[node_type]["boosts"] = boosts
    return {
        "version": version,
        "trees": trees,
        "types": types,
        "tiers": [
            [[level["Cost"], round(level["Duration"])] for level in tier["LevelInfoByTier"]]
            for tier in sorted(tiers.values(), key=lambda tier: tier["Tier"])
        ],
    }


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    data = extract(Path(sys.argv[1]), *sys.argv[2:])
    OUTPUT.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{OUTPUT}: config {data['version']}, {sum(map(len, data['trees'].values()))} nodes")
