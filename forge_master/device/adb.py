from __future__ import annotations

import os
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from forge_master import memory
from forge_master.device.blackbox import BLACK_BOX
from forge_master.device.tools import DeviceError, locate_adb
from forge_master.device.whereabouts import Whereabouts

DEFAULT_TIMEOUT = 20.0
# A screen takes a second or two. A connection that hangs for longer does not recover by itself.
CAPTURE_TIMEOUT = 10.0
# screencap's uncompressed reply is a header then rows of RGBA. Android 10 added a colour
# space field to that header, so both lengths are in circulation.
RAW_HEADER_SIZES = (16, 12)
RGBA_8888 = 1
# Where the usual Windows emulators listen: BlueStacks and LDPlayer, their second and third
# instances, Nox, MuMu 12 and older MuMu.
EMULATOR_PORTS = (5555, 5557, 5565, 5575, 62001, 62025, 16384, 16416, 7555)
PROBE_TIMEOUT = 0.15
SERVER_PORT = 5037
SERVER_TRIES = 3
CHUNK = 1 << 20
NO_MEMORY = "This computer has no memory left, so adb.exe could not start."

__all__ = ["AdbClient", "Device", "DeviceError", "locate_adb"]


class DeviceTimeout(DeviceError):
    """adb did not answer in time. Whether the command was carried out is unknown."""


class DeviceShortOfMemory(DeviceError, memory.MemoryShort):
    """Windows had no memory left to start adb with."""


@dataclass(frozen=True, slots=True)
class Device:
    serial: str
    model: str

    @property
    def label(self) -> str:
        return f"{self.model} ({self.serial})" if self.model else self.serial


