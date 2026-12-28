"""Steps behind build_portable.sh: assemble the cached Windows runtime, then add the app to it."""

from __future__ import annotations

import argparse
import ast
import compileall
import py_compile
import shutil
import sys
import zipfile
from pathlib import Path

NAME = "ForgeMaster"
SITE = Path("python/Lib/site-packages")
# Explorer cannot extract beyond 260 characters, so leave room for the user's own folder.
LONGEST_PATH = 150

STDLIB_DROP = ("ensurepip", "idlelib", "lib2to3", "site-packages", "test", "tkinter",
               "turtledemo", "turtle.py", "venv", "pydoc_data", "sqlite3")
DLL_DROP = ("sqlite3.dll", "_sqlite3.pyd", "python.cat")

# What the app imports. check_app_imports says when one is missing.
QT_MODULES = ("Core", "Gui", "Widgets", "Svg")
QT_PLUGINS = {
    "iconengines": None,
    "imageformats": {"qgif", "qico", "qjpeg", "qsvg", "qwebp"},
    "platforms": {"qwindows", "qoffscreen"},
    "styles": None,
}
CRT = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll",
       "msvcp140_codecvt_ids.dll", "concrt140.dll")

DROP_GLOBS = (
    "**/*.pyi", "**/*.lib", "**/*.a", "**/*.h", "**/*.hpp", "**/*.pxd", "**/*.pyx",
    "cv2/opencv_videoio_ffmpeg*.dll",
    "numpy/**/tests", "numpy/_core/include", "numpy/f2py", "numpy/_pyinstaller",
    "onnxruntime/datasets", "onnxruntime/quantization", "onnxruntime/tools",
    "onnxruntime/transformers", "onnxruntime/backend",
    # A second copy of what onnxruntime_pybind11_state.pyd holds already, for programs in C.
    "onnxruntime/capi/onnxruntime.dll",
    "adbutils", "adbutils-*",
    "shiboken6/vcamp140.dll", "shiboken6/vccorlib140.dll", "shiboken6/vcomp140.dll",
)
# Files the bundle must never lose: without them the app fails or tries to download something.
REQUIRED = (
    "python/python.exe", "python/pythonw.exe", "python/python313.dll", "python/python3.dll",
    "python/vcruntime140.dll", "python/vcruntime140_1.dll", "python/msvcp140.dll",
    "python/msvcp140_1.dll", "python/msvcp140_2.dll",
    "platform-tools/adb.exe", "platform-tools/AdbWinApi.dll", "platform-tools/AdbWinUsbApi.dll",
    f"{SITE}/PySide6/plugins/platforms/qwindows.dll",
    f"{SITE}/py_mini_racer/mini_racer.dll", f"{SITE}/py_mini_racer/icudtl.dat",
)
WINDOWS_DLLS = set("""
advapi32 authz bcrypt cfgmgr32 comctl32 comdlg32 crypt32 d3d9 d3d11 d3d12 dbghelp dnsapi dwmapi
dwrite dxgi gdi32 icuuc imm32 iphlpapi kernel32 mpr mscms msvcrt ncrypt netapi32 ntdll ole32 oleaut32
powrprof propsys psapi rpcrt4 secur32 setupapi shcore shell32 shlwapi ucrtbase uiautomationcore
user32 userenv uxtheme version winhttp winmm winusb ws2_32 wtsapi32 d2d1 mf mfplat mfreadwrite
""".split())


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    runtime = commands.add_parser("runtime")
    for option in ("nupkg", "wheels", "licenses", "dest"):
        runtime.add_argument(f"--{option}", type=Path, required=True)
    app = commands.add_parser("app")
    for option in ("runtime", "repo", "launcher", "starter", "out"):
        app.add_argument(f"--{option}", type=Path, required=True)
    options = vars(parser.parse_args())
    {"runtime": build_runtime, "app": build_app}[options.pop("command")](**options)


