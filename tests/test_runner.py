from __future__ import annotations

import numpy as np
import pytest

from forge_master.bot.runner import BotRunner, BotSettings, EventLevel
from forge_master.domain.decision import DecisionEngine
from forge_master.domain.item import Item, Substat
from forge_master.domain.profile import Profile, WeaponPreference
from forge_master.domain.stats import StatCatalog
from forge_master.vision.screen import Observation, ScreenState

AUTO = (900, 1800)
START = (540, 1960)
SELL = (330, 1880)
EQUIP = (750, 1880)
CONFIRM = (330, 1680)
PILE = (430, 1820)
FAST = BotSettings(
    dialog_settle=0.0,
    poll_interval=0.0,
    idle_poll_interval=0.0,
    batch_idle_timeout=0.0,
    unreadable_retries=2,
    auto_tap_backoff=0.0,
    forge_settled_timeout=0.0,
    pile_tap_grace=0.0,
)


class FakeClient:
    def __init__(self) -> None:
        self.taps: list[tuple[int, int]] = []
        self.settles: list[float] = []
        self.tap_counts: list[int] = []
        self.screenshots = 0

    def ensure_device(self):
        from forge_master.device.adb import Device

        return Device("emulator", "Fake")

    def screenshot(self) -> np.ndarray:
        self.screenshots += 1
        return _frame()

    def tap_and_capture(
        self, x: int, y: int, settle: float = 0.0, taps: int = 1
    ) -> np.ndarray:
        self.taps.append((x, y))
        self.settles.append(settle)
        self.tap_counts.append(taps)
        return _frame()


def _frame() -> np.ndarray:
    return np.zeros((2340, 1080, 3), dtype=np.uint8)


GLANCE_STATES = (ScreenState.SELL_CONFIRM, ScreenState.ITEM_POPUP)


class ScriptedReader:
    def __init__(self, script: list[Observation], runner_box: list[BotRunner]) -> None:
        self._script = script
        self._runner_box = runner_box
        self._pending: Observation | None = None

    def analyze(
        self, frame: np.ndarray, read_text: bool = True, detail: bool = False
    ) -> Observation:
        if detail:
            return Observation(ScreenState.UNKNOWN)
        if read_text and self._pending is not None:
            observation, self._pending = self._pending, None
            return observation
        if not self._script:
            self._runner_box[0].stop()
            return Observation(ScreenState.UNKNOWN)

        observation = self._script.pop(0)
        if read_text:
            return observation
        self._pending = observation
        state = observation.state if observation.state in GLANCE_STATES else ScreenState.UNKNOWN
        return Observation(state, observation.targets)


def item(name: str, *substats: tuple[str, float], ranged: bool = False) -> Item:
    return Item(name, tuple(Substat(stat_id, value) for stat_id, value in substats), ranged)


def main_screen(pile: bool = False) -> Observation:
    return Observation(ScreenState.MAIN, {"auto": AUTO, "pile": PILE} if pile else {"auto": AUTO})


def forge_dialog() -> Observation:
    return Observation(ScreenState.AUTO_FORGE_DIALOG, {"start": START})


def popup(candidate: Item | None, equipped: Item | None = None) -> Observation:
    return Observation(ScreenState.ITEM_POPUP, {"sell": SELL, "equip": EQUIP}, equipped, candidate)


class ScriptedIndicator:
    def __init__(self, forging: list[bool]) -> None:
        self._forging = forging

    def is_forging(self, frame: np.ndarray, auto_point: tuple[int, int]) -> bool:
        return self._forging.pop(0) if self._forging else False


def run(
    script: list[Observation],
    profile: Profile,
    settings: BotSettings = FAST,
    indicator: ScriptedIndicator | None = None,
) -> tuple[FakeClient, BotRunner, list]:
    catalog = StatCatalog.load()
    client = FakeClient()
    box: list[BotRunner] = []
    reader = ScriptedReader(script, box)
    events: list = []
    runner = BotRunner(
        client, reader, DecisionEngine(catalog, profile), settings, events.append, indicator
    )
    box.append(runner)
    runner.run()
    return client, runner, events


@pytest.fixture
def profile() -> Profile:
    return Profile(frozenset({"lifesteal", "attack_speed"}), 90.0, WeaponPreference.ANY)


