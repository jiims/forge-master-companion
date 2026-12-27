from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


class DeviceError(RuntimeError):
    pass


FALLBACK_ADB_PATHS = (
    Path(r"C:\platform-tools\adb.exe"),
    Path(r"C:\Android\platform-tools\adb.exe"),
    Path.home() / "AppData/Local/Android/Sdk/platform-tools/adb.exe",
    Path("/usr/bin/adb"),
    Path("/usr/local/bin/adb"),
)


def bundled_directory() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def winget_packages() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    packages = Path(local) / "Microsoft/WinGet/Packages"
    return packages if packages.is_dir() else None


def locate_scrcpy() -> Path | None:
    override = os.environ.get("FORGE_MASTER_SCRCPY")
    if override and Path(override).is_file():
        return Path(override)

    found = shutil.which("scrcpy")
    if found:
        return Path(found)

    packages = winget_packages()
    if packages is not None:
        return next(iter(sorted(packages.glob("**/scrcpy.exe"))), None)
    return None


def locate_adb() -> Path:
    override = os.environ.get("FORGE_MASTER_ADB")
    if override and Path(override).is_file():
        return Path(override)

    bundled = bundled_directory() / "platform-tools"
    for candidate in (bundled / "adb.exe", bundled / "adb"):
        if candidate.is_file():
            return candidate

    found = shutil.which("adb")
    if found:
        return Path(found)

    scrcpy = locate_scrcpy()
    if scrcpy is not None:
        beside = scrcpy.parent / ("adb.exe" if scrcpy.suffix else "adb")
        if beside.is_file():
            return beside

    for candidate in FALLBACK_ADB_PATHS:
        if candidate.is_file():
            return candidate

    raise DeviceError(
        "adb was not found. Install scrcpy with 'winget install Genymobile.scrcpy', which "
        "includes adb, or set the FORGE_MASTER_ADB environment variable to the full path of "
        "adb.exe."
    )
