"""Puts a fetched version in the place of the old one, once the app has closed, and opens it.

    update/run/python/pythonw.exe -m forge_master.install APPLICATION LOG PROCESS

``update.fetch`` leaves the new version in ``update/new`` and this file, with a Python of its own, in
``update/run``. That Python has no packages, so only the standard library can be used here. Only what
the new version brings is replaced: reports and whatever else is in the folder stay as they are. If
anything cannot be moved, everything goes back to where it was, and the old version opens again.
"""

from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

# The app takes a few seconds to close, and a virus scanner may hold on to a new file for a while.
PATIENCE = 60.0
PAUSE = 0.25
# The app runs from the first, and its adb from the second. The launcher goes last.
FIRST, LAST = ("python", "platform-tools", "forge_master"), ("ForgeMaster.bat",)
# A virus scanner may not let go of this one, or take it away. ForgeMaster.bat does the same.
SPARE, SPARE_PATIENCE = "ForgeMaster.exe", 10.0
NO_WINDOW = 0x08000000


def main() -> int:
    application, log = Path(sys.argv[1]), Path(sys.argv[2])
    lines: list[str] = []
    if not has_ended(int(sys.argv[3])):
        return 1  # it is still open, and stays as it is
    try:
        put_in_place(application, lines.append)
        flag = "--updated"
    except OSError as error:
        lines.append(f"failed: {error}")
        flag = "--update-failed"
    lines.append(flag)
    try:
        log.write_text("\n".join(f"{datetime.now():%Y-%m-%d %H:%M:%S} {line}" for line in lines), encoding="utf-8")
    except OSError:
        pass
    try:
        subprocess.Popen(  # noqa: S603
            [str(application / "python/pythonw.exe"), "-m", "forge_master", flag], cwd=application, close_fds=True,
        )
    except OSError as error:
        tell(f"Forge Master Companion could not be opened again: {error}\n\nIts folder is {application}")
        return 1
    return 0


def has_ended(process: int, patience: float = PATIENCE) -> bool:
    """Whether the app has closed, for which it gets some time. It cannot be opened twice."""
    if sys.platform != "win32":
        return True
    import ctypes

    kernel, synchronize, timed_out = ctypes.windll.kernel32, 0x00100000, 0x102
    kernel.OpenProcess.restype = ctypes.c_void_p
    held = kernel.OpenProcess(synchronize, False, process)
    if not held:
        return True
    try:
        return kernel.WaitForSingleObject(ctypes.c_void_p(held), int(1000 * patience)) != timed_out
    finally:
        kernel.CloseHandle(ctypes.c_void_p(held))


def put_in_place(application: Path, say: Callable[[str], object], patience: float = PATIENCE) -> None:
    """Raises OSError once everything is back to what it was."""
    new, old = application / "update/new", application / "update/old"
    old.mkdir(exist_ok=True)
    there = {path.name for path in new.iterdir()}
    names = [name for name in FIRST if name in there]
    names += sorted(there - {*FIRST, *LAST, SPARE}) + [name for name in LAST if name in there]
    undo: list[tuple[Path, Path]] = []
    until = time.monotonic() + patience
    try:
        for name in names:
            for source, target in ((application / name, old / name), (new / name, application / name)):
                if source.exists():
                    move(source, target, until, application)
                    undo.append((target, source))
            say(f"replaced {name}")
    except OSError as error:
        say(f"going back: {error}")
        until = time.monotonic() + patience
        for source, target in reversed(undo):
            move(source, target, until, application)
        raise
    if SPARE in there:
        replace_spare(application, say, min(patience, SPARE_PATIENCE))


def replace_spare(application: Path, say: Callable[[str], object], patience: float) -> None:
    """The new version is in place and works without it, so a failure is only noted."""
    current, new, old = application / SPARE, application / "update/new" / SPARE, application / "update/old" / SPARE
    until = time.monotonic() + patience
    try:
        if current.exists():
            move(current, old, until, application)
        move(new, current, until, application)
        say(f"replaced {SPARE}")
    except OSError as error:
        say(f"left out {SPARE}: {error}")
        try:
            if old.exists() and not current.exists():
                old.rename(current)
        except OSError:
            pass


def move(source: Path, target: Path, until: float, application: Path) -> None:
    """Again and again, for as long as something still holds on to it."""
    if source == application / "platform-tools":
        stop_adb(source / "adb.exe")  # its server goes on after the app has closed
    while True:
        try:
            source.rename(target)
            return
        except OSError:
            if time.monotonic() >= until:
                raise
        time.sleep(PAUSE)


def stop_adb(adb: Path) -> None:
    try:
        subprocess.run(  # noqa: S603
            [str(adb), "kill-server"], timeout=10, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def tell(text: str) -> None:
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Forge Master Companion", 0x10)


if __name__ == "__main__":
    sys.exit(main())
