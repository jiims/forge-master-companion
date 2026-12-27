from __future__ import annotations

from pathlib import Path

import pytest

from forge_master.device import tools
from forge_master.device.tools import DeviceError, locate_adb, locate_scrcpy


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.delenv("FORGE_MASTER_ADB", raising=False)
    monkeypatch.delenv("FORGE_MASTER_SCRCPY", raising=False)
    monkeypatch.setattr(tools.shutil, "which", lambda name: None)
    monkeypatch.setattr(tools, "bundled_directory", lambda: tmp_path / "missing")
    monkeypatch.setattr(tools, "winget_packages", lambda: None)
    monkeypatch.setattr(tools, "FALLBACK_ADB_PATHS", ())


def test_adb_is_found_beside_scrcpy(monkeypatch, tmp_path):
    scrcpy = tmp_path / "scrcpy.exe"
    scrcpy.write_bytes(b"")
    adb = tmp_path / "adb.exe"
    adb.write_bytes(b"")
    monkeypatch.setattr(tools, "locate_scrcpy", lambda: scrcpy)
    assert locate_adb() == adb


def test_missing_adb_explains_how_to_install_it(monkeypatch):
    monkeypatch.setattr(tools, "locate_scrcpy", lambda: None)
    with pytest.raises(DeviceError, match="scrcpy"):
        locate_adb()


def test_the_environment_override_wins(monkeypatch, tmp_path):
    adb = tmp_path / "custom-adb.exe"
    adb.write_bytes(b"")
    monkeypatch.setenv("FORGE_MASTER_ADB", str(adb))
    assert locate_adb() == adb


def test_scrcpy_is_found_in_the_winget_packages_folder(monkeypatch, tmp_path):
    package = tmp_path / "Genymobile.scrcpy" / "scrcpy-win64"
    package.mkdir(parents=True)
    (package / "scrcpy.exe").write_bytes(b"")
    monkeypatch.setattr(tools, "winget_packages", lambda: tmp_path)
    assert locate_scrcpy() == package / "scrcpy.exe"


def test_missing_scrcpy_is_not_an_error(monkeypatch):
    assert locate_scrcpy() is None
