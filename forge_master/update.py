"""New versions of the app: finds them on GitHub, fetches them, and hands over to ``install``.

A version is a release of the repository, with the Windows build attached as ``...-windows.zip``. While
the repository is private, GitHub only shows it to someone with a key. The player makes that key and
enters it in Settings. It is never part of the app, is kept apart from the other settings so that no bug
report has it, and is never written to the log or shown in an error.

Everything is fetched, checked and unpacked while the app goes on. ``install`` then only has to swap
folders, for which the app has to be closed.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from forge_master import __version__
from forge_master.domain.files import write_whole

REPOSITORY = "jiims/forge-master-helper"
"""If it gets another name, GitHub passes this one on, as long as no new repository takes it."""
API = "https://api.github.com"
PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
# https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens
KEY_PAGE = (
    "https://github.com/settings/personal-access-tokens/new"
    "?name=Forge%20Master%20Companion%20updates&expires_in=366&contents=read"
)
PACKAGE = "-windows.zip"
ROOT = "ForgeMaster"
"""The folder that everything in the package is in."""
FOLDER = "update"
"""In the folder of the app, so that putting it in place is a matter of renaming."""
KEY_NAME = "update.key"
LOG_NAME = "update.log"
TIMEOUT = 20
CHUNK = 1 << 18
# The package, what is in it, and some to spare.
SPACE = 6
NEEDED = ("python/pythonw.exe", "forge_master/__main__.py", "forge_master/install.py", "ForgeMaster.bat")
UPDATED, NOT_UPDATED = "--updated", "--update-failed"


class UpdateError(Exception):
    """``key`` is that of a translation."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


