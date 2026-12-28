from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import traceback
from collections import Counter
from dataclasses import replace
from datetime import datetime
from functools import lru_cache, partial
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from PySide6.QtCore import QLockFile, QObject, QSize, QThread, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSlider,
    QStackedWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from forge_master import __version__, bug_report, memory, update
from forge_master.discord import Field
from forge_master.domain.timers import Timer
from forge_master.bot.build_scanner import BuildScanned, BuildScanner
from forge_master.bot.chores import MARGIN, ChoreKeeper, Errands, Live, Switched, TimersSeen, Wishes
from forge_master.bot.dailies import DUNGEON_ICON, LEAGUE_ICON, DailyKeeper, RivalsSeen
from forge_master.bot.everything import DoEverything, PartBegun, PartDone
from forge_master.bot.explorer import Explorer
from forge_master.bot.missions import MissionKeeper
from forge_master.bot.reconnect import EarningsSeen, Reconnector
from forge_master.bot.runner import BotEvent, BotRunner, BotSettings, EventLevel, trouble
from forge_master.bot.scanner import ListScanned, Scanned, Scanner, StockSeen
from forge_master.bot.tech_scanner import TechScanned, TechScanner
from forge_master.device.adb import AdbClient, DeviceError
from forge_master.device.blackbox import BLACK_BOX
from forge_master.device.mirror import Mirror
from forge_master.device.whereabouts import whereabouts
from forge_master.domain.card import ACTIVE_PETS, Card, KeepRule
from forge_master.domain.dailies import DailyPlan
from forge_master.domain.decision import Decision, DecisionEngine, RejectionReason, Verdict
from forge_master.domain.item import Item
from forge_master.domain.matching import StatMatcher
from forge_master.domain.profile import (
    DEFAULT_PERFECTION,
    SLOTS,
    UNITS,
    Judge,
    Profile,
    ProfileError,
    WeaponPreference,
)
from forge_master.domain.history import stage_number
from forge_master.domain.progress import TEXT_SIZES, Progress
from forge_master.domain.session import started_now
from forge_master.domain.stats import StatCatalog
from forge_master.domain.swaps import Swap, from_steps
from forge_master.game.advisor import Advice, NotScanned, Stopped, advise, describe
from forge_master.game.ascension import Holding, account_of, guess, levels as summon_levels
from forge_master.game.combat import DEFAULT_WINDUP, BuildStats
from forge_master.game.forge import max_level
from forge_master.game.items import AGES, find_item
from forge_master.game.skills import is_at, skill_at
from forge_master.game.tech import NODES, BuildContext, bonuses, offline_hours
from forge_master.paths import (
    BUGS_DIRECTORY,
    CRASH_PATH,
    DIAGNOSTICS_DIRECTORY,
    EXPLORER_DIRECTORY,
    LOG_PATH,
    PROFILE_PATH,
    PROGRESS_PATH,
    REPORTS_DIRECTORY,
    STORAGE_DIRECTORY,
    application_directory,
    carry_over,
)
from forge_master.ui import rolls, theme
from forge_master.ui.activity import ActivityList
from forge_master.ui.advice_page import AdvicePage
from forge_master.ui import notes, pictures
from forge_master.ui.alerts import Alerts
from forge_master.ui.ascension_page import AscensionPage
from forge_master.ui.build_page import BuildPage
from forge_master.ui.dailies_page import DailiesPage, event_words
from forge_master.ui.feedback_dialog import FeedbackDialog
from forge_master.ui.forge_page import ForgePage
from forge_master.ui.history_page import HistoryPage
from forge_master.ui.presets_page import PresetsPage
from forge_master.ui.report_page import ReportPage
from forge_master.ui.scan_pages import GearPage, UnitsPage
from forge_master.ui.settings_page import SettingsPage
from forge_master.ui.tech_page import TechPage
from forge_master.ui.timers_page import TimersPage
from forge_master.ui.translations import Translator
from forge_master.ui.updates import Updater
from forge_master.ui.widgets import (
    Column, Ground, NavDelegate, Switch, TileLayout, button, card, chip, clear, flow, label, row, scrolled, segment,
    wheel_needs_focus,
)
from forge_master.vision.card import CardReader, Stock, WornSkill
from forge_master.vision.connection import ConnectionReader
from forge_master.vision.dailies import DailyReader
from forge_master.vision.hatchery import HatcheryReader
from forge_master.vision.indicator import ForgeIndicator
from forge_master.vision.keep import KeepReader
from forge_master.vision.loadout import LoadoutReader
from forge_master.vision.ocr import OcrEngine
from forge_master.vision.profile_card import ProfileCardReader
from forge_master.vision.rally import RallyReader
from forge_master.vision.screen import ScreenReader, ScreenState
from forge_master.vision.techtree import TechReader

PAGES = (
    "equip", "advice", "ascension", "build", "gear", "units", "presets", "tech", "forge", "report",
    "history", "timers", "dailies", "settings",
)
PLANNER_URL = "https://1vcian.me/fm"
LOG_LIMIT = 500
HISTORY_LIMIT = 500
SIDEBAR_WIDTH = 236
LEAST_SIZE = QSize(1160, 780)
"""Of the window, at the normal text size."""
SIDE_COLUMN_WIDTH = 344
# Long enough that dragging the perfection slider writes the file once, not once a pixel.
SAVE_DELAY_MS = 400
# How often to see whether missions and locking can go on: a phone may have been plugged in.
IDLE_CHECK_MS = 10_000
# Without memory nothing can go on, and trying over and over only takes more of it.
MEMORY_PAUSE = 60.0
# It is not said again before that.
MEMORY_SILENCE = 1800.0
# What the biggest programs use is written to the log this often, to see later when it began to grow.
MEMORY_LOG_SECONDS = 600
CLOSE_WAIT_MS = 3000
# Not at once: opening the app takes the computer long enough.
FIRST_UPDATE_MS, UPDATE_MS = 5_000, 6 * 3600 * 1000
TIMER_CHECK_MS = 15_000
# The totals of the session report are written this often while the helper runs.
TALLY_SAVE_SECONDS = 60
LEVEL_PREFIX = {
    EventLevel.INFO: "·",
    EventLevel.ACTION: "→",
    EventLevel.DECISION: "★",
    EventLevel.WARNING: "!",
    EventLevel.ERROR: "×",
}
# These come again and again while the game is not where the helper can go on from.
STUCK_KEYS = frozenset({"unknown_screen", "unexpected_dialog", "dialog_not_opening", "pile_not_opening", "device_retry"})
STUCK_SECONDS = 60
# The app is at a loss, or the game showed something that it does not know. Each is worth a report.
BUG_KEYS = frozenset({
    "unexpected_error", "out_of_memory", "advice_failed", "window_error", "app_crashed", "taps_ignored", "holding",
    "unreadable_giving_up", "equip_not_confirmed", "forge_timeout", "dialog_not_opening", "pile_not_opening",
    "mission_cannot_leave", "mission_not_opening", "reward_not_closing", "connection_not_loading",
    "chores_unknown_window", "chores_egg_not_started", "chores_egg_stuck", "chores_research_not_started",
    "chores_node_not_found", "chores_no_eggs_page", "chores_no_research_page", "scan_still_open", "lock_failed",
    "dungeon_no_button", "dungeon_no_page", "challenge_no_list", "challenge_no_page", "challenge_unclear",
    "build_missed", "build_skills_missed", "scan_pets_missed", "scan_mounts_missed", "scan_slot_missed",
    "tech_missed", "tech_mismatch", "tech_unread",
})
# One for each kind of trouble until the app is closed, and never a flood of them.
MOST_REPORTS = 10
# What goes wrong right after something else mostly has the same cause, and the first report shows it.
REPORT_PAUSE = 120.0
STAT_TILES_IN_A_ROW = 4
NOTED_KEYS = frozenset({
    "connected", "advise_enabled", "stopped", "settings_carried", "devices_found", "connection_back",
    "reward_collecting", "chores_egg_opened", "chores_egg_started", "chores_research_collected",
    "chores_research_started", "chores_too_dear", "chores_all_researched", "chores_no_eggs",
    "chores_no_such_eggs", "chores_eggs_full",
    "forge_upgrade_running", "forge_upgrade_pressed", "forge_paid", "dungeon_swept", "dungeon_won",
    "challenge_started", "challenge_won", "challenge_lost",
})
DAILY_MODES = ("run_dungeons", "run_challenges")
# How a visit to them went, which can be sent to Discord.
DAILY_RESULTS = {
    "dungeon_swept": "dungeon", "dungeon_won": "dungeon", "dungeon_lost": "dungeon",
    "challenge_won": "challenge", "challenge_lost": "challenge",
}
# These say what goes on now, and make way for how it went.
PASSING_KEYS = frozenset({
    "scan_running", "scan_watching", "tech_reading", "explore_at", "chores_looking", "dungeon_sweeping",
    "dungeon_entering", "challenge_started", "everything_doing",
})
RESULTS_SHOWN = 3
PICTURE = 24
"""In the tables."""
QUIET_MISSION_KEYS = frozenset({"mission_watching", "mission_found", "mission_joining", "mission_waiting"})
# After these the same item may be judged a second time.
REPEATING_KEYS = ("tap_lost", "mission_", "connection_")
# These have been tried for long enough already.
HELPLESS_KEYS = frozenset({
    "mission_cannot_leave", "connection_still_lost", "connection_not_loading", "reward_not_closing",
    "out_of_memory",
})
REASON_KEYS = {
    RejectionReason.UNREADABLE: "reason_unreadable",
    RejectionReason.WEAPON_TYPE_MISMATCH: "reason_weapon",
    RejectionReason.UNSELECTED_SUBSTAT: "reason_unselected",
    RejectionReason.BELOW_PERFECTION: "reason_threshold",
    RejectionReason.NOT_AN_UPGRADE: "reason_not_upgrade",
    RejectionReason.NO_SUBSTATS: "reason_no_substats",
    RejectionReason.LOCKED_SLOT: "reason_locked_slot",
    RejectionReason.UNKNOWN_SLOT: "reason_unknown_slot",
    RejectionReason.TOO_SMALL_A_GAIN: "reason_small_gain",
    RejectionReason.BUILD_MISMATCH: "reason_build_mismatch",
    RejectionReason.LOWER_RARITY: "reason_lower_rarity",
    RejectionReason.BELOW_TARGET: "reason_below_target",
    RejectionReason.COSTS_MORE: "reason_costs_more",
    RejectionReason.NOT_THE_SWAP: "reason_not_the_swap",
}
VERDICT_KEYS = {
    Verdict.EQUIP: "verdict_equip",
    Verdict.SELL: "verdict_sell",
    Verdict.HOLD: "verdict_hold",
}
COUNTS = ("items_reviewed", "items_equipped", "items_sold")


def _failure(error: Exception, key: str = "unexpected_error") -> BotEvent:
    """Inside an ``except``."""
    return BotEvent(EventLevel.ERROR, "out_of_memory" if memory.is_short(error) else key, trouble(error))


def _is_main(reader: ScreenReader, frame) -> bool:
    return reader.analyze(frame).state is not ScreenState.UNKNOWN


def _reconnector(
    client: AdbClient, ocr: OcrEngine, reader: ScreenReader, emit: Callable[[object], None]
) -> Reconnector:
    return Reconnector(client, ConnectionReader(ocr), partial(_is_main, reader), emit)


def _mission_keeper(
    client: AdbClient, ocr: OcrEngine, reader: ScreenReader, emit: Callable[[object], None],
    reconnector: Reconnector, live: Live,
) -> MissionKeeper:
    def has_item(frame) -> bool:
        return reader.analyze(frame, read_text=False).state is ScreenState.ITEM_POPUP

    return MissionKeeper(
        client, RallyReader(ocr), partial(_is_main, reader), has_item, emit, reconnector.look,
        lambda: live.watch_every,
    )


@lru_cache(maxsize=1)
def _ocr() -> OcrEngine:
    """One for all workers, since it takes seconds to load."""
    return OcrEngine()


def _profile_eyes(ocr: OcrEngine, live: Live) -> dict[str, object]:
    """What the profiles of opponents are read with."""
    return {
        "card_eye": ProfileCardReader(ocr, StatCatalog.load()), "loadout_eye": LoadoutReader(ocr),
        "skill_tech": live.skill_tech,
    }


def _errands(
    client: AdbClient, ocr: OcrEngine, reader: ScreenReader, matcher: StatMatcher,
    emit: Callable[[object], None], live: Live,
) -> tuple[Errands, Reconnector]:
    """What is seen to beside the forging, and what brings a lost game back."""
    reconnector = _reconnector(client, ocr, reader, emit)
    keeper = Switched(_mission_keeper(client, ocr, reader, emit, reconnector, live), live, reconnector.look)
    eyes = CardReader(ocr, matcher), TechReader(ocr), HatcheryReader(ocr)
    chores = ChoreKeeper(client, *eyes, emit, live.wishes, DIAGNOSTICS_DIRECTORY, DailyReader(ocr))
    chores.collect_reward = reconnector.collect
    dailies = DailyKeeper(
        client, *eyes, emit, live.plan, DailyReader(ocr), DIAGNOSTICS_DIRECTORY, **_profile_eyes(ocr, live)
    )
    chores.missions = dailies.missions = keeper
    return Errands(client, emit, keeper, chores, dailies, guide=dailies, live=live), reconnector


def _look_around(client: AdbClient, ocr: OcrEngine, matcher: StatMatcher, emit: Callable[[object], None]) -> None:
    """The main quest battle, coins and forge level, when the main screen happens to be open."""
    try:
        stock = CardReader(ocr, matcher).look(client.screenshot()).stock
    except DeviceError:
        return  # whoever comes next deals with that
    if stock is not None:
        emit(StockSeen(stock))


def _has_ascended(kind: str, before: Holding, stars: int) -> bool:
    """Whether more stars are an ascension, which takes the highest level, and not a correction."""
    top = max_level(before.ascension) if kind == "forge" else len(summon_levels(kind, before.ascension))
    return stars > before.ascension and before.level == top


class BotWorker(QObject):
    event = Signal(object)
    finished = Signal()

    def __init__(
        self, client: AdbClient, profile: Profile, settings: BotSettings, live: Live,
    ) -> None:
        super().__init__()
        self._client = client
        self._profile = profile
        self._settings = settings
        self._live = live
        self._stopped = False
        self._runner: BotRunner | None = None

    @property
    def statistics(self) -> dict[str, int] | None:
        return self._runner.statistics.snapshot() if self._runner is not None else None

    @Slot()
    def start(self) -> None:
        try:
            catalog = StatCatalog.load()
            ocr = _ocr()
            ocr.warm_up()
            matcher = StatMatcher(catalog)
            reader = ScreenReader(ocr, matcher)
            engine = DecisionEngine(catalog, self._profile)
            emit = self.event.emit
            errands, reconnector = _errands(
                self._client, ocr, reader, matcher, emit, self._live,
            )
            self._runner = BotRunner(
                self._client,
                reader,
                engine,
                self._settings,
                emit,
                ForgeIndicator(),
                errands,
                reconnector,
                KeepReader(ocr),
            )
            # Stop may have been pressed while everything was loading.
            if self._stopped:
                self._runner.stop()
            else:
                _look_around(self._client, ocr, matcher, emit)
            self._runner.run()
        except Exception as error:
            self.event.emit(_failure(error))
        finally:
            self.finished.emit()

    def stop(self) -> None:
        self._stopped = True
        if self._runner is not None:
            self._runner.stop()