class AdbClient:
    def __init__(self, adb_path: Path | None = None, serial: str | None = None) -> None:
        self._adb = adb_path or locate_adb()
        self._serial = serial
        self.whereabouts = Whereabouts()
        self._raw_capture = True
        self._raw_works = False
        self._server_tries = SERVER_TRIES

    @property
    def serial(self) -> str | None:
        return self._serial

    def bind(self, serial: str) -> None:
        if serial != self._serial:
            self.whereabouts = Whereabouts()
        self._serial = serial

    def list_devices(self) -> list[Device]:
        output = self._run(["devices", "-l"], global_command=True).decode("utf-8", "replace")
        devices: list[Device] = []
        for line in output.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 2 or parts[1] != "device":
                continue
            model = ""
            for token in parts[2:]:
                if token.startswith("model:"):
                    model = token.removeprefix("model:").replace("_", " ")
            devices.append(Device(parts[0], model))
        return devices

    def has_unauthorised_device(self) -> bool:
        output = self._run(["devices"], global_command=True).decode("utf-8", "replace")
        return any(line.split()[1:2] == ["unauthorized"] for line in output.splitlines()[1:])

    def connect(self, address: str) -> None:
        """Reach a phone over Wi-Fi, or an emulator, at host:port."""
        output = self._run(["connect", address], global_command=True).decode("utf-8", "replace")
        # adb reports a failed connection on stdout and exits with 0 all the same.
        if "connected to" not in output:
            raise DeviceError(output.strip() or f"Could not connect to {address}.")

    def connect_emulators(self) -> None:
        """Attach emulators running on this computer, which adb does not always do by itself."""
        for port in EMULATOR_PORTS:
            if not _is_listening(port):
                continue
            try:
                self.connect(f"127.0.0.1:{port}")
            except DeviceError:
                continue

    def ensure_device(self) -> Device:
        devices = self.list_devices()
        if not devices:
            raise DeviceError(
                "No authorised Android device found. Enable USB debugging, connect the phone "
                "and accept the confirmation dialog on the device."
            )
        if self._serial is None:
            self._serial = devices[0].serial
        for device in devices:
            if device.serial == self._serial:
                return device
        raise DeviceError(f"Device {self._serial!r} is no longer connected.")

    def screen_size(self) -> tuple[int, int]:
        output = self._run(["shell", "wm", "size"]).decode("utf-8", "replace")
        for line in reversed(output.splitlines()):
            if "x" in line and ":" in line:
                width, _, height = line.split(":")[-1].strip().partition("x")
                return int(width), int(height)
        raise DeviceError("Could not read the device screen size.")

    def screenshot(self) -> np.ndarray:
        return self._capture("")

    def tap_and_capture(self, x: int, y: int, settle: float = 0.0) -> np.ndarray:
        """Tap, then bring back the screen that tap produced, in a single adb call.

        Every adb invocation costs a process launch and a connection handshake, and the
        screenshot that follows a tap is the slowest thing the bot does. Running both on the
        device in one command pays for that once instead of twice, and the capture itself is
        long enough to double as the pause the interface needs to catch up — so the loop no
        longer has to sleep on a guess before looking again.
        """
        BLACK_BOX.did(f"tap {int(x)} {int(y)}")
        command = f"input tap {int(x)} {int(y)}"
        if settle > 0:
            command += f"; sleep {settle:.2f}"
        return self._capture(f"{command}; ")

    def tap_often_and_capture(self, x: int, y: int, times: int, settle: float = 0.0) -> np.ndarray:
        """The same place several times, with one picture after the last."""
        BLACK_BOX.did(f"tap {int(x)} {int(y)}, {times} times")
        taps = "; ".join([f"input tap {int(x)} {int(y)}"] * times)
        return self._capture(f"{taps}; sleep {settle:.2f}; ")

    def swipe_and_capture(
        self, start: tuple[int, int], end: tuple[int, int], milliseconds: int, settle: float = 0.0
    ) -> np.ndarray:
        numbers = " ".join(str(int(number)) for number in (*start, *end, milliseconds))
        BLACK_BOX.did(f"swipe {numbers}")
        return self._capture(f"input swipe {numbers}; sleep {settle:.2f}; ")

    def _capture(self, prelude: str) -> np.ndarray:
        """Bring back the screen, uncompressed if the phone will do it.

        Asked for a PNG, the phone spends over a second compressing a busy game frame. Asked
        for the raw framebuffer it spends none, and the extra megabytes over the cable cost far
        less than the compression did. A phone whose raw reply is not plainly RGBA rows only
        gets asked once; after that it is PNG for the rest of the session.
        """
        try:
            frame = self._capture_once(prelude)
        except DeviceTimeout as error:
            # Emulators do this now and then. The tap may have arrived, so it is not repeated:
            # whoever asked for it looks at the screen and finds out.
            BLACK_BOX.did(f"no picture: {error}")
            self._reconnect()
            frame = self._capture_once("")
        except DeviceShortOfMemory:
            raise
        except DeviceError as error:
            # An emulator that was closed and opened again is only found if somebody asks for it.
            # Whether the tap went anywhere is unknown here as well.
            if self._serial is None or ":" not in self._serial:
                raise
            BLACK_BOX.did(f"no picture: {error}")
            self._reconnect()
            frame = self._capture_once("")
        BLACK_BOX.saw(frame)
        return frame

    def _reconnect(self) -> None:
        """A fresh connection to a phone at host:port. A cable has nothing to renew."""
        if self._serial is None or ":" not in self._serial:
            return
        for command in ("disconnect", "connect"):
            try:
                self._run([command, self._serial], timeout=CAPTURE_TIMEOUT, global_command=True)
            except DeviceError:
                continue

    def _capture_once(self, prelude: str) -> np.ndarray:
        if self._raw_capture:
            frame = _decode_raw(self._exec_out(f"{prelude}screencap"))
            if frame is not None:
                self._raw_works = True
                return frame
            if self._raw_works:
                raise DeviceTimeout("The connection broke off in the middle of a picture.")
            self._raw_capture = False
            prelude = ""  # that part has been carried out
        return _decode_png(self._exec_out(f"{prelude}screencap -p"))

    def _exec_out(self, command: str) -> bytes:
        """What `adb exec-out` does, without starting a program for it.

        adb itself only passes the command on to the server it keeps running. Starting it takes
        Windows longer than some phones need for the whole picture.
        """
        if self._server_tries and self._serial:
            try:
                connection = _open_exec(self._serial, command)
            except OSError:
                # Nothing has been sent to the phone. The program starts a server if there is
                # none, so the next time may work, but every failure costs up to a second.
                self._server_tries -= 1
            else:
                return _read_all(connection)
        return self._run(["exec-out", command], CAPTURE_TIMEOUT)

    def _run(
        self,
        arguments: list[str],
        timeout: float = DEFAULT_TIMEOUT,
        global_command: bool = False,
    ) -> bytes:
        command = [str(self._adb)]
        if not global_command and self._serial:
            command += ["-s", self._serial]
        command += arguments

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=_creation_flags(),
            )
        except FileNotFoundError as error:
            raise DeviceError(f"Could not execute {self._adb}.") from error
        except subprocess.TimeoutExpired as error:
            raise DeviceTimeout(f"adb {' '.join(arguments)} timed out.") from error
        except OSError as error:
            if memory.is_short(error):
                raise DeviceShortOfMemory(NO_MEMORY) from error
            raise DeviceError(f"Could not execute {self._adb}: {error}") from error

        if memory.ended_for_lack(completed.returncode):
            raise DeviceShortOfMemory(NO_MEMORY)
        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", "replace").strip()
            raise DeviceError(f"adb {' '.join(arguments)} failed: {message or 'unknown error'}")
        return completed.stdout


