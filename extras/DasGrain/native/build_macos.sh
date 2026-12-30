#!/bin/bash
# Compile against the exact SDK in a local Nuke app bundle.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=${1:?Pass a Nuke .app bundle}
output=${2:?Pass an output directory}
sdk="$app/Contents/MacOS"
header="$sdk/include/DDImage/ddImageVersionNumbers.h"
test -f "$sdk/libDDImage.dylib" && test -f "$header" || { echo "Nuke SDK missing from $app" >&2; exit 1; }
version=$(awk '/^#define kDDImageVersion(Major|Minor|Release)Num / {print $3}' "$header" | paste -sd ' ' -)
read -r major minor release <<<"$version"
name="BDEGrainAnalyze3_${major}_${minor}v${release}.dylib"
# Do not inherit the build machine's (potentially much newer) deployment target.
minos=$(xcrun otool -arch arm64 -l "$sdk/libDDImage.dylib" | awk '$1 == "minos" {print $2}')
[[ "$minos" =~ ^[0-9]+([.][0-9]+){0,2}$ ]] || { echo "Missing arm64 deployment target" >&2; exit 1; }
mkdir -p "$output"
xcrun clang++ -std=c++17 -arch arm64 "-mmacosx-version-min=$minos" -fPIC -O3 -ffp-contract=off -fvisibility=hidden \
    -Wall -Wextra -Wpedantic -dynamiclib -isystem "$sdk/include" -L"$sdk" -lDDImage \
    -Wl,-rpath,@executable_path -Wl,-install_name,"@rpath/$name" \
    "$here/Analyze.cpp" -o "$output/$name"
codesign --verify "$output/$name"
echo "$output/$name"
