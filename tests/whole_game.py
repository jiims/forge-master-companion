"""The whole game at once, made of a player's own pictures: forge, items, missions, eggs, research,
dungeons, league, lost connections. Whatever is not expected of a tap is written down as wrong."""

from __future__ import annotations

import random
from collections import Counter
from types import SimpleNamespace

import cv2
import numpy as np
from picture_game import DATA, alive, close_button, near, words
from test_chores import ChoreGame, a_player
from test_end_to_end import EQUIP, PANEL_HEIGHT, PANEL_SIDES, PANEL_TOPS, SELL
from test_rivals import ProfileGame, load_cards

from forge_master.device.adb import Device
from forge_master.device.tools import DeviceError

W, H = 1080, 1920
AUTO, ICON, HUB = (922, 1549), (91, 693), (541, 1821)
START, DIALOG_CLOSE = (540, 1200), (540, 1420)
BACK = (540, 1700)
COLLECT, REWARD_CLOSE = (540, 1254), (540, 1492)
ITEM_SCALE, ITEM_TOP = 1080 / 591, 560
RALLY, FIGHT, OPEN_FOR = 17.0, 25.0, 60.0


class Clock(SimpleNamespace):
    def monotonic(self) -> float:
        return self.now


class Event:
    """Like threading.Event, on the clock of the game."""

    clock: Clock

    def __init__(self) -> None:
        self.on = False

    def set(self) -> None:
        self.on = True

    def is_set(self) -> bool:
        return self.on

    def wait(self, seconds=None) -> bool:
        if not self.on:
            type(self).clock.now += seconds or 0.0
        return self.on


def fit(image, height=H):
    return cv2.resize(image, (W, height), interpolation=cv2.INTER_AREA)


class Art:
    def __init__(self, pages, pictures, screens):
        self.pages, self.pictures, self.screens = pages, pictures, screens
        self.cards = load_cards()
        load = lambda name: cv2.imread(str(DATA / f"{name}.png"))  # noqa: E731
        self.icon = fit(load("mission_icon"))[640:790, 25:160]
        self.rally = {name: fit(load(f"rally_{name}")) for name in ("join", "leave", "done")}
        empty = self.rally["join"].copy()
        empty[110:] = 255
        self.rally["none"] = empty
        for frame in self.rally.values():
            close_button(frame, BACK, 58)
        self.lost = fit(load("connection_lost"))
        self.reward = fit(load("offline_reward"))
        self.collected = self.reward.copy()  # the same window, with its Collect button grey
        x, y = COLLECT
        button = self.collected[y - 60 : y + 60, x - 190 : x + 190]
        button[(button[..., 0] > 180) & (button[..., 2] < 80)] = (163, 163, 163)