def test_starts_a_forge_batch_from_the_main_screen(profile: Profile) -> None:
    client, runner, _ = run([main_screen(), forge_dialog()], profile)
    assert client.taps == [AUTO, START]
    assert runner.statistics.batches_started == 1


def test_sells_an_item_that_misses_the_threshold(profile: Profile) -> None:
    candidate = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    client, runner, _ = run([popup(candidate)], profile)
    assert client.taps == [SELL]
    assert runner.statistics.items_sold == 1
    assert runner.statistics.items_equipped == 0


def test_equips_then_sells_the_replaced_item(profile: Profile) -> None:
    equipped = item("Old Ring", ("lifesteal", 5.0), ("attack_speed", 6.0))
    candidate = item("New Ring", ("lifesteal", 19.0), ("attack_speed", 38.0))
    script = [popup(candidate, equipped), popup(candidate, equipped), popup(equipped, candidate)]
    client, runner, _ = run(script, profile)
    assert client.taps == [EQUIP, SELL]
    assert runner.statistics.items_equipped == 1
    assert runner.statistics.items_reviewed == 1


def test_confirms_the_sale_when_the_game_asks(profile: Profile) -> None:
    candidate = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    script = [popup(candidate), Observation(ScreenState.SELL_CONFIRM, {"confirm": CONFIRM})]
    client, _, _ = run(script, profile)
    assert client.taps == [SELL, CONFIRM]


def test_forges_again_once_the_batch_runs_dry(profile: Profile) -> None:
    candidate = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    script = [main_screen(), forge_dialog(), popup(candidate), main_screen(), main_screen()]
    client, runner, _ = run(script, profile)
    assert client.taps == [AUTO, START, SELL, AUTO]
    assert runner.statistics.batches_started == 1


def test_does_not_restart_forging_while_waiting_for_items(profile: Profile) -> None:
    script = [main_screen(), forge_dialog(), main_screen(), main_screen(), main_screen()]
    client, _, _ = run(script, profile)
    assert client.taps == [AUTO, START]


def test_an_unreadable_popup_is_retried_and_never_sold(profile: Profile) -> None:
    client, _, events = run([popup(None) for _ in range(4)], profile)
    assert client.taps == []
    assert [event.key for event in events if event.level is EventLevel.ERROR] == [
        "unreadable_giving_up"
    ]


def test_a_repeated_problem_is_only_recorded_once(tmp_path, profile: Profile) -> None:
    catalog = StatCatalog.load()
    client = FakeClient()
    box: list[BotRunner] = []
    settings = BotSettings(
        dialog_settle=0.0,
        poll_interval=0.0,
        idle_poll_interval=0.0,
        batch_idle_timeout=0.0,
        diagnostics_directory=tmp_path,
    )
    script = [Observation(ScreenState.UNKNOWN) for _ in range(5)]
    runner = BotRunner(client, ScriptedReader(script, box), DecisionEngine(catalog, profile), settings)
    box.append(runner)
    runner.run()
    assert len(list(tmp_path.glob("*.png"))) == 1


def test_a_new_problem_is_recorded_again_after_recovery(tmp_path, profile: Profile) -> None:
    catalog = StatCatalog.load()
    client = FakeClient()
    box: list[BotRunner] = []
    settings = BotSettings(
        dialog_settle=0.0,
        poll_interval=0.0,
        idle_poll_interval=0.0,
        batch_idle_timeout=0.0,
        diagnostics_directory=tmp_path,
    )
    script = [
        Observation(ScreenState.UNKNOWN),
        Observation(ScreenState.UNKNOWN),
        main_screen(),
        Observation(ScreenState.UNKNOWN),
    ]
    runner = BotRunner(client, ScriptedReader(script, box), DecisionEngine(catalog, profile), settings)
    box.append(runner)
    runner.run()
    assert len(list(tmp_path.glob("*.png"))) == 2


def test_repeated_auto_taps_back_off(profile: Profile) -> None:
    client, _, events = run([main_screen() for _ in range(5)], profile)
    assert client.taps == [AUTO] * 5
    assert any(event.key == "dialog_not_opening" for event in events)


def test_a_stuck_indicator_cannot_stall_the_bot_forever(profile: Profile) -> None:
    settings = BotSettings(
        dialog_settle=0.0,
        poll_interval=0.0,
        idle_poll_interval=0.0,
        batch_idle_timeout=0.0,
        auto_tap_backoff=0.0,
        forge_settled_timeout=0.0,
        forge_wait_timeout=0.0,
    )
    script = [main_screen(), forge_dialog()] + [Observation(ScreenState.UNKNOWN) for _ in range(3)]
    client, _, events = run(script, profile, settings, ScriptedIndicator([False] + [True] * 8))
    assert client.taps[:2] == [AUTO, START]
    assert any(event.key == "forge_timeout" for event in events)


