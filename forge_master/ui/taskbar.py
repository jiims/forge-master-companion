"""Which program the taskbar of Windows shows the app as, and opens when the app is pinned there.

The app runs in pythonw.exe. Without this, pinning its window would pin a Python that opens nothing.
https://learn.microsoft.com/windows/win32/shell/appids
"""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

APP_ID = "ForgeMaster.Helper"
"""From before the app was renamed. Another one would cut the pins loose that players have."""
STARTER = "ForgeMaster.exe"
NAME = "Forge Master Companion"
"""Of the pin. Without the version, since a pin outlives it."""


def name_process() -> None:
    """Before there is a window. Otherwise the taskbar shows the icon of Python."""
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def name_window(window: int, application: Path) -> bool:
    """Tells the taskbar to open ForgeMaster.exe for this window. Whether it took that."""
    starter = application / STARTER
    if sys.platform != "win32" or not starter.is_file():
        return False
    return _set(window, (
        (2, f'"{starter}"'),  # System.AppUserModel.RelaunchCommand
        (3, f"{starter},0"),  # RelaunchIconResource
        (4, NAME),            # RelaunchDisplayNameResource
        (5, APP_ID),          # ID, last: from then on the taskbar uses the others
    ))


class _Guid(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]


class _Key(ctypes.Structure):
    _fields_ = [("format", _Guid), ("number", ctypes.c_uint32)]


class _Value(ctypes.Structure):
    """A PROPVARIANT with a text in it."""

    _fields_ = [
        ("kind", ctypes.c_uint16), ("reserved", ctypes.c_uint16 * 3),
        ("text", ctypes.c_wchar_p), ("rest", ctypes.c_void_p),
    ]


VT_LPWSTR = 31
RELEASE, SET_VALUE, COMMIT = 2, 6, 7  # places in the table of IPropertyStore
STORE = _Guid(0x886D8EEB, 0x8CF2, 0x4446, (ctypes.c_ubyte * 8)(0x8D, 0x02, 0xCD, 0xBA, 0x1D, 0xBD, 0xCF, 0x99))
FORMAT = _Guid(0x9F4C2855, 0x9F79, 0x4B39, (ctypes.c_ubyte * 8)(0xA8, 0xD0, 0xE1, 0xD4, 0x2D, 0xE1, 0xD5, 0xF3))


def _set(window: int, properties: tuple[tuple[int, str], ...]) -> bool:
    store = ctypes.c_void_p()
    find = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    find.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)]
    if find(window, ctypes.byref(STORE), ctypes.byref(store)) < 0 or not store:
        return False
    table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents

    def call(place: int, *given: object) -> int:
        kinds = [ctypes.c_void_p] * (1 + len(given))
        return ctypes.WINFUNCTYPE(ctypes.c_long, *kinds)(table[place])(store, *given)

    try:
        for number, text in properties:
            key, value = _Key(FORMAT, number), _Value(kind=VT_LPWSTR, text=text)
            if call(SET_VALUE, ctypes.addressof(key), ctypes.addressof(value)) < 0:
                return False
        return call(COMMIT) >= 0
    finally:
        call(RELEASE)
