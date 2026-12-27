"""Works around gaps in Ubuntu's Wine 9.0 so that the bundle can be tested there.

    python3 wine_shims.py <bundle-root> <wineprefix>       (needs pefile and mingw-w64)

Only the test machine is changed, never the bundle. Real Windows 10 1809+ has all of this:
* ucrtbase.dll: numpy calls crealf() and friends, which Wine 9.0 has as stubs that abort.
* mscms.dll: Qt calls WcsCreateIccProfile() when a window opens; also an aborting stub.
* icuuc.dll: part of Windows, imported by Qt6Core, absent from Wine. A stand-in whose functions
  all return 0 goes into the prefix's system32.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pefile

WINE = Path("/usr/lib/x86_64-linux-gnu/wine/x86_64-windows")
UCRT = {
    b"crealf": "660f6ec1c3",                # movd xmm0, ecx
    b"cimagf": "488bc148c1e820660f6ec0c3",  # movd xmm0, high half of rcx
    b"cimag": "f20f104108c3",               # movsd xmm0, [rcx+8]
    b"creall": "f20f1001c3",                # movsd xmm0, [rcx]
    b"cimagl": "f20f104108c3",
}
MSCMS = {b"WcsCreateIccProfile": "31c0c3"}   # return NULL: no colour profile


def patch(path, functions):
    image = pefile.PE(str(path))
    exports = {e.name: e.address for e in image.DIRECTORY_ENTRY_EXPORT.symbols if e.name}
    data = bytearray(path.read_bytes())
    for name, code in functions.items():
        offset = image.get_offset_from_rva(exports[name])
        code = bytes.fromhex(code)
        if data[offset:offset + len(code)] == code:
            continue
        if data[offset:offset + 7] == bytes.fromhex("4883ec28488d0d"):  # Wine's stub thunk
            data[offset:offset + len(code)] = code
    image.close()
    if data != path.read_bytes():
        backup = path.with_suffix(".dll.orig")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_bytes(data)
        print("patched", path)


def add_icuuc(bundle, prefix):
    core = pefile.PE(str(bundle / "python/Lib/site-packages/PySide6/Qt6Core.dll"))
    names = [i.name.decode() for e in core.DIRECTORY_ENTRY_IMPORT
             if e.dll.lower() == b"icuuc.dll" for i in e.imports]
    target = prefix / "drive_c/windows/system32/icuuc.dll"
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "icuuc.c"
        source.write_text("".join(
            f"__declspec(dllexport) long long {name}(void) {{ return 0; }}\n" for name in names))
        subprocess.run(["x86_64-w64-mingw32-gcc", "-shared", "-O1", "-o", target, source],
                       check=True)
    print("stand-in icuuc.dll:", " ".join(names))


patch(WINE / "ucrtbase.dll", UCRT)
patch(WINE / "mscms.dll", MSCMS)
add_icuuc(Path(sys.argv[1]), Path(sys.argv[2]))