class World:
    def __init__(self, art, seed, faults=0.0, lag=0.0, minutes=20.0, eggs=2):
        self.art, self.random = art, random.Random(seed)
        self.clock = Event.clock = Clock(now=100.0)
        levels = a_player(3)
        self.daily = ProfileGame(art.pages, art.cards, weak={1}, keys=(1, 1, 0, 1), wins=[True, False] * 9, tickets=2)
        self.chores = ChoreGame(art.pictures, levels, ["44s", None], running=("Power", "1d 5h"))
        self.daily.clock = self.chores.clock = self.clock
        self.faults, self.lag, self.end = faults, lag, 100.0 + 60 * minutes
        self.log, self.wrong, self.count = [], [], Counter()
        self.where = "main"
        """main, dialog, rally, lost, loading or reward; the pages of the two smaller games lie under it."""
        self.worn, self.queue, self.next_item = "Rarium Ring", [], 0.0
        self.forging_until = None
        self.mission, self.mission_until = None, 0.0
        self.next_mission = self.clock.now + self.random.uniform(5, 60)
        self.next_lost = self.clock.now + (self.random.uniform(100, 500) if faults else 1e9)
        self.loaded_at = 0.0
        self.rewards = self.collected = False
        self.shown = self.before = None
        self.changes_at = 0.0
        self.stop_at, self.stopper = 1e9, None
        self.trail = []

    # What goes on by itself

    def live(self):
        now = self.clock.now
        if self.forging_until is not None and now >= self.forging_until:
            self.forging_until = None
            self.queue = [self.random.choice(sorted(self.art.screens.panels)) for _ in range(self.random.randint(1, 4))]
            self.next_item = now
        if self.mission is None and now >= self.next_mission:
            self.mission, self.mission_until = "open", now + OPEN_FOR
            self.count["missions"] += 1
        elif self.mission == "open" and now >= self.mission_until:
            self.mission, self.next_mission = None, now + self.random.uniform(30, 200)
            self.count["missed"] += 1
            self.log.append(("missed", round(now), self.place(), self.trail[-6:]))
        elif self.mission == "joined" and now >= self.mission_until:
            self.mission, self.mission_until = "fight", now + FIGHT
        elif self.mission == "fight" and now >= self.mission_until:
            self.mission, self.rewards = "done", True
        if now >= self.next_lost and self.daily.at not in ("fight", "result"):
            self.next_lost, self.where = now + self.random.uniform(200, 900), "lost"
            self.count["lost"] += 1
        if self.where == "loading" and now >= self.loaded_at:
            self.where, self.daily.at, self.chores.at = "reward", "main", "main"
            self.collected = False
            self.queue, self.forging_until = [], None

    def place(self):
        if self.where != "main":
            return self.where
        if self.daily.at != "main":
            return self.daily.at
        if self.chores.at != "main":
            return f"chores {self.chores.at}"
        return "item" if self.queue and self.clock.now >= self.next_item else "main"

    # What it shows

    def draw(self):
        place = self.place()
        if place == "lost":
            return self.art.lost
        if place == "loading":
            return np.zeros((H, W, 3), np.uint8)
        if place == "rally":
            return self.art.rally[
                {"open": "join", "joined": "leave", "done": "done"}.get(self.mission, "none")
            ] if self.mission != "done" or self.rewards else self.without_rewards()
        if self.where == "main" and self.daily.at != "main":
            return self.daily.page()
        if self.where == "main" and self.chores.at != "main":
            page = self.chores.page()
            return fit(cv2.copyMakeBorder(page, 0, 1360 - len(page), 0, 0, cv2.BORDER_REPLICATE))
        frame = self.daily.page().copy()
        if self.mission is not None:
            part = self.art.icon
            frame[640 : 640 + len(part), 25 : 25 + part.shape[1]] = part
        if self.forging_until is not None or self.queue:
            x, y = AUTO
            cv2.rectangle(frame, (x - 50, y - 48), (x + 50, y + 48), (90, 90, 90), -1)
        if place == "reward":
            return self.art.collected if self.collected else self.art.reward
        if place == "dialog":
            frame = (frame * 0.12).astype(np.uint8)
            cv2.rectangle(frame, (120, 600), (960, 1420), (255, 255, 255), -1)
            words(frame, "Auto Forge", (540, 680), 1.6, (0, 0, 0), 4)
            words(frame, "Hammers per forge", (540, 860), 1.2, (0, 0, 0), 3)
            x, y = START
            cv2.rectangle(frame, (x - 190, y - 70), (x + 190, y + 70), (255, 96, 0), -1)
            words(frame, "Start", START, 1.8, (255, 255, 255), 5)
            close_button(frame, DIALOG_CLOSE, 58)
        elif place == "item":
            popup = self.art.screens.popup.copy()
            for name, item in (("worn", self.worn), ("offered", self.queue[0])):
                top = PANEL_TOPS[name]
                popup[top : top + PANEL_HEIGHT, slice(*PANEL_SIDES)] = self.art.screens.panels[item]
            part = popup[ITEM_TOP:1118, 45:543]
            part = cv2.resize(part, None, fx=ITEM_SCALE, fy=ITEM_SCALE, interpolation=cv2.INTER_CUBIC)
            icon = frame[640 : 640 + 150, 25:160].copy()
            frame = (frame * 0.3).astype(np.uint8)
            if self.mission is not None:
                frame[640:790, 25:160] = icon
            left, top = 82, 800
            frame[top : top + len(part), left : left + part.shape[1]] = part
        return frame

    def without_rewards(self):
        frame = self.art.rally["done"].copy()
        frame[115:300] = 255
        return frame

    def ensure_device(self):
        return Device("game", "Game")

    def screenshot(self):
        self.clock.now += 0.3
        if self.stopper is not None and self.clock.now >= self.stop_at:
            stopper, self.stopper = self.stopper, None
            stopper()
        self.live()
        if self.random.random() < self.faults:
            self.count["cable"] += 1
            raise DeviceError("offline")
        if self.before is not None and self.clock.now < self.changes_at:
            return self.before.copy()
        self.before = None
        self.shown = self.place(), tuple(self.queue), self.worn
        page = self.draw()
        return alive(page, self.clock.now) if self.place() == "main" else page.copy()

    # What a tap does

    def tap_and_capture(self, x, y, settle=0.0):
        self.live()
        place, old = self.place(), self.draw() if self.lag else None
        self.trail.append((round(self.clock.now), place, (x, y)))
        if self.shown[0] != place and not (self.shown[0] == "main" and place == "item"):
            self.count["late taps"] += 1  # the game was faster
            if self.shown[0].startswith("chores") or place in ("main", "item"):
                self.clock.now += settle
                return self.screenshot()
        self.tap(place, (x, y))
        if self.lag:
            self.before, self.changes_at = old, self.clock.now + self.random.uniform(0, self.lag)
        self.clock.now += settle
        return self.screenshot()

    def fail(self, what):
        self.wrong.append((what, self.trail[-5:]))

    def tap(self, place, point):
        now = self.clock.now
        if place == "main":
            if self.mission is not None and near(point, ICON, 60):
                self.where = "rally"
            elif near(point, AUTO, 55):
                if self.forging_until is None:
                    self.where = "dialog"
                else:
                    self.fail("stopped the forge")
            elif near(point, (68, 997), 60):
                self.where = "reward"
            elif near(point, HUB, 60):
                self.chores.at = "pets"
            else:
                page = self.daily.follow(point)
                if page is None:
                    self.fail("unexpected tap on main")
                else:
                    self.daily.at = page
        elif place == "dialog":
            if near(point, START, 100):
                self.where, self.forging_until = "main", now + self.random.uniform(2, 60)
                self.count["forged"] += 1
            elif near(point, DIALOG_CLOSE, 60):
                self.where = "main"
            else:
                self.fail("unexpected tap on the dialog")
        elif place == "item":
            if self.mission is not None and near(point, ICON, 60):
                self.where = "rally"
                return
            left, top = 82, 800
            spot = (point[0] - left) / ITEM_SCALE + 45, (point[1] - top) / ITEM_SCALE + ITEM_TOP
            sell, equip = (b[0] <= spot[0] <= b[2] and b[1] <= spot[1] <= b[3] for b in (SELL, EQUIP))
            if not sell and not equip:
                if self.shown[0] == "item":
                    self.fail("unexpected tap on an item")
                return
            if self.shown != ("item", tuple(self.queue), self.worn):
                self.fail("answered an item that was not on the last picture")
            self.log.append(("sold" if sell else "equipped", self.worn, self.queue[0]))
            if sell:
                self.queue.pop(0)
            else:
                self.worn, self.queue[0] = self.queue[0], self.worn
            self.next_item = now + 0.4
        elif place == "rally":
            if near(point, BACK, 60):
                self.where = "main"
            elif self.mission == "open" and near(point, (834, 482), 60):
                self.mission, self.mission_until = "joined", now + RALLY
                self.count["joined"] += 1
            elif self.mission == "done" and near(point, (844, 608), 60):
                self.mission, self.next_mission = None, now + self.random.uniform(30, 200)
            elif near(point, (952, 50), 80):
                self.rewards = False
            elif not near(point, (539, 47), 60):
                self.fail(f"unexpected tap on the rallies ({self.mission})")
        elif place == "lost":
            if near(point, (546, 1094), 80):
                self.where, self.loaded_at = "loading", now + 8
        elif place == "reward":
            if near(point, REWARD_CLOSE, 80):
                self.where = "main"
            elif near(point, COLLECT, 80):
                if not self.collected:
                    self.count["rewards"] += 1
                self.collected = True
        elif place.startswith("chores"):
            page = self.chores.follow((point[0] * 765 / 1080, point[1] * 765 / 1080))
            if page is None:
                self.fail("unexpected tap on " + place)
            else:
                self.chores.at = page
        elif place != "loading":
            page = self.daily.follow(point)
            if page is None:
                if self.daily.at != "fight":
                    self.fail("unexpected tap on " + place)
            else:
                self.daily.at = page

    def tap_often_and_capture(self, x, y, times, settle=0.0):
        for _ in range(times):
            if self.place() == "dungeon" and x > 540 and self.daily.level[self.daily.inside] >= self.daily.top:
                break  # the arrow is gone, and nothing is in its place
            self.tap_and_capture(x, y)
        return self.screenshot()

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        self.clock.now += milliseconds / 1000 + settle
        if self.place().startswith("chores") and self.shown[0] == self.place():
            to_small = 765 / 1080
            self.chores.swipe_and_capture(
                [round(v * to_small) for v in start], [round(v * to_small) for v in end], milliseconds, settle
            )
        elif self.place() == "profile" and self.shown[0] == "profile":
            self.daily.scroll(start, end)
        return self.screenshot()
