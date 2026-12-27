from __future__ import annotations

import threading
import time
import traceback
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

import numpy as np

from forge_master import memory
from forge_master.device.adb import AdbClient, DeviceError
from forge_master.domain.decision import Decision, DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import MAX_SUBSTATS_PER_ITEM, Item
from forge_master.game.items import AGES
from forge_master.vision.card import HUB_ICON
from forge_master.vision.indicator import ForgeIndicator
from forge_master.vision.keep import KeepReader
from forge_master.vision.screen import Observation, ScreenReader, ScreenState


class EventLevel(Enum):
    INFO = "info"
    ACTION = "action"
    DECISION = "decision"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class BotEvent:
    level: EventLevel
    key: str
    params: Mapping[str, Any] = field(default_factory=dict)
    decision: Decision | None = None
    item: Item | None = None
    replaced: Item | None = None


def trouble_key(error: Exception) -> str:
    return "out_of_memory" if memory.is_short(error) else "unexpected_error"


def trouble(error: Exception) -> dict[str, str]:
    """Inside an ``except``: what the player reads, and for the report where it was."""
    found = {"error": str(error) or type(error).__name__, "trace": traceback.format_exc()}
    if memory.is_short(error):
        used = memory.use()
        found["biggest"] = used.biggest if used is not None and used.programs else "?"
    return found


@dataclass(slots=True)
class BotStatistics:
    batches_started: int = 0
    items_reviewed: int = 0
    items_equipped: int = 0
    items_sold: int = 0

    def snapshot(self) -> dict[str, int]:
        return {
            "batches_started": self.batches_started,
            "items_reviewed": self.items_reviewed,
            "items_equipped": self.items_equipped,
            "items_sold": self.items_sold,
        }


@dataclass(frozen=True, slots=True)
class BotSettings:
    # The forge dialog animates open, and tapping Auto again while it does would close it.
    # This costs a second once per batch, and batches run for minutes, so it stays generous.
    dialog_settle: float = 1.0
    poll_interval: float = 0.25
    # Between looks while a tap takes effect. Taking a picture is a pause by itself, and one
    # that shows nothing new is not read again.
    effect_poll_interval: float = 0.05
    # Missions show up meanwhile, and close after a minute.
    idle_poll_interval: float = 0.7
    batch_idle_timeout: float = 3.0
    forge_wait_timeout: float = 5400.0
    unreadable_retries: int = 5
    # Say what to do with each item and leave every tap to the player.
    advise_only: bool = False
    diagnostics_directory: Path | None = None
    diagnostics_limit: int = 10
    auto_tap_backoff: float = 3.0
    auto_taps_before_backoff: int = 3
    # How long the Auto button has to be back before the batch looks finished.
    forge_settled_timeout: float = 5.0
    # Forged items wait in a pile until its front card is tapped.
    pile_taps: int = 4
    pile_tap_grace: float = 2.5
    # How long the screen may go on showing what was just answered. The game animates, and the
    # screenshot that comes back with a tap is usually older than the tap's effect. Only past
    # this is the tap taken for lost.
    answer_timeout: float = 4.0
    lost_taps: int = 4
    # How often the whole screen is read while the forge seems to run. A window that dims the
    # main screen looks the same to a glance.
    forge_check_interval: float = 5.0


@dataclass(slots=True)
class Answer:
    """The last item answered, and how: the next popup is only new if it is not this one."""

    candidate: Item
    equipped: Item | None
    verdict: Verdict
    at: float
    gone: bool = False
    """The popup has been away since. If the same is back, it is another one just like it."""


class _Stopped(Exception):
    """Stop was pressed. Nothing is tapped after that."""


class Missions(Protocol):
    """What is seen to before any forging."""

    def look(self, frame: np.ndarray, over_item: bool = False) -> bool: ...

    def stop(self) -> None: ...


class Recovery(Protocol):
    """What brings the game back when it has lost its connection."""

    def look(self, frame: np.ndarray) -> bool: ...

    def stop(self) -> None: ...


