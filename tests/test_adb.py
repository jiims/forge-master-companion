from __future__ import annotations

import socket
import struct
import threading

import cv2
import numpy as np
import pytest

from forge_master.device.adb import RGBA_8888, AdbClient, _decode_raw

WIDTH, HEIGHT = 4, 3
ORANGE_RGBA = (240, 130, 20, 255)


def payload(
    header: int = 16,
    width: int = WIDTH,
    height: int = HEIGHT,
    pixel_format: int = RGBA_8888,
    pixels: bytes | None = None,
) -> bytes:
    fields = [width, height, pixel_format, 0][: header // 4]
    body = bytes(ORANGE_RGBA) * (width * height) if pixels is None else pixels
    return struct.pack(f"<{len(fields)}I", *fields) + body


def test_a_modern_header_decodes() -> None:
    frame = _decode_raw(payload())
    assert frame is not None
    assert frame.shape == (HEIGHT, WIDTH, 3)


def test_the_older_twelve_byte_header_decodes_too() -> None:
    frame = _decode_raw(payload(header=12))
    assert frame is not None
    assert frame.shape == (HEIGHT, WIDTH, 3)


def test_the_channels_come_out_in_the_order_opencv_expects() -> None:
    """A swap here would turn the red Sell button blue and the bot would tap Equip."""
    red, green, blue, _ = ORANGE_RGBA
    frame = _decode_raw(payload())
    assert frame is not None
    assert tuple(int(value) for value in frame[0, 0]) == (blue, green, red)


@pytest.mark.parametrize(
    ("description", "broken"),
    [
        ("a format that is not RGBA", payload(pixel_format=5)),
        ("a truncated body", payload()[: 16 + 8]),
        ("a body that is too long", payload() + b"\x00" * 4),
        ("nothing at all", b""),
        ("a header and no pixels", payload(pixels=b"")),
    ],
)
def test_anything_unexpected_is_refused_so_the_caller_can_fall_back(
    description: str, broken: bytes
) -> None:
    assert _decode_raw(broken) is None, description


def test_a_full_size_frame_round_trips() -> None:
    width, height = 1080, 2340
    rgba = np.random.default_rng(0).integers(0, 256, (height, width, 4), dtype=np.uint8)
    frame = _decode_raw(struct.pack("<4I", width, height, RGBA_8888, 0) + rgba.tobytes())
    assert frame is not None
    assert np.array_equal(frame, rgba[:, :, [2, 1, 0]])


def test_a_hung_capture_reconnects_and_never_repeats_the_tap(monkeypatch) -> None:
    from forge_master.device import adb

    client, calls = adb.AdbClient(adb_path="adb", serial="127.0.0.1:5555"), []

    def run(arguments, timeout=0, global_command=False):
        calls.append(arguments)
        if len(calls) == 1:
            raise adb.DeviceTimeout("hung")
        return payload()

    monkeypatch.setattr(client, "_run", run)
    monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", "1")  # nobody there
    assert client.tap_and_capture(5, 6).shape == (HEIGHT, WIDTH, 3)
    assert [call[0] for call in calls] == ["exec-out", "disconnect", "connect", "exec-out"]
    assert "tap 5 6" in calls[0][1] and calls[3][1] == "screencap"


class Server:
    """adb's own server, as far as a capture needs it: one reply for each connection."""

    def __init__(self, monkeypatch, replies) -> None:
        self.asked, self._replies = [], list(replies)
        self._socket = socket.create_server(("127.0.0.1", 0))
        monkeypatch.setenv("ANDROID_ADB_SERVER_PORT", str(self._socket.getsockname()[1]))
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        for reply in self._replies:
            connection, _ = self._socket.accept()
            with connection, connection.makefile("rb") as asked:
                for answer in reply:
                    self.asked.append(asked.read(int(asked.read(4), 16)).decode())
                    connection.sendall(answer)


def test_a_capture_asks_the_server_without_starting_adb(monkeypatch) -> None:
    server = Server(monkeypatch, [(b"OKAY", b"OKAY" + payload())] * 2)
    client = AdbClient(adb_path="adb", serial="phone")
    monkeypatch.setattr(client, "_run", lambda *_: pytest.fail("started adb"))
    assert client.tap_and_capture(5, 6).shape == (HEIGHT, WIDTH, 3)
    assert client.screenshot().shape == (HEIGHT, WIDTH, 3)
    assert server.asked == [
        "host:transport:phone", "exec:input tap 5 6; screencap", "host:transport:phone", "exec:screencap",
    ]


def test_a_server_that_does_not_know_the_phone_leaves_it_to_adb(monkeypatch) -> None:
    server = Server(monkeypatch, [(b"FAIL0009not found",)])
    client, calls = AdbClient(adb_path="adb", serial="phone"), []
    monkeypatch.setattr(client, "_run", lambda command, *_: calls.append(command[1]) or payload())
    client.tap_and_capture(5, 6)
    assert server.asked == ["host:transport:phone"] and calls == ["input tap 5 6; screencap"]


def test_a_picture_that_breaks_off_does_not_repeat_the_tap(monkeypatch) -> None:
    whole, half = (b"OKAY", b"OKAY" + payload()), (b"OKAY", b"OKAY" + payload()[:30])
    server = Server(monkeypatch, [whole, half, whole])
    client = AdbClient(adb_path="adb", serial="phone")
    client.screenshot()
    client.tap_and_capture(5, 6)
    assert [a for a in server.asked if a.startswith("exec")] == [
        "exec:screencap", "exec:input tap 5 6; screencap", "exec:screencap",
    ]


def test_a_phone_that_only_makes_png_is_tapped_once(monkeypatch) -> None:
    png = cv2.imencode(".png", np.zeros((HEIGHT, WIDTH, 3), np.uint8))[1].tobytes()
    server = Server(monkeypatch, [(b"OKAY", b"OKAY"), (b"OKAY", b"OKAY" + png)])
    assert AdbClient(adb_path="adb", serial="phone").tap_and_capture(5, 6).shape == (HEIGHT, WIDTH, 3)
    assert server.asked[1::2] == ["exec:input tap 5 6; screencap", "exec:screencap -p"]


def test_several_taps_go_to_the_phone_at_once(monkeypatch) -> None:
    server = Server(monkeypatch, [(b"OKAY", b"OKAY" + payload())])
    client = AdbClient(adb_path="adb", serial="phone")
    assert client.tap_often_and_capture(5, 6, 3, settle=0.2).shape == (HEIGHT, WIDTH, 3)
    assert server.asked[1] == "exec:input tap 5 6; input tap 5 6; input tap 5 6; sleep 0.20; screencap"
