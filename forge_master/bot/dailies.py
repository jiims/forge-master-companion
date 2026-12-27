"""Uses up the dungeon keys and the challenge tickets of the day.

A red dot on an icon in the bottom bar says that something is left. Each step is one dungeon or one
challenge. The next one begins on the same page: all dungeons are done in one go, as the player asked.
Between challenges it is back to the main screen now and then while missions are joined, since those
show nowhere else and are open for a minute.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np

from forge_master.bot.chores import AFTER_FAILURE, BAR, GLANCE_EVERY, WITH_NOTHING, ChoreKeeper, Live, Wishes
from forge_master.bot.missions import MissionKeeper
from forge_master.bot.profiles import CardPages, ProfileEye
from forge_master.bot.runner import EventLevel
from forge_master.bot.scanner import OPEN_TIMEOUT, SETTLE, _Frozen, _StillOpen, _Stopped
from forge_master.domain.dailies import DUNGEON_NAMES, SKIP, SWEEP, Choice, DailyPlan, Level, level_at, level_number, read_level
from forge_master.game.arena import Fighter, Opponent, best, chance, odds
from forge_master.vision.dailies import DailyReader, DungeonWindow, League, Rivals
from forge_master.vision.loadout import LoadoutReader
from forge_master.vision.profile_card import ProfileCard

DUNGEON_ICON, LEAGUE_ICON = "bar_2", "bar_1"
FIGHT_LOOK, FIGHT_TIMEOUT, SWEEP_TIMEOUT = 0.5, 300.0, 20.0
# Nothing moves for this many looks: a window waits for an answer, and no fight is on.
SURE_LOOKS, STILL_LOOKS, PUZZLED_LOOKS = 3, 6, 30
MOST_LOSSES = 2
# After this long a lost dungeon is tried again.
FORGIVEN = 6 * 3600.0
# So many taps on an arrow go to the phone at once, and as often the way to a level is corrected.
BURST, MOST_BURSTS, MOST_CORRECTIONS = 8, 50, 6
MOST_STEPS = 40
# So long after the last look at the main screen the next fight begins without going there. A fight takes
# a quarter of a minute, and a mission waits for a whole one.
MOST_STAY = 25.0
LEAST_LOOKS = 5
# A challenge takes up to a minute, so less may have passed before one if the profiles were read first.
SOON = 10.0
# So many profiles that do not open, and it goes by the power alone.
MOST_MISSES = 2
SAME_POWER = 0.01


@dataclass(frozen=True, slots=True)
class RivalsSeen:
    """Everyone that could be challenged, with the chance to win, and who was."""

    ours: float
    rivals: tuple[tuple[str, float, int, float], ...]
    chosen: int
    profiles: tuple[Fighter | None, ...] = ()
    """What the profile of each says. None where it was not read, and the chance is from the power alone."""
    me: Fighter | None = None


class DailyKeeper(CardPages, ChoreKeeper):
    def __init__(
        self, phone, eye, tech_eye, nest_eye, emit, plan: DailyPlan, daily_eye: DailyReader, pictures=None,
        missions: MissionKeeper | None = None, card_eye: ProfileEye | None = None,
        loadout_eye: LoadoutReader | None = None, skill_tech: float | None = None,
    ) -> None:
        """`missions` come in between when everything is done in one go. Without the last eyes, opponents
        are only compared by their power."""
        super().__init__(phone, eye, tech_eye, nest_eye, emit, Wishes(), pictures, daily_eye)
        self._plan, self.missions = plan, missions
        self._card_eye, self._loadout_eye, self._skill_tech = card_eye, loadout_eye, skill_tech
        self._live: Live | None = None
        self._me: Fighter | None = None
        self._me_at: float | None = None
        """The power that the league page showed when the own profile was read."""
        self._known: dict[tuple[str, float], Fighter | None] = {}
        self._misses, self._missed_at = 0, 0.0
        self._restless = False
        """A mission may have come up, whatever the clock says."""
        self._losses: dict[str, int] = {}
        self._lost_at = 0.0
        self._staying = False
        """The page of the last step was not left, and the next one begins there."""
        self._keys = 0
        self._inside = ""
        """The dungeon whose window was opened last."""
        self._outcome: bool | None = None
        """Won or lost, as the result of the last fight said."""

    def take(self, live: Live) -> None:
        self._live, self._plan, self._skill_tech = live, live.plan, live.skill_tech

    def look(self, frame: np.ndarray) -> bool:
        now = self._now()
        jobs = [
            (icon, step) for wanted, icon, step in (
                (self._plan.dungeons, DUNGEON_ICON, self._dungeon), (self._plan.challenges, LEAGUE_ICON, self._challenge)
            ) if wanted and now >= self._notes.due.get(icon, 0.0)
        ]
        if not jobs or now < self._next_glance:
            return False
        self._next_glance = now + GLANCE_EVERY
        try:
            home = self._see(frame)
            if home.auto is None or home.hub is None:
                return False
            for icon, step in jobs:
                if self._daily_eye.has_dot(frame, self._icon(icon, home.hub)):
                    self._in_a_row(icon, step)
                    return True
        except _Stopped:
            return True
        except _Frozen:
            self._notes.due[icon] = self._now() + AFTER_FAILURE
            self._say("game_frozen", EventLevel.WARNING)
            return True
        return False

    def _in_a_row(self, icon: str, step: Callable[[], bool]) -> None:
        """One after the other without leaving the page, until a mission may have come up."""
        for _ in range(MOST_STEPS):
            if not self._attempt(icon, step, stay=True) or not self._staying:
                return
            if self._live is not None:
                self._plan = self._live.plan
                if not (self._plan.dungeons if icon == DUNGEON_ICON else self._plan.challenges):
                    break  # switched off meanwhile
        self._staying = False
        if not self._go_home():
            self._fail("scan_still_open")
            self._notes.due[icon] = self._now() + AFTER_FAILURE

    def _go_home(self) -> bool:
        self._finish_fight()
        return super()._go_home()

    def _home(self):
        self._finish_fight()
        return super()._home()

    def _wait_for_fight(self, frame: np.ndarray) -> None:
        """One that the player has started."""
        if self._daily_eye.fight(frame):
            self._notes.fighting, self._outcome = True, None
            self._finish_fight()

    def _may_stay(self) -> bool:
        return not self._joins() or self._now() - self._left_at < MOST_STAY

    def _joins(self) -> bool:
        """Whether missions are joined in between."""
        return self.missions is not None and getattr(self.missions, "wanted", True)

    def _finish_fight(self) -> None:
        """A fight that a stop or a lost cable left behind. Closing it would give it up."""
        if self._notes.fighting:
            self._see_through(self._is_ours, FIGHT_TIMEOUT, "fight")

    def _is_ours(self, frame: np.ndarray) -> bool:
        """One of the pages that a fight is started from."""
        eye = self._daily_eye
        return any(read(frame) is not None for read in (eye.dungeons, eye.dungeon, eye.league, eye.rivals))

    def run_dungeons(self) -> None:
        """All of them now, whether or not there is a dot."""
        self._guard(lambda: self._all(DUNGEON_ICON, self._dungeon))

    def run_challenges(self) -> None:
        self._guard(lambda: self._all(LEAGUE_ICON, self._challenge))

    def _all(self, icon: str, step: Callable[[], bool]) -> None:
        for _ in range(MOST_STEPS):
            if not self._attempt(icon, step, stay=True):
                break
            if self.missions is not None and not self._staying:
                self._see_to_missions(self._last if self._arrived is not None else self._fresh())
        self._say("daily_done")

    def _attempt(self, icon: str, step: Callable[[], bool], stay: bool = False) -> bool:
        """One step. If there was nothing to do or it failed, the icon is left alone for a while.

        ``stay`` leaves its page open for the next step, unless a mission may have come up meanwhile.
        """
        self._failed = False
        try:
            more = step()
            self._staying = stay and more and not self._failed and not self._restless and (
                icon == DUNGEON_ICON or self._may_stay()
            )
            self._restless = False
            if not self._staying and not self._go_home():
                raise _StillOpen
        except _StillOpen:
            self._fail("scan_still_open")
            more = self._staying = False
        if self._failed or not more:
            self._notes.due[icon] = self._now() + (AFTER_FAILURE if self._failed else WITH_NOTHING)
        self._next_glance = 0.0
        return more and not self._failed

    def _icon(self, name: str, hub: tuple[int, int]) -> tuple[int, int]:
        return int(BAR[name] * self._size[0]), hub[1]

    def _open_page(self, icon: str, read: Callable[[np.ndarray], object]):
        if self._staying and (page := self._twice(read)) is not None:
            return page
        if self._arrived is None and not self._go_home():
            self._fail("scan_need_main")
            return None
        home = self._home()
        if home is None or home.hub is None:
            self._fail("scan_need_main")
            return None
        self._tap(self._icon(icon, home.hub))
        return self._twice(read)

    def _twice(self, read: Callable[[np.ndarray], object], timeout: float = OPEN_TIMEOUT):
        """What is read once two looks agree: windows slide in."""
        before, deadline, looks = None, self._now() + timeout, 0
        # A slow computer gets a few looks as well.
        while self._now() < deadline or looks < LEAST_LOOKS:
            looks += 1
            seen = read(self._fresh())
            if seen is not None and seen == before:
                return seen
            before = seen
        return None

    # Dungeons

    def _dungeon(self) -> bool:
        if self._now() - self._lost_at >= FORGIVEN:
            self._losses.clear()  # new keys, and the build may be better
        window = self._still_open()
        if window is None:
            window = self._next_dungeon()
            if self._failed or not self._inside:
                return False
        name, choice = self._inside, self._choice(self._inside)
        if window is not None:
            window = self._to_level(window, choice.level) if choice.level else self._set_level(window, choice.below)
        return self._play(name, choice, window)

    def _still_open(self) -> DungeonWindow | None:
        """The window of the last dungeon, which the game shows again after a fight, if a key is left."""
        if not self._staying:
            return None
        eye = self._daily_eye
        seen = self._twice(lambda frame: eye.dungeon(frame) or eye.dungeons(frame))
        if not isinstance(seen, DungeonWindow):
            return None
        if seen.keys and self._losses.get(self._inside, 0) < MOST_LOSSES:
            return seen
        close = eye.close(self._fresh())
        if close is not None:
            self._tap(close)
        return None

    def _next_dungeon(self) -> DungeonWindow | None:
        """Opens the first that is wanted and has a key. Its name is empty if there is none."""
        self._inside = ""
        page = self._open_page(DUNGEON_ICON, self._daily_eye.dungeons)
        if page is None:
            self._fail("dungeon_no_page")
            return None
        dungeon = next(
            (
                dungeon for dungeon in page
                if dungeon.keys and self._choice(dungeon.name).action != SKIP
                and self._losses.get(dungeon.name, 0) < MOST_LOSSES
            ),
            None,
        )
        if dungeon is None:
            return None
        self._inside, self._keys = dungeon.name, dungeon.keys
        self._tap(dungeon.open)
        return self._twice(self._daily_eye.dungeon)

    def _play(self, name: str, choice: Choice, window: DungeonWindow | None) -> bool:
        button = None if window is None or window.keys == 0 else window.sweep if choice.action == SWEEP else window.enter
        if button is None:
            self._lose(name)
            self._keep_picture(self._fresh(), "dungeon")
            self._say("dungeon_no_button", EventLevel.WARNING, dungeon=DUNGEON_NAMES[name])
            return True  # the others may have theirs
        self._say("dungeon_sweeping" if choice.action == SWEEP else "dungeon_entering", dungeon=DUNGEON_NAMES[name], to=window.level)
        self._begin_fight(button)
        keys = window.keys or self._keys

        def used(frame: np.ndarray) -> bool:
            """The key is spent, which only happens once it is won."""
            now = self._daily_eye.dungeon(frame)
            if now is not None:
                return now.keys is not None and now.keys < keys
            rest = self._daily_eye.dungeons(frame)
            return rest is not None and any(d.name == name and d.keys is not None and d.keys < keys for d in rest)

        won = self._see_through(used, SWEEP_TIMEOUT if choice.action == SWEEP else FIGHT_TIMEOUT, "dungeon")
        if self._outcome is not None:
            won = self._outcome
        if won is None:
            # The result closed itself, or the main screen came back.
            self._staying = False
            rest = self._open_page(DUNGEON_ICON, self._daily_eye.dungeons)
            won = rest is not None and any(d.name == name and d.keys is not None and d.keys < keys for d in rest)
        if won:
            self._losses.pop(name, None)
            done = "dungeon_swept" if choice.action == SWEEP else "dungeon_won"
            self._say(done, EventLevel.ACTION, dungeon=DUNGEON_NAMES[name], to=window.level)
        else:
            self._lose(name)
            self._say("dungeon_lost", EventLevel.WARNING, dungeon=DUNGEON_NAMES[name], to=window.level)
        return True

    def _lose(self, name: str) -> None:
        self._losses[name] = self._losses.get(name, 0) + 1
        self._lost_at = self._now()

    def _choice(self, name: str) -> Choice:
        return self._plan.choices.get(name, Choice())

    def _set_level(self, window: DungeonWindow, below: int) -> DungeonWindow | None:
        """Up to the highest level, and so many down from there."""
        for _ in range(MOST_BURSTS):
            if window.harder is None:
                break
            self._tap_often(window.harder, BURST)
            following = self._twice(self._daily_eye.dungeon)
            if following is None:
                return None
            if following.level == window.level:
                break
            window = following
        top = read_level(window.level)
        if not below or top is None:
            return window
        return self._to_level(window, level_at(level_number(top) - below))

    def _to_level(self, window: DungeonWindow, level: Level) -> DungeonWindow | None:
        """With the arrows to this level, or as close to it as is open.

        All taps at once, and then a look at where that led: some may have been lost.
        """
        stuck = 0
        for _ in range(MOST_CORRECTIONS):
            now = read_level(window.level)
            if now is None or now == level:
                break
            steps = level_number(level) - level_number(now)
            arrow = window.harder if steps > 0 else window.easier
            if arrow is None:
                break
            self._tap_often(arrow, abs(steps))
            following = self._twice(self._daily_eye.dungeon)
            if following is None:
                return None
            stuck = stuck + 1 if following.level == window.level else 0
            window = following
            if stuck > 1:
                break
        return window

    def _tap_often(self, arrow: tuple[int, int], times: int) -> None:
        """Until the arrow is gone, which it is at the last level that is open."""
        while times > 0:
            if self._stop.is_set():
                raise _Stopped
            self._notes.away, self._notes.tapped_at = True, self._now()
            burst = min(BURST, times)
            times -= burst
            if not self._daily_eye.is_blue(self._phone.tap_often_and_capture(*arrow, burst, settle=SETTLE), arrow):
                break

    # Challenges

    def _challenge(self) -> bool:
        league = self._open_page(LEAGUE_ICON, self._daily_eye.league)
        if league is None:
            self._fail("challenge_no_page")
            return False
        self._tap(league.challenge)
        window = self._twice(self._daily_eye.rivals)
        if window is None and self._card_eye is not None and (card := self._card_eye.look(self._fresh())) is not None:
            # The player has opened someone's profile in the league at the same moment.
            self._last_card = card
            window = self._twice(self._daily_eye.rivals) if self._back_to_rivals(True) else None
        if window is None:
            if self._daily_eye.fight(self._fresh()):
                # The player was quicker, and has chosen an opponent. That fight is waited out.
                return True
            self._fail("challenge_no_list")
            return False
        if not window.tickets:
            return False
        if window.opponents and self._reads_profiles():
            if self._me_at is None or abs(self._me_at - league.power) > SAME_POWER * league.power:
                self._me_at = league.power
                self._read_me()
                return self._challenge()
            if self._me is not None and not self._scout(window.opponents):
                return not self._failed
        chances = self._chances(league.power, window.opponents)
        rival = best(window.opponents, chances)
        if rival is None:
            self._keep_picture(self._fresh(), "challenge")
            self._fail("challenge_no_list")
            return False
        self._tell_rivals(league, window.opponents, chances, rival)
        win = round(100 * chances[window.opponents.index(rival)])
        self._say("challenge_started", EventLevel.ACTION, name=rival.name, stars=rival.stars, chance=win)
        self._begin_fight(rival.point)
        tickets = window.tickets

        def over(frame: np.ndarray) -> bool:
            rest = self._daily_eye.rivals(frame)
            if rest is not None:
                return rest.tickets is not None and rest.tickets < tickets
            return self._daily_eye.league(frame) is not None

        if self._see_through(over, FIGHT_TIMEOUT, "challenge") is False:
            self._fail("challenge_unclear", name=rival.name)
            return False
        if self._outcome is not None:
            won = "challenge_won" if self._outcome else "challenge_lost"
            self._say(won, EventLevel.ACTION, name=rival.name, **({"stars": rival.stars} if self._outcome else {}))
            return True
        self._staying = False
        after = self._open_page(LEAGUE_ICON, self._daily_eye.league)
        if after is None or after.stars is None or league.stars is None:
            self._say("challenge_unclear", EventLevel.WARNING, name=rival.name)
        elif after.stars > league.stars:
            self._say("challenge_won", EventLevel.ACTION, name=rival.name, stars=after.stars - league.stars)
        else:
            self._say("challenge_lost", EventLevel.ACTION, name=rival.name)
        return True

    def _reads_profiles(self) -> bool:
        if self._misses >= MOST_MISSES and self._now() - self._missed_at >= FORGIVEN:
            self._misses, self._me_at = 0, None
        return self._card_eye is not None and self._loadout_eye is not None and self._misses < MOST_MISSES

    def _read_me(self) -> None:
        """The player's own profile, from the main screen."""
        self._staying, self._me = False, None
        home = self._home() if self._go_home() else None
        card = self._open_own(home.auto) if home is not None and home.auto is not None else None
        if card is not None:
            self._me = self._fighter(card)
        if self._me is None:
            self._misses, self._missed_at = MOST_MISSES, self._now()
            self._keep_picture(self._fresh(), "profile")
            self._say("challenge_no_profile", EventLevel.WARNING)
        if not self._go_home():
            raise _StillOpen

    def _scout(self, rivals: Sequence[Opponent]) -> bool:
        """Opens the profile of everyone who is not known yet. False if the list is not open any more, or
        if a mission may have come up meanwhile. What was read is kept for the next time."""
        opened = False
        for rival in rivals:
            who = rival.name, rival.power
            if who in self._known or rival.profile is None or not self._reads_profiles():
                continue
            if not self._may_stay():
                return False
            opened = True
            card = self._card(self._tap(rival.profile))
            # Someone else's would be worse than none.
            right = card is not None and (card.power is None or abs(card.power - rival.power) <= SAME_POWER * rival.power)
            self._known[who] = fighter = self._fighter(card) if right else None
            if fighter is None:
                self._misses, self._missed_at = self._misses + 1, self._now()
                self._keep_picture(self._fresh(), "profile")
                if self._misses >= MOST_MISSES:
                    self._say("challenge_no_profile", EventLevel.WARNING)
            else:
                self._misses = 0
            if not self._back_to_rivals(card is not None):
                self._staying = False
                return False
        # The fight itself may take a minute.
        self._restless = opened and self._joins() and self._now() - self._left_at >= SOON
        return not self._restless

    def _fighter(self, card: ProfileCard) -> Fighter | None:
        # The pictures are only where they belong while the list has not been moved.
        worn = self._loadout_eye.read(self._card_frame, card.skills)
        read = self._walk(card)
        if read is None or worn is None:
            return None
        stats = read.substats
        ranged = (
            worn.weapon.is_ranged if worn.weapon is not None
            else stats.get("ranged_damage", 0.0) >= stats.get("melee_damage", 0.0)
        )
        weapon = worn.weapon.name if worn.weapon is not None else None
        return Fighter(read.damage, read.health, ranged, stats, weapon, worn.skills, read.extras, card.power)

    def _back_to_rivals(self, opened: bool) -> bool:
        """Closes a profile. Once it is gone nothing more is closed: the list has a red X as well."""
        eye = self._daily_eye
        if opened:
            frame = self._fresh()
            if self._card_eye.look(frame) is not None and (close := self._last_card.close or eye.close(frame)):
                self._tap(close)
        seen = self._twice(lambda frame: eye.rivals(frame) or eye.league(frame))
        if isinstance(seen, League):
            self._tap(seen.challenge)
            seen = self._twice(eye.rivals)
        return isinstance(seen, Rivals)

    def _chances(self, ours: float, rivals: Sequence[Opponent]) -> list[float]:
        chances = [chance(ours, rival.power) for rival in rivals]
        known = [n for n, rival in enumerate(rivals) if self._known.get((rival.name, rival.power)) is not None]
        if self._me is not None and known:
            fought = odds(self._me, [self._known[rivals[n].name, rivals[n].power] for n in known], self._skill_tech)
            for n, won in zip(known, fought):
                chances[n] = won
        return chances

    def _tell_rivals(
        self, league: League, rivals: Sequence[Opponent], chances: Sequence[float], chosen: Opponent
    ) -> None:
        self._emit(RivalsSeen(
            league.power,
            tuple((rival.name, rival.power, rival.stars, won) for rival, won in zip(rivals, chances)),
            list(rivals).index(chosen),
            tuple(self._known.get((rival.name, rival.power)) if self._me else None for rival in rivals), self._me,
        ))

    # Fights

    def _begin_fight(self, point: tuple[int, int]) -> None:
        # Stays set if a stop or a lost cable comes in between, until the result was seen.
        self._notes.fighting, self._outcome = True, None
        self._tap(point)

    def _see_through(self, over: Callable[[np.ndarray], bool], timeout: float, kind: str) -> bool | None:
        """Wait out a fight and press what leads on from its result.

        True once it is over for sure, None if only the main screen is back, False if neither came.
        While something moves nothing is closed: a red X may give the fight up.
        """
        done = self._wait_out(over, timeout, kind)
        self._notes.fighting = False
        return done

    def _wait_out(self, over: Callable[[np.ndarray], bool], timeout: float, kind: str) -> bool | None:
        deadline, before, still, point_before, kept = self._now() + timeout, None, 0, None, False
        ended = back = 0
        while self._now() < deadline:
            self._pause(FIGHT_LOOK)
            frame = self._phone.screenshot()
            self._size = frame.shape[1], frame.shape[0]
            still = still + 1 if before is not None and self._eye.same_picture(before, frame) else 0
            before = frame
            said = self._daily_eye.outcome(frame)
            point = self._daily_eye.go_on(frame) or (self._daily_eye.close(frame) if said is not None else None)
            if point is not None and point_before is not None and max(
                abs(a - b) for a, b in zip(point, point_before)
            ) < 12:
                self._outcome = self._outcome if said is None else said
                self._tap(point)
                point_before, still, ended, back = None, 0, 0, 0
                continue
            point_before = point
            if point is not None:
                continue
            # The page shows for a moment before a fight begins as well.
            ended = ended + 1 if over(frame) or self._outcome is not None and self._is_ours(frame) else 0
            if ended >= (SURE_LOOKS if self._outcome is None else 1):
                return True
            if ended:
                continue
            home = self._daily_eye.dungeons(frame) is not None or self._see(frame).auto is not None
            back = back + 1 if home else 0
            if back >= STILL_LOOKS:
                return None
            if home or still < STILL_LOOKS:
                continue
            close = self._daily_eye.close(frame)
            if close is not None:
                if not kept:
                    kept = True
                    self._keep_picture(frame, kind)
                self._tap(close)
                still = 0
            elif still >= PUZZLED_LOOKS and not kept:
                kept = True
                self._keep_picture(frame, kind)
                self._tap((frame.shape[1] // 2, int(0.03 * frame.shape[0])))
        self._keep_picture(self._phone.screenshot(), kind)
        return False