def _decode_png(payload: bytes) -> np.ndarray:
    frame = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise DeviceError("Received an unreadable screenshot from the device.")
    return frame


def _decode_raw(payload: bytes) -> np.ndarray | None:
    """The uncompressed reply, or None for anything that is not exactly that.

    The pixels have to fill the frame the header describes, to the byte, in the one format
    worth reading. That turns every realistic bad reply — an error on stdout, a closed pipe, a
    device that answers in some other format — into a fall back to PNG rather than a picture
    that is subtly wrong. The one thing it cannot tell apart is a reply short by exactly the
    four bytes that separate the two header layouts, which no device produces.
    """
    for header in RAW_HEADER_SIZES:
        if len(payload) < header:
            continue
        width, height, pixel_format = struct.unpack_from("<III", payload)
        if pixel_format != RGBA_8888 or not width or not height:
            return None
        if width * height * 4 != len(payload) - header:
            continue
        pixels = np.frombuffer(payload, dtype=np.uint8, offset=header)
        return cv2.cvtColor(pixels.reshape(height, width, 4), cv2.COLOR_RGBA2BGR)
    return None


def _open_exec(serial: str, command: str) -> socket.socket:
    """A connection on which the output of the command arrives. OSError if it did not start."""
    port = int(os.environ.get("ANDROID_ADB_SERVER_PORT") or SERVER_PORT)
    connection = socket.create_connection(("127.0.0.1", port), 1.0)
    try:
        connection.settimeout(CAPTURE_TIMEOUT)
        _request(connection, f"host:transport:{serial}")
    except (OSError, ValueError) as error:
        connection.close()
        raise OSError(str(error)) from error
    try:
        _request(connection, f"exec:{command}")
    except OSError as error:
        # From here on the tap in the command may have arrived, so it must not be sent again.
        connection.close()
        raise DeviceTimeout(f"adb exec-out did not start: {error}") from error
    return connection


def _request(connection: socket.socket, service: str) -> None:
    payload = service.encode("utf-8")
    connection.sendall(b"%04x" % len(payload) + payload)
    answer = b""
    while len(answer) < 4:
        part = connection.recv(4 - len(answer))
        if not part:
            break
        answer += part
    if answer != b"OKAY":
        raise ConnectionError(f"adb server refused {service!r}")


def _read_all(connection: socket.socket) -> bytes:
    """Everything until the phone hangs up, within the time a capture may take."""
    deadline = time.monotonic() + CAPTURE_TIMEOUT
    parts = []
    with connection:
        try:
            while part := connection.recv(CHUNK):
                parts.append(part)
                connection.settimeout(max(0.01, deadline - time.monotonic()))
        except OSError as error:
            raise DeviceTimeout("adb exec-out screencap timed out.") from error
    return b"".join(parts)


def _is_listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), PROBE_TIMEOUT):
            return True
    except OSError:
        return False


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)
