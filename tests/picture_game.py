"""A game made of a player's own pictures: pages, windows over them, and the taps that lead on."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np

DATA = Path(__file__).parent / "data"
W, H = 765, 1342
HUB, BACK, MIDDLE_X = (383, 1290), (43, 1088), (383, 1290)


def load(name: str, width: int = W) -> np.ndarray:
    image = cv2.imread(str(DATA / f"{name}.png"))
    scale = width / image.shape[1]
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def words(frame, text, center, scale=0.9, color=(0, 0, 0), thick=2):
    width = cv2.getTextSize(text, 0, scale, thick)[0][0]
    cv2.putText(frame, text, (int(center[0] - width / 2), int(center[1] + 11 * scale)), 0, scale, color, thick, cv2.LINE_AA)


def close_button(frame, center, size=42):
    cv2.circle(frame, center, size, (0, 0, 0), -1)
    cv2.circle(frame, center, size - 4, (28, 24, 243), -1)


def window(page, title, *buttons):
    """A white window with blue buttons and a red X. Buttons are (words, center)."""
    frame = (page * 0.12).astype(np.uint8)
    cv2.rectangle(frame, (60, 380), (W - 60, 900), (255, 255, 255), -1)
    words(frame, title, (W // 2, 440))
    for text, (x, y) in buttons:
        cv2.rectangle(frame, (x - 110, y - 40), (x + 110, y + 40), (255, 96, 0), -1)
        words(frame, text, (x, y), 1.0, (255, 255, 255), 3)
    close_button(frame, (W // 2, 900))
    return frame


class Pictures:
    def __init__(self):
        skills = load("tab_skills_open")[:H]
        self.tabs = skills[1137:1342].copy()
        self.skills = skills
        pets = np.full((H, W, 3), 255, np.uint8)
        pets[:1241] = load("list_pets")[:1241]
        pets[1137:1342] = self._tabs("Pets")
        self.pets = pets
        menu = np.full((H, W, 3), 255, np.uint8)
        menu[:640] = load("tech_menu")[:640]
        menu[1137:1342] = self._tabs("Tech Tree")
        cv2.rectangle(menu, (18, 1066), (70, 1108), (28, 24, 243), -1)
        self.menu = menu
        self.main = np.full((H, W, 3), (90, 180, 20), np.uint8)
        lower = load("main_lower")
        self.main[H - len(lower) :] = lower
        self.forge = (self.main * 0.1).astype(np.uint8)
        pop = load("forge_window", 600)
        self.forge[60 : 60 + len(pop), 82:682] = pop

    def _tabs(self, chosen):
        strip = self.tabs.copy()
        cv2.rectangle(strip, (0, 0), (W, 107), (170, 170, 170), -1)
        for text, x in (("Skills", 150), ("Pets", 383), ("Tech Tree", 616)):
            cv2.rectangle(strip, (x - 116, 25), (x + 116, 85), (255, 96, 0) if text == chosen else (30, 18, 14), -1)
            words(strip, text, (x, 55), 0.8, (255, 255, 255))
        return strip


def alive(frame, now):
    """Something always moves on the main screen. Without it the game would pass for frozen."""
    height, width = frame.shape[:2]
    frame = frame.copy()
    x = int(0.4 * width) + int(now * 10) % 40
    frame[int(0.12 * height) :][:6, x : x + 6] = (0, 0, 255)
    return frame


def near(point, target, reach=45):
    return max(abs(a - b) for a, b in zip(point, target)) <= reach


class PictureGame:
    """Pages by name. ``ways`` lead from one to another, and any other tap has to be harmless."""

    def __init__(self, frames, ways, harmless=()):
        self.clock = SimpleNamespace(now=100.0)
        self.frames, self.ways, self.harmless = frames, ways, harmless
        self.at, self.taps, self.went = "main", [], Counter()

    def screenshot(self):
        self.clock.now += 0.3
        frame = self.frames[self.at]
        return (frame() if callable(frame) else frame).copy()

    def tap_and_capture(self, x, y, settle=0.0):
        self.taps.append((self.at, (x, y)))
        for spot, follows in self.ways.get(self.at, ()):
            if near((x, y), spot):
                self.went[self.at, follows if isinstance(follows, str) else "?"] += 1
                self.at = follows if isinstance(follows, str) else follows() or self.at
                return self.screenshot()
        raise AssertionError(f"tapped {x, y} on {self.at}")

    def swipe_and_capture(self, start, end, milliseconds, settle=0.0):
        return self.screenshot()