def test_advice_never_taps(profile: Profile) -> None:
    candidate = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    catalog = StatCatalog.load()
    client = FakeClient()
    box: list[BotRunner] = []
    settings = BotSettings(
        dialog_settle=0.0,
        poll_interval=0.0,
        idle_poll_interval=0.0,
        batch_idle_timeout=0.0,
        advise_only=True,
    )
    runner = BotRunner(
        client,
        ScriptedReader([main_screen(), popup(candidate)], box),
        DecisionEngine(catalog, profile),
        settings,
    )
    box.append(runner)
    runner.run()
    assert client.taps == []


def test_a_tap_brings_its_own_screenshot_back(profile: Profile) -> None:
    """The screen a tap produces arrives with the tap, so the loop never asks twice."""
    weak = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    weaker = item("Weaker Ring", ("lifesteal", 3.0), ("attack_speed", 38.0))
    client, _, _ = run([popup(weak), popup(weaker)], profile)
    assert client.taps == [SELL, SELL]
    assert client.screenshots == 1


def test_only_the_auto_button_is_given_time_to_settle(profile: Profile) -> None:
    """The forge dialog animates open; item buttons answer at once."""
    weak = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    settings = BotSettings(
        dialog_settle=1.0,
        poll_interval=0.0,
        idle_poll_interval=0.0,
        batch_idle_timeout=0.0,
        auto_tap_backoff=0.0,
    )
    client, _, _ = run([main_screen(), forge_dialog(), popup(weak)], settings=settings, profile=profile)
    assert client.taps == [AUTO, START, SELL]
    assert client.settles == [1.0, 0.0, 0.0]


def test_a_running_forge_is_left_alone(profile: Profile) -> None:
    script = [main_screen(), forge_dialog()] + [Observation(ScreenState.UNKNOWN) for _ in range(6)]
    client, _, _ = run(script, profile, indicator=ScriptedIndicator([False] + [True] * 8))
    assert client.taps == [AUTO, START]


def test_a_batch_that_shows_nothing_opens_the_pile(profile: Profile) -> None:
    script = [main_screen(), forge_dialog(), Observation(ScreenState.UNKNOWN), main_screen(pile=True)]
    client, _, _ = run(script, profile, indicator=ScriptedIndicator([]))
    assert client.taps == [AUTO, START, PILE]


def test_a_pile_that_will_not_open_does_not_hold_the_forge_up(profile: Profile) -> None:
    client, _, events = run([main_screen(pile=True) for _ in range(6)], profile)
    assert client.taps == [PILE] * FAST.pile_taps + [AUTO]
    assert any(event.key == "pile_not_opening" for event in events)


def test_a_dialog_the_bot_did_not_raise_is_left_alone(profile: Profile) -> None:
    client, _, events = run([Observation(ScreenState.SELL_CONFIRM, {"confirm": CONFIRM})], profile)
    assert client.taps == []
    assert any(event.key == "unexpected_dialog" for event in events)


def test_a_batch_that_showed_items_goes_on_to_the_next(profile: Profile) -> None:
    candidate = item("Weak Ring", ("lifesteal", 4.0), ("attack_speed", 38.0))
    script = [
        main_screen(),
        forge_dialog(),
        popup(candidate),
        Observation(ScreenState.UNKNOWN),
        main_screen(),
    ]
    client, _, _ = run(script, profile, indicator=ScriptedIndicator([]))
    assert client.taps == [AUTO, START, SELL, AUTO]


def test_an_item_is_not_sold_while_a_substat_may_still_be_fading_in(profile: Profile) -> None:
    half, whole = item("[Space] Ring", ("block_chance", 2.0)), item(
        "[Space] Ring", ("block_chance", 2.0), ("double_chance", 40.0)
    )
    client, _, _ = run([main_screen(), forge_dialog(), popup(half), popup(whole)], profile)
    assert SELL not in client.taps
    client, _, _ = run([main_screen(), forge_dialog(), popup(half), popup(half)], profile)
    assert client.taps.count(SELL) == 1
