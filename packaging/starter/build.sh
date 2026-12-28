#!/usr/bin/env bash
# Compiles ForgeMaster.exe, the small program that opens the app.
#
#   packaging/starter/build.sh <ForgeMaster.exe>
#
# Needs: apt install gcc-mingw-w64-x86-64-win32
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ $# -eq 1 ] || { echo "usage: $0 <ForgeMaster.exe>" >&2; exit 2; }
out="$(realpath -m "$1")"
version="$(sed -n 's/^__version__ = "\([0-9.]*\)"$/\1/p' "$here/../../forge_master/__init__.py")"
[ -n "$version" ] || { echo "No version in forge_master/__init__.py" >&2; exit 1; }
IFS=. read -r major minor patch _ <<< "$version.0.0.0"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$here"
{ echo "#define VERSION \"$version\""; echo "#define NUMBERS $major,$minor,$patch,0"; } > "$work/version.h"
x86_64-w64-mingw32-windres -I "$work" -O coff ForgeMaster.rc "$work/resources.o"
# Without the time of the build, so that the same source gives the same file.
x86_64-w64-mingw32-gcc -std=c11 -O2 -Wall -Wextra -Werror -municode -mwindows -static -s \
    -Wl,--no-insert-timestamp -Wl,--dynamicbase,--nxcompat,--high-entropy-va \
    -o "$out" ForgeMaster.c "$work/resources.o"