class Cancelled(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    page: str
    package: str
    """Where the API has the package."""
    size: int
    digest: str
    """Of the package, by SHA-256."""


def numbers(version: str) -> tuple[int, ...]:
    """1.10 comes after 1.9, and 1.2.0 is the same as 1.2. Empty if it is no version."""
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    parts = [int(part) for part in found[1].split(".")] if found else []
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return tuple(parts)


def is_newer(version: str, than: str = __version__) -> bool:
    return numbers(version) > numbers(than)


def is_key(text: str) -> bool:
    return re.fullmatch(r"\w{20,300}", text, re.ASCII) is not None


def latest(key: str = "") -> Release | None:
    """The newest one that has a package, or None. Raises ``UpdateError``."""
    answer = _ask(f"{API}/repos/{REPOSITORY}/releases/latest", key, "application/vnd.github+json")
    try:
        found = answer.json()
        for asset in found["assets"]:
            digest = str(asset.get("digest") or "")
            # While it is being uploaded it has no digest yet.
            if asset["name"].endswith(PACKAGE) and digest.startswith("sha256:") and numbers(found["tag_name"]):
                return Release(
                    found["tag_name"].strip().removeprefix("v"), str(found["html_url"]), str(asset["url"]),
                    int(asset["size"]), digest.removeprefix("sha256:"),
                )
    except (ValueError, KeyError, TypeError, AttributeError):
        raise UpdateError("update_refused") from None
    finally:
        answer.close()
    return None


def _ask(address: str, key: str, accept: str) -> Any:
    import requests  # as in discord.py

    headers = {"Accept": accept, "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "ForgeMasterCompanion"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        # GitHub passes on to where the file is. The key does not go along to another server.
        answer = requests.get(address, headers=headers, timeout=TIMEOUT, stream=True)
    except requests.RequestException:
        raise UpdateError("update_no_connection") from None
    if answer.ok:
        return answer
    answer.close()
    if answer.status_code == 429 or answer.headers.get("X-RateLimit-Remaining") == "0":
        raise UpdateError("update_busy")
    if answer.status_code in (401, 403, 404):  # 404 is also what a private repository answers to a stranger
        raise UpdateError("update_bad_key" if key else "update_need_key")
    raise UpdateError("update_refused")


def can_install(application: Path) -> bool:
    """Only the Windows build can be replaced, and only where the player may write."""
    if sys.platform != "win32" or Path(sys.executable).resolve().parent != application / "python":
        return False
    from forge_master.paths import _is_writable

    return _is_writable(application)


def fetch(
    release: Release, key: str, application: Path, progress: Callable[[int], None], stopped: Callable[[], bool],
) -> None:
    """Leaves the new version ready in ``application/update``. ``progress`` gets the percentage.

    Raises ``UpdateError`` or ``Cancelled``, and then leaves nothing behind.
    """
    folder = application / FOLDER
    try:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < SPACE * release.size:
            raise UpdateError("update_disk_full")
        package = folder / "package.zip"
        _download(release, key, package, progress, stopped)
        _unpack(package, folder / "new", release.version, stopped)
        package.unlink()
        _make_runner(folder)
    except BaseException as error:
        shutil.rmtree(folder, ignore_errors=True)
        if isinstance(error, (OSError, shutil.Error)):
            raise UpdateError("update_no_write") from None
        raise


def _download(
    release: Release, key: str, path: Path, progress: Callable[[int], None], stopped: Callable[[], bool],
) -> None:
    import requests

    answer = _ask(release.package, key, "application/octet-stream")
    found, size, shown = hashlib.sha256(), 0, -1
    try:
        with open(path, "wb") as file:
            for chunk in answer.iter_content(CHUNK):
                if stopped():
                    raise Cancelled
                size += len(chunk)
                if size > release.size:
                    break
                file.write(chunk)
                found.update(chunk)
                percent = 100 * size // release.size
                if percent != shown:
                    shown = percent
                    progress(percent)
    except requests.RequestException:
        raise UpdateError("update_no_connection") from None
    finally:
        answer.close()
    if size != release.size or found.hexdigest() != release.digest:
        raise UpdateError("update_broken")


def _unpack(package: Path, new: Path, version: str, stopped: Callable[[], bool]) -> None:
    try:
        with zipfile.ZipFile(package) as archive:
            for entry in archive.infolist():
                if stopped():
                    raise Cancelled
                parts = PurePosixPath(entry.filename).parts
                if parts[:1] != (ROOT,) or ".." in parts or "\\" in entry.filename or ":" in entry.filename:
                    raise UpdateError("update_broken")
                if entry.is_dir():
                    continue
                target = new.joinpath(*parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, open(target, "wb") as copy:
                    shutil.copyfileobj(source, copy, CHUNK)
    except (zipfile.BadZipFile, EOFError):
        raise UpdateError("update_broken") from None
    if not all((new / name).is_file() for name in NEEDED):
        raise UpdateError("update_broken")
    # Otherwise it would be found to be newer again and again.
    said = re.search(r'__version__ = "([^"]+)"', (new / "forge_master/__init__.py").read_text("utf-8"))
    if said is None or numbers(said[1]) != numbers(version):
        raise UpdateError("update_broken")


def _make_runner(folder: Path) -> None:
    """A Python of its own to put things in place with: a folder that a program runs from cannot be moved."""
    new, run = folder / "new", folder / "run"
    packages = new / "python/Lib"

    def spare(directory: str, names: list[str]) -> list[str]:
        return ["site-packages"] if Path(directory) == packages and "site-packages" in names else []

    shutil.copytree(new / "python", run / "python", ignore=spare)
    (run / "forge_master").mkdir()
    for name in ("__init__.py", "install.py"):
        shutil.copy2(new / "forge_master" / name, run / "forge_master" / name)


def hand_over(application: Path, storage: Path) -> None:
    """Starts what waits for this app to close, puts the new version in place and opens it. Raises OSError."""
    subprocess.Popen(  # noqa: S603
        [
            str(application / FOLDER / "run/python/pythonw.exe"), "-m", "forge_master.install",
            str(application), str(storage / LOG_NAME), str(os.getpid()),
        ],
        cwd=application, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def clean_up(application: Path, tries: int = 20, pause: float = 1.0) -> None:
    """What an update leaves behind, the version of before among it.

    Windows does not rename a folder that a program runs from, so nothing is taken away from an
    ``install`` that is still at it.
    """
    folder, done = application / FOLDER, application / f"{FOLDER}.done"
    for _ in range(tries):
        shutil.rmtree(done, ignore_errors=True)
        if not folder.exists() and not done.exists():
            return
        try:
            if not done.exists():
                folder.rename(done)
                continue
        except OSError:
            pass
        time.sleep(pause)


def load_key(storage: Path) -> str:
    try:
        kept = base64.b64decode((storage / KEY_NAME).read_text("ascii"), validate=True)
        key = _guard(kept, False).decode("ascii")
    except (OSError, ValueError):
        return ""
    return key if is_key(key) else ""


def save_key(storage: Path, key: str) -> None:
    """Raises OSError. An empty one takes away what was there."""
    if not key:
        (storage / KEY_NAME).unlink(missing_ok=True)
        return
    write_whole(storage / KEY_NAME, base64.b64encode(_guard(key.encode("ascii"), True)).decode("ascii"))


def _guard(data: bytes, close: bool) -> bytes:
    """So that only this Windows account can read it. Elsewhere it stays as it is."""
    if sys.platform != "win32":
        return data
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt, kernel = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    ask = crypt.CryptProtectData if close else crypt.CryptUnprotectData
    given = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    made = Blob()
    no_window = 0x1
    if not ask(ctypes.byref(given), None, None, None, None, no_window, ctypes.byref(made)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(made.data, made.size)
    finally:
        kernel.LocalFree(made.data)