def build_runtime(nupkg: Path, wheels: Path, licenses: Path, dest: Path) -> None:
    root = dest / NAME
    python, site = root / "python", root / SITE
    unpacked = dest / "nupkg"
    with zipfile.ZipFile(nupkg) as archive:
        archive.extractall(unpacked)
    root.mkdir(parents=True)
    shutil.move(unpacked / "tools", python)
    shutil.rmtree(unpacked)
    for name in ("include", "libs", "Scripts", *(f"Lib/{entry}" for entry in STDLIB_DROP),
                 *(f"DLLs/{entry}" for entry in DLL_DROP)):
        remove(python / name)

    site.mkdir(parents=True)
    for wheel in sorted(wheels.glob("*.whl")):
        check_wheel_tag(wheel)
        with zipfile.ZipFile(wheel) as archive:
            archive.extractall(site)
    # Some wheels keep their package in a folder that an installer would empty.
    for data in list(site.glob("*.data")):
        for path in list((data / "purelib").iterdir()):
            shutil.move(path, site / path.name)
        remove(data)

    tools = root / "platform-tools"
    tools.mkdir()
    for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"):
        shutil.copy2(site / "adbutils/binaries" / name, tools / name)
    # onnxruntime ships no C++ runtime. Beside python.exe every extension module finds it.
    for name in CRT:
        if (site / "PySide6" / name).is_file():
            shutil.copy2(site / "PySide6" / name, python / name)

    trim_qt(site / "PySide6")
    # What V8 knows about the languages of the world: 11 MB for Intl, which the battle engine does not
    # use. The file itself has to be there.
    (site / "py_mini_racer/icudtl.dat").write_bytes(b"")
    for pattern in DROP_GLOBS:
        for path in list(site.glob(pattern)):
            remove(path)

    # A ._pth file makes this Python ignore PYTHONPATH, the registry and per-user packages, so a
    # Python already on the PC cannot interfere. ".." is the folder that holds forge_master.
    (python / "python313._pth").write_text("..\nLib\nDLLs\nLib\\site-packages\n", "ascii")

    shutil.copytree(licenses, root / "licenses")
    shutil.copy2(python / "LICENSE.txt", root / "licenses/Python-LICENSE.txt")

    # Unchecked: zip timestamps would otherwise make every .pyc look stale on the user's PC.
    if sys.version_info[:2] == (3, 13):
        compileall.compile_dir(
            python / "Lib", quiet=2, workers=0, stripdir=str(root),
            invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
        )
    else:
        print("note: not Python 3.13, so no .pyc files; the first start on Windows is slower")

    check_runtime(root)
    write_zip(dest / "runtime.zip", root, sorted(files_in(root)), mode="w")


def check_wheel_tag(wheel: Path) -> None:
    interpreter, abi, platform = wheel.stem.split("-")[-3:]
    pure = abi == "none" and platform in ("any", "win_amd64")
    if not pure and not (platform == "win_amd64" and abi in ("cp313", "abi3")):
        sys.exit(f"{wheel.name} is not a Windows x64 wheel for Python 3.13")


def trim_qt(qt: Path) -> None:
    kept = {f"Qt6{name}.dll" for name in QT_MODULES} | {f"Qt{name}.pyd" for name in QT_MODULES}
    kept |= {"pyside6.abi3.dll", "plugins", "translations", *CRT}
    for path in list(qt.iterdir()):
        if path.suffix != ".py" and path.name not in kept:
            remove(path)
    for path in list((qt / "plugins").iterdir()):
        if path.name not in QT_PLUGINS:
            remove(path)
            continue
        wanted = QT_PLUGINS[path.name]
        for plugin in list(path.iterdir()):
            if wanted is not None and plugin.stem not in wanted:
                remove(plugin)


