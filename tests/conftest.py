from __future__ import annotations

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def apart_from_the_real_app(tmp_path_factory, monkeypatch):
    """The app ends itself if a worker does not stop in time. That would end the tests as well."""
    if "forge_master.ui.app" in sys.modules:
        module, folder = sys.modules["forge_master.ui.app"], tmp_path_factory.mktemp("app")
        monkeypatch.setattr(module, "CLOSE_WAIT_MS", 60_000)
        monkeypatch.setattr(module, "LOG_PATH", folder / "session.log")
        monkeypatch.setattr(module, "STORAGE_DIRECTORY", folder)
        monkeypatch.setattr(module, "BUGS_DIRECTORY", folder / "bug reports")
        monkeypatch.setattr(module, "show_file", lambda path: None)


@pytest.fixture
def window(tmp_path, monkeypatch):
    """The app without a phone, with its files in a folder of the test."""
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from forge_master.ui import app as app_module

    class NoPhone:
        def list_devices(self):
            return []

        def connect_emulators(self):
            pass

        def has_unauthorised_device(self):
            return False

    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(app_module, "PROFILE_PATH", tmp_path / "profile.json")
    monkeypatch.setattr(app_module, "PROGRESS_PATH", tmp_path / "progress.json")
    monkeypatch.setattr(app_module, "AdbClient", NoPhone)
    made = app_module.MainWindow()
    yield made
    made.close()
    application.processEvents()
