#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# Reproducible builds: fixed timestamps and hash ordering
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct)}"
export SOURCE_DATE_EPOCH PYTHONHASHSEED=0

ARCH="${ARCH:-x86_64}"
APPDIR="$ROOT/Redoubt.AppDir"
VENV="$ROOT/.build-venv"
REQUIREMENTS="${REQUIREMENTS:-$ROOT/packaging/constraints-linux.txt}"

# PyInstaller cannot cross-compile: ARCH must match the build host
if [[ "$ARCH" != "$(uname -m)" ]]; then
    echo "ARCH=$ARCH does not match host $(uname -m)"
    exit 1
fi
case "$ARCH" in
    x86_64)  RUNTIME_SHA256="2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d" ;;
    aarch64) RUNTIME_SHA256="00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444" ;;
    *) echo "Unsupported ARCH: $ARCH"; exit 1 ;;
esac

# Check tools
for cmd in python appimagetool curl sha256sum; do
    command -v "$cmd" >/dev/null || {
        echo "Missing dependency: $cmd"
        exit 1
    }
done

# Python env
python -m venv "$VENV"
. "$VENV/bin/activate"

python -m pip install --only-binary :all: --require-hashes -r "$REQUIREMENTS"
# Install the project itself after the hashed dependencies. Build dependencies
# (setuptools, wheel) and runtime dependencies are already installed above.
WHEEL_DIR="$(mktemp -d)"
trap 'rm -rf "$WHEEL_DIR"' EXIT
python -m pip wheel --no-deps --no-build-isolation -w "$WHEEL_DIR" .
(cd "$WHEEL_DIR" && python -m pip install --no-deps ./*.whl)
python -m pip freeze

# Single source of truth for the version: pyproject.toml (override with VERSION=... if needed)
VERSION="${VERSION:-$(python -c 'import tomllib; print(tomllib.load(open("pyproject.toml", "rb"))["project"]["version"])')}"
echo "Building Redoubt $VERSION ($ARCH)"

# PyInstaller
rm -rf build dist "$APPDIR"

pyinstaller --clean --noconfirm \
    --name Redoubt \
    --console \
    --collect-all sqlcipher3 \
    --collect-all textual \
    launcher.py

# Pinned AppImage runtime (otherwise appimagetool downloads the rolling "continuous" one)
RUNTIME="$ROOT/.runtime-$ARCH"
curl --proto '=https' --tlsv1.2 -fsSL -o "$RUNTIME" \
    "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-$ARCH"
echo "$RUNTIME_SHA256  $RUNTIME" | sha256sum -c -

# AppDir
mkdir -p "$APPDIR/usr/bin"
cp -a dist/Redoubt/. "$APPDIR/usr/bin/"

cp packaging/AppRun "$APPDIR/AppRun"
cp packaging/redoubt.desktop "$APPDIR/redoubt.desktop"
cp packaging/redoubt.png "$APPDIR/redoubt.png"

chmod +x "$APPDIR/AppRun"

# AppImage
ARCH="$ARCH" appimagetool --runtime-file "$RUNTIME" "$APPDIR" "$ROOT/Redoubt-$VERSION-$ARCH.AppImage"

echo "Build completed: Redoubt-$VERSION-$ARCH.AppImage"
