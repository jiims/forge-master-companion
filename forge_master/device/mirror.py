from __future__ import annotations

import subprocess

from forge_master.device.tools import DeviceError, locate_scrcpy


class Mirror:
    def __init__(self, serial: str | None = None) -> None:
        self._serial = serial
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        if self.is_running:
            return
        executable = locate_scrcpy()
        if executable is None:
            raise DeviceError(
                "scrcpy was not found. Install it with 'winget install Genymobile.scrcpy' "
                "or set the FORGE_MASTER_SCRCPY environment variable."
            )
        command = [str(executable), "--window-title", "Forge Master", "--max-size", "1024"]
        if self._serial:
            command += ["--serial", self._serial]
        self._process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def stop(self) -> None:
        if self._process is None:
            return
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
        self._process = None