# Items without substats can be exactly alike, and then a sale looks like a lost tap. To sell what
# was judged to be sold is right either way, so that is tried this much longer.
LIKE_EACH_OTHER = 5
Listener = Callable[[BotEvent], None]
MAX_CONSECUTIVE_DEVICE_ERRORS = 5
DEVICE_RETRY_DELAY = 2.0
# Memory comes back when another program is closed, or the emulator is started anew.
MEMORY_RETRY_DELAY = 30.0


class BotRunner:
    def __init__(
        self,
        client: AdbClient,
        reader: ScreenReader,
        engine: DecisionEngine,
        settings: BotSettings = BotSettings(),
        listener: Listener | None = None,
        indicator: ForgeIndicator | None = None,
        missions: Missions | None = None,
        recovery: Recovery | None = None,
        keep: KeepReader | None = None,
    ) -> None:
        self._client = client
        self._reader = reader
        self._engine = engine
        self._settings = settings
        self._indicator = indicator
        self._missions = missions
        self._recovery = recovery
        self._keep = keep
        self._filtered: frozenset[int] | None = None
        self._listener = listener or (lambda event: None)
        self._stop = threading.Event()
        self._statistics = BotStatistics()
        self._frame: np.ndarray | None = None
        self._read: np.ndarray | None = None
        """The picture this step is about, and when it was asked for."""
        self._asked_at = 0.0
        self._forge_checked_at = 0.0
        self._forging = False
        self._batch_had_items = False
        self._last_popup_at = 0.0
        self._forge_started_at = 0.0
        self._answer: Answer | None = None
        self._confirmed_at: float | None = None
        self._cancelled_at: float | None = None
        self._lost_taps = 0
        self._lost_item: Item | None = None
        self._unreadable_streak = 0
        self._worn_unread = 0
        self._snapshots = 0
        self._last_snapshot: str | None = None
        self._auto_taps = 0
        self._auto_point: tuple[int, int] | None = None
        self._indicator_doubted = False
        self._forge_seen_at = 0.0
        self._pile_taps = 0
        self._pile_tapped_at = 0.0

    @property
    def statistics(self) -> BotStatistics:
        return self._statistics

    @property
    def is_running(self) -> bool:
        return not self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()
        if self._missions is not None:
            self._missions.stop()
        if self._recovery is not None:
            self._recovery.stop()

    def run(self) -> None:
        """Until stopped, also if that was asked before it began."""
        self._frame = None
        try:
            device = self._client.ensure_device()
            self._emit(EventLevel.INFO, "connected", device=device.label)
            if self._settings.advise_only:
                self._emit(EventLevel.INFO, "advise_enabled")
            failures, short = 0, False
            while not self._stop.is_set():
                try:
                    self._step()
                    failures, short = 0, False
                except _Stopped:
                    break
                except Exception as error:
                    self._frame = None
                    if memory.is_short(error):
                        # Forging goes on by itself as soon as there is memory again.
                        if not short:
                            self._emit(EventLevel.WARNING, "out_of_memory", **trouble(error))
                        short = True
                        self._sleep(MEMORY_RETRY_DELAY)
                        continue
                    if not isinstance(error, DeviceError):
                        raise
                    failures += 1
                    if failures >= MAX_CONSECUTIVE_DEVICE_ERRORS:
                        raise
                    self._emit(EventLevel.WARNING, "device_retry", error=str(error))
                    self._sleep(DEVICE_RETRY_DELAY)
        except DeviceError as error:
            self._emit(EventLevel.ERROR, "device_error", error=str(error))
        except Exception as error:
            self._emit(EventLevel.ERROR, trouble_key(error), **trouble(error))
        finally:
            self._stop.set()
            self._emit(EventLevel.INFO, "stopped")

    def _step(self) -> None:
        frame = self._take_frame()
        if self._recovery is not None and self._recovery.look(frame):
            self._start_over()
            return
        glance = self._reader.analyze(frame, read_text=False)
        if self._answer is not None and glance.state is ScreenState.UNKNOWN:
            self._answer.gone = True

        if glance.state in (ScreenState.ITEM_POPUP, ScreenState.SELL_CONFIRM):
            # A red and a blue button side by side: colour says that a dialog is waiting, and
            # only its text says which one.
            observation = self._inspect(frame)
            if observation.state is ScreenState.SELL_CONFIRM:
                self._handle_sell_confirm(observation)
            elif observation.state is ScreenState.ITEM_POPUP:
                self._handle_item_popup(frame, observation)
            elif not self._see_to_missions(frame):
                self._sleep(self._settings.poll_interval)
            return
        if self._see_to_missions(frame):
            return
        if self._settings.advise_only:
            # Whatever comes next is a new question, even if it is about the same item.
            self._answer = None
            self._sleep(self._settings.poll_interval)
            return
        if self._forging:
            self._handle_waiting(frame)
            return

        observation = self._inspect(frame)
        if observation.state is ScreenState.AUTO_FORGE_DIALOG:
            self._handle_auto_forge_dialog(frame, observation)
        elif observation.state is ScreenState.MAIN:
            self._handle_main(frame, observation)
        else:
            self._emit(EventLevel.WARNING, "unknown_screen")
            self._sleep(self._settings.poll_interval)

    def _start_over(self) -> None:
        """The game was loaded anew. Nothing that was going on before it is certain any more."""
        self._answer = self._confirmed_at = self._lost_item = None
        self._forging = self._batch_had_items = False
        self._auto_taps = self._pile_taps = self._unreadable_streak = self._lost_taps = self._worn_unread = 0

    def _see_to_missions(self, frame: np.ndarray, over_item: bool = False) -> bool:
        """Missions go before forging, but never between an item's answer and its effect."""
        if self._missions is None:
            return False
        if not over_item and self._answer is not None and self._is_settling(self._answer.at):
            return False
        self._missions.busy = self._forging
        if not self._missions.look(frame, over_item):
            return False
        # Whatever was answered is long done, and an item may be back on screen unanswered.
        answer, self._answer = self._answer, None
        equipping = answer is not None and answer.verdict is Verdict.EQUIP
        if equipping and not over_item and not self._settings.advise_only:
            self._confirm_equip(answer)
        # The forge went on without being watched. Whether it is done is a new question.
        now = time.monotonic()
        self._forge_seen_at = now
        self._auto_taps = self._pile_taps = 0
        return True

    def _handle_sell_confirm(self, observation: Observation) -> None:
        self._last_popup_at = time.monotonic()
        if self._settings.advise_only:
            self._sleep(self._settings.poll_interval)
            return
        if self._answer is None or self._answer.verdict is not Verdict.SELL:
            # Nothing was being sold, so this is not a question the bot raised.
            if self._is_settling(self._cancelled_at) or self._see_to_missions(self._read):
                self._sleep(self._settings.effect_poll_interval)
                return
            self._emit(EventLevel.WARNING, "unexpected_dialog")
            if "cancel" in observation.targets:
                # Left over from before a stop. Once it is gone the item is judged again.
                self._tap(observation.target("cancel"))
                self._cancelled_at = time.monotonic()
                return
            self._sleep(self._settings.idle_poll_interval)
            return
        if self._is_settling(self._confirmed_at):
            self._sleep(self._settings.effect_poll_interval)
            return
        self._emit(EventLevel.ACTION, "confirming_sale")
        self._tap(observation.target("confirm"))
        # The popup behind the confirmation stays up a moment longer. It is still answered.
        self._confirmed_at = self._answer.at = time.monotonic()

    def _read_filter(self, frame: np.ndarray) -> None:
        """Which ages the game sells by itself from here on. Said when it is news."""
        filtered = self._keep.filtered(frame) if self._keep is not None else None
        if filtered is None or filtered == self._filtered:
            return
        self._filtered = filtered
        names = ", ".join(age.name for age in AGES if age.index in filtered)
        self._emit(EventLevel.INFO, "ages_kept" if filtered else "all_ages_kept", ages=names, filtered=filtered)

    def _handle_auto_forge_dialog(self, frame: np.ndarray, observation: Observation) -> None:
        self._read_filter(frame)
        self._emit(EventLevel.ACTION, "starting_batch")
        self._tap(observation.target("start"))
        self._statistics.batches_started += 1
        self._follow_the_forge()

    def _follow_the_forge(self) -> None:
        self._auto_taps = 0
        self._forging = True
        self._batch_had_items = False
        self._forge_started_at = time.monotonic()
        self._forge_seen_at = self._forge_checked_at = self._forge_started_at
        self._pile_taps = 0

    def _handle_main(self, frame: np.ndarray, observation: Observation) -> None:
        self._auto_point = observation.target("auto")
        doubted, self._indicator_doubted = self._indicator_doubted, False
        if not doubted and self._indicator is not None and self._indicator.is_forging(frame, self._auto_point):
            # It runs already: the player started it, or Start arrived although the cable came
            # loose. Another tap would stop it.
            self._follow_the_forge()
            return
        pile = observation.targets.get("pile")
        if pile is not None and self._pile_taps <= self._settings.pile_taps:
            self._open_pile(frame, observation, pile)
            return

        if self._auto_taps >= self._settings.auto_taps_before_backoff:
            self._emit(EventLevel.WARNING, "dialog_not_opening")
            self._sleep(self._settings.auto_tap_backoff)
        self._emit(EventLevel.ACTION, "opening_dialog")
        self._auto_taps += 1
        self._tap(self._auto_point, self._settings.dialog_settle)

    def _open_pile(
        self, frame: np.ndarray, observation: Observation, pile: tuple[int, int]
    ) -> None:
        """Bring up the forged items that are still waiting, before forging any more."""
        now = time.monotonic()
        if self._pile_taps and now - self._pile_tapped_at < self._settings.pile_tap_grace:
            self._sleep(self._settings.poll_interval)
            return
        self._pile_taps += 1
        if self._pile_taps > self._settings.pile_taps:
            self._record("pile_not_opening", frame, observation)
            self._emit(EventLevel.WARNING, "pile_not_opening")
            return
        self._pile_tapped_at = now
        self._emit(
            EventLevel.ACTION,
            "opening_pile",
            attempt=self._pile_taps,
            total=self._settings.pile_taps,
        )
        self._tap(pile)

    def _handle_waiting(self, frame: np.ndarray) -> None:
        now = time.monotonic()

        if self._batch_had_items:
            if now - self._last_popup_at >= self._settings.batch_idle_timeout:
                self._emit(EventLevel.INFO, "popups_finished")
                self._finish_batch()
            else:
                self._sleep(self._settings.effect_poll_interval)
            return

        if now - self._forge_started_at >= self._settings.forge_wait_timeout:
            self._emit(EventLevel.WARNING, "forge_timeout")
            self._indicator_doubted = True  # nothing takes that long
            self._finish_batch()
            return

        if self._indicator is not None and self._auto_point is not None:
            if self._indicator.is_forging(frame, self._auto_point):
                self._forge_seen_at = now
                if now - self._forge_checked_at >= self._settings.forge_check_interval:
                    self._forge_checked_at = now
                    if not self._is_forge_in_view(frame):
                        return
            elif now - self._forge_seen_at >= self._settings.forge_settled_timeout:
                # The main screen decides what comes next: items may be waiting in the pile,
                # or the game's own filter dealt with everything it rolled.
                self._finish_batch()
                return

        # Nothing is pending: the forge is running on its own and will do so for minutes.
        # Looking less often here is most of what keeps the bot quiet in the background.
        self._sleep(self._settings.idle_poll_interval)

    def _is_forge_in_view(self, frame: np.ndarray) -> bool:
        """False if it only seemed to run, because something lies over the main screen."""
        observation = self._reader.analyze(frame)
        if observation.state is ScreenState.AUTO_FORGE_DIALOG:
            # Start was not taken. The dialog is still there to be started.
            self._forging = False
            return False
        if observation.state is ScreenState.UNKNOWN and HUB_ICON.find(frame) is None:
            self._emit(EventLevel.WARNING, "unknown_screen")
            self._sleep(self._settings.poll_interval)
            return False
        return True

    def _handle_item_popup(self, frame: np.ndarray, observation: Observation) -> None:
        self._forging = True
        self._batch_had_items = True
        self._last_popup_at = time.monotonic()
        self._pile_taps = 0

        candidate = observation.candidate
        if candidate is None or not candidate.is_readable:
            self._handle_unreadable()
            return
        self._unreadable_streak = 0

        if self._answer is not None and candidate.is_same_as(self._answer.candidate):
            self._handle_answered_item(observation)
            if self._answer is not None:
                return

        if self._is_the_item_just_taken_off(observation):
            self._sell_the_replaced(observation)
            return

        self._judge(frame, observation)

    def _handle_answered_item(self, observation: Observation) -> None:
        """The popup still shows the item that was just answered.

        Judging it again would send a second tap, and by the time that one lands the next item
        is on screen: it would be equipped or sold without anyone having looked at it.
        """
        if self._settings.advise_only or self._is_settling(self._answer.at):
            self._sleep(self._effect_pause)
            return
        unworn = self._answer.verdict is Verdict.EQUIP and (
            self._answer.equipped is observation.equipped is None
            or self._is_still_worn(observation.equipped)
        )
        # With the old item still on, it is the same popup again and Equip was lost.
        if self._answer.gone and not unworn:
            self._finish_answer()
            return
        if self._lost_item is None or not self._lost_item.is_same_as(self._answer.candidate):
            self._lost_taps = 0
        self._lost_taps += 1
        self._lost_item = self._answer.candidate
        selling = self._answer.verdict is Verdict.SELL
        if self._lost_taps >= self._settings.lost_taps * (LIKE_EACH_OTHER if selling else 1):
            self._emit(EventLevel.ERROR, "taps_ignored")
            self.stop()
            return
        self._emit(EventLevel.WARNING, "tap_lost")
        if selling:
            self._statistics.items_sold -= 1
        self._answer = None

    def _is_still_worn(self, worn: Item | None) -> bool:
        """The item that Equip was to take off is the one the popup still shows as worn."""
        before = self._answer.equipped
        return before is not None and before.is_same_as(worn) and not self._answer.candidate.is_same_as(worn)

    def _finish_answer(self) -> None:
        """What was answered went through."""
        answer, self._answer = self._answer, None
        self._lost_taps = 0
        if answer.verdict is Verdict.EQUIP:
            self._confirm_equip(answer)

    def _is_the_item_just_taken_off(self, observation: Observation) -> bool:
        answer = self._answer
        return (
            answer is not None
            and answer.verdict is Verdict.EQUIP
            and answer.equipped is not None
            and observation.candidate.is_same_as(answer.equipped)
        )

    def _sell_the_replaced(self, observation: Observation) -> None:
        answer, candidate = self._answer, observation.candidate
        if observation.equipped is None or not observation.equipped.is_same_as(answer.candidate):
            # The old item is on offer, yet the new one does not show as worn. Caught halfway
            # through the swap this passes; if it stays, selling could lose the wrong one.
            if self._settings.advise_only or self._is_settling(answer.at):
                self._sleep(self._effect_pause)
                return
            self._emit(EventLevel.ERROR, "equip_not_confirmed")
            self.stop()
            return
        self._confirm_equip(answer)
        if self._settings.advise_only:
            self._answer = Answer(candidate, observation.equipped, Verdict.SELL, time.monotonic())
            return
        self._emit(EventLevel.ACTION, "selling_replaced", item=candidate)
        self._sell(observation)

    def _judge(self, frame: np.ndarray, observation: Observation) -> None:
        equipping = self._answer is not None and self._answer.verdict is Verdict.EQUIP
        if equipping and not self._settings.advise_only:
            if not self._is_still_worn(observation.equipped):
                # The game went straight on to the next item, so the swap went through. Only once:
                # this item may need more than one look.
                self._finish_answer()
            elif self._is_settling(self._answer.at):
                self._sleep(self._effect_pause)
                return
            else:
                self._emit(EventLevel.WARNING, "tap_lost")
                self._answer = None
        elif equipping and self._answer.candidate.is_same_as(observation.equipped):
            if not self._is_still_worn(observation.equipped):
                self._confirm_equip(self._answer)  # the player put it on
                self._answer = None

        candidate, equipped = observation.candidate, observation.equipped
        decision = self._engine.evaluate(candidate, equipped)
        if decision.verdict is Verdict.SELL and decision.hinges_on_a_figure:
            closer = self._reader.analyze(frame, detail=True)
            if closer.candidate is not None and closer.candidate.is_readable:
                candidate, equipped = closer.candidate, closer.equipped
                decision = self._engine.evaluate(candidate, equipped)

        # The worn item gets the same second chances as the new one before everything stops.
        if decision.reason is RejectionReason.UNREADABLE and not self._settings.advise_only:
            self._worn_unread += 1
            if self._worn_unread < self._settings.unreadable_retries:
                self._emit(
                    EventLevel.WARNING,
                    "unreadable_retry",
                    attempt=self._worn_unread,
                    total=self._settings.unreadable_retries,
                )
                self._sleep(self._settings.poll_interval)
                return
        else:
            self._worn_unread = 0

        if decision.verdict is Verdict.SELL and not self._settings.advise_only:
            # A mission does not wait for the rest of the pile. The items do.
            if self._see_to_missions(frame, over_item=True):
                return

        # A substat that is still fading in looks like one that is not there.
        half_drawn = (
            len(candidate.substats) < MAX_SUBSTATS_PER_ITEM
            and decision.reason not in (RejectionReason.LOWER_RARITY, RejectionReason.LOCKED_SLOT)
        )
        if (decision.verdict is Verdict.EQUIP or half_drawn) and not self._settings.advise_only:
            confirmed = self._look_again(candidate)
            if confirmed is None:
                return
            observation = confirmed

        self._statistics.items_reviewed += 1
        self._emit(
            EventLevel.DECISION, "decision", decision=decision, item=candidate, replaced=equipped
        )
        if self._settings.advise_only:
            self._answer = Answer(candidate, equipped, decision.verdict, time.monotonic())
            return
        if decision.verdict is Verdict.HOLD:
            self._emit(EventLevel.ERROR, "holding")
            self.stop()
            return
        if decision.verdict is Verdict.EQUIP:
            self._answer = Answer(candidate, equipped, Verdict.EQUIP, time.monotonic())
            self._confirmed_at = None
            self._tap(observation.target("equip"))
            self._answer.at = time.monotonic()
            return
        self._sell(observation)

    def _look_again(self, candidate: Item) -> Observation | None:
        """A fresh look right before answering: the item has to be on screen still."""
        self._sleep(self._settings.effect_poll_interval)
        self._asked_at = time.monotonic()
        frame = self._client.screenshot()
        # It may have been judged by the detailed reading, which can differ in a digit.
        for observation in (self._inspect(frame), self._reader.analyze(frame, detail=True)):
            if (
                observation.state is ScreenState.ITEM_POPUP
                and observation.candidate is not None
                and candidate.is_same_as(observation.candidate)
            ):
                return observation
        self._emit(EventLevel.INFO, "item_changed")
        self._frame = frame
        return None

    def _confirm_equip(self, answer: Answer) -> None:
        self._statistics.items_equipped += 1
        build = self._engine.commit(answer.candidate, answer.equipped)
        self._emit(EventLevel.ACTION, "equip_confirmed", item=answer.candidate, build=build)

    def _handle_unreadable(self) -> None:
        if self._answer is not None and self._is_settling(self._answer.at):
            self._sleep(self._settings.effect_poll_interval)
            return
        self._unreadable_streak += 1
        if self._settings.advise_only:
            self._sleep(self._settings.poll_interval)
            return
        if self._unreadable_streak < self._settings.unreadable_retries:
            self._emit(
                EventLevel.WARNING,
                "unreadable_retry",
                attempt=self._unreadable_streak,
                total=self._settings.unreadable_retries,
            )
            self._sleep(self._settings.poll_interval)
            return
        # Selling what could not be read is how a good item is lost without a trace.
        self._emit(EventLevel.ERROR, "unreadable_giving_up")
        self.stop()

    def _sell(self, observation: Observation) -> None:
        self._answer = Answer(
            observation.candidate, observation.equipped, Verdict.SELL, time.monotonic()
        )
        self._confirmed_at = None
        if self._stop.is_set():
            raise _Stopped
        self._statistics.items_sold += 1
        self._tap(observation.target("sell"))
        self._answer.at = time.monotonic()

    @property
    def _effect_pause(self) -> float:
        """In advice mode it is the player who taps, whenever they are ready."""
        if self._settings.advise_only:
            return self._settings.poll_interval
        return self._settings.effect_poll_interval

    def _is_settling(self, since: float | None) -> bool:
        """By when the picture was asked for: a slow one shows how things were before."""
        return since is not None and self._asked_at - since < self._settings.answer_timeout

    def _finish_batch(self) -> None:
        if self._answer is not None and self._answer.verdict is Verdict.EQUIP:
            self._confirm_equip(self._answer)
        self._forging = False
        self._batch_had_items = False
        self._answer = None

    def _inspect(self, frame: np.ndarray) -> Observation:
        observation = self._reader.analyze(frame, read_text=True)
        label = _diagnostic_label(observation)
        if label is not None and label != self._last_snapshot:
            self._save_snapshot(frame, observation, label)
        self._last_snapshot = label
        return observation

    def _record(self, label: str, frame: np.ndarray, observation: Observation) -> None:
        """Keep a picture of a moment worth understanding later, once per session."""
        if label != self._last_snapshot:
            self._save_snapshot(frame, observation, label)
        self._last_snapshot = label

    def _save_snapshot(self, frame: np.ndarray, observation: Observation, label: str) -> None:
        directory = self._settings.diagnostics_directory
        if directory is None or self._snapshots >= self._settings.diagnostics_limit:
            return
        from forge_master.vision.diagnostics import save_snapshot

        self._snapshots += 1
        try:
            path = save_snapshot(directory, frame, observation, label)
        except OSError as error:
            self._emit(EventLevel.WARNING, "snapshot_failed", error=str(error))
            return
        self._emit(EventLevel.INFO, "snapshot_saved", path=str(path))

    def _take_frame(self) -> np.ndarray:
        frame, self._frame = self._frame, None
        if frame is None:
            self._asked_at = time.monotonic()
            frame = self._client.screenshot()
        self._read = frame
        return frame

    def _tap(self, point: tuple[int, int], settle: float = 0.0) -> None:
        """Tap, and keep the screen the tap produced for the next step to read.

        The device sends the screenshot back in the same breath as the tap, which is both one
        adb round trip instead of two and slow enough to be the pause the interface needs.
        """
        if self._stop.is_set():
            raise _Stopped
        self._asked_at = time.monotonic()
        self._frame = self._client.tap_and_capture(*point, settle)

    def _sleep(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def _emit(
        self,
        level: EventLevel,
        key: str,
        decision: Decision | None = None,
        item: Item | None = None,
        replaced: Item | None = None,
        **params: Any,
    ) -> None:
        self._listener(BotEvent(level, key, params, decision, item, replaced))


def _diagnostic_label(observation: Observation) -> str | None:
    if observation.state is ScreenState.UNKNOWN:
        return "unknown_screen"
    if observation.state is ScreenState.ITEM_POPUP and observation.candidate is None:
        return "unreadable_item"
    return None