def check_runtime(root: Path) -> None:
    """Static checks: required files, architecture, and that every imported DLL is present."""
    import pefile

    problems = [f"missing: {name}" for name in REQUIRED if not (root / name).is_file()]
    binaries = [p for p in files_in(root) if p.suffix.lower() in (".dll", ".pyd", ".exe")]
    shared = [root / "python", root / "python/DLLs", root / SITE / "PySide6",
              root / SITE / "shiboken6", *(root / SITE).glob("*.libs")]
    available = {folder: {p.name.lower() for p in folder.iterdir()}
                 for folder in {*shared, *(p.parent for p in binaries)}}
    for binary in binaries:
        relative = binary.relative_to(root)
        image = pefile.PE(str(binary), fast_load=True)
        image.parse_data_directories(directories=[
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
            pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
        ])
        # Google only builds the Windows adb as 32-bit, which 64-bit Windows runs as it is.
        expected = 0x14C if relative.parts[0] == "platform-tools" else 0x8664
        if image.FILE_HEADER.Machine != expected:
            problems.append(f"wrong architecture: {relative}")
        entries = [*getattr(image, "DIRECTORY_ENTRY_IMPORT", ()),
                   *getattr(image, "DIRECTORY_ENTRY_DELAY_IMPORT", ())]
        folders = [binary.parent]
        if relative.parts[0] == "python":
            folders += shared
        for entry in entries:
            name = entry.dll.decode().lower()
            if name.startswith(("api-ms-win-", "ext-ms-")):
                continue
            if name.removesuffix(".dll") in WINDOWS_DLLS:
                continue
            if not any(name in available[folder] for folder in folders):
                problems.append(f"{relative} needs {name}, which is not in the bundle")
        image.close()
    if problems:
        sys.exit("The runtime is incomplete:\n  " + "\n  ".join(problems))
    print(f"Checked {len(binaries)} binaries: architecture and DLL imports are fine")


def build_app(runtime: Path, repo: Path, launcher: Path, starter: Path, out: Path) -> None:
    target = out / NAME
    if target.exists() and not (target / "python/pythonw.exe").is_file():
        sys.exit(f"{target} exists and is not an earlier build; move it away first")
    staging = out / f".{NAME}.part"
    remove(staging)
    shutil.copytree(runtime / NAME, staging)
    built_in = set(files_in(staging))

    shutil.copytree(repo / "forge_master", staging / "forge_master",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.log"))
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "NOTICE"):
        if (repo / name).is_file():
            shutil.copy2(repo / name, staging / name)
    for path in launcher.iterdir():
        text = path.read_text("ascii").replace("\r\n", "\n").replace("\n", "\r\n")
        (staging / path.name).write_bytes(text.encode("ascii"))
    shutil.copy2(starter, staging / starter.name)
    check_app_imports(staging)

    added = sorted(set(files_in(staging)) - built_in)
    longest = max((len(str(p.relative_to(staging))) for p in files_in(staging)))
    if longest > LONGEST_PATH:
        sys.exit(f"A path inside the bundle is {longest} characters long; Windows may not unzip it")

    archive = out / f"{NAME}-windows-x64.zip"
    partial = out / f".{archive.name}.part"
    shutil.copyfile(runtime / "runtime.zip", partial)
    write_zip(partial, staging, added, mode="a")
    remove(target)
    staging.rename(target)
    partial.replace(archive)
    size = sum(p.stat().st_size for p in files_in(target))
    print(f"{target}  {size / 1e6:.0f} MB unpacked")
    print(f"{archive}  {archive.stat().st_size / 1e6:.0f} MB")


def check_app_imports(root: Path) -> None:
    """Fails on a syntax error, or on an import that is not in the bundle."""
    site, problems = root / SITE, []
    for source in sorted((root / "forge_master").rglob("*.py")):
        for node in ast.walk(ast.parse(source.read_text("utf-8"), str(source))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and not node.level:
                names = [node.module or ""]
                if node.module == "PySide6":
                    names = [f"PySide6.{alias.name}" for alias in node.names]
            else:
                continue
            for name in names:
                top, _, rest = name.partition(".")
                if top == "forge_master" or top in sys.stdlib_module_names:
                    continue
                present = (site / top).is_dir() or any(site.glob(f"{top}.*"))
                if top == "PySide6" and rest:
                    present = (site / "PySide6" / f"{rest.split('.')[0]}.pyd").is_file()
                if not present:
                    problems.append(f"{source.relative_to(root)}:{node.lineno} imports {name}")
    if problems:
        sys.exit("Not in the bundle (see QT_MODULES in bundle.py and requirements-windows.lock):\n  "
                 + "\n  ".join(problems))


def write_zip(archive: Path, root: Path, files: list[Path], mode: str) -> None:
    with zipfile.ZipFile(archive, mode, zipfile.ZIP_DEFLATED, compresslevel=9) as output:
        for path in files:
            output.write(path, f"{NAME}/{path.relative_to(root).as_posix()}")


def files_in(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file()]


def remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
