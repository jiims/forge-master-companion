"""Regenerate forge_master/game/data/skills.json from a checkout of https://github.com/1vcian/fm.

Usage: python tools/extract_skill_data.py PATH_TO_FM [CONFIG_VERSION]

How much of its damage a skill lands on one enemy is not in the game files: the site measures it by
running its battle engine. That part runs here too, so node and npx (esbuild) are needed.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

OUTPUT = Path(__file__).resolve().parent.parent / "forge_master" / "game" / "data" / "skills.json"
MELEE, RANGED = 0.3, 7
"""Attack ranges of the weapons."""

PROBE = """
import {{ skillYieldPerCast }} from '{fm}/src/engine/skillYield';
import {{ BUFF_SKILL_TYPES, skillDamageCount }} from '{fm}/src/engine/skills';
import library from '{library}';
console.log(JSON.stringify(Object.fromEntries(Object.entries(library).map(([id, s]: any) => [id, {{
  buff: BUFF_SKILL_TYPES.has(id), pieces: skillDamageCount(id),
  lands: BUFF_SKILL_TYPES.has(id) ? [0, 0]
    : [{melee}, {ranged}].map((d) => +skillYieldPerCast(id, s.ActiveDuration, d).toFixed(3)),
}}]))));
"""


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def measure(fm: Path, library: Path) -> dict:
    with tempfile.TemporaryDirectory() as place:
        source, bundle = Path(place, "probe.ts"), Path(place, "probe.js")
        source.write_text(PROBE.format(fm=fm, library=library, melee=MELEE, ranged=RANGED))
        subprocess.run(
            ["npx", "--yes", "esbuild", source, "--bundle", "--platform=node",
             f"--outfile={bundle}", "--log-level=error"], check=True,
        )
        return json.loads(subprocess.run(["node", bundle], check=True, capture_output=True).stdout)


def extract(fm: Path, version: str | None = None) -> dict:
    configs = fm / "public" / "parsed_configs"
    version = version or max(read(configs / "versions.json"))
    library = configs / version / "SkillLibrary.json"
    names, measured = read(configs / "Localization.json")["skills"], measure(fm, library)
    ascensions = read(configs / version / "AscensionConfigsLibrary.json")["Skills"]["AscensionConfigPerLevel"]
    return {
        "version": version,
        "ascensions": [1] + [
            1 + next(
                stat["FixedValue"] for stat in row["StatContributions"]
                if stat["StatNodes"][0]["Target"]["Kind"] == "ActiveSkill"
                and stat["StatNodes"][0]["UniqueStat"]["StatType"] == "Damage"
            )
            for row in ascensions
        ],
        "skills": [
            {
                "id": key, "name": names[key]["en"], "rarity": row["Rarity"],
                "cooldown": row["Cooldown"], "active": row["ActiveDuration"], **measured[key],
                "damage": row["DamagePerLevel"], "health": row["HealthPerLevel"],
            }
            for key, row in read(library).items()
        ],
        "eggs": {
            row["Rarity"]: row["HatchTime"]
            for row in read(configs / version / "EggLibrary.json").values()
        },
    }


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    data = extract(Path(sys.argv[1]).resolve(), *sys.argv[2:])
    OUTPUT.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{OUTPUT}: config {data['version']}, {len(data['skills'])} skills")