class ScanWorker(QObject):
    event = Signal(object)
    finished = Signal()

    def __init__(
        self, client: AdbClient, mode: str, live: Live | None = None
    ) -> None:
        super().__init__()
        self._client = client
        self._mode, self._live = mode, live or Live(False, Wishes(), DailyPlan())
        self._scanner: Scanner | None = None
        self._reconnector: Reconnector | None = None
        self._stopped = False

    @Slot()
    def start(self) -> None:
        try:
            ocr = _ocr()
            ocr.warm_up()
            catalog = StatCatalog.load()
            reader = CardReader(ocr, StatMatcher(catalog))
            self._client.ensure_device()
            emit = self.event.emit
            screen = ScreenReader(ocr, StatMatcher(catalog))
            self._reconnector = _reconnector(self._client, ocr, screen, emit)
            missions = Switched(
                _mission_keeper(self._client, ocr, screen, emit, self._reconnector, self._live), self._live,
                self._reconnector.look,
            )
            if self._mode == "scan_tech":
                self._scanner = TechScanner(self._client, reader, TechReader(ocr), emit)
            elif self._mode in ("scan_timers", "scan_forge"):
                self._scanner = ChoreKeeper(
                    self._client, reader, TechReader(ocr), HatcheryReader(ocr), emit, Wishes(), DIAGNOSTICS_DIRECTORY
                )
                self._scanner.collect_reward = self._reconnector.collect
            elif self._mode in DAILY_MODES:
                self._scanner = DailyKeeper(
                    self._client, reader, TechReader(ocr), HatcheryReader(ocr), emit, self._live.plan,
                    DailyReader(ocr), DIAGNOSTICS_DIRECTORY, **_profile_eyes(ocr, self._live),
                )
            elif self._mode == "run_everything":
                self._scanner = DoEverything(
                    self._client, reader, TechReader(ocr), HatcheryReader(ocr), emit, self._live.plan,
                    DailyReader(ocr), self._live.wishes, self._live.parts, DIAGNOSTICS_DIRECTORY, missions,
                    **_profile_eyes(ocr, self._live),
                )
                self._scanner.collect_reward = self._reconnector.collect
            elif self._mode == "explore":
                self._scanner = Explorer(
                    self._client, reader, TechReader(ocr), HatcheryReader(ocr), ocr, emit, EXPLORER_DIRECTORY
                )
            elif self._mode == "scan_build":
                card_reader = ProfileCardReader(ocr, catalog)
                self._scanner = BuildScanner(self._client, reader, card_reader, emit, DIAGNOSTICS_DIRECTORY)
            elif self._mode in ("scan_all", "scan_ascension"):
                # The items first: they tell whether the weapon of the profile card is ranged.
                self._scanner = Scanner(self._client, reader, emit)
                self._scanner.missions = missions
                if not self._stopped:
                    self._scanner.scan_profile()
                self._scanner = BuildScanner(
                    self._client, reader, ProfileCardReader(ocr, catalog), emit, DIAGNOSTICS_DIRECTORY
                )
                self._scanner.missions = missions
                if not self._stopped:
                    self._scanner.scan_build()
                return
            else:
                self._scanner = Scanner(self._client, reader, emit)
            self._scanner.missions = missions
            if not self._stopped:
                getattr(self._scanner, self._mode)()
        except DeviceError as error:
            self.event.emit(BotEvent(EventLevel.ERROR, "device_error", {"error": str(error)}))
        except Exception as error:
            self.event.emit(_failure(error))
        finally:
            self.finished.emit()

    def stop(self) -> None:
        self._stopped = True
        if self._reconnector is not None:
            self._reconnector.stop()
        if self._scanner is not None:
            self._scanner.stop()


class AdviceWorker(QObject):
    """Fights the battles that tell which build to go for. Needs no phone."""

    event = Signal(object)
    """An ``Advice``, or a ``BotEvent``."""
    finished = Signal()

    def __init__(self, account: Mapping[str, Any], beside: IdleWorker | None = None) -> None:
        """``beside`` goes on with the phone in the meantime."""
        super().__init__()
        self._account, self._beside = account, beside
        self._stopped = False

    @Slot()
    def start(self) -> None:
        def progress(done: int, total: int) -> None:
            self.event.emit(
                BotEvent(EventLevel.INFO, "advice_working", {"percent": round(100 * done / total)})
            )

        others = threading.Thread(target=self._beside.start) if self._beside is not None else None
        if others is not None:
            others.start()
        try:
            progress(0, 1)
            self.event.emit(advise(self._account, progress, lambda: self._stopped))
        except Stopped:
            self.event.emit(BotEvent(EventLevel.INFO, "scan_stopped"))
        except Exception as error:
            self.event.emit(_failure(error, "advice_failed"))
        finally:
            if others is not None:
                self._beside.stop()
                others.join()
            self.finished.emit()

    def stop(self) -> None:
        self._stopped = True


class IdleWorker(QObject):
    """What goes on while neither the equip helper nor a scan runs: missions, and locking."""

    event = Signal(object)
    finished = Signal()

    def __init__(
        self, client: AdbClient, live: Live, keep: Callable[[Card], bool] | None,
    ) -> None:
        super().__init__()
        self._client = client
        self._live = live
        self._keep = keep
        self._parts: list[Errands | Scanner | Reconnector] = []
        self._stopped = False

    @Slot()
    def start(self) -> None:
        try:
            ocr = _ocr()
            ocr.warm_up()
            matcher = StatMatcher(StatCatalog.load())
            scanner = None
            errands, reconnector = _errands(
                self._client, ocr, ScreenReader(ocr, matcher), matcher, self.event.emit,
                self._live,
            )
            self._parts += [reconnector, errands]
            if self._keep is not None:
                scanner = Scanner(
                    self._client, CardReader(ocr, matcher), self.event.emit, self._keep,
                    errands.look, lambda: self._live.watch_every,
                )
                self._parts.append(scanner)
            if self._stopped:
                return
            _look_around(self._client, ocr, matcher, self.event.emit)
            if self._stopped:
                return
            if scanner is not None:
                self.event.emit(BotEvent(EventLevel.INFO, errands.greeting))
                scanner.lock_good()
            else:
                errands.watch()
        except DeviceError as error:
            self.event.emit(BotEvent(EventLevel.WARNING, "mission_no_phone", {"error": str(error)}))
        except Exception as error:
            self.event.emit(_failure(error))
        finally:
            self.finished.emit()

    @property
    def was_stopped(self) -> bool:
        return self._stopped

    def stop(self) -> None:
        self._stopped = True
        for part in tuple(self._parts):
            part.stop()


HIGHEST_TARGET, TARGET_COLUMNS = 999, 2
CHORE_TIMERS = {"eggs": "egg", "research": "research", "forge": "forge"}


