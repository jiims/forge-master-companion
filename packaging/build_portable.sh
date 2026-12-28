#!/usr/bin/env bash
# Assembles a portable Windows x64 build of ForgeMaster on Linux.
#
#   packaging/build_portable.sh <output-dir>
#
# Writes <output-dir>/ForgeMaster/ and <output-dir>/ForgeMaster-windows-x64.zip.
# The runtime (Python, wheels, adb) is built once and cached; the app and launchers are copied
# from the working tree on every run. Needs python3 with pip, curl and network on the first run, and
# gcc-mingw-w64-x86-64-win32 for ForgeMaster.exe.
set -euo pipefail

PYTHON_VERSION=3.13.17
PYTHON_SHA256=dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5
PEFILE_VERSION=2024.8.26

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(dirname "$here")"
cache="${FORGE_CACHE:-/root/work/cache}"
[ $# -eq 1 ] || { echo "usage: $0 <output-dir>" >&2; exit 2; }
out="$(realpath -m "$1")"
case "$out/" in "$repo"/*) echo "The output directory must be outside the repository." >&2; exit 2;; esac
mkdir -p "$out" "$cache"

lock="$here/requirements-windows.lock"
key="$(cat "$here/build_portable.sh" "$here/bundle.py" "$lock" "$here"/licenses/* | sha256sum | cut -c1-16)"
runtime="$cache/runtime-$key"

if [ ! -f "$runtime/runtime.zip" ]; then
    nupkg="$cache/python-$PYTHON_VERSION.nupkg"
    if [ ! -f "$nupkg" ]; then
        echo "Downloading Python $PYTHON_VERSION for Windows"
        curl -fsSL --retry 3 -o "$nupkg.part" \
            "https://api.nuget.org/v3-flatcontainer/python/$PYTHON_VERSION/python.$PYTHON_VERSION.nupkg"
        mv "$nupkg.part" "$nupkg"
    fi
    echo "$PYTHON_SHA256  $nupkg" | sha256sum --check --quiet

    wheels="$cache/wheels-$(sha256sum "$lock" | cut -c1-16)"
    if [ ! -d "$wheels" ]; then
        echo "Downloading Windows wheels"
        rm -rf "$wheels.part"
        python3 -m pip download --quiet --disable-pip-version-check --cache-dir "$cache/pip" \
            --no-deps --require-hashes --only-binary=:all: --platform win_amd64 \
            --python-version 3.13 --implementation cp -d "$wheels.part" -r "$lock"
        mv "$wheels.part" "$wheels"
    fi
    pefile="$cache/pefile-$PEFILE_VERSION"
    if [ ! -d "$pefile" ]; then
        python3 -m pip install --quiet --disable-pip-version-check --root-user-action=ignore \
            --target "$pefile.part" "pefile==$PEFILE_VERSION"
        mv "$pefile.part" "$pefile"
    fi

    echo "Assembling the runtime"
    rm -rf "$runtime.part"
    PYTHONPATH="$pefile" python3 "$here/bundle.py" runtime \
        --nupkg "$nupkg" --wheels "$wheels" --licenses "$here/licenses" --dest "$runtime.part"
    rm -rf "$runtime"
    mv "$runtime.part" "$runtime"
fi

starter="$(mktemp -d)"
trap 'rm -rf "$starter"' EXIT
"$here/starter/build.sh" "$starter/ForgeMaster.exe"
python3 "$here/bundle.py" app --runtime "$runtime" --repo "$repo" \
    --launcher "$here/launcher" --starter "$starter/ForgeMaster.exe" --out "$out"
