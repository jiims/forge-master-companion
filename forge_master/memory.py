"""When Windows has no memory left to give: how to tell, and who has it all.

Emulators may take several gigabytes. Once memory and page file are used up, every program on the
computer fails at whatever it does next, this one included, and adb.exe does not even start.
"""

from __future__ import annotations

import ctypes
import errno
import sys
from collections import Counter
from dataclasses import dataclass, field

import cv2

# What Windows ends a program with that it could not give memory to: STATUS_COMMITMENT_LIMIT and
# STATUS_NO_MEMORY.
EXIT_CODES = frozenset({0xC000012D, 0xC0000017})
# ERROR_NOT_ENOUGH_MEMORY, ERROR_OUTOFMEMORY and ERROR_COMMITMENT_LIMIT.
WINDOWS_ERRORS = frozenset({8, 14, 1455})
# onnxruntime and OpenCV raise errors of their own, and RapidOCR only passes the text on.
WORDS = ("bad allocation", "bad_alloc", "insufficient memory", "memoryerror", "0xc000012d", "failed to allocate memory")
MOST_PROGRAMS = 5
GIGABYTE, MEGABYTE = 1 << 30, 1 << 20
# Of all emulators together. BlueStacks, LDPlayer, MuMu, Nox and MEmu, each with what its machine runs in.
EMULATORS = (
    "hd-player", "dnplayer", "ldplayer", "ld9boxheadless", "ldvboxheadless", "ldboxheadless", "mumu", "nemu",
    "nox", "memu", "vboxheadless",
)

SEM_FAILCRITICALERRORS, SEM_NOGPFAULTERRORBOX = 0x0001, 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class MemoryShort(Exception):
    """Mixed into an error of another kind that has this as its cause."""


def is_short(error: BaseException) -> bool:
    if isinstance(error, (MemoryShort, MemoryError)):
        return True
    if isinstance(error, cv2.error):
        return error.code == cv2.Error.StsNoMem or says_short(str(error))
    if isinstance(error, OSError):
        return error.errno == errno.ENOMEM or getattr(error, "winerror", None) in WINDOWS_ERRORS
    return says_short(str(error))


def says_short(text: str) -> bool:
    text = text.lower()
    return any(words in text for words in WORDS)


def ended_for_lack(exit_code: int) -> bool:
    return exit_code & 0xFFFFFFFF in EXIT_CODES


def spare_the_player_error_boxes() -> None:
    """Without this, Windows shows a box for every adb.exe that it cannot start.

    The programs that this one starts inherit it. Such an error is still told, by the app itself.
    """
    if sys.platform != "win32":
        return
    kernel = ctypes.windll.kernel32
    kernel.SetErrorMode(kernel.GetErrorMode() | SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX)


@dataclass(frozen=True, slots=True)
class Use:
    """In bytes. ``left`` of ``most`` is what Windows can still promise, page file included."""

    left: int
    most: int
    own: int
    programs: tuple[tuple[str, int], ...]
    """The biggest ones, the biggest first. One that runs several times counts as one."""
    emulator: int = 0
    """What the emulators have, or 0 if none runs that is known."""

    @property
    def share_left(self) -> float:
        return self.left / self.most if self.most else 1.0

    @property
    def biggest(self) -> str:
        return ", ".join(f"{name} {size / GIGABYTE:.1f} GB" for name, size in self.programs)

    def __str__(self) -> str:
        return (
            f"{self.left / GIGABYTE:.1f} of {self.most / GIGABYTE:.1f} GB left, "
            f"this app {self.own / MEGABYTE:.0f} MB, biggest: {self.biggest or 'unknown'}"
        )


def is_emulator(program: str) -> bool:
    return program.lower().startswith(EMULATORS)


@dataclass(slots=True)
class Watch:
    """Says when to warn. Each limit is 0 if the player does not want to hear of it."""

    least_left: int = 0
    """In percent of what Windows can give."""
    most_used: int = 0
    """By the emulator, in GB."""
    _told: set[str] = field(default_factory=set)

    def look(self, used: Use) -> list[str]:
        """What has just become true, of "left" and "emulator". It is news again only after it was
        clearly over: a value that goes up and down around the limit is told once."""
        left, taken = 100 * used.share_left, used.emulator / GIGABYTE
        found = []
        for name, limit, now, over in (
            ("left", self.least_left, left < self.least_left, left > self.least_left + 10),
            ("emulator", self.most_used, taken > self.most_used, taken < 0.8 * self.most_used),
        ):
            if not limit or over:
                self._told.discard(name)
            elif now and name not in self._told:
                self._told.add(name)
                found.append(name)
        return found

    def set(self, least_left: int, most_used: int) -> None:
        """Another limit is another question, whatever was told about the one of before."""
        if least_left != self.least_left:
            self._told.discard("left")
        if most_used != self.most_used:
            self._told.discard("emulator")
        self.least_left, self.most_used = least_left, most_used


def use() -> Use | None:
    """None where there is no telling, which is everywhere but on Windows."""
    if sys.platform != "win32":
        return None
    try:
        return _ask_windows()
    except (OSError, AttributeError, MemoryError, ctypes.ArgumentError):
        return None


class _Status(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32), ("load", ctypes.c_uint32),
        *((name, ctypes.c_uint64) for name in (
            "physical", "physical_left", "commit", "commit_left", "virtual", "virtual_left", "extended_left",
        )),
    ]


class _Counters(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32), ("faults", ctypes.c_uint32),
        *((name, ctypes.c_size_t) for name in (
            "peak_working", "working", "peak_paged_pool", "paged_pool", "peak_other_pool", "other_pool",
            "page_file", "peak_page_file", "private",
        )),
    ]


def _ask_windows() -> Use:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = kernel.GetCurrentProcess.restype = ctypes.c_void_p
    status = _Status(size=ctypes.sizeof(_Status))
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())

    def private(process: int) -> int:
        counters = _Counters(size=ctypes.sizeof(_Counters))
        asked = kernel.K32GetProcessMemoryInfo(ctypes.c_void_p(process), ctypes.byref(counters), counters.size)
        # Both are the same number. Some systems fill in only one of them.
        return max(counters.private, counters.page_file) if asked else 0

    ids, filled = (ctypes.c_uint32 * 4096)(), ctypes.c_uint32()
    sizes: Counter[str] = Counter()
    if kernel.K32EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(filled)):
        for number in ids[:filled.value // ctypes.sizeof(ctypes.c_uint32)]:
            process = kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, number)
            if not process:
                continue  # one of Windows itself
            try:
                name, length = ctypes.create_unicode_buffer(1024), ctypes.c_uint32(1024)
                if kernel.QueryFullProcessImageNameW(ctypes.c_void_p(process), 0, name, ctypes.byref(length)):
                    # Only the name of the program: its folder is nobody's business.
                    sizes[name.value.rsplit("\\", 1)[-1]] += private(process)
            finally:
                kernel.CloseHandle(ctypes.c_void_p(process))
    return Use(
        status.commit_left, status.commit, private(kernel.GetCurrentProcess()),
        tuple(sizes.most_common(MOST_PROGRAMS)),
        sum(size for name, size in sizes.items() if is_emulator(name)),
    )
