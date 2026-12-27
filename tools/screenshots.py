"""Takes the pictures of the README: the real window with a made-up account, without a phone.

    QT_SCALE_FACTOR=2 python tools/screenshots.py OUTPUT_DIR

The judgements and the recommendation are worked out by the app itself, which takes about a minute.
"""

from __future__ import annotations

import os
import random
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication  # noqa: E402

from forge_master.bot.runner import BotEvent, EventLevel  # noqa: E402
from forge_master.device.adb import Device  # noqa: E402
from forge_master.domain.card import Card, Collection  # noqa: E402
from forge_master.domain.decision import DecisionEngine  # noqa: E402
from forge_master.domain.item import Item, Substat  # noqa: E402
from forge_master.domain.profile import Profile, WeaponPreference  # noqa: E402
from forge_master.domain.progress import Progress  # noqa: E402
from forge_master.domain.stats import StatCatalog  # noqa: E402
from forge_master.domain.timers import Timer  # noqa: E402
from forge_master.game.advisor import advise, describe  # noqa: E402
from forge_master.game.combat import BuildStats  # noqa: E402
from forge_master.game.forge import age_chances  # noqa: E402
from forge_master.game.skills import Skill  # noqa: E402
from forge_master.ui import app as app_module  # noqa: E402

SIZE = 1400, 900
LEVEL = 18
KEPT_OUT = frozenset(range(4))
"""Ages that the game sells by itself."""


def card(kind, name, tier, damage, health, slot=None, worn=True, **rolls):
    substats = tuple(Substat(stat, value) for stat, value in rolls.items())
    return Card(kind, name, tier, substats, damage * 1e6, health * 1e6, slot, worn)


CARDS = (
    card("item", "Space Pistol", "Space", 0.31, 0, "Weapon", attack_speed=34.1, health_regen=2.9),
    card("item", "Destroyer Mask", "Interstellar", 0, 5.9, "Helmet", critical_damage=61.0, lifesteal=15.2),
    card("item", "Exoskeleton", "Space", 0, 1.4, "Body", lifesteal=12.6, critical_damage=68.0),
    card("item", "Rainbow Gloves", "Multiverse", 2.6, 0, "Gloves", double_chance=9.1, lifesteal=16.6),
    card("item", "Corset", "Space", 0, 1.4, "Belt", critical_chance=3.2, attack_speed=31.0),
    card("item", "Kuiper Necklace", "Space", 0.18, 0, "Necklace", critical_damage=74.0, double_chance=12.9),
    card("item", "Connection Ring", "Multiverse", 1.6, 0, "Ring", block_chance=2.1, attack_speed=20.8),
    card("item", "Fast Travellers", "Multiverse", 0, 15.0, "Shoe", double_chance=8.0, lifesteal=17.2),
    card("pet", "Spectral Tiger", "Mythic", 7.6, 20.2, attack_speed=32.0, double_chance=14.1),
    card("pet", "Genie", "Mythic", 2.5, 60.6, critical_damage=17.0, double_chance=16.9),
    card("pet", "Genie", "Mythic", 2.1, 51.2, lifesteal=11.0, critical_damage=36.0),
    card("mount", "Hover Disk", "Mythic", 14.4, 115.0, lifesteal=17.1, critical_damage=66.0),
)
BUILD = BuildStats(
    31.2e6, 288e6, True,
    {"critical_chance": 3.2, "critical_damage": 322.0, "health_regen": 2.9, "lifesteal": 89.7,
     "double_chance": 61.0, "attack_speed": 117.9, "block_chance": 2.1},
    skills=(Skill("Bomb", 2.2e6), Skill("Meteorite", 3.1e6)),
)
EXTRAS = {"move_speed": 55.0, "nth_attack": 220.0}
WANTED = frozenset({"critical_chance", "critical_damage", "lifesteal", "attack_speed", "double_chance"})
OFFERED = (
    # What was forged, and the slot it is for.
    ("Ring", Item("Rarium Ring", (Substat("attack_speed", 38.9), Substat("critical_chance", 11.1)), damage=0.9e6)),
    ("Body", Item("Exoskeleton", (Substat("health", 7.1), Substat("skill_damage", 12.4)), health=1.3e6)),
    ("Belt", Item("Corset", (Substat("critical_chance", 10.7), Substat("attack_speed", 36.5)), health=1.4e6)),
    ("Necklace", Item("Kuiper Necklace", (Substat("critical_damage", 22.0), Substat("lifesteal", 4.1)), damage=0.2e6)),
    ("Weapon", Item("Ray Gun", (Substat("double_chance", 17.2), Substat("lifesteal", 14.8)), True, damage=0.5e6)),
)


