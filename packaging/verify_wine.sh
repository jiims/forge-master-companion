#!/usr/bin/env bash
# Runs a built zip under Wine, with no network, from a path that contains spaces.
#
#   packaging/verify_wine.sh <ForgeMaster-windows-x64.zip>
#
# Needs: apt install wine wine64 wine32:i386 xvfb gcc-mingw-w64-x86-64-win32 (wine32 only for the 32-bit adb.exe).
# Wine is not Windows: a pass shows the bundle is complete, not that every PC will run it.
set -uo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ $# -eq 1 ] || { echo "usage: $0 <zip>" >&2; exit 2; }
zip="$(realpath "$1")"
if [ -z "${FORGE_VERIFY_INNER:-}" ]; then
    work="$(mktemp -d /tmp/forge-verify.XXXXXX)"
    trap 'rm -rf "$work"' EXIT
    # A private network with only 127.0.0.1, which adb needs: any attempt to download must fail.
    export LOOPBACK_UP='import fcntl, socket, struct
fcntl.ioctl(socket.socket(), 0x8914, struct.pack("16sH14x", b"lo", 0x49))'
    # Wine 9.0 on Ubuntu aborts when the runtime directory is missing.
    mkdir -p -m 700 "$work/run"
    FORGE_VERIFY_INNER="$work" XDG_RUNTIME_DIR="$work/run" \
        unshare -n bash -c 'python3 -c "$LOOPBACK_UP"; exec xvfb-run -a -s "-screen 0 1280x900x24" "$@"' \
        verify "$here/verify_wine.sh" "$zip"
    exit $?
fi

work="$FORGE_VERIFY_INNER"
export WINEPREFIX="${FORGE_WINEPREFIX:-/root/work/wineprefix}"
# "n" forbids Wine's own C++ runtime, so a missing DLL shows up here as it would on a clean PC.
crt="msvcp140,msvcp140_1,msvcp140_2,vcruntime140,vcruntime140_1,concrt140=n"
export WINEDEBUG="${WINEDEBUG:--all}" WINEDLLOVERRIDES="mscoree,mshtml,winedbg.exe=d;$crt"
[ -d "$WINEPREFIX/drive_c" ] || WINEDLLOVERRIDES="mscoree,mshtml=d" wine wineboot -i >/dev/null 2>&1

place="$work/My Games (test)"
mkdir -p "$place"
unzip -q "$zip" -d "$place"
root="$place/ForgeMaster"
PYTHONPATH="$(ls -d "${FORGE_CACHE:-/root/work/cache}"/pefile-* | tail -1)" \
    python3 "$here/wine_shims.py" "$root" "$WINEPREFIX" || exit 1
cp "$here/verify_bundle.py" "$work/"
cp "$(dirname "$here")/captures/en_screen_item_popup.jpg" "$work/popup.jpg"
cd "$work" || exit 1
failed=0
step() { local name="$1"; shift; echo "== $name"; if timeout 180 "$@"; then echo "-- ok"; else echo "-- FAILED ($?)"; failed=1; fi; }

step "imports" wine "$root/python/python.exe" verify_bundle.py imports
step "OCR on the item popup" wine "$root/python/python.exe" verify_bundle.py ocr popup.jpg
step "OCR under pythonw (no console)" wine "$root/python/pythonw.exe" verify_bundle.py ocr popup.jpg pythonw.txt
cat pythonw.txt 2>/dev/null; echo
step "battle engine" wine "$root/python/python.exe" verify_bundle.py battles
step "use of memory" wine "$root/python/python.exe" verify_bundle.py memory
step "adb.exe version" wine "$root/platform-tools/adb.exe" version
step "app selftest" wine "$root/python/python.exe" -m forge_master --selftest
step "main window" wine "$root/python/python.exe" verify_bundle.py window "${FORGE_SCREENSHOT:-window.png}"
# A launcher, given --selftest, must leave the app's selftest.log beside it. Called through a small
# batch file, which quotes the way Explorer does, with a pipe as stdin for the final "pause".
launch() {
    rm -f "$root/selftest.log"
    # "call" of an .exe waits for it, but not for the app that it opens.
    printf '@echo off\r\ncd /d C:\\\r\ncall "%s\\%s" --selftest\r\n' "$(winepath -w "$root")" "$1" > run.bat
    echo | wine cmd /c run.bat 2>&1 | cat > launch.txt  # Wine breaks on a plain file
    cat launch.txt
    for _ in $(seq 60); do
        [ -s "$root/selftest.log" ] && { [ -z "$2" ] || grep -q "$2" launch.txt; } && return 0
        sleep 1
    done
    return 1
}
export -f launch; export root
step "ForgeMaster.bat" bash -c 'launch ForgeMaster.bat ""'
step "ForgeMaster.exe" bash -c 'launch ForgeMaster.exe ""'
step "ForgeMaster (show errors).bat" \
    bash -c 'launch "ForgeMaster (show errors).bat" "ended with code 0"'
timeout 30 wine "$root/platform-tools/adb.exe" kill-server >/dev/null 2>&1
timeout 30 wineserver -k 2>/dev/null
echo; [ $failed = 0 ] && echo "ALL PASSED" || echo "SOME STEPS FAILED"
exit $failed
