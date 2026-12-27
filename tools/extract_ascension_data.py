"""Regenerate forge_master/game/data/ascension.json from a checkout of https://github.com/1vcian/fm.

Usage: python tools/extract_ascension_data.py PATH_TO_FM [CONFIG_VERSION]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "forge_master" / "game" / "data" / "ascension.json"
SUMMONS = {"pet": "EggSummonConfig", "mount": "MountSummonConfig", "skill": "SkillSummonConfig"}
KINDS = {"pet": "Pets", "mount": "Mounts", "skill": "Skills", "forge": "Forge"}


def extract(fm: Path, version: str | None = None) -> dict:
    configs = fm / "public" / "parsed_configs"
    version = version or max(json.loads((configs / "versions.json").read_text(encoding="utf-8")))

    def read(name: str) -> dict:
        return json.loads((configs / version / f"{name}.json").read_text(encoding="utf-8"))

    rarities = list(read("PetUpgradeLibrary"))
    ascensions = read("AscensionConfigsLibrary")
    multipliers = {
        kind: [1] + [
            1 + row["StatContributions"][0]["FixedValue"]
            for row in ascensions[name]["AscensionConfigPerLevel"]
        ]
        for kind, name in KINDS.items()
    }
    summons = {}
    for kind, name in SUMMONS.items():
        config = read(name)
        summons[kind] = {
            "price": config["SingleSummonCost"]["Amount"],
            # A later ascension keeps the rows of the earlier ones and may add some.
            "added_levels": [
                [[row["SummonsRequired"], *(round(row[rarity], 6) for rarity in rarities)]
                 for row in (entry or {}).get("Levels") or ()]
                for entry in config["Ascensions"]
            ],
        }

    def main(library: str) -> dict:
        """Damage and health at level 1."""
        return {
            rarity: [stat["FixedValue"] for stat in entry["LevelInfo"][0]["Stats"]]
            for rarity, entry in read(library).items()
        }

    return {
        "version": version,
        "rarities": rarities,
        "multipliers": multipliers,
        "summons": summons,
        "units": {"pet": main("PetUpgradeLibrary"), "mount": main("MountUpgradeLibrary")},
        "pet_types": {
            name: [entry["DamageMultiplier"], entry["HealthMultiplier"]]
            for name, entry in read("PetBalancingLibrary").items()
        },
        "hatch_slots": read("PetBaseConfig")["EggHatchSlotStartCount"],
    }


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(extract(Path(sys.argv[1]), *sys.argv[2:3]), separators=(",", ":")) + "\n")
    print(f"{OUTPUT}: {OUTPUT.stat().st_size // 1024} KB")
