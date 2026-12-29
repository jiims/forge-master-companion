"""New versions: found, fetched, checked, and put in the place of the old one."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
import threading
import time
import zipfile
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from forge_master import install, update
from forge_master.ui import app
from forge_master.update import Release, UpdateError

KEY = "github_pat_" + "a1B2" * 10
FILES = {
    "python/pythonw.exe": "python 9.3", "python/Lib/os.py": "", "python/Lib/site-packages/big.py": "big",
    "platform-tools/adb.exe": "adb 9.3", "forge_master/__init__.py": '__version__ = "9.3"\n',
    "forge_master/__main__.py": "", "forge_master/install.py": "", "ForgeMaster.bat": "9.3", "ForgeMaster.exe": "9.3", "NEW.txt": "new",
}


def package(files=FILES, root="ForgeMaster") -> bytes:
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w") as archive:
        for name, text in files.items():
            archive.writestr(f"{root}/{name}", text)
    return held.getvalue()


class GitHub:
    """Private, as the repository is: without the key it has never heard of it."""

    def __init__(self) -> None:
        self.tag, self.data, self.status, self.digest = "v9.3", package(), 0, None
        self.passed_on: list[str | None] = []
        github = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status, body=b"", **headers):
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/file":  # on another server, as the files of GitHub are
                    github.passed_on.append(self.headers.get("Authorization"))
                    return self.reply(200, github.data)
                if github.status:
                    return self.reply(github.status)
                if self.headers.get("Authorization") != f"Bearer {KEY}":
                    return self.reply(404)
                if self.path == "/asset" and self.headers["Accept"] == "application/octet-stream":
                    return self.reply(302, Location=f"http://localhost:{github.port}/file")
                self.reply(200, json.dumps(github.release()).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_port
        self.address = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def release(self):
        digest = self.digest or f"sha256:{hashlib.sha256(self.data).hexdigest()}"
        asset = {"name": "ForgeMasterCompanion-v9.3-windows.zip", "url": f"{self.address}/asset",
                 "size": len(self.data), "digest": digest}
        return {"tag_name": self.tag, "html_url": "https://github.com/page",
                "assets": [{"name": "notes.txt", "digest": None}, asset]}


@pytest.fixture
def github(monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    made = GitHub()
    monkeypatch.setattr(update, "API", made.address)
    yield made
    made.server.shutdown()
    made.server.server_close()


@pytest.fixture
def home(tmp_path):
    """The folder of version 1.2, with a report of the player in it."""
    folder = tmp_path / "My Games" / "ForgeMaster"
    old = {"python/pythonw.exe": "python 1.2", "python/gone.py": "", "platform-tools/adb.exe": "adb 1.2",
           "forge_master/__init__.py": "1.2", "ForgeMaster.bat": "1.2", "bug reports/mine.zip": "mine"}
    for name, text in old.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


def content(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): path.read_text() for path in folder.rglob("*")
        if path.is_file() and path.relative_to(folder).parts[0] != "update"
    }


def get(home, stopped=lambda: False) -> list[int]:
    seen: list[int] = []
    update.fetch(update.latest(KEY), KEY, home, seen.append, stopped)
    return seen


def test_versions_are_compared_as_numbers() -> None:
    assert update.is_newer("1.10", "1.9") and update.is_newer("v1.2.1", "1.2") and update.is_newer("2", "1.9")
    assert not update.is_newer("1.2.0", "1.2") and not update.is_newer("1.1", "1.2") and not update.is_newer("beta", "1.2")


def test_a_release_is_found_fetched_and_put_in_place(github, home) -> None:
    before = content(home)
    assert get(home)[-1] == 100
    assert content(home) == before, "nothing changes while the app is open"
    assert github.passed_on == [None], "the key stays with GitHub"
    run = home / "update/run"
    assert (run / "python/pythonw.exe").is_file() and not (run / "python/Lib/site-packages").exists()
    install.put_in_place(home, lambda line: None)
    assert content(home) == {**FILES, "bug reports/mine.zip": "mine"}
    update.clean_up(home)
    assert {path.name for path in home.iterdir()} == {name.split("/")[0] for name in FILES} | {"bug reports"}


def test_if_something_is_held_on_to_everything_goes_back(github, home, monkeypatch) -> None:
    get(home)
    before, rename, said = content(home), Path.rename, []

    def held(self, target):
        if self == home / "ForgeMaster.bat":
            raise PermissionError(13, "in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", held)
    monkeypatch.setattr(install, "PAUSE", 0.01)
    with pytest.raises(OSError):
        install.put_in_place(home, said.append, patience=0.1)
    assert content(home) == before and "replaced python" in said


@pytest.mark.parametrize("had_one", [False, True])
@pytest.mark.parametrize("stuck", ["application", "new"])
def test_the_exe_does_not_hold_up_an_update(github, home, monkeypatch, had_one, stuck) -> None:
    if had_one:
        (home / "ForgeMaster.exe").write_text("1.6")
    get(home)
    rename, said = Path.rename, []

    def held(self, target):
        if self == (home if stuck == "application" else home / "update/new") / "ForgeMaster.exe":
            raise PermissionError(13, "in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", held)
    monkeypatch.setattr(install, "PAUSE", 0.01)
    install.put_in_place(home, said.append, patience=0.1)
    after = content(home)
    assert after["ForgeMaster.bat"] == after["platform-tools/adb.exe"].removeprefix("adb ") == "9.3"
    assert after.get("ForgeMaster.exe") == ("1.6" if had_one else "9.3" if stuck == "application" else None)


def test_what_is_let_go_of_in_time_is_waited_for(github, home, monkeypatch) -> None:
    get(home)
    rename, tries, stopped = Path.rename, [], []

    def held(self, target):
        if self == home / "platform-tools":
            tries.append(1)
            if len(tries) < 4:
                raise PermissionError(13, "in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", held)
    monkeypatch.setattr(install, "PAUSE", 0.01)
    monkeypatch.setattr(install, "stop_adb", stopped.append)
    install.put_in_place(home, lambda line: None)
    assert stopped == [home / "platform-tools/adb.exe"] and content(home)["platform-tools/adb.exe"] == "adb 9.3"


@pytest.mark.parametrize("change, problem", [
    ({"digest": "sha256:" + "0" * 64}, "update_broken"),
    ({"data": b"no zip at all"}, "update_broken"),
    ({"data": package(root="Elsewhere")}, "update_broken"),
    ({"data": package({**FILES, "../../evil.txt": ""})}, "update_broken"),
    ({"data": package({**FILES, "forge_master/__init__.py": '__version__ = "1.2"'})}, "update_broken"),
    ({"data": package({"ForgeMaster.bat": ""})}, "update_broken"),
])
def test_a_bad_package_is_thrown_away(github, home, change, problem) -> None:
    for name, value in change.items():
        setattr(github, name, value)
    before = content(home)
    with pytest.raises(UpdateError) as caught:
        get(home)
    assert caught.value.key == problem
    assert content(home) == before and not (home / "update").exists()


def test_it_can_be_cancelled(github, home) -> None:
    with pytest.raises(update.Cancelled):
        get(home, lambda: True)
    assert not (home / "update").exists()


def test_a_full_disk_is_noticed_before_the_download(github, home, monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(update.shutil, "disk_usage", lambda path: SimpleNamespace(free=len(github.data)))
    with pytest.raises(UpdateError) as caught:
        get(home)
    assert caught.value.key == "update_disk_full" and not github.passed_on


@pytest.mark.parametrize("key, status, problem", [
    ("", 0, "update_need_key"), ("wrong" * 10, 0, "update_bad_key"), (KEY, 401, "update_bad_key"),
    (KEY, 429, "update_busy"), (KEY, 500, "update_refused"),
])
def test_what_github_answers_is_told_in_words(github, key, status, problem) -> None:
    github.status = status
    with pytest.raises(UpdateError) as caught:
        update.latest(key)
    assert caught.value.key == problem and problem in app.Translator.__call__.__globals__["STRINGS"]


def test_no_connection(github) -> None:
    github.server.shutdown()
    github.server.server_close()
    with pytest.raises(UpdateError) as caught:
        update.latest(KEY)
    assert caught.value.key == "update_no_connection"
    assert KEY not in str(caught.value)


def test_a_release_without_its_file_is_none_yet(github, monkeypatch) -> None:
    release = github.release()
    release["assets"].pop()
    monkeypatch.setattr(github, "release", lambda: release)
    assert update.latest(KEY) is None


def test_the_key_is_kept_apart_from_the_settings(window, tmp_path) -> None:
    window._settings_page._key.setText(f" {KEY} ")
    window._updater.cancel()
    assert update.load_key(app.STORAGE_DIRECTORY) == KEY == window._updater.key
    window._store_profile()
    assert KEY not in app.PROGRESS_PATH.read_text() and KEY not in json.dumps(window._progress.to_dict())
    assert not window._log.path.exists() or KEY not in window._log.path.read_text()
    window._settings_page._key.setText("half a key")
    assert update.load_key(app.STORAGE_DIRECTORY) == KEY
    window._settings_page._key.setText("")
    assert update.load_key(app.STORAGE_DIRECTORY) == ""


def test_what_puts_it_in_place_needs_no_packages() -> None:
    tree = ast.parse(Path(install.__file__).read_text())
    for node in ast.walk(tree):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
            [node.module] if isinstance(node, ast.ImportFrom) else [])
        assert all(name.split(".")[0] in sys.stdlib_module_names for name in names)


def wait_for(window, state) -> None:
    from PySide6.QtWidgets import QApplication

    until = time.monotonic() + 10
    while window._updater.state != state:
        assert time.monotonic() < until, (window._updater.state, window._updater.problem)
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture
def installed(window, github, home, monkeypatch):
    """The window as it is in the Windows build."""
    handed: list[Path] = []
    window._updater.key, window._updater.can_install, window._updater._application = KEY, True, home
    monkeypatch.setattr(app, "application_directory", lambda: home)
    monkeypatch.setattr(app.update, "hand_over", lambda application, storage: handed.append(application))
    monkeypatch.setattr(window, "close", lambda: handed.append("closed"))
    yield window, handed
    monkeypatch.undo()


def test_one_press_updates_the_app(installed, home) -> None:
    window, handed = installed
    assert window._update_bar.isHidden()
    window._look_for_updates()
    wait_for(window, "found")
    assert not window._update_bar.isHidden() and "Version 9.3 is out" in window._update_text.text()
    assert not handed and not (home / "update").exists(), "nothing is fetched before the player says so"
    window._update_go.click()
    wait_for(window, "ready")
    assert handed == [home, "closed"]


def test_a_bar_shows_how_far_the_download_is(installed) -> None:
    window, _ = installed
    window._updater.look()
    wait_for(window, "found")
    bar = window._update_progress
    assert bar.isHidden()
    release = window._updater.release = replace(window._updater.release, size=117 << 20)
    window._updater._become("fetching", release)
    window._updater._advance(10)
    assert not bar.isHidden() and bar.value() == 10
    assert "10% (12 of 117 MB)" in window._update_text.text()
    assert "10% (12 of 117 MB)" in window._settings_page._update_state.text()
    assert bar.accessibleName() == window._update_text.text()
    window._updater._advance(100)
    assert not bar.isHidden() and bar.value() == 100 and "Unpacking" in window._update_text.text()
    assert "Unpacking" in window._settings_page._update_state.text()
    window._updater.fail("update_broken")
    assert bar.isHidden()


def test_forging_is_not_broken_off(installed, home, monkeypatch) -> None:
    window, handed = installed
    window._updater.look()
    wait_for(window, "found")
    monkeypatch.setattr(window, "_is_free", lambda: False)
    window._update_go.click()
    wait_for(window, "ready")
    assert not handed and window._update_go.text() == "Restart now"
    window._update_go.click()
    assert handed == [home, "closed"]


def test_later_means_later(installed, github) -> None:
    window, _ = installed
    window._updater.look()
    wait_for(window, "found")
    window._update_hide.click()
    assert window._update_bar.isHidden()
    window._updater.look()
    wait_for(window, "found")
    assert window._update_bar.isHidden()
    github.tag = "v9.4"
    window._updater.look()
    wait_for(window, "found")
    assert not window._update_bar.isHidden()


def test_the_newest_version_is_left_alone(installed, github) -> None:
    window, _ = installed
    github.tag = f"v{app.__version__}"
    window._updater.look()
    wait_for(window, "newest")
    assert window._update_bar.isHidden() and "newest version" in window._settings_page._update_state.text()


def test_it_does_not_look_when_switched_off(installed) -> None:
    window, _ = installed
    window._settings_page._find_updates.setChecked(False)
    window._look_for_updates()
    assert window._updater.state == ""


def test_afterwards_the_app_says_how_it_went(window, monkeypatch) -> None:
    monkeypatch.setattr(app.QTimer, "singleShot", lambda *_: None)
    window.begin_updates([update.UPDATED])
    assert "Updated to version" in window._update_text.text() and not window._update_bar.isHidden()
    window._update_hide.click()
    assert window._update_bar.isHidden()
    window.begin_updates([update.NOT_UPDATED])
    assert "still have version" in window._update_text.text()


def test_outside_the_windows_build_there_is_only_the_page(window, monkeypatch) -> None:
    opened = []
    monkeypatch.setattr(app.QDesktopServices, "openUrl", opened.append)
    window._updater._become("found", Release("9.0", "https://github.com/page", "", 1, ""))
    assert window._update_go.text() == "Open the download page"
    window._update_go.click()
    assert [url.toString() for url in opened] == ["https://github.com/page"]