class Phone:
    def list_devices(self):
        return [Device("emulator-5554", "Android emulator")]

    def connect_emulators(self):
        pass

    def has_unauthorised_device(self):
        return False

    def __getattr__(self, name):
        raise app_module.DeviceError("There is no phone behind these pictures.")


def account() -> Progress:
    now, dice = datetime.now().replace(hour=9, minute=0), random.Random(4)
    made = Progress(forge_level=LEVEL, theme="dark", missions=False, extras=EXTRAS, filtered_ages=KEPT_OUT)
    made.collection = Collection()
    for entry in CARDS:
        made.collection.add(entry)
    chances = age_chances(LEVEL)
    for age in dice.choices(range(len(chances)), chances, k=2000):
        if age not in KEPT_OUT:
            made.tally.drop(LEVEL, age, KEPT_OUT)
    forged = made.tally.by_age().total()
    made.tally.counts.update(forged=forged, equipped=14, sold=forged - 14, missions=37)
    made.tally.seconds, made.tally.since = 5 * 3600 + 1260, (now - timedelta(days=3)).isoformat()
    for day in range(22):
        share = day / 21
        made.history.note(
            now - timedelta(days=21 - day),
            power=(0.93 + 0.72 * share ** 1.3 + dice.uniform(0, 0.02)) * 1e9,
            damage=(20.5 + 10.7 * share ** 1.2 + dice.uniform(0, 0.4)) * 1e6,
            health=(196 + 92 * share + dice.uniform(-6, 0)) * 1e6, stage=f"Hard {1 + day // 9}-{1 + day * 2 % 18}",
        )
    for days, kind, what in ((17, "forge", "16"), (12, "equipped", "Destroyer Mask"), (8, "ascended", "forge"),
                             (5, "forge", "17"), (3, "equipped", "Rainbow Gloves"), (1, "forge", "18")):
        made.history.upgraded(now - timedelta(days=days), kind, what)
    made.timers = [Timer("egg", "Mythic", time.time() + 8300), Timer("egg", "Ultimate", time.time() + 25000),
                   Timer("research", "Ring Mastery II", time.time() + 4100), Timer("forge", "19", time.time() + 90000)]
    most = {stat.id: stat.max_value for stat in StatCatalog.load()}
    made.advice = advise(describe(BUILD, made.collection.worn, most, EXTRAS))
    return made


def judge(window) -> None:
    """The helper's own judgement of each item, as it comes in while forging."""
    equipped = 0
    engine = DecisionEngine(window._catalog, window._current_profile())
    worn = {entry.slot: Item(entry.name, entry.substats, entry.slot == "Weapon", entry.damage, entry.health)
            for entry in CARDS if entry.slot}
    for slot, offered in OFFERED:
        decision = engine.evaluate(offered, worn[slot])
        window._on_event(BotEvent(EventLevel.INFO, "decision", {}, decision, offered, worn[slot]))
        if decision.is_equip:
            worn[slot] = offered
            equipped += 1
    window._statistics = dict(zip(app_module.COUNTS, (len(OFFERED), equipped, len(OFFERED) - equipped)))
    window._render_statistics()


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    application = QApplication([])
    with tempfile.TemporaryDirectory() as kept:
        kept = Path(kept)
        app_module.PROFILE_PATH, app_module.PROGRESS_PATH = kept / "profile.json", kept / "progress.json"
        app_module.LOG_PATH, app_module.BUGS_DIRECTORY = kept / "session.log", kept / "bug reports"
        app_module.AdbClient = Phone
        account().save(app_module.PROGRESS_PATH)
        Profile(WANTED, smart=True, build=BUILD, weapon_preference=WeaponPreference.RANGED).save(app_module.PROFILE_PATH)
        window = app_module.MainWindow()
        window.resize(*SIZE)
        window.refresh_devices()
        window.show()

        def take(page: str, look: str, name: str) -> None:
            window._choose_look(look)
            window._menu.setCurrentRow(app_module.PAGES.index(page))
            for _ in range(20):
                application.processEvents()
                time.sleep(0.02)
            window.grab().save(str(folder / f"{name}.png"))

        window._gear_page.view = "build"
        window._report_page._spans[1].click()
        take("gear", "dark", "my-profile")
        take("advice", "light", "best-build")
        take("report", "dark", "session-report")
        take("history", "light", "progress")
        take("timers", "dark", "timers")
        judge(window)
        take("equip", "dark", "equip-helper")
        window.close()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
