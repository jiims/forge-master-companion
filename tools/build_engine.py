"""Regenerate forge_master/game/data/engine.js from a checkout of https://github.com/1vcian/fm.

Usage: python tools/build_engine.py PATH_TO_FM [CONFIG_VERSION]

Bundles tools/engine/advisor.ts with the site's battle engine and the game files that it reads.
Needs node and npx (esbuild).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / "forge_master" / "game" / "data" / "engine.js"
FILES = (
    "MainBattleLibrary", "EnemyAgeScalingLibrary", "EnemyLibrary", "WeaponLibrary", "MainBattleConfig",
    "ItemBalancingConfig", "ProjectilesLibrary", "SkillLibrary", "MountLibrary", "GameTiers", "PvpBaseConfig",
)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def bundle(fm: Path, version: str | None = None) -> str:
    configs = fm / "public" / "parsed_configs"
    version = version or max(read(configs / "versions.json"))
    data = {name[0].lower() + name[1:]: read(configs / version / f"{name}.json") for name in FILES}
    names = read(configs / "Localization.json")
    data["weapons"] = {
        names["items"][str(row["LocalizationId"])]["en"]: [row["Age"], row["Idx"]]
        for row in read(configs / "AutoItemMapping.json").values() if row["TypeName"] == "Weapon"
    }
    data["mounts"] = {
        name["en"]: [key.split("_")[0], int(key.split("_")[1])] for key, name in names["mounts"].items()
    }
    data["meleeBase"] = data["itemBalancingConfig"]["PlayerMeleeDamageMultiplier"]
    with tempfile.TemporaryDirectory() as place:
        config, made = Path(place, "config.json"), Path(place, "engine.js")
        config.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        subprocess.run(
            ["npx", "--yes", "esbuild", HERE / "engine" / "advisor.ts", "--bundle", "--format=iife",
             "--minify", "--target=es2022", "--legal-comments=none", f"--alias:virtual:config={config}",
             f"--alias:@fm={fm / 'src'}", f"--outfile={made}", "--log-level=error"], check=True,
        )
        notice = f"// Battle engine: https://github.com/1vcian/fm, MIT License, Copyright (c) 2026 1vcian. Game data {version}.\n"
        return notice + made.read_text(encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    OUTPUT.write_text(bundle(Path(sys.argv[1]).resolve(), *sys.argv[2:]), encoding="utf-8", newline="\n")
    print(f"{OUTPUT}: {OUTPUT.stat().st_size // 1024} KB")
