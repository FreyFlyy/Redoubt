#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

ARCH="${ARCH:-x86_64}"
APPDIR="$ROOT/Redoubt.AppDir"
VENV="$ROOT/.build-venv"
CONSTRAINTS="${CONSTRAINTS:-$ROOT/packaging/constraints-linux.txt}"

# Check tools
for cmd in python appimagetool; do
    command -v "$cmd" >/dev/null || {
        echo "Missing dependency: $cmd"
        exit 1
    }
done

# Python env
python -m venv "$VENV"
. "$VENV/bin/activate"

if [[ -z "${PIP_CONSTRAINT:-}" && -f "$CONSTRAINTS" ]]; then
    export PIP_CONSTRAINT="$CONSTRAINTS"
fi

python -m pip install --only-binary :all: --upgrade pip
python -m pip install --only-binary :all: -e . pyinstaller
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

# AppDir
mkdir -p "$APPDIR/usr/bin"
cp -a dist/Redoubt/. "$APPDIR/usr/bin/"

cp packaging/AppRun "$APPDIR/AppRun"
cp packaging/redoubt.desktop "$APPDIR/redoubt.desktop"
cp packaging/redoubt.png "$APPDIR/redoubt.png"

chmod +x "$APPDIR/AppRun"

# AppImage
ARCH="$ARCH" appimagetool "$APPDIR" "$ROOT/Redoubt-$VERSION-$ARCH.AppImage"

echo "Build completed: Redoubt-$VERSION-$ARCH.AppImage"