class MainWindow(QMainWindow):
    report_written = Signal(str, bool)
    """Its path, or an empty text if it could not be written, and whether the player asked for it."""
    failed = Signal(str, str)
    """An error in the window itself, and where. It may come from any thread."""

    def __init__(self) -> None:
        super().__init__()
        self._catalog = StatCatalog.load()
        self._client = AdbClient()
        self._mirror = Mirror()
        self._translate = Translator()
        self._thread: QThread | None = None
        self._worker: BotWorker | ScanWorker | AdviceWorker | IdleWorker | None = None
        # What to start as soon as the missions and the locking have made way.
        self._next: Callable[[], None] | None = None
        self._closing = self._starting = self._handing_over = False
        self._updater = Updater(application_directory(), self)
        self._trying_webhook = False
        self._kinds_read: set[str] = set()
        """What the scan that runs has seen of what can be ascended."""
        self._skills_read = False
        self._holdings_before: dict[str, Holding] = {}
        self._progress = Progress()
        self._scan_events: list[BotEvent] = []
        self._last_read = ""
        self._mission_event: BotEvent | None = None
        self._checkboxes: dict[str, QPushButton] = {}
        self._events: list[BotEvent] = []
        self._history: list[tuple[datetime, Decision, Item, Item | None]] = []
        self._statistics: dict[str, int] = {}
        self._loading = False
        self._session = started_now()
        self._last_dropped: Item | None = None
        self._live: Live | None = None
        self._log = bug_report.SessionLog(LOG_PATH)
        self._reported: set[str] = set()
        self._reported_at = float("-inf")
        self._memory_told_at = self._idle_not_before = float("-inf")
        self._memory_watch = memory.Watch()
        self._memory_logged_at = float("-inf")
        self._writing: threading.Thread | None = None
        self._report_path: Path | None = None
        self.report_written.connect(self._on_report)
        self.failed.connect(self._on_failure)
        self._may_repeat = False
        self._asked_to_stop = False
        self._last_problem: BotEvent | None = None
        self._stuck_since: float | None = None
        self._told_stuck = False
        self._running_since: float | None = None

        self._statistics_timer = QTimer(self)
        self._statistics_timer.setInterval(1000)
        self._statistics_timer.timeout.connect(self._refresh_statistics)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self._store_profile)

        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(IDLE_CHECK_MS)
        self._idle_timer.timeout.connect(self._check_idle)

        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(TIMER_CHECK_MS)
        self._reminder_timer.timeout.connect(self._check_timers)
        self._reminder_timer.timeout.connect(self._check_memory)

        self._update_timer = QTimer(self)
        self._update_timer.setInterval(UPDATE_MS)
        self._update_timer.timeout.connect(self._look_for_updates)

        self.setMinimumSize(LEAST_SIZE)
        self.resize(1280, 880)
        self.setWindowIcon(theme.app_icon())
        wheel_needs_focus()
        self._alerts = Alerts(self, self._bring_up)
        self._text_larger = QShortcut(QKeySequence("Ctrl++"), self, lambda: self._step_text(1))
        self._text_larger.setKeys([QKeySequence("Ctrl++"), QKeySequence("Ctrl+=")])
        self._text_smaller = QShortcut(QKeySequence("Ctrl+-"), self, lambda: self._step_text(-1))
        self._text_normal = QShortcut(QKeySequence("Ctrl+0"), self, lambda: self._step_text(0))
        self._updater.key = update.load_key(STORAGE_DIRECTORY)
        self._build()
        self._load_profile()
        self._load_progress()
        self._on_judge_changed()
        self._retranslate()
        self._wear_look(self._progress.theme)
        self.refresh_devices()
        self._sync_idle()
        self._idle_timer.start()
        self._check_timers()
        self._reminder_timer.start()

    def _build(self) -> None:
        self._build_page = BuildPage(self._catalog, self._translate)
        self._build_page.changed.connect(self._schedule_save)
        self._build_page.changed.connect(self._show_progress)
        self._advice_page = AdvicePage(self._catalog, self._translate)
        self._advice_page.asked_again.connect(self.work_out_advice)
        self._advice_page.target_chosen.connect(self._choose_advice)
        self._ascension_page = AscensionPage(self._translate)
        self._ascension_page.changed.connect(self._on_holdings_typed)
        self._history_page = HistoryPage(self._translate)
        self._forge_page = ForgePage(self._translate)
        self._timers_page = TimersPage(self._translate)
        self._dailies_page = DailiesPage(self._translate, self._next_lines)
        self._dailies_page.parts_changed.connect(self._on_parts_changed)
        self._forge_page.level_changed.connect(self._on_forge_level)
        self._gear_page = GearPage(self._catalog, self._translate)
        self._gear_page.view_changed.connect(self._schedule_save)
        self._units_page = UnitsPage(self._catalog, self._translate)
        self._scan_mode = ""
        self._build_scanned = False
        """Whether the scan that runs has read the profile card."""
        self._units_page.view_changed.connect(self._schedule_save)
        self._units_page.forget_requested.connect(self._forget_units)
        self._units_page.locking_changed.connect(self._on_locking_changed)
        self._presets_page = PresetsPage(self._catalog, self._translate)
        self._presets_page.target_chosen.connect(self._choose_target)
        self._tech_page = TechPage(self._translate)
        self._tech_page.changed.connect(self._schedule_save)
        self._tech_page.changed.connect(self._show_forge_costs)
        for page in (
            self._advice_page, self._ascension_page, self._build_page, self._gear_page, self._units_page,
            self._tech_page, self._forge_page, self._timers_page, self._dailies_page,
        ):
            page.scan_bar.scan_requested.connect(self.start_scan)
            page.scan_bar.stop_requested.connect(self.stop_scan)
        self._report_page = ReportPage(self._translate, LOG_LIMIT)
        self._timers_page.changed.connect(self._schedule_save)
        self._timers_page.chores_changed.connect(self._on_chores_changed)
        self._timers_page.reward_changed.connect(self._on_reward_changed)
        self._timers_page.eggs_changed.connect(self._on_eggs_changed)
        self._dailies_page.changed.connect(self._on_dailies_changed)
        self._settings_page = SettingsPage(
            self._translate, STORAGE_DIRECTORY, REPORTS_DIRECTORY, EXPLORER_DIRECTORY, PLANNER_URL, BUGS_DIRECTORY,
            self._updater,
        )
        self._settings_page.report_asked.connect(self._report_by_hand)
        self._settings_page.scan_bar.scan_requested.connect(self.start_scan)
        self._settings_page.scan_bar.stop_requested.connect(self.stop_scan)
        self._settings_page.look_chosen.connect(self._choose_look)
        self._settings_page.alerts_changed.connect(self._schedule_save)
        self._settings_page.alert_tried.connect(self._try_alert)
        self._settings_page.webhook_changed.connect(self._on_webhook)
        self._settings_page.webhook_tried.connect(self._try_webhook)
        self._settings_page.watching_changed.connect(self._schedule_save)
        self._settings_page.watching_changed.connect(self._restart_idle)
        self._settings_page.memory_changed.connect(self._on_memory_limits)
        self._settings_page.memory_changed.connect(self._schedule_save)
        self._settings_page.key_changed.connect(self._on_key)
        self._settings_page.ease_changed.connect(self._choose_ease)
        self._settings_page.updates_changed.connect(self._schedule_save)
        self._alerts.discord_answered.connect(self._on_discord)

        self._pages = QStackedWidget()
        self._undressed: set[str] = set()
        """The pages that do not have the current look yet. They get it when they are opened."""
        for name, page in zip(PAGES, (
            self._build_equip_page(), self._advice_page, self._ascension_page, self._build_page, self._gear_page, self._units_page,
            self._presets_page, self._tech_page, self._forge_page, self._report_page, self._history_page,
            self._timers_page, self._dailies_page, self._settings_page,
        ), strict=True):
            page.setProperty("page", name)
            page.layout().setContentsMargins(0, 0, 0, 0)
            self._pages.addWidget(page)

        central = self._ground = Ground()
        columns = QHBoxLayout(central)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)
        self._shell = self._build_sidebar(), self._build_top_bar(), self._build_trouble(), self._build_update_bar()
        """What is there beside every page."""
        self._ask_from = self._shell[0]
        """The parent of dialogs. The window itself has no look to give them."""
        self._feedback = FeedbackDialog(self._translate, self._ask_from)
        self._feedback.file_asked.connect(self._report_by_hand)
        sidebar, *above = self._shell
        columns.addWidget(sidebar)
        content = QVBoxLayout()
        content.setContentsMargins(28, 22, 28, 26)
        content.setSpacing(18)
        for made in above:
            content.addWidget(made)
        content.addWidget(self._pages, stretch=1)
        columns.addLayout(content, stretch=1)
        self.setCentralWidget(central)

        self._menu.currentRowChanged.connect(self._dress_page)  # before it shows
        self._menu.currentRowChanged.connect(self._pages.setCurrentIndex)
        self._pages.currentChanged.connect(self._dress_page)
        self._pages.currentChanged.connect(self._menu.setCurrentRow)
        self._pages.currentChanged.connect(self._name_page)
        self._menu.setCurrentRow(0)

    def _build_sidebar(self) -> QWidget:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        theme.make_room(sidebar, width=SIDEBAR_WIDTH)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(16, 24, 16, 18)
        layout.setSpacing(12)
        self._brand = label("brand")
        self._brand.setText("Forge Helper")
        self._brand.setContentsMargins(10, 0, 0, 4)
        layout.addWidget(self._brand)
        self._menu = QListWidget()
        self._menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._menu.setMouseTracking(True)
        self._menu.setItemDelegate(NavDelegate(PAGES, self._menu))
        for _ in PAGES:
            self._menu.addItem("")
        layout.addWidget(self._menu, stretch=1)
        # Styled like the buttons of its page.
        place = QWidget()
        place.setProperty("page", "dailies")
        inside = QVBoxLayout(place)
        inside.setContentsMargins(0, 0, 0, 0)
        self._everything = button("primary")
        theme.make_room(self._everything, icon=18)
        self._everything.clicked.connect(self._on_everything)
        inside.addWidget(self._everything)
        layout.addWidget(place)
        holder, column = card("missions", margin=14, spacing=6)
        self._missions_title = label("heading")
        self._missions = Switch()
        self._missions.toggled.connect(self._on_missions_toggled)
        column.addLayout(row(self._missions_title, None, self._missions))
        self._missions_status = label(wrap=True)
        column.addWidget(self._missions_status)
        layout.addWidget(holder)
        return sidebar

    @Slot()
    def _on_everything(self) -> None:
        if self._runs_everything():
            self.stop_scan()
            return
        self._menu.setCurrentRow(PAGES.index("dailies"))
        self.start_scan("run_everything")

    def _runs_everything(self) -> bool:
        return isinstance(self._worker, ScanWorker) and self._scan_mode == "run_everything"

    def _show_everything_button(self) -> None:
        """Stop while it runs; otherwise off while anything else runs or there is no phone."""
        look, running = theme.look(), self._runs_everything()
        color = look.primary[1] if look.primary else "#ffffff"
        self._everything.setText(self._translate("scan_stop" if running else "everything_now"))
        self._everything.setIcon(theme.icon("stop" if running else "play", color, 18))
        busy = self._starting or self._worker is not None and not isinstance(self._worker, IdleWorker)
        ready = not busy and self._selected_serial() is not None and bool(self._dailies_page.parts)
        self._everything.setEnabled(running or ready)

    @Slot()
    def _on_parts_changed(self) -> None:
        self._schedule_save()
        self._show_everything_button()

    def _next_lines(self) -> list[str]:
        """What to improve next, from what the app has stored. Nothing is worked out anew."""
        translate, found = self._translate, []
        advice = self._progress.advice
        if advice is not None and advice.plan.steps:
            step = advice.plan.steps[0]
            found.append(translate(
                "everything_next_advice", piece=translate(f"slot_{step.piece.lower()}"),
                old=self._catalog.get(step.old).display_name,
                new=self._catalog.get(step.new).display_name,
            ))
        levels = self._tech_page.levels
        if any(any(known.values()) for known in levels.values()):
            upgrades = self._tech_page.choose(levels)
            if upgrades:
                found.append(translate(
                    "everything_next_research", name=upgrades[0].node.name, level=upgrades[0].to_level,
                ))
        gear = self._gear()
        if self._smart.isChecked() and gear:
            short = []
            for definition in self._catalog:
                target = self._targets[definition.id].value() if definition.id in self._wanted() else 0
                total = sum(rolls.get(definition.id, 0.0) for rolls in gear.values())
                if target and total + 0.05 < target:
                    name = definition.display_name
                    short.append(translate("everything_next_short", name=name, total=total, target=target))
            if short:
                found.append(translate("everything_next_targets", names=", ".join(short[:3])))
        return found

    def _build_top_bar(self) -> QWidget:
        """The name of the page, the look, and the phone, which most pages need."""
        self._page_title = label("title")
        self._look_button = QToolButton()
        self._look_button.setProperty("role", "bare")
        theme.make_room(self._look_button, icon=20)
        self._look_button.clicked.connect(self._switch_look)
        self._feedback_button = QToolButton()
        self._feedback_button.setProperty("role", "bare")
        theme.make_room(self._feedback_button, icon=20)
        self._feedback_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._feedback_button.clicked.connect(lambda: self._feedback.ask())
        pill = QFrame()
        pill.setProperty("role", "pill")
        inside = QHBoxLayout(pill)
        inside.setContentsMargins(14, 2, 4, 2)
        inside.setSpacing(2)
        self._device_dot = label()
        self._device_dot.setFixedSize(9, 9)
        inside.addWidget(self._device_dot)
        self._device_box = QComboBox()
        theme.make_room(self._device_box, least=230)
        self._device_box.activated.connect(self._restart_idle)
        inside.addWidget(self._device_box)
        self._refresh_button = QToolButton()
        self._refresh_button.clicked.connect(self.refresh_devices)
        self._more_button = QToolButton()
        menu = QMenu(self._more_button)
        self._connect_button = menu.addAction("")
        self._connect_button.triggered.connect(self.connect_address)
        self._mirror_button = menu.addAction("")
        self._mirror_button.triggered.connect(self.toggle_mirror)
        self._more_button.setMenu(menu)
        self._more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        for made in (self._refresh_button, self._more_button):
            theme.make_room(made, icon=18)
            inside.addWidget(made)
        bar = QWidget()
        line = row(self._page_title, None, self._feedback_button, self._look_button, pill)
        line.setContentsMargins(0, 0, 0, 0)
        bar.setLayout(line)
        return bar

    def _build_trouble(self) -> QWidget:
        """Shows on every page that a report was written, until it is waved away."""
        self._trouble, column = card(margin=14, spacing=6)
        self._trouble_text = label(wrap=True)
        self._trouble_show, self._trouble_hide = button(), button()
        self._trouble_show.clicked.connect(self._show_report_file)
        self._trouble_hide.clicked.connect(self._trouble.hide)
        line = row(self._trouble_text, self._trouble_show, self._trouble_hide, spacing=12)
        line.setStretch(0, 1)
        column.addLayout(line)
        self._trouble_what: tuple[str, dict[str, Any]] | None = None
        self._trouble.hide()
        return self._trouble

    def _build_update_bar(self) -> QWidget:
        """Shows on every page that there is a new version, until it is waved away."""
        self._update_bar, column = card(margin=14, spacing=6)
        self._update_text, self._update_news = label(wrap=True), button("link")
        self._update_go, self._update_hide = button(), button()
        self._update_news.clicked.connect(self._open_release)
        self._update_go.clicked.connect(self._on_update)
        self._update_hide.clicked.connect(self._on_update_hidden)
        line = row(self._update_text, self._update_news, self._update_go, self._update_hide, spacing=12)
        line.setStretch(0, 1)
        column.addLayout(line)
        self._update_progress = QProgressBar()
        self._update_progress.setTextVisible(False)  # the line above says it
        column.addWidget(self._update_progress)
        self._update_note = ""
        """How the last update went, until there is something newer to say."""
        self._update_waved = ""
        """The version that the player does not want to hear of now."""
        self._updater.changed.connect(self._on_updater)
        self._show_update_bar()
        return self._update_bar

    @Slot()
    def _on_updater(self) -> None:
        self._update_note = "" if self._updater.release is not None else self._update_note
        self._show_update_bar()
        if self._updater.state == "ready" and not self._handing_over and self._is_free():
            self._put_update_in_place()

    def _is_free(self) -> bool:
        """Whether nothing runs that the player started, and that closing the app would break off."""
        return not self._starting and (self._worker is None or isinstance(self._worker, IdleWorker))

    def _show_update_bar(self) -> None:
        translate, updater = self._translate, self._updater
        state, release = updater.state, updater.release
        shown = release is not None and (state in ("fetching", "ready") or release.version != self._update_waved)
        self._update_bar.setVisible(shown or bool(self._update_note))
        if shown:
            key = "update_is_found" if state == "checking" else updater.words
            self._update_text.setText(translate(key, version=release.version, mine=__version__, **updater.figures))
        elif self._update_note:
            self._update_text.setText(translate(self._update_note, mine=__version__))
        self._update_progress.setVisible(state == "fetching")
        self._update_progress.setValue(updater.percent)
        self._update_progress.setAccessibleName(self._update_text.text())
        self._update_news.setVisible(shown and updater.can_install)
        self._update_go.setVisible(shown and state != "fetching")
        self._update_news.setText(translate("update_news"))
        self._update_go.setText(translate(
            "update_page" if not updater.can_install else "update_restart" if state == "ready" else "update_now"
        ))
        self._update_hide.setVisible(state != "ready")
        self._update_hide.setText(translate(
            "report_hide" if not shown else "update_cancel" if state == "fetching" else "update_later"
        ))

    @Slot()
    def _open_release(self) -> None:
        if self._updater.release is not None:
            QDesktopServices.openUrl(QUrl(self._updater.release.page))

    @Slot()
    def _on_update(self) -> None:
        if not self._updater.can_install:
            self._open_release()
        elif self._updater.state == "ready":
            self._put_update_in_place()
        else:
            self._updater.fetch()

    @Slot()
    def _on_update_hidden(self) -> None:
        if self._updater.state == "fetching":
            self._updater.cancel()
            return
        self._update_note = ""
        if self._updater.release is not None:
            self._update_waved = self._updater.release.version
        self._show_update_bar()

    def _put_update_in_place(self) -> None:
        self._log.write(f"update | to {self._updater.release.version}")
        self._store_profile()
        try:
            update.hand_over(application_directory(), STORAGE_DIRECTORY)
        except OSError as error:
            self._log.write(f"update | {error}")
            self._updater.fail("update_no_write")
            return
        self._handing_over = True
        self.close()

    @Slot()
    def _look_for_updates(self) -> None:
        if self._settings_page.find_updates:
            self._updater.look()

    def begin_updates(self, arguments: Iterable[str]) -> None:
        """Once the window is open. ``arguments`` tell whether an update has just been put in place."""
        if update.UPDATED in arguments or update.NOT_UPDATED in arguments:
            self._update_note = "update_was_done" if update.UPDATED in arguments else "update_not_done"
            self._show_update_bar()
        if self._updater.can_install:
            # It may have to wait for what put the update in place, and that must not hold up the window.
            threading.Thread(target=update.clean_up, args=(application_directory(),), daemon=True).start()
        QTimer.singleShot(FIRST_UPDATE_MS, self._look_for_updates)
        self._update_timer.start()

    @Slot(str)
    def _on_key(self, key: str) -> None:
        self._updater.key = key
        try:
            update.save_key(STORAGE_DIRECTORY, key)
        except OSError as error:
            self._append(BotEvent(EventLevel.WARNING, "profile_save_failed", {"error": str(error)}))
        if key:
            self._updater.look()

    @Slot()
    def _on_memory_limits(self) -> None:
        page = self._settings_page
        self._memory_watch.set(
            page.memory_left if "left" in page.memory_alerts else 0,
            page.memory_used if "emulator" in page.memory_alerts else 0,
        )

    def _name_trouble(self) -> None:
        translate = self._translate
        self._trouble_show.setText(translate("report_show"))
        self._trouble_hide.setText(translate("report_hide"))
        if self._trouble_what is not None:
            key, params = self._trouble_what
            self._trouble_text.setText(translate("report_ready", what=translate(key, **params)))

    @Slot()
    def _show_report_file(self) -> None:
        if self._report_path is not None:
            show_file(self._report_path)

    @Slot(object)
    def _note(self, event: object) -> None:
        """Everything a worker says goes into the log. Some of it is worth a report."""
        if not isinstance(event, BotEvent):
            self._log.write(f"{type(event).__name__} {str(event)[:300]}")
            return
        params = {name: value for name, value in event.params.items() if name not in ("trace", "build")}
        found = [event.level.value, event.key, Translator()(event.key, **event.params)]
        found += [str(part) for part in (params, event.decision, event.item) if part]
        self._log.write(" | ".join(found))
        if event.key in BUG_KEYS:
            self._report(event)
        if event.key == "out_of_memory":
            self._idle_not_before = time.monotonic() + MEMORY_PAUSE

    def _report(self, event: BotEvent) -> None:
        trace = str(event.params.get("trace", ""))
        # However many places memory runs out in, it is one and the same trouble.
        kind = event.key if event.key == "out_of_memory" else trace or event.key
        if kind in self._reported or len(self._reported) >= MOST_REPORTS:
            return
        if time.monotonic() - self._reported_at < REPORT_PAUSE:
            return
        self._reported_at = time.monotonic()
        self._reported.add(kind)
        params = {name: value for name, value in event.params.items() if name != "trace"}
        self._trouble_what = event.key, params
        self._write_report(Translator()(event.key, **params), trace)

    @Slot(str)
    def _report_by_hand(self, note: str) -> None:
        self._write_report("Asked for by the player", note=note, asked=True)

    def _write_report(self, what: str, trace: str = "", note: str = "", asked: bool = False) -> None:
        self._log.write(f"report | {what}")
        worker = type(self._worker).__name__ if self._worker is not None else "nothing"
        used = memory.use()
        made = bug_report.Report(
            what, trace, note,
            {
                "Page": PAGES[self._pages.currentIndex()], "Running": f"{worker} {self._scan_mode}".strip(),
                "Only advise": bool(self._mode_box.currentData()), "Phone": self._device_box.currentText(),
                "Missions": self._missions.isChecked(), "Locking": self._units_page.locking,
                "Chores": ", ".join(sorted(self._timers_page.chores)) or "none",
                "Dailies": self._dailies_page.plan, "Offline reward every": f"{self._timers_page.reward_every} minutes",
                "Eggs to hatch": self._timers_page.only_eggs or "highest rarity first",
                "Memory": used if used is not None else "unknown",
            },
            {"progress": self._progress.to_dict(), "profile": self._profile_for_report()},
            self._log.files(), BLACK_BOX.steps(), BLACK_BOX.pictures(),
        )
        before = self._writing

        def work() -> None:
            if before is not None:
                before.join()
            try:
                path = str(bug_report.write(BUGS_DIRECTORY, made))
            except Exception:  # noqa: BLE001 - a report about a report would never end
                path = ""
            try:
                self.report_written.emit(path, asked)
            except RuntimeError:
                pass  # the window is gone

        self._writing = threading.Thread(target=work)
        self._writing.start()

    def _profile_for_report(self) -> dict[str, Any]:
        try:
            return self._current_profile().to_dict()
        except ProfileError:
            return {}

    @Slot(str, bool)
    def _on_report(self, path: str, asked: bool) -> None:
        if not path:
            self._settings_page.show_report("report_failed")
            return
        self._report_path = Path(path)
        self._settings_page.show_report("report_saved", name=self._report_path.name)
        if asked:
            self._show_report_file()
        else:
            self._name_trouble()
            self._trouble.show()

    @Slot(str, str)
    def _on_failure(self, error: str, trace: str) -> None:
        if trace in self._reported:
            return
        event = BotEvent(EventLevel.ERROR, "window_error", {"error": error, "trace": trace})
        if memory.says_short(trace):
            used = memory.use()
            event = replace(event, key="out_of_memory", params={**event.params, "biggest": used.biggest if used else "?"})
        self._note(event)
        self._append(event)

    def tell_of_crash(self, where: str) -> None:
        event = BotEvent(EventLevel.ERROR, "app_crashed", {"trace": where})
        self._note(event)
        self._append(event)

    @Slot()
    def _name_page(self) -> None:
        self._page_title.setText(self._translate(f"page_{PAGES[self._pages.currentIndex()]}"))

    def _build_equip_page(self) -> QWidget:
        page = QWidget()
        columns = QHBoxLayout(page)
        columns.setSpacing(18)
        self._criteria_group = Column()
        left = QVBoxLayout(self._criteria_group)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(18)
        left.addWidget(self._build_stats_card())
        left.addWidget(self._build_rules_card())
        left.addStretch(1)
        columns.addWidget(scrolled(self._criteria_group), stretch=1)
        self._perfection.wheelEvent = lambda event: event.ignore()  # the wheel scrolls the page
        side = QWidget()
        theme.make_room(side, width=SIDE_COLUMN_WIDTH)
        right = QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(18)
        right.addWidget(self._build_control_card())
        holder, column = card()
        self._activity_title = label("heading")
        self._activity_empty = label("small", wrap=True)
        self._activity = ActivityList()
        column.addWidget(self._activity_title)
        column.addWidget(self._activity_empty)
        column.addWidget(self._activity, stretch=1)
        right.addWidget(holder, stretch=1)
        columns.addWidget(side)
        return page

    def _build_stats_card(self) -> QWidget:
        holder, column = card(spacing=18)
        self._stats_title = label("heading", wrap=True)
        self._judges = {judge: button() for judge in Judge}
        choice, self._judge_choice = segment(self._judges.values(), self)
        line = row(self._stats_title, choice)
        line.setStretch(0, 1)
        column.addLayout(line)
        self._rules = QWidget()
        rules = QVBoxLayout(self._rules)
        rules.setContentsMargins(0, 0, 0, 0)
        rules.setSpacing(18)
        # Two ways to compare: whichever item is better, or only above a minimum roll.
        self._ways = {smart: button() for smart in (True, False)}
        self._smart, self._by_minimum = self._ways.values()
        way, self._way_choice = segment(self._ways.values(), self)
        self._smart.setChecked(True)
        self._way_hint = label("small", wrap=True)
        for made in self._ways.values():
            made.toggled.connect(self._on_judge_changed)
        rules.addLayout(row(way, None))
        rules.addWidget(self._way_hint)
        for definition in self._catalog:
            made = chip("stat")
            made.setProperty("stat", definition.id)
            made.toggled.connect(self._update_requirements)
            made.toggled.connect(self._schedule_save)
            made.toggled.connect(self._show_progress)
            made.toggled.connect(self._on_wanted_changed)
            self._checkboxes[definition.id] = made
        # In the dark look they are tiles in rows of equal width, in the light one a line of words.
        self._stat_flow = flow(())
        self._stat_grid = flow((), layout=TileLayout(STAT_TILES_IN_A_ROW))
        rules.addWidget(self._stat_flow)
        rules.addWidget(self._stat_grid)
        self._perfection_title = label("headline")
        self._perfection = QSlider(Qt.Orientation.Horizontal)
        self._perfection.setRange(0, 100)
        self._perfection.setValue(int(DEFAULT_PERFECTION))
        self._perfection.valueChanged.connect(self._update_requirements)
        self._perfection.valueChanged.connect(self._schedule_save)
        self._perfection_label = label("slider")
        theme.make_room(self._perfection_label, least=66)
        self._perfection_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        line = row(self._perfection_title, self._perfection, self._perfection_label, spacing=16)
        line.setStretch(1, 1)
        rules.addLayout(line)
        rules.addWidget(self._build_targets())
        column.addWidget(self._rules)
        self._by_build = label("muted", wrap=True)
        self._by_build.setVisible(False)
        column.addWidget(self._by_build)
        self._judges[Judge.RULES].setChecked(True)
        for made in self._judges.values():
            made.toggled.connect(self._on_judge_changed)
        return holder

    def _build_targets(self) -> QWidget:
        """For every ticked substat how much of it is enough, if the player says so."""
        self._goals = QWidget()
        column = QVBoxLayout(self._goals)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self._goals_title, self._goals_words = label("headline"), label("small", wrap=True)
        self._goal_grid = QGridLayout()
        self._goal_grid.setHorizontalSpacing(24)
        self._goal_grid.setVerticalSpacing(8)
        self._goal_cells, self._goal_names, self._goal_now, self._targets = {}, {}, {}, {}
        for definition in self._catalog:
            stat, box = definition.id, QDoubleSpinBox()
            box.setRange(0, HIGHEST_TARGET)
            box.setDecimals(0)
            box.setSingleStep(5)
            box.setSuffix(" %")
            box.setSpecialValueText("-")
            theme.make_room(box, width=100)
            # Not at every keystroke: 50 would start as 5.
            box.setKeyboardTracking(False)
            box.valueChanged.connect(self._show_targets)
            box.valueChanged.connect(self._schedule_save)
            self._targets[stat], self._goal_names[stat] = box, label(wrap=True)
            box.setAccessibleName(f"{self._translate('targets_title')}: {definition.display_name}")
            self._goal_now[stat] = label("small")
            cell = self._goal_cells[stat] = QWidget(self._goals)
            words = QVBoxLayout()
            words.setSpacing(0)
            words.addWidget(self._goal_names[stat])
            words.addWidget(self._goal_now[stat])
            line = row(spacing=8)
            line.addLayout(words, stretch=1)
            line.addWidget(box)
            line.setContentsMargins(0, 0, 0, 0)
            cell.setLayout(line)
        for place in range(TARGET_COLUMNS):
            self._goal_grid.setColumnStretch(place, 1)
        column.addWidget(self._goals_title)
        column.addWidget(self._goals_words)
        column.addLayout(self._goal_grid)
        self._show_targets()
        return self._goals

    def _gear(self) -> dict[str, dict[str, float]]:
        """Percent of each substat by slot, and of the pets and the mount together."""
        found: dict[str, Counter[str]] = {}
        for owned in self._progress.collection.worn:
            place = found.setdefault(owned.slot if owned.kind == "item" else UNITS, Counter())
            for substat in owned.substats:
                place[substat.stat_id] += substat.magnitude
        return {place: dict(rolls) for place, rolls in found.items()}

    @Slot()
    def _show_targets(self) -> None:
        translate, look, wanted, gear = self._translate, theme.look(), self._wanted(), self._gear()
        shown = [definition.id for definition in self._catalog if definition.id in wanted]
        for cell in self._goal_cells.values():
            self._goal_grid.removeWidget(cell)
            cell.setVisible(False)
        for index, stat in enumerate(shown):
            self._goal_grid.addWidget(self._goal_cells[stat], index // TARGET_COLUMNS, index % TARGET_COLUMNS)
            self._goal_cells[stat].setVisible(True)
            name, target = self._catalog.get(stat).display_name, self._targets[stat].value()
            total = sum(rolls.get(stat, 0.0) for rolls in gear.values())
            hit = bool(target) and total + 0.05 >= target
            self._goal_names[stat].setText(name)
            self._goal_now[stat].setText(translate("target_hit" if hit else "target_now", total=total) if gear else "")
            self._goal_now[stat].setStyleSheet(
                f"color: {look.good if hit else look.poor if target and gear else look.muted};"
            )
        words = translate("targets_hint" if gear else "targets_scan")
        missing = len(SLOTS) - len(self._progress.collection.items)
        if gear and missing > 0:
            words += " " + translate("targets_partial", count=missing, total=len(SLOTS))
        self._goals_words.setText(words)
        self._goals_title.setVisible(bool(shown))
        self._goals_words.setVisible(bool(shown))

    def _arrange_stats(self) -> None:
        dark = theme.look().dark
        self._stat_flow.setVisible(not dark)
        self._stat_grid.setVisible(dark)
        for made in self._checkboxes.values():
            self._stat_flow.layout().removeWidget(made)
            self._stat_grid.layout().removeWidget(made)
            (self._stat_grid if dark else self._stat_flow).layout().addWidget(made)

    def _build_rules_card(self) -> QWidget:
        holder, column = card(spacing=18)
        self._rules_title = label("heading")
        column.addWidget(self._rules_title)
        choices = QGridLayout()
        choices.setHorizontalSpacing(16)
        choices.setVerticalSpacing(16)
        choices.setColumnStretch(1, 1)
        self._weapon_choice = QButtonGroup(self)
        self._weapon_buttons = {preference: chip() for preference in WeaponPreference}
        for made in self._weapon_buttons.values():
            self._weapon_choice.addButton(made)
        self._weapon_buttons[WeaponPreference.ANY].setChecked(True)
        self._locks = {slot: chip() for slot in SLOTS}
        self._rarity_first, self._require_all = chip(), chip()
        for made in (self._rarity_first, self._require_all):
            made.setChecked(True)
        self._rarity_first.toggled.connect(self._advice_page.set_rarity_first)
        self._weapon_title, self._lock_title, self._also_title = (label("muted") for _ in range(3))
        lines = (
            (self._weapon_title, self._weapon_buttons.values()), (self._lock_title, self._locks.values()),
            (self._also_title, (self._rarity_first, self._require_all)),
        )
        for index, (title, made_chips) in enumerate(lines):
            for made in made_chips:
                made.toggled.connect(self._schedule_save)
            choices.addWidget(title, index, 0)
            choices.addWidget(flow(made_chips), index, 1)
        # Filled in from the Best build page. One that is not pressed does not count.
        self._swaps: dict[Swap, QPushButton] = {}
        self._swaps_title, self._swaps_place = label("muted"), flow(())
        self._no_swaps = button("link")
        self._no_swaps.clicked.connect(lambda: self._set_swaps(()))
        choices.addWidget(self._swaps_title, len(lines), 0)
        choices.addWidget(self._swaps_place, len(lines), 1)
        column.addLayout(choices)
        for part in (self._swaps_title, self._swaps_place, self._no_swaps):
            part.setVisible(False)
        return holder

    def _set_swaps(self, swaps: Iterable[Swap]) -> None:
        layout = self._swaps_place.layout()
        layout.removeWidget(self._no_swaps)
        clear(layout)
        self._swaps = {swap: chip() for swap in swaps}
        for made in self._swaps.values():
            made.setChecked(True)
            made.toggled.connect(self._schedule_save)
            layout.addWidget(made)
        layout.addWidget(self._no_swaps)
        for part in (self._swaps_title, self._swaps_place, self._no_swaps):
            part.setVisible(bool(self._swaps))
        self._name_swaps()
        self._order_tabs()
        self._schedule_save()

    def _order_tabs(self) -> None:
        """Down the Equip helper page as it is read. Widgets that were moved about would come last."""
        order = [
            *self._judges.values(), *self._ways.values(), *self._checkboxes.values(), self._perfection,
            *self._targets.values(), *self._weapon_buttons.values(), *self._locks.values(),
            self._rarity_first, self._require_all, *self._swaps.values(), self._no_swaps,
            self._start_button, self._stop_button, self._mode_box,
        ]
        order = [widget for widget in order if widget.window() is self]  # "Clear" is not there before a swap is
        for before, after in zip(order, order[1:]):
            QWidget.setTabOrder(before, after)

    def _name_swaps(self) -> None:
        worn = {
            owned.slot: {substat.stat_id for substat in owned.substats}
            for owned in self._progress.collection.worn if owned.kind == "item"
        }
        for swap, made in self._swaps.items():
            done = "_done" if swap.is_done(worn.get(swap.slot, ())) else ""
            made.setText(self._translate(f"swap{done}", **self._swap_words(swap)))
            made.setToolTip(self._translate("swap_tip"))

    def _swap_words(self, swap: Swap) -> dict[str, str]:
        old, new = (self._catalog.get(stat).display_name for stat in (swap.old, swap.new))
        return {"slot": self._translate(f"slot_{swap.slot.lower()}"), "old": old, "new": new}

    @property
    def _judge(self) -> Judge:
        # Between two buttons, none is pressed for a moment.
        return next((judge for judge, made in self._judges.items() if made.isChecked()), Judge.RULES)

    @Slot()
    def _on_judge_changed(self) -> None:
        by_rules = self._judge is Judge.RULES
        self._rules.setVisible(by_rules)
        self._by_build.setVisible(not by_rules)
        smart = self._smart.isChecked()
        for part in (self._perfection_title, self._perfection, self._perfection_label):
            part.setVisible(not smart)
        self._way_hint.setText(self._translate("smart_hint" if smart else "minimum_hint"))
        self._goals.setVisible(smart)
        self._require_all.setVisible(by_rules)
        self._update_requirements()
        self._schedule_save()

    def _build_control_card(self) -> QWidget:
        hero, column = card("hero", spacing=14)
        line = row(spacing=0)
        self._counts, self._count_names = {}, {}
        for name in COUNTS:
            self._counts[name], self._count_names[name] = label("figure"), label("small")
            pair = QVBoxLayout()
            pair.setSpacing(0)
            pair.addWidget(self._counts[name])
            pair.addWidget(self._count_names[name])
            line.addLayout(pair)
            if name != COUNTS[-1]:
                line.addStretch(1)
        column.addLayout(line)
        self._start_button, self._stop_button = button(), button()
        for made in (self._start_button, self._stop_button):
            theme.make_room(made, icon=18)
            column.addWidget(made)
        self._start_button.clicked.connect(self.start_bot)
        self._stop_button.setEnabled(False)
        self._stop_button.setVisible(False)
        self._stop_button.clicked.connect(self.stop_bot)
        self._mode_box = QComboBox()
        for advise in (False, True):
            self._mode_box.addItem("", advise)
        self._mode_box.currentIndexChanged.connect(self._show_sell_warning)
        self._mode_box.currentIndexChanged.connect(self._schedule_save)
        column.addWidget(self._mode_box)
        self._slot_warning = label("small", wrap=True)
        column.addWidget(self._slot_warning)
        return hero

    @Slot()
    def _show_sell_warning(self) -> None:
        """Nothing is sold while the helper only advises."""
        self._slot_warning.setVisible(not self._mode_box.currentData())

    @Slot()
    def _switch_look(self) -> None:
        self._choose_look("light" if theme.look().dark else "dark")

    @Slot(str)
    def _choose_look(self, name: str) -> None:
        self._progress.theme = name
        self._settings_page.show_look(name)
        self._wear_look(name)
        self._schedule_save()

    @Slot()
    def _choose_ease(self) -> None:
        kept, page = self._progress, self._settings_page
        kept.text_size, kept.strong_contrast, kept.safe_colors = page.text_size, page.strong_contrast, page.safe_colors
        self._wear_look(kept.theme)
        self._schedule_save()

    def _step_text(self, steps: int) -> None:
        """Larger or smaller by so many sizes, or the normal one for 0."""
        place = TEXT_SIZES.index(self._progress.text_size) + steps if steps else TEXT_SIZES.index(100)
        self._settings_page.text_size = TEXT_SIZES[max(0, min(len(TEXT_SIZES) - 1, place))]
        self._choose_ease()

    def _wear_look(self, name: str) -> None:
        kept = self._progress
        theme.use(name, kept.text_size, kept.strong_contrast, kept.safe_colors)
        self._make_room()
        self._undressed = set(PAGES)
        for made in self._shell:
            theme.dress(made, "dailies")  # of which "Do everything" has the colours
        self._ground.update()
        self._name_shell()
        self._dress_page()

    def _make_room(self) -> None:
        """Larger words need a larger window, as far as the screen goes. Past that the pages scroll sideways."""
        screen = self._screen_size()
        self.setMinimumSize(
            max(LEAST_SIZE.width(), min(theme.px(LEAST_SIZE.width()), screen.width())),
            max(LEAST_SIZE.height(), min(theme.px(LEAST_SIZE.height()), screen.height())),
        )

    def _screen_size(self) -> QSize:
        """What a window can have of it, without its frame."""
        return self.screen().availableSize() - (self.frameSize() - self.size())

    @Slot()
    def _dress_page(self, index: int | None = None) -> None:
        """Gives a page the current look. The others wait until they are opened, so that changing the look
        takes no longer than one page does."""
        name = PAGES[self._pages.currentIndex() if index is None else index]
        if name not in self._undressed:
            return
        self._undressed.remove(name)
        page = self._pages.widget(PAGES.index(name))
        theme.dress(page, name)
        self._name_page_content(name)

    def greet_after_update(self) -> None:
        self._append(BotEvent(EventLevel.INFO, "settings_carried"))

    def _bring_up(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    @Slot()
    def _try_alert(self) -> None:
        self._alerts.show(self._translate("window_title"), self._translate("alert_try_text"))

    @Slot(str)
    def _on_webhook(self, address: str) -> None:
        self._alerts.webhook = self._progress.webhook = address
        self._schedule_save()

    @Slot()
    def _try_webhook(self) -> None:
        self._trying_webhook = True
        self._settings_page.show_discord("discord_sending")
        self._alerts.send(*notes.sample(self._translate))

    @Slot(str)
    def _on_discord(self, problem: str) -> None:
        if problem:
            self._settings_page.show_discord(problem)
            self._append(BotEvent(EventLevel.WARNING, problem))
        elif self._trying_webhook:
            self._settings_page.show_discord("discord_sent")
        else:
            self._settings_page.show_discord("")
        self._trying_webhook = False

    def _show_full_reward(self) -> None:
        self._timers_page.set_full(3600 * offline_hours(self._tech_page.levels))

    @Slot()
    def _check_timers(self) -> None:
        self._show_full_reward()
        self._timers_page.refresh()
        for timer in self._timers_page.due():
            about = self._timers_page.describe(timer)
            self._call(
                "timers", timer.kind, f"alert_{timer.kind}_done", about,
                rich=f"**{notes.plain(about)}**", fields=self._after(timer),
            )

    @Slot()
    def _check_memory(self) -> None:
        """Call for the player while there still is some: an emulator can take more and more of it."""
        used = memory.use()
        if used is None:
            return
        now = time.monotonic()
        if now - self._memory_logged_at >= MEMORY_LOG_SECONDS:
            self._memory_logged_at = now
            self._log.write(f"memory | {used}")
        self._settings_page.show_memory(used)
        found = self._memory_watch.look(used)
        if not found:
            return
        self._log.write(f"memory {', '.join(found)} | {used}")
        words = {
            "left": f"{used.left / memory.GIGABYTE:.1f}", "most": f"{used.most / memory.GIGABYTE:.0f}",
            "used": f"{used.emulator / memory.GIGABYTE:.1f}", "biggest": used.biggest,
        }
        # A PC that is about to run out matters more than who has it all, and that is in there as well.
        title, text = ("alert_memory", "memory_low") if "left" in found else ("alert_emulator", "memory_emulator")
        self._call("memory", "trouble", title, self._translate(text, **words), True)

    def _after(self, timer: Timer) -> list[Field]:
        """What to do next, and what else runs."""
        fields = []
        if timer.kind == "research" and any(self._tech_page.levels.values()):
            levels = notes.with_finished(self._wishes().levels, timer.name, NODES)
            best = next(iter(self._tech_page.choose(levels)), None) if levels is not None else None
            if best is not None:
                name = f"{best.node.name} {best.to_level}"
                fields.append(Field(f"➡️ {self._translate('discord_next')}", notes.plain(name)))
        others = [other for other in self._timers_page.timers if other is not timer]
        return fields + notes.running(others, time.time(), self._timers_page.describe, self._translate)

    def _call(
        self, alert: str, event: str, title: str, text: str, trouble: bool = False, *,
        rich: str = "", fields: Iterable[Field] = (),
    ) -> None:
        """On this PC and on Discord, each if the player wants to hear of it there. ``rich`` is the
        text for Discord, if it is another. The alert "memory" has a switch of its own."""
        if alert == "memory" or alert in self._settings_page.alerts:
            self._alerts.show(self._translate(title), text, trouble)
        if event in self._settings_page.discord:
            self._alerts.send(notes.note(title, self._translate, rich or notes.plain(text), fields))

    @Slot(int)
    def _on_forge_level(self, level: int) -> None:
        self._progress.forge_level = level
        self._change_holding("forge", level=level)
        self._schedule_save()

    def _retranslate(self) -> None:
        """Every word, and with them everything that is drawn in the colours of the look."""
        self._name_shell()
        for name in PAGES:
            self._name_page_content(name)
        self._refresh_log()

    def _name_page_content(self, name: str) -> None:
        if name == "equip":
            self._name_equip_page()
            self._refresh_activity()
        else:
            self._pages.widget(PAGES.index(name)).retranslate()
        if name == "report":
            self._refresh_history()

    def _name_shell(self) -> None:
        translate, look = self._translate, theme.look()
        self.setWindowTitle(f"{translate('window_title')} {__version__}")
        self._alerts.name(translate("window_title"))
        for index, name in enumerate(PAGES):
            self._menu.item(index).setText(translate(f"page_{name}"))
        self._name_page()
        self._missions_title.setText(translate("missions_switch"))
        self._missions.setToolTip(translate("missions_tip"))
        self._missions.setAccessibleName(translate("missions_switch"))
        self._show_mission_status()
        self._name_trouble()
        self._show_update_bar()
        self._feedback_button.setText(f" {translate('feedback')}")
        self._feedback_button.setIcon(theme.icon("feedback", look.text))
        self._connect_button.setText(translate("connect_address"))
        for made, icon, tip in (
            (self._look_button, "sun" if look.dark else "moon", "look_switch"),
            (self._refresh_button, "refresh", "refresh"), (self._more_button, "more", ""),
        ):
            made.setIcon(theme.icon(icon, look.text))
            made.setToolTip(translate(tip) if tip else "")
            made.setAccessibleName(translate(tip) if tip else "...")
        self._mirror_button.setText(
            translate("hide_screen") if self._mirror.is_running else translate("show_screen")
        )
        if self._device_box.count() == 1 and self._selected_serial() is None:
            self._device_box.setItemText(0, translate("no_device"))
        self._device_box.setAccessibleName(translate("device_name"))
        self._show_device()

    def _name_equip_page(self) -> None:
        translate, look = self._translate, theme.look()
        self._stats_title.setText(translate("equip_stats"))
        for judge, made in self._judges.items():
            made.setText(translate(f"judge_{judge.value}"))
        self._by_build.setText(translate("equip_by_build"))
        self._perfection_title.setText(translate("perfection"))
        self._rules_title.setText(translate("equip_rules"))
        self._weapon_title.setText(translate("weapon_slot"))
        for preference, made in self._weapon_buttons.items():
            made.setText(translate(f"weapon_{preference.value}"))
        self._lock_title.setText(translate("locked_slots"))
        for slot, made in self._locks.items():
            made.setText(translate(f"slot_{slot.lower()}"))
        self._also_title.setText(translate("also"))
        self._swaps_title.setText(translate("swaps"))
        self._no_swaps.setText(translate("swaps_clear"))
        self._name_swaps()
        self._rarity_first.setText(translate("rarity_first"))
        self._rarity_first.setToolTip(translate("rarity_first_tip"))
        self._require_all.setText(translate("require_all"))
        self._smart.setText(translate("smart"))
        self._by_minimum.setText(translate("minimum"))
        self._way_hint.setText(translate("smart_hint" if self._smart.isChecked() else "minimum_hint"))
        self._goals_title.setText(translate("targets_title"))
        self._show_targets()
        for name in COUNTS:
            self._count_names[name].setText(translate(name.replace("items_", "count_")))
        color = look.primary[1] if look.primary else look.accents["equip"][0]
        self._start_button.setText(translate("start_bot"))
        self._start_button.setIcon(theme.icon("play", color, 18))
        stopping = self._asked_to_stop and isinstance(self._worker, BotWorker)
        self._stop_button.setText(translate("stopping_bot" if stopping else "stop_bot"))
        self._stop_button.setIcon(theme.icon("stop", color, 18))
        self._mode_box.setItemText(0, translate("mode_auto"))
        self._mode_box.setItemText(1, translate("mode_advise"))
        self._slot_warning.setText(translate("warning_all_slots"))
        self._perfection.setAccessibleName(translate("perfection"))
        self._mode_box.setAccessibleName(translate("mode_name"))
        self._order_tabs()
        self._activity_title.setText(translate("activity"))
        self._activity_empty.setText(translate("activity_empty"))

        self._arrange_stats()
        self._update_requirements()
        self._render_statistics()

    def _show_device(self) -> None:
        look, found = theme.look(), self._selected_serial() is not None
        self._device_dot.setStyleSheet(
            f"background: {look.good if found else look.poor}; border-radius: 4px;"
        )
        self._show_everything_button()

    @Slot()
    def refresh_devices(self) -> None:
        before = self._selected_serial()
        self._device_box.blockSignals(True)
        try:
            self._find_devices()
            index = self._device_box.findData(before) if before is not None else -1
            if index >= 0:
                self._device_box.setCurrentIndex(index)
        finally:
            self._device_box.blockSignals(False)
        self._show_device()
        if self._selected_serial() != before:
            self._restart_idle()

    def _find_devices(self) -> None:
        self._device_box.clear()
        try:
            devices = self._client.list_devices()
            if not devices:
                self._client.connect_emulators()
                devices = self._client.list_devices()
            unauthorised = not devices and self._client.has_unauthorised_device()
        except DeviceError as error:
            self._device_box.addItem(self._translate("no_device"))
            self._device_box.setEnabled(False)
            self._append(BotEvent(EventLevel.ERROR, "device_error", {"error": str(error)}))
            return

        self._device_box.setEnabled(bool(devices))
        if not devices:
            self._device_box.addItem(self._translate("no_device"))
            hint = "authorise_hint" if unauthorised else "connect_hint"
            self._append(BotEvent(EventLevel.WARNING, hint))
            return
        for device in devices:
            self._device_box.addItem(device.label, device.serial)
        self._append(BotEvent(EventLevel.INFO, "devices_found", {"count": len(devices)}))

    @Slot()
    def connect_address(self) -> None:
        address, accepted = QInputDialog.getText(
            self._ask_from,
            self._translate("connect_address"),
            self._translate("connect_prompt"),
            text="127.0.0.1:5555",
        )
        if not accepted or not address.strip():
            return
        try:
            self._client.connect(address.strip())
        except DeviceError as error:
            QMessageBox.warning(self._ask_from, self._translate("connect_address"), str(error))
            return
        self.refresh_devices()

    @Slot()
    def toggle_mirror(self) -> None:
        try:
            if self._mirror.is_running:
                self._mirror.stop()
            else:
                self._mirror = Mirror(self._selected_serial())
                self._mirror.start()
        except DeviceError as error:
            QMessageBox.warning(self._ask_from, self._translate("dialog_mirror_title"), str(error))
        self._mirror_button.setText(
            self._translate("hide_screen") if self._mirror.is_running else self._translate("show_screen")
        )

    @Slot()
    def start_bot(self) -> None:
        profile = self._current_profile()
        try:
            profile.validate(self._catalog)
        except ProfileError:
            QMessageBox.warning(
                self,
                self._translate("dialog_settings_title"),
                self._translate(
                    "error_no_build" if profile.judge is Judge.BUILD
                    else "error_min_substats"
                ),
            )
            return

        if self._after_idle(self.start_bot):
            # The button turns into Stop at once, so that pressing it again is no second start.
            self._starting = True
            self._set_running(True)
            return
        self._starting = False
        if self._worker is not None or not self._bind_device():
            return
        self._save_profile(profile)
        self._events.clear()
        self._refresh_log()
        self._asked_to_stop, self._last_problem = False, None
        self._stuck_since, self._told_stuck = None, False
        self._running_since = time.monotonic()

        settings = BotSettings(
            diagnostics_directory=DIAGNOSTICS_DIRECTORY,
            advise_only=self._mode_box.currentData(),
        )
        self._run(BotWorker(self._client, profile, settings, self._go_live()), self._on_event)
        self._statistics_timer.start()

    def _bind_device(self) -> bool:
        serial = self._selected_serial()
        if serial is None:
            QMessageBox.warning(
                self,
                self._translate("dialog_no_device_title"),
                self._translate("dialog_no_device_body"),
            )
            return False
        self._client.bind(serial)
        return True

    def _run(self, worker: BotWorker | ScanWorker | AdviceWorker | IdleWorker, on_event: Callable[[object], None]) -> None:
        self._worker = worker
        self._thread = QThread(self)
        worker.moveToThread(self._thread)
        self._thread.started.connect(worker.start)
        worker.event.connect(self._note)
        worker.event.connect(on_event)
        worker.finished.connect(self._on_finished)
        self._thread.start()
        self._set_running(True)

    @Slot(str)
    def start_scan(self, mode: str) -> None:
        if self._after_idle(lambda: self.start_scan(mode)):
            return
        if self._worker is not None or not self._bind_device():
            return
        self._scan_mode = mode
        self._build_scanned = False
        self._kinds_read.clear()
        self._skills_read = False
        self._holdings_before = dict(self._progress.holdings)
        self._scan_events = [BotEvent(EventLevel.INFO, "scan_running")]
        self._last_read = ""
        if mode == "run_everything":
            self._dailies_page.begin_run()
        self._show_scan_status()
        self._run(ScanWorker(self._client, mode, self._go_live()), self._on_scan_event)

    @Slot()
    def stop_scan(self) -> None:
        self._build_scanned = False
        if isinstance(self._worker, (ScanWorker, AdviceWorker)):
            self._worker.stop()

    @Slot()
    def work_out_advice(self) -> None:
        """From what has been scanned, for the page that shows the best build."""
        if self._after_idle(self.work_out_advice):
            return
        if self._worker is not None:
            return
        if self._scan_mode != "scan_all":
            self._scan_events, self._last_read = [], ""
        self._scan_mode = "scan_all"
        most = {stat.id: stat.max_value for stat in self._catalog}
        try:
            account = describe(
                self._build_page.build, self._progress.collection.worn, most, self._progress.extras
            )
        except NotScanned:
            self._scan_events = [BotEvent(EventLevel.WARNING, "advice_need_scan")]
            self._show_scan_status()
            return
        beside, serial = None, self._selected_serial()
        if self._missions.isChecked() and serial is not None:
            self._client.bind(serial)
            beside = IdleWorker(self._client, self._go_live(), None)
            beside.event.connect(self._note)
            beside.event.connect(self._on_idle_event)
        self._run(AdviceWorker(account, beside), self._on_advice)

    @Slot(object)
    def _on_advice(self, event: object) -> None:
        if isinstance(event, Advice):
            self._scan_events = [old for old in self._scan_events if old.level is EventLevel.WARNING]
            self._progress.advice = event
            self._advice_page.show_advice(event)
            self._gear_page.show_advice(event)
            self._units_page.show_advice(event)
            self._schedule_save()
        else:
            self._scan_events = [
                old for old in self._scan_events
                if old.key != "advice_working" and old.level is EventLevel.WARNING
            ] + [event]
        self._show_scan_status()

    @Slot(object)
    def _choose_advice(self, stat_ids: frozenset[str]) -> None:
        """The weapon goes with the substats: a roll for the other kind does nothing."""
        self._pick_weapon(self._progress.advice.go_ranged)
        self._choose_target(stat_ids)
        self._set_swaps(from_steps(self._progress.advice.plan.steps))

    def _after_idle(self, action: Callable[[], None]) -> bool:
        """Whether missions or locking have to stop first. The action then follows by itself."""
        if not isinstance(self._worker, IdleWorker):
            return False
        self._next = action
        self._worker.stop()
        return True

    @Slot()
    def _restart_idle(self) -> None:
        """What is switched on, or on which phone, has changed."""
        if self._live is not None:
            # For a worker that goes on: the equip helper, or a scan.
            self._live.missions, self._live.plan = self._missions.isChecked(), self._dailies_page.plan
            self._live.wishes, self._live.parts = self._wishes(), self._dailies_page.parts
            self._live.watch_every = self._settings_page.watch_every
        if isinstance(self._worker, IdleWorker):
            self._worker.stop()
        else:
            self._sync_idle()

    @Slot()
    def _check_idle(self) -> None:
        wanted = self._missions.isChecked() or self._timers_page.chores or self._dailies_page.plan.any
        if self._worker is None and wanted and self._selected_serial() is None:
            try:
                found = bool(self._client.list_devices())
            except DeviceError:
                return
            if found:
                self.refresh_devices()
        self._sync_idle()

    def _sync_idle(self) -> None:
        missions, locking = self._missions.isChecked(), self._units_page.locking
        serial = self._selected_serial()
        if self._worker is not None or self._closing or serial is None:
            return
        if time.monotonic() < self._idle_not_before:
            return
        chores = self._timers_page.chores
        if not missions and not locking and not chores and not self._dailies_page.plan.any:
            return
        keep = None
        if locking:
            keep = KeepRule(
                self._catalog, self._wanted(), self._units_page.minimum_roll, self._units_page.every
            )
        self._client.bind(serial)
        self._run(IdleWorker(self._client, self._go_live(), keep), self._on_idle_event)

    def _go_live(self) -> Live:
        self._live = Live(
            self._missions.isChecked(), self._wishes(), self._dailies_page.plan, self._dailies_page.parts,
            bonuses(levels).get("SkillDamage", 0.0) if any((levels := self._tech_page.levels).values()) else None,
            self._settings_page.watch_every,
        )
        return self._live

    def _wishes(self) -> Wishes:
        """Copies, since a worker thread goes on with them."""
        chores = self._timers_page.chores
        levels = {tree: dict(known) for tree, known in self._tech_page.levels.items()}
        return Wishes(
            "eggs" in chores, "research" in chores, levels, self._tech_page.choose, "forge" in chores,
            60.0 * self._timers_page.reward_every if "reward" in chores else 0.0, self._timers_page.only_eggs,
        )

    @Slot()
    def _on_chores_changed(self) -> None:
        self._schedule_save()
        due, chores = whereabouts(self._client).due, self._timers_page.chores
        for name in chores - self._chores_before:
            due[name] = 0.0  # what was just switched on is seen to at once
        if "reward" in chores - self._chores_before:
            self._plan_reward()  # unless it has been collected a moment ago
        self._chores_before = chores
        self._restart_idle()

    @Slot()
    def _on_reward_changed(self) -> None:
        self._schedule_save()
        self._plan_reward()
        if "reward" in self._timers_page.chores:
            self._restart_idle()

    @Slot()
    def _on_eggs_changed(self) -> None:
        self._schedule_save()
        if "eggs" in self._timers_page.chores:
            whereabouts(self._client).due["eggs"] = 0.0  # a place may have stayed empty for want of others
            self._restart_idle()

    def _plan_reward(self) -> None:
        """From when it was last collected, by whatever part of the app."""
        whereabouts(self._client).due["reward"] = time.monotonic() + self._timers_page.reward_left()

    @Slot()
    def _on_dailies_changed(self) -> None:
        self._schedule_save()
        for icon in (DUNGEON_ICON, LEAGUE_ICON):
            whereabouts(self._client).due[icon] = 0.0
        self._restart_idle()

    def _plan_chores(self) -> None:
        """What is known to run is left alone until it is over, also after the app was closed."""
        self._chores_before = self._timers_page.chores
        ahead = time.monotonic() - time.time()
        if "reward" in self._chores_before:
            self._plan_reward()
        for name in self._chores_before & CHORE_TIMERS.keys():
            ends = [timer.ends for timer in self._timers_page.timers if timer.kind == CHORE_TIMERS[name]]
            if ends:
                whereabouts(self._client).due[name] = min(ends) + MARGIN + ahead

    @Slot()
    def _on_missions_toggled(self) -> None:
        self._show_mission_status()
        self._schedule_save()
        if not self._loading:
            self._restart_idle()

    @Slot()
    def _on_wanted_changed(self) -> None:
        """Locking goes by the same substats, and has begun with those of before."""
        if not self._loading and self._units_page.locking and isinstance(self._worker, IdleWorker):
            self._restart_idle()

    @Slot()
    def _on_locking_changed(self) -> None:
        self._schedule_save()
        if self._units_page.locking and not self._wanted():
            self._units_page.locking = False
            QMessageBox.warning(
                self._ask_from, self._translate("lock_switch"), self._translate("lock_tick_first")
            )
            return
        if self._units_page.locking and self._selected_serial() is None:
            self._units_page.locking = False
            self._bind_device()
            return
        if self._worker is None or isinstance(self._worker, IdleWorker):
            self._scan_events, self._last_read = [], ""
            self._show_scan_status()
        self._restart_idle()

    @Slot(object)
    def _on_idle_event(self, event: BotEvent | Scanned | StockSeen | TimersSeen | TechScanned) -> None:
        if self._take(event):
            return
        if isinstance(event, Scanned) or event.key.startswith(("lock_", "scan_")):
            if isinstance(event, BotEvent) and event.key == "scan_stopped":
                return
            if isinstance(event, BotEvent) and event.key in ("lock_checking", "lock_waiting"):
                self._scan_events, self._last_read, self._scan_mode = [], "", "lock_good"
            elif isinstance(event, BotEvent):
                self._scan_events = [e for e in self._scan_events if e.key != "lock_checking"]
            self._on_scan_event(event)
            return
        self._on_event(event)

    def _show_mission_status(self) -> None:
        event = self._mission_event
        if not self._missions.isChecked():
            text = ""
        elif event is None:
            text = self._translate("mission_no_phone_yet")
        else:
            text = self._translate(event.key, **event.params)
        self._missions_status.setText(text)
        self._missions_status.setVisible(bool(text))

    @Slot(object)
    def _on_scan_event(self, event: BotEvent | Scanned) -> None:
        if isinstance(event, Scanned):
            card = event.card
            self._last_read = f"[{card.tier}] {card.name}"
            self._progress.collection.add(card)
            self._kinds_read.add("forge" if card.kind == "item" else card.kind)
            self._show_progress()
            self._schedule_save()
        elif isinstance(event, PartBegun):
            self._dailies_page.part_begun(event.part)
            self._on_scan_event(BotEvent(EventLevel.INFO, "everything_doing", {"part": event.part}))
            return
        elif isinstance(event, PartDone):
            self._dailies_page.part_done(event)
        elif self._take(event):
            pass
        elif isinstance(event, BotEvent) and event.key.startswith(("mission_", "connection_", "reward_")):
            self._on_event(event)
            return
        elif isinstance(event, BuildScanned):
            self._take_build(event)
            self._build_scanned = True
        else:
            # What is going on makes way for how it went.
            self._scan_events = [
                old for old in self._scan_events
                if old.key not in PASSING_KEYS
            ] + [event]
            if self._scan_mode in (*DAILY_MODES, "run_everything"):
                del self._scan_events[:-RESULTS_SHOWN]
                self._append(event)
                self._tell_result(event)
        self._show_scan_status()

    def _take(self, event: object) -> bool:
        """What any worker may come across in the game. False if it is something else."""
        if isinstance(event, StockSeen):
            self._take_stock(event.stock)
        elif isinstance(event, TechScanned):
            self._tech_page.take_scan(event.tree, event.levels)
        elif isinstance(event, TimersSeen):
            self._take_timers(event.kind, event.entries)
        elif isinstance(event, EarningsSeen):
            self._take_earnings(event)
        elif isinstance(event, RivalsSeen):
            self._dailies_page.show_rivals(event)
        elif isinstance(event, ListScanned):
            self._progress.collection.keep_only(event.kind, event.cards)
            self._show_progress()
            self._schedule_save()
        else:
            return False
        return True

    def _take_earnings(self, seen: EarningsSeen) -> None:
        before = self._progress.earnings.get("coins", 0.0)
        now = {name: value for name in ("coins", "hammers") if (value := getattr(seen, name)) is not None}
        self._progress.earnings = self._progress.earnings | now
        self._forge_page.set_earnings(self._progress.earnings)
        typed = self._progress.holdings.get("forge", Holding()).per_day
        if "coins" in now and (not typed or abs(typed - 24 * before) <= 0.01 * typed):
            # Only what was typed in by hand stays.
            self._change_holding("forge", per_day=24 * now["coins"])
        self._schedule_save()

    def _tell_result(self, event: BotEvent) -> None:
        kind = DAILY_RESULTS.get(event.key)
        if kind is not None:
            text = self._translate(event.key, **event.params)
            self._call("", kind, f"alert_{kind}", text, rich=f"{notes.RESULTS[event.key]} {notes.plain(text)}")

    def _take_timers(self, kind: str, entries: tuple) -> None:
        self._check_timers()  # what is over is told before it makes way for what comes next
        self._timers_page.take(kind, entries)
        self._check_timers()

    def _take_build(self, scan: BuildScanned) -> None:
        """The card does not say whether the weapon is ranged. A scanned one does."""
        page, weapon = self._build_page, self._progress.collection.items.get("Weapon")
        info = find_item(weapon.name) if weapon is not None else None
        old = page.build
        ranged = info.is_ranged if info is not None else old.is_ranged if old is not None else page.ranged
        windup = info.windup if info is not None and info.windup else DEFAULT_WINDUP
        skills = scan.skills if scan.skills is not None else page.skills
        build = BuildStats(scan.damage, scan.health, ranged, scan.substats, windup, skills)
        if scan.forge_level is not None:
            self._take_forge_level(scan.forge_level)
        self._progress.extras = dict(scan.extras)
        self._progress.history.note(
            datetime.now(), power=scan.power, damage=scan.damage, health=scan.health
        )
        self._history_page.refresh()
        self._skills_read = scan.skills is not None
        page.load(build, page.goal, page.minimum_gain)
        self._show_progress()
        self._schedule_save()

    def _take_forge_level(self, level: int) -> None:
        old = self._progress.forge_level
        self._forge_page.set_level(level)
        self._progress.forge_level = self._forge_page.level
        if old is not None and level > old:
            self._progress.history.upgraded(datetime.now(), "forge", str(level))
            self._history_page.refresh()
        self._change_holding("forge", level=level)
        self._schedule_save()

    def _take_stock(self, stock: Stock) -> None:
        """What a screen said about a currency, a level and the main quest."""
        if stock.stage is not None and stage_number(stock.stage) is not None:
            self._progress.history.note(datetime.now(), stage=stock.stage)
            self._history_page.refresh()
        if stock.level is not None and stock.kind == "forge":
            self._take_forge_level(stock.level)
        if stock.hammers is not None:
            self._progress.hammers = int(stock.hammers)
            self._forge_page.set_hammers(self._progress.hammers)
        if stock.level is not None and stock.kind == "forge":
            running = () if stock.upgrade is None else ((str(stock.level + 1), stock.upgrade),)
            self._take_timers("forge", running)
        known = {
            name: value for name, value in (("amount", stock.amount), ("price", stock.price))
            if value is not None
        }
        if stock.kind != "forge" and stock.level is not None:
            known["level"] = stock.level
        before = self._progress.holdings.get(stock.kind, Holding())
        if stock.stars > before.ascension:
            # An ascension is never undone, so fewer stars are ones that were not seen.
            known["ascension"] = stock.stars
            if _has_ascended(stock.kind, before, stock.stars):
                self._progress.history.upgraded(datetime.now(), "ascended", stock.kind)
                self._history_page.refresh()
            self._holdings_before[stock.kind] = replace(before, ascension=stock.stars)
        if stock.worn:
            known["worn"] = tuple((worn.rarity, worn.level) for worn in stock.worn)
            self._take_worn_skills(stock.worn, max(stock.stars, before.ascension))
        self._change_holding(stock.kind, **known)
        if stock.kind != "forge" and stock.amount is not None:
            self._progress.intake.note(stock.kind, time.time(), stock.amount)
            self._show_paces()
        if stock.maxed:
            stars = self._progress.holdings[stock.kind].ascension
            self._change_holding(stock.kind, level=len(summon_levels(stock.kind, stars)))
        self._schedule_save()

    def _take_worn_skills(self, worn: tuple[WornSkill, ...], stars: int) -> None:
        """What the skills do follows from their levels. Numbers that were read from the game stay."""
        if any(skill.id is None for skill in worn):
            return
        tech = bonuses(self._tech_page.levels).get("SkillDamage", 0.0)
        known = {skill.id: skill for skill in self._build_page.skills}
        self._build_page.set_skills(tuple(
            known[skill.id] if skill.id in known and is_at(known[skill.id], skill.level, stars)
            else skill_at(skill.id, skill.level, stars, tech) for skill in worn
        ))
        self._show_progress()

    def _show_paces(self) -> None:
        paces = {kind: self._progress.intake.pace(kind) for kind in ("pet", "mount", "skill")}
        self._ascension_page.set_paces({kind: pace for kind, pace in paces.items() if pace is not None})

    def _change_holding(self, kind: str, **known: float) -> None:
        holding = replace(self._progress.holdings.get(kind, Holding()), **known)
        self._progress.holdings[kind] = holding
        self._ascension_page.load({kind: holding})

    def _guess_ascensions(self) -> None:
        """From the main stats of what the scan that has just ended read."""
        owned, skills = self._progress.collection, self._build_page.skills
        mount = owned.active_mount
        things = {
            "forge": list(owned.items.values()), "pet": owned.active_pets,
            "mount": [mount] if mount is not None else [], "skill": skills,
        }
        read = self._kinds_read | ({"skill"} if self._skills_read else set())
        for kind in read:
            stars = guess(kind, things[kind])
            if stars is None:
                continue
            before = self._holdings_before.get(kind)
            if before is not None and _has_ascended(kind, before, stars):
                self._progress.history.upgraded(datetime.now(), "ascended", kind)
                self._history_page.refresh()
            if stars != self._progress.holdings.get(kind, Holding()).ascension:
                self._change_holding(kind, ascension=stars)
        self._schedule_save()

    @Slot()
    def _on_holdings_typed(self) -> None:
        old, new = self._progress.holdings, self._ascension_page.holdings
        for kind, holding in new.items():
            if kind in old and _has_ascended(kind, old[kind], holding.ascension):
                self._progress.history.upgraded(datetime.now(), "ascended", kind)
                self._history_page.refresh()
        self._progress.holdings = new
        self._schedule_save()

    def _show_scan_status(self) -> None:
        events, last_read = tuple(self._scan_events), self._last_read
        reading = isinstance(self._worker, ScanWorker) or self._units_page.locking

        def message(locking: bool = True) -> str:
            texts = []
            for event in events:
                if not locking and event.key.startswith("lock_"):
                    continue  # that is about the pets and mounts
                texts.append(event_words(self._translate, event))
            if last_read and reading:
                texts.append(self._translate("scan_read", name=last_read))
            return " ".join(texts)

        build_bar, tech_bar = self._build_page.scan_bar, self._tech_page.scan_bar
        own = {"scan_all": (self._advice_page, self._gear_page), "scan_ascension": (self._ascension_page.scan_bar,), "scan_build": (build_bar,), "scan_tech": (tech_bar,), "explore": (self._settings_page.scan_bar,),
            "scan_timers": (self._timers_page.scan_bar,), "scan_forge": (self._forge_page.scan_bar,),
            "run_dungeons": (self._dailies_page.scan_bar,), "run_challenges": (self._dailies_page.scan_bar,),
            "run_everything": (self._dailies_page.scan_bar,),
        }
        shown = own.get(self._scan_mode, (self._gear_page, self._units_page))
        for place in (
            self._advice_page, self._ascension_page.scan_bar, self._gear_page, self._units_page, build_bar, tech_bar,
            self._settings_page.scan_bar, self._timers_page.scan_bar, self._forge_page.scan_bar,
            self._dailies_page.scan_bar,
        ):
            place.set_status(
                (lambda: "") if place not in shown else
                (lambda: message(False)) if place is self._gear_page else message
            )

    @Slot()
    def _forget_units(self) -> None:
        self._progress.collection.pets.clear()
        self._progress.collection.mounts.clear()
        self._show_progress()
        self._schedule_save()

    @Slot(object)
    def _choose_target(self, stat_ids: frozenset[str]) -> None:
        """A preset's substats become the ones to look for."""
        for stat_id, checkbox in self._checkboxes.items():
            checkbox.setChecked(stat_id in stat_ids)
        self._judges[Judge.RULES].setChecked(True)
        self._set_swaps(())
        self._pages.setCurrentIndex(PAGES.index("equip"))

    def _totals(self) -> dict[str, float] | None:
        """Percent of each substat on the whole build, as the profile card gives them."""
        build = self._build_page.build
        return None if build is None else {stat: abs(value) for stat, value in build.substats.items()}

    def _pick_weapon(self, ranged: bool) -> None:
        self._weapon_buttons[WeaponPreference.RANGED if ranged else WeaponPreference.MELEE].setChecked(True)

    def _wanted(self) -> frozenset[str]:
        return frozenset(
            stat_id for stat_id, checkbox in self._checkboxes.items() if checkbox.isChecked()
        )

    @Slot()
    def _show_progress(self) -> None:
        """Everything that depends on what was scanned or on which substats are wanted."""
        if self._loading:
            return
        owned = self._progress.collection
        wanted = self._wanted()
        stars = {kind: holding.ascension for kind, holding in self._progress.holdings.items()}
        if stars != pictures.STARS:
            pictures.STARS.clear()
            pictures.STARS.update(stars)
            self._build_page.draw_skills()
        self._show_targets()
        self._gear_page.show_collection(owned, wanted)
        self._units_page.show_collection(owned, wanted)
        self._presets_page.set_rolls(owned.rolls)
        self._show_forge_costs()
        self._name_swaps()
        pets, mount = owned.active_pets, owned.active_mount
        self._advice_page.set_items({slot: card.name for slot, card in owned.items.items()})
        self._ascension_page.set_account(
            account_of(self._build_page.build, list(owned.items.values()), pets, mount, self._tech_page.levels)
        )
        self._tech_page.set_context(
            BuildContext(
                items={slot: (card.damage, card.health) for slot, card in owned.items.items()},
                pets=[(pet.damage, pet.health) for pet in pets] if len(pets) == ACTIVE_PETS else None,
                mount=(mount.damage, mount.health) if mount is not None else None,
                stats=self._build_page.build,
            )
        )

    @Slot()
    def _show_forge_costs(self) -> None:
        levels, holding = self._tech_page.levels, self._progress.holdings.get("forge")
        known = any(any(tree.values()) for tree in levels.values())
        self._forge_page.set_bonuses(bonuses(levels) if known else None, holding.ascension if holding else 0)

    @Slot()
    def stop_bot(self) -> None:
        self._asked_to_stop = True
        if self._starting:
            # Missions or locking are still making way for it.
            self._starting, self._next = False, None
            self._set_running(False)
            return
        self._stop_button.setEnabled(False)
        self._stop_button.setText(self._translate("stopping_bot"))
        if isinstance(self._worker, BotWorker):
            self._worker.stop()

    @Slot(object)
    def _on_event(self, event: BotEvent | StockSeen | TimersSeen | TechScanned) -> None:
        if self._take(event):
            return
        if event.key == "out_of_memory" and isinstance(self._worker, IdleWorker):
            now = time.monotonic()
            if now - self._memory_told_at < MEMORY_SILENCE:
                return
            self._memory_told_at = now
        self._append(event)
        if event.key == "reward_collecting":
            self._timers_page.reward_at = time.time()
            self._timers_page.show_reward()
            self._plan_reward()
            self._schedule_save()
        if event.key.startswith("mission_"):
            self._mission_event = event
            self._show_mission_status()
        build = event.params.get("build")
        if build is not None:
            self._build_page.load(build, self._build_page.goal, self._build_page.minimum_gain)
            self._schedule_save()
        self._count(event)
        self._watch(event)
        self._tell_result(event)
        if event.key == "equip_confirmed" and event.item is not None:
            self._progress.history.upgraded(datetime.now(), "equipped", event.item.name)
            self._history_page.refresh()
            self._wear(event.item)
        if event.decision is not None and event.replaced is not None and event.replaced.is_readable:
            self._wear(event.replaced)
        if event.decision is not None and event.item is not None:
            self._history.append((datetime.now(), event.decision, event.item, event.replaced))
            del self._history[:-HISTORY_LIMIT]
            self._insert_history_row(self._history[-1])

    def _count(self, event: BotEvent) -> None:
        """Into the session report. An item whose tap was lost is judged twice but dropped once."""
        if event.key.startswith(REPEATING_KEYS):
            self._may_repeat = True
        tallies = self._session, self._progress.tally
        if "filtered" in event.params:
            self._progress.filtered_ages = event.params["filtered"]
        if event.key == "mission_joined":
            for tally in tallies:
                tally.counts["missions"] += 1
        elif event.key == "equip_confirmed":
            for tally in tallies:
                tally.counts["equipped"] += 1
        elif event.decision is not None and event.item is not None:
            repeated = self._may_repeat and event.item.is_same_as(self._last_dropped)
            self._may_repeat, self._last_dropped = False, event.item
            if repeated:
                return
            info, filtered = find_item(event.item.name), self._progress.filtered_ages
            if info is not None and filtered and info.age_index in filtered:
                # The player has ticked it meanwhile.
                filtered = self._progress.filtered_ages = filtered - {info.age_index}
            for tally in tallies:
                tally.counts["forged"] += 1
                if event.decision.verdict is Verdict.SELL and not self._mode_box.currentData():
                    tally.counts["sold"] += 1
                if info is not None:
                    tally.drop(self._progress.forge_level or 0, info.age_index, filtered)
        else:
            return
        self._show_report()
        self._schedule_save()

    def _show_report(self) -> None:
        self._report_page.show_tallies(self._session, self._progress.tally)

    def _watch(self, event: BotEvent) -> None:
        """Calls for the player when they should know. Only the helper itself can be stuck."""
        if event.level is EventLevel.ERROR:
            self._last_problem = event
        if event.key == "stopped" and isinstance(self._worker, BotWorker) and not (
            self._asked_to_stop or self._closing
        ):
            reason = self._last_problem or event
            # An item that waits for an answer has just been sent there with its substats.
            told = reason.key == "holding" and "review" in self._settings_page.discord
            self._call(
                "trouble", "" if told else "trouble", "alert_stopped",
                self._translate(reason.key, **reason.params), True,
            )
        elif event.key in STUCK_KEYS | HELPLESS_KEYS:
            now = time.monotonic()
            if self._stuck_since is None:
                self._stuck_since = now
            lasting = now - self._stuck_since >= STUCK_SECONDS or event.key in HELPLESS_KEYS
            if lasting and not self._told_stuck:
                self._told_stuck = True
                self._report(event)
                self._call(
                    "trouble", "trouble", "alert_stuck", self._translate(event.key, **event.params), True
                )
        elif event.decision is not None or event.key in ("starting_batch", "mission_joined", "connection_back"):
            self._stuck_since, self._told_stuck = None, False
        if event.item is None:
            return
        about = "\n".join(filter(None, (event.item.name, self._substats(event.item))))
        if event.key == "equip_confirmed":
            top = self._is_top_tier(event.item)
            self._call(
                "top_item" if top else "", "equipped", "alert_top_title" if top else "alert_equipped", about,
                rich=self._item_note(event.item), fields=self._instead_of(event.item),
            )
        elif event.decision is not None and (
            event.decision.verdict is Verdict.HOLD
            or event.decision.verdict is Verdict.EQUIP and self._mode_box.currentData()
        ):
            why = self._why(event.decision)
            why = why[:1].upper() + why[1:]
            fields = [Field(f"💬 {self._translate('discord_why')}", notes.plain(why))]
            if event.replaced is not None:
                fields.insert(0, Field(f"👕 {self._translate('discord_worn')}", self._item_note(event.replaced)))
            self._call("", "review", "alert_review", f"{about}\n{why}", rich=self._item_note(event.item), fields=fields)

    def _item_note(self, item: Item) -> str:
        return notes.item_text(item, self._catalog, self._wanted())

    def _instead_of(self, item: Item) -> list[Field]:
        """What the item that was just put on took the place of, and why."""
        if not self._history or not self._history[-1][2].is_same_as(item):
            return []
        _, decision, _, replaced = self._history[-1]
        fields = []
        if replaced is not None:
            fields.append(Field(f"🔁 {self._translate('discord_instead')}", self._item_note(replaced)))
        if decision.verdict is Verdict.EQUIP:
            why = self._why(decision)
            fields.append(Field(f"💬 {self._translate('discord_why')}", notes.plain(why[:1].upper() + why[1:])))
        return fields

    def _is_top_tier(self, item: Item) -> bool:
        """Whether nothing the player is known to wear, or to have worn, is of a higher tier."""
        info = find_item(item.name)
        if info is None:
            return False
        ranks = {age.name: age.index for age in AGES}
        known = [ranks.get(owned.tier, 0) for owned in self._progress.collection.items.values()]
        worn = (find_item(replaced.name) for *_, replaced in self._history if replaced is not None)
        known += [other.age_index for other in worn if other is not None]
        return info.age_index >= max(known, default=0)

    def _wear(self, item: Item) -> None:
        """What was just equipped, or is seen as worn, takes its place on My profile without another scan."""
        info = find_item(item.name)
        if info is None:
            return
        card = Card(
            "item", info.name, AGES[info.age_index].name, item.substats, item.damage, item.health,
            info.slot, True, complete=item.complete,
        )
        known = self._progress.collection.items.get(info.slot)
        if known is not None and card.is_same_as(known):
            return
        self._progress.collection.add(card)
        self._show_progress()
        self._schedule_save()

    @Slot()
    def _refresh_statistics(self) -> None:
        now = time.monotonic()
        if self._running_since is not None and isinstance(self._worker, BotWorker):
            before = self._progress.tally.seconds
            for tally in (self._session, self._progress.tally):
                tally.seconds += now - self._running_since
            self._running_since = now
            self._show_report()
            if self._progress.tally.seconds // TALLY_SAVE_SECONDS != before // TALLY_SAVE_SECONDS:
                self._schedule_save()
        snapshot = self._worker.statistics if isinstance(self._worker, BotWorker) else None
        if snapshot is not None:
            self._statistics = snapshot
            self._render_statistics()

    @Slot()
    def _on_finished(self) -> None:
        self._refresh_statistics()
        was_scan = isinstance(self._worker, ScanWorker)
        was_everything = self._runs_everything()
        failed = isinstance(self._worker, IdleWorker) and not self._worker.was_stopped
        self._statistics_timer.stop()
        if self._thread is not None:
            self._thread.quit()
            if self._thread.wait(3000):
                self._thread.deleteLater()  # it would stay until the window closes
        self._thread = None
        self._worker = None
        self._starting = False
        if was_scan:
            self._guess_ascensions()
        self._set_running(False)
        if was_everything:
            self._dailies_page.finish_run()
        self._show_scan_status()
        following, self._next = self._next, None
        if following is None and was_scan and self._scan_mode == "scan_all" and self._build_scanned:
            following = self.work_out_advice
        if following is not None and not self._closing:
            following()
        if not failed:
            self._sync_idle()  # otherwise the timer does, a little later

    def _set_running(self, running: bool) -> None:
        """What the loop was started with stays put while it runs."""
        # Missions and locking make way for anything else, so they block nothing.
        running = self._starting or running and not isinstance(self._worker, IdleWorker)
        scanning = isinstance(self._worker, (ScanWorker, AdviceWorker))
        self._start_button.setEnabled(not running)
        self._stop_button.setEnabled(running and not scanning)
        self._stop_button.setText(self._translate("stop_bot"))
        self._start_button.setVisible(not (running and not scanning))
        self._stop_button.setVisible(running and not scanning)
        for scan in (
            self._advice_page, self._ascension_page.scan_bar, self._gear_page, self._units_page,
            self._build_page.scan_bar, self._tech_page.scan_bar, self._settings_page.scan_bar,
            self._timers_page.scan_bar, self._forge_page.scan_bar,
            self._dailies_page,
        ):
            scan.set_running(running and scanning, blocked=running)
        self._build_page.allow_changes(not running)
        self._show_everything_button()
        for widget in (
            self._criteria_group, self._mode_box, self._device_box,
            self._refresh_button, self._connect_button, self._presets_page,
        ):
            widget.setEnabled(not running)

    def _append(self, event: BotEvent) -> None:
        self._events.append(event)
        del self._events[:-LOG_LIMIT]
        self._report_page.log.appendPlainText(self._format_event(event))
        self._show_activity(event)

    def _refresh_log(self) -> None:
        self._report_page.log.clear()
        for event in self._events:
            self._report_page.log.appendPlainText(self._format_event(event))

    def _refresh_activity(self) -> None:
        self._activity.clear()
        self._activity_empty.setVisible(True)
        for event in self._events:
            self._show_activity(event)

    def _show_activity(self, event: BotEvent) -> None:
        """What a player wants to know. Every single step is in the full log."""
        translate = self._translate
        if event.decision is not None and event.item is not None:
            why = self._why(event.decision)
            tags = {Verdict.EQUIP: "good", Verdict.SELL: "plain", Verdict.HOLD: "bad"}
            verdict = event.decision.verdict
            advice = "_advice" if self._mode_box.currentData() and verdict is not Verdict.HOLD else ""
            shown = (
                tags[verdict], translate(f"tag_{verdict.value}{advice}"), event.item.name,
                why[:1].upper() + why[1:], self._rich(event.item),
            )
        elif event.key.startswith("mission_"):
            if event.key in QUIET_MISSION_KEYS:
                return
            shown = "mission", translate("tag_mission"), translate(event.key, **event.params)
        elif event.level in (EventLevel.WARNING, EventLevel.ERROR):
            shown = "bad", translate("tag_problem"), translate(event.key, **event.params)
        elif event.key in NOTED_KEYS:
            shown = "plain", translate("tag_note"), translate(event.key, **event.params)
        else:
            return
        self._activity_empty.setVisible(False)
        self._activity.add(*shown, item=event.item.name if event.item is not None else "")

    def _format_event(self, event: BotEvent) -> str:
        prefix = LEVEL_PREFIX[event.level]
        if event.decision is None or event.item is None:
            return f"{prefix} {self._translate(event.key, **event.params)}"
        return f"{prefix} {self._describe(event.decision, event.item)}"

    def _describe(self, decision: Decision, item: Item) -> str:
        return f"{self._translate(VERDICT_KEYS[decision.verdict], item=item.name)}: {self._why(decision)}"

    def _why(self, decision: Decision) -> str:
        if decision.reason is not None:
            return self._translate(REASON_KEYS[decision.reason], **self._reason_params(decision))
        if decision.gain is not None:
            return self._translate("reason_gain", gain=decision.gain)
        if decision.ages is not None:
            return self._translate("reason_higher_rarity", **self._reason_params(decision))
        # An equip only carries the two quality figures when there was something readable
        # to compare against.
        accepted = "reason_upgrade" if decision.threshold is not None else "reason_accepted"
        return self._translate(accepted, **self._reason_params(decision))

    def _reason_params(self, decision: Decision) -> dict[str, object]:
        params: dict[str, object] = {}
        if decision.swap is not None:
            params.update(self._swap_words(decision.swap))
        if decision.stat_id is not None:
            params["stat"] = self._catalog.get(decision.stat_id).display_name
        if decision.value is not None:
            params["value"] = decision.value
        if decision.threshold is not None:
            params["threshold"] = decision.threshold
        if decision.gain is not None:
            params["gain"] = decision.gain
        if decision.ages is not None:
            params["offered"], params["worn"] = decision.ages
        return params

    def _refresh_history(self) -> None:
        self._report_page.equipped.setRowCount(0)
        self._report_page.sold.setRowCount(0)
        for entry in self._history:
            self._insert_history_row(entry)

    def _insert_history_row(
        self, entry: tuple[datetime, Decision, Item, Item | None]
    ) -> None:
        moment, decision, item, replaced = entry
        values = [moment.strftime("%Y-%m-%d %H:%M:%S"), item.name, self._substats(item)]
        if decision.verdict is Verdict.EQUIP:
            rows = self._report_page.equipped
            values += [
                replaced.name if replaced is not None else "",
                self._substats(replaced),
            ]
        elif decision.verdict is Verdict.SELL:
            rows = self._report_page.sold
        else:
            return

        rows.insertRow(0)
        for column, value in enumerate(values):
            cell = QTableWidgetItem(value)
            if column in (1, 3) and value:
                cell.setIcon(pictures.icon("item", value, PICTURE))
            of = {2: item, 4: replaced}.get(column)
            if of is not None:
                cell.setData(rolls.RICH, self._rich(of))
            rows.setItem(0, column, cell)

    def _rich(self, item: Item) -> str:
        return rolls.rich(
            item.substats, self._catalog, self._wanted(), "&nbsp;&nbsp;&nbsp;"
        )

    def _substats(self, item: Item | None) -> str:
        if item is None:
            return ""
        return "   ".join(
            f"{self._catalog.get(substat.stat_id).display_name} "
            f"{substat.value:g}%"
            for substat in item.substats
        )

    def _render_statistics(self) -> None:
        for name, made in self._counts.items():
            made.setText(f"{self._statistics.get(name, 0):,}")

    @Slot()
    def _update_requirements(self) -> None:
        """What each substat has to roll at least, on its button."""
        perfection = float(self._perfection.value())
        self._perfection_label.setText(self._translate("perfection_value", value=perfection))
        dark = theme.look().dark
        for definition in self._catalog:
            made = self._checkboxes[definition.id]
            text = definition.display_name
            if made.isChecked() and self._smart.isChecked():
                text += f"\n{self._translate('stat_on')}" if dark else ""
            elif made.isChecked():
                least = self._translate("stat_from", value=definition.threshold(perfection))
                text += f"\n{least}" if dark else f"  {definition.threshold(perfection):.3g}%+"
            elif dark:
                text += f"\n{self._translate('stat_off')}"
            made.setText(text)
        self._stat_flow.updateGeometry()

    def _selected_serial(self) -> str | None:
        return self._device_box.currentData()

    def _current_profile(self) -> Profile:
        """Whatever the controls currently say. Whether it is a profile worth running is a
        separate question, asked by Profile.validate when the bot starts."""
        preference = next(
            key for key, button in self._weapon_buttons.items() if button.isChecked()
        )
        return Profile(
            self._wanted(),
            float(self._perfection.value()),
            preference,
            require_all=self._require_all.isChecked(),
            smart=self._smart.isChecked(),
            locked_slots=frozenset(slot for slot, box in self._locks.items() if box.isChecked()),
            judge=self._judge,
            goal=self._build_page.goal,
            minimum_gain=self._build_page.minimum_gain,
            build=self._build_page.build,
            rarity_first=self._rarity_first.isChecked(),
            targets={stat: box.value() for stat, box in self._targets.items() if box.value()},
            gear=self._gear(),
            swaps=tuple(swap for swap, made in self._swaps.items() if made.isChecked()),
        )

    @Slot()
    def _schedule_save(self) -> None:
        if not self._loading:
            self._save_timer.start()

    @Slot()
    def _store_profile(self) -> None:
        self._save_profile(self._current_profile())
        self._save_progress()

    def _save_progress(self) -> None:
        self._progress.tech = self._tech_page.levels
        self._progress.tech_goal, self._progress.tech_by = self._tech_page.goal, self._tech_page.by
        self._progress.missions = self._missions.isChecked()
        self._progress.lock_roll = self._units_page.minimum_roll
        self._progress.lock_every = self._units_page.every
        self._progress.alerts = self._settings_page.alerts
        self._progress.watch_every = self._settings_page.watch_every
        self._progress.memory_left = self._settings_page.memory_left
        self._progress.memory_used = self._settings_page.memory_used
        self._progress.memory_alerts = self._settings_page.memory_alerts
        self._progress.find_updates = self._settings_page.find_updates
        self._progress.timers = self._timers_page.timers
        self._progress.discord, self._progress.chores = self._settings_page.discord, self._timers_page.chores
        self._progress.dailies = self._dailies_page.plan
        self._progress.reward_every, self._progress.reward_at = (
            self._timers_page.reward_every, self._timers_page.reward_at
        )
        self._progress.everything_parts = self._dailies_page.parts
        self._progress.only_eggs = self._timers_page.only_eggs
        self._progress.gear_view = self._gear_page.view
        self._progress.units_view = self._units_page.view
        self._progress.advise_only = bool(self._mode_box.currentData())
        try:
            self._progress.save(PROGRESS_PATH)
        except OSError as error:
            self._append(BotEvent(EventLevel.WARNING, "profile_save_failed", {"error": str(error)}))

    def _load_progress(self) -> None:
        try:
            self._progress = Progress.load(PROGRESS_PATH)
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001 - whatever is wrong with a file must not keep the app from opening
            self._set_aside(PROGRESS_PATH)
        try:
            self._show_loaded()
        except Exception:  # noqa: BLE001 - it parses, but holds something that no page can show
            self._set_aside(PROGRESS_PATH)
            self._progress = Progress()
            self._ascension_page.clear()
            self._show_loaded()

    def _show_loaded(self) -> None:
        self._loading = True
        self._missions.setChecked(self._progress.missions)
        self._mode_box.setCurrentIndex(self._mode_box.findData(self._progress.advise_only))
        self._loading = False
        self._units_page.load_locking(self._progress.lock_roll, self._progress.lock_every)
        self._tech_page.load(
            self._progress.tech, self._progress.tech_goal, self._progress.tech_by
        )
        self._advice_page.show_advice(self._progress.advice)
        self._gear_page.view = self._progress.gear_view
        self._units_page.view = self._progress.units_view
        self._gear_page.show_advice(self._progress.advice)
        self._units_page.show_advice(self._progress.advice)
        if self._progress.forge_level is not None:
            self._forge_page.set_level(self._progress.forge_level)
            self._change_holding("forge", level=self._progress.forge_level)
        if not self._progress.tally.since:
            self._progress.tally.since = self._session.since
        self._settings_page.load(self._progress.theme, self._progress.alerts, self._progress.webhook, self._progress.discord)
        self._settings_page.load_choices(self._progress, self._updater.key)
        self._on_memory_limits()
        self._ascension_page.load(self._progress.holdings)
        self._show_paces()
        self._history_page.show_history(self._progress.history)
        self._timers_page.load(self._progress.timers, self._progress.chores)
        self._timers_page.load_eggs(self._progress.only_eggs)
        self._timers_page.load_reward(self._progress.reward_every, self._progress.reward_at)
        self._show_full_reward()
        self._plan_chores()
        self._dailies_page.load(self._progress.dailies)
        self._dailies_page.load_parts(self._progress.everything_parts)
        if self._progress.hammers is not None:
            self._forge_page.set_hammers(self._progress.hammers)
        self._forge_page.set_earnings(self._progress.earnings)
        self._show_report()
        self._show_progress()

    def _save_profile(self, profile: Profile) -> None:
        self._save_timer.stop()
        try:
            profile.save(PROFILE_PATH)
        except OSError as error:
            self._append(BotEvent(EventLevel.WARNING, "profile_save_failed", {"error": str(error)}))

    def _set_aside(self, path: Path) -> None:
        """A file that cannot be read is kept, since the next save writes a new one in its place."""
        kept = path.with_name(f"{path.stem}.damaged-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}")
        try:
            kept.write_bytes(path.read_bytes())
        except OSError:
            pass
        self._append(BotEvent(EventLevel.WARNING, "file_damaged", {"path": str(kept)}))

    def _load_profile(self) -> None:
        if not PROFILE_PATH.is_file():
            return
        try:
            profile = Profile.load(PROFILE_PATH)
        except Exception:  # noqa: BLE001 - as for the progress
            self._set_aside(PROFILE_PATH)
            return
        self._loading = True
        try:
            for stat_id, checkbox in self._checkboxes.items():
                checkbox.setChecked(stat_id in profile.selected_stat_ids)
            self._perfection.setValue(int(profile.perfection))
            self._weapon_buttons[profile.weapon_preference].setChecked(True)
            self._require_all.setChecked(profile.require_all)
            self._ways[profile.smart].setChecked(True)
            self._rarity_first.setChecked(profile.rarity_first)
            for slot, box in self._locks.items():
                box.setChecked(slot in profile.locked_slots)
            for stat, box in self._targets.items():
                box.setValue(profile.targets.get(stat, 0.0))
            known = set(self._catalog.ids)
            self._set_swaps(swap for swap in profile.swaps if swap.slot in SLOTS and {swap.old, swap.new} <= known)
            self._judges[profile.judge].setChecked(True)
            self._build_page.load(profile.build, profile.goal, profile.minimum_gain)
        finally:
            self._loading = False

    def closeEvent(self, event) -> None:
        self._closing = True
        self._idle_timer.stop()
        self._reminder_timer.stop()
        self._update_timer.stop()
        self._updater.cancel()
        self._alerts.close()
        self._store_profile()
        if self._worker is not None:
            self._worker.stop()
        self._mirror.stop()
        if self._writing is not None:
            self._writing.join(CLOSE_WAIT_MS / 1000)
        if self._thread is not None:
            self._thread.quit()
            if not self._thread.wait(CLOSE_WAIT_MS):
                # The phone does not answer. Everything is saved, and Qt would abort over the thread.
                leave_at_once()
        super().closeEvent(event)


def show_file(path: Path) -> None:
    """In its folder, marked where the system can do that."""
    if sys.platform == "win32" and path.exists():
        subprocess.Popen(f'explorer /select,"{path}"')  # noqa: S603 - explorer wants exactly this form
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


_watch: bug_report.CrashWatch | None = None


def _hear_failures(window: MainWindow) -> None:
    """Errors that nobody caught. Without this they would vanish, since the app has no console."""
    def heard(kind, error, place) -> None:
        if issubclass(kind, KeyboardInterrupt):
            return
        try:
            window.failed.emit(str(error) or kind.__name__, "".join(traceback.format_exception(kind, error, place)))
        except RuntimeError:
            pass  # the window is gone

    sys.excepthook = heard
    threading.excepthook = lambda caught: heard(caught.exc_type, caught.exc_value, caught.exc_traceback)


def leave_at_once() -> None:
    if _watch is not None:
        _watch.close()
    os._exit(0)


def run() -> int:
    if sys.platform == "win32":
        import ctypes

        memory.spare_the_player_error_boxes()
        # Otherwise the taskbar shows the icon of Python, which this runs on.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ForgeMaster.Helper")
    application = QApplication(sys.argv)
    application.setStyle("Fusion")
    lock = QLockFile(str(STORAGE_DIRECTORY / "running.lock"))
    STORAGE_DIRECTORY.mkdir(parents=True, exist_ok=True)
    lock.setStaleLockTime(0)
    if not lock.tryLock(200) and lock.error() is QLockFile.LockError.LockFailedError:
        translate = Translator()
        QMessageBox.information(None, translate("window_title"), translate("already_open"))
        return 0
    carried = carry_over(STORAGE_DIRECTORY, application_directory())
    global _watch
    _watch = bug_report.CrashWatch(CRASH_PATH)
    window = MainWindow()
    _hear_failures(window)
    if carried:
        window.greet_after_update()
    window.show()
    if _watch.last:
        window.tell_of_crash(_watch.last)
    window.begin_updates(sys.argv[1:])
    code = application.exec()
    _watch.close()
    return code
