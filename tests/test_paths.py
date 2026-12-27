from __future__ import annotations

import json
import os
from pathlib import Path

from forge_master import paths


def test_settings_live_in_the_user_folder_whatever_the_version(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    for version in ("fm5", "fm6"):
        monkeypatch.setattr(paths, "application_directory", lambda: tmp_path / version)
        assert paths.storage_directory() == tmp_path / "appdata" / paths.APPLICATION_NAME
        assert paths.reports_directory() == tmp_path / version


def test_a_folder_that_cannot_be_written_to_is_not_used(tmp_path: Path, monkeypatch) -> None:
    app, data = tmp_path / "app", tmp_path / "appdata" / paths.APPLICATION_NAME
    monkeypatch.setattr(paths, "application_directory", lambda: app)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    monkeypatch.setattr(paths, "_is_writable", lambda directory: directory == app)
    assert paths.storage_directory() == app
    monkeypatch.setattr(paths, "_is_writable", lambda directory: directory == data)
    assert paths.reports_directory() == data


def test_the_probe_file_is_not_left_behind(tmp_path: Path) -> None:
    assert paths._is_writable(tmp_path)
    assert list(tmp_path.iterdir()) == []


def write(path: Path, content: object, age: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(content))
    os.utime(path, (1_000_000 - age, 1_000_000 - age))


def test_the_newest_earlier_version_is_carried_over_once(tmp_path: Path) -> None:
    downloads, storage = tmp_path / "Downloads", tmp_path / "data"
    app = downloads / "fm9" / "ForgeMaster"
    app.mkdir(parents=True)
    write(downloads / "fm4/ForgeMaster/profile.json", {"selected_stat_ids": ["old"]}, 90)
    write(downloads / "fm5/ForgeMaster/profile.json", {"selected_stat_ids": ["new"]}, 50)
    write(downloads / "fm3/progress.json", {"tech": {}}, 70)
    write(downloads / "other/profile.json", {"name": "someone else's"}, 0)
    write(downloads / "broken/progress.json", "text", 0)
    assert paths.carry_over(storage, app) == ["profile.json", "progress.json"]
    assert json.loads((storage / "profile.json").read_text()) == {"selected_stat_ids": ["new"]}
    # What is there already is never replaced.
    write(app / "profile.json", {"selected_stat_ids": ["newer"]}, 0)
    assert paths.carry_over(storage, app) == []


def test_there_may_be_nothing_to_carry_over(tmp_path: Path) -> None:
    assert paths.carry_over(tmp_path / "data", tmp_path / "a" / "b") == []
    assert not (tmp_path / "data").exists()
