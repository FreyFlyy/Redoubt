#!/bin/sh
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
set -eu

REPO="FreyFlyy/Redoubt"
# Standard location variables: DESTDIR (staged install, prefixed to every written path) and XDG_DATA_HOME
DESTDIR="${DESTDIR:-}"
DATA_HOME="${XDG_DATA_HOME:-}"
case "$DATA_HOME" in
    /*) ;;
    *) DATA_HOME="$HOME/.local/share" ;;   # XDG spec: unset or relative values are ignored
esac

INSTALL_DIR="$HOME/.redoubt"               # final location, referenced by the desktop entry
APP_DIR="$DESTDIR$INSTALL_DIR"
APPLICATIONS_DIR="$DESTDIR$DATA_HOME/applications"
FONTS_DIR="$DESTDIR$DATA_HOME/fonts/MesloLGS"

# Version to install: REDOUBT_VERSION (e.g. v2.3.0 or 2.3.0) or, by default, the latest stable GitHub release
# REDOUBT_REQUIRE_CHECKSUM=1 refuses to install when the release publishes no SHA256SUMS
REQUESTED_VERSION="${REDOUBT_VERSION:-}"
REQUIRE_CHECKSUM="${REDOUBT_REQUIRE_CHECKSUM:-0}"

die() {
    echo "Error: $*" >&2
    exit 1
}

fetch() {   # fetch URL OUTPUT: HTTPS only (also across redirects), fails on any HTTP error
    curl --proto '=https' --tlsv1.2 -fL --progress-bar "$1" -o "$2"
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | cut -d ' ' -f 1
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | cut -d ' ' -f 1
    else
        return 1
    fi
}

# Resolve the release tag (the /releases/latest redirect needs no API token and has no API rate limit)
if [ -n "$REQUESTED_VERSION" ]; then
    TAG="v${REQUESTED_VERSION#v}"
else
    LATEST_URL="$(curl --proto '=https' --tlsv1.2 -fsSL -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest")" \
        || die "cannot determine the latest release"
    TAG="${LATEST_URL##*/}"
fi
case "$TAG" in
    v[0-9]*) ;;
    *) die "unexpected release tag: '$TAG'" ;;
esac
case "$TAG" in
    *[!0-9A-Za-z.+-]*) die "unexpected characters in release tag: '$TAG'" ;;
esac
VERSION="${TAG#v}"

APP_NAME="Redoubt-$VERSION-x86_64.AppImage"
RELEASE_BASE_URL="https://github.com/$REPO/releases/download/$TAG"
APP_URL="$RELEASE_BASE_URL/$APP_NAME"
SUMS_URL="$RELEASE_BASE_URL/SHA256SUMS"
# Auxiliary files come from the SAME tag as the binary, never from the moving main branch
ICON_URL="https://raw.githubusercontent.com/$REPO/$TAG/packaging/redoubt.png"
FONT_BASE_URL="https://raw.githubusercontent.com/$REPO/$TAG/packaging/fonts"

APP_FILE="$APP_DIR/$APP_NAME"
ICON_FILE="$APP_DIR/redoubt.png"
DESKTOP_FILE="$APPLICATIONS_DIR/Redoubt.desktop"

FONT_FILES="
MesloLGS NF Regular.ttf
MesloLGS NF Bold.ttf
MesloLGS NF Italic.ttf
MesloLGS NF Bold Italic.ttf
"

echo "Installing Redoubt $TAG..."

# Create directories
mkdir -p "$APP_DIR"
mkdir -p "$APPLICATIONS_DIR"
mkdir -p "$FONTS_DIR"

WORK_DIR="$(mktemp -d)"
PART_FILE="$APP_FILE.part"
trap 'rm -rf "$WORK_DIR" "$PART_FILE"' EXIT INT TERM HUP

# Download AppImage (to a temporary name: an interrupted or rejected download never replaces a working install)
echo "Downloading AppImage..."
fetch "$APP_URL" "$PART_FILE"

# Verify AppImage against the release SHA256SUMS
echo "Verifying AppImage..."
SUMS_CODE="$(curl --proto '=https' --tlsv1.2 -sSL -o "$WORK_DIR/SHA256SUMS" -w '%{http_code}' "$SUMS_URL" || true)"
case "$SUMS_CODE" in
    200)
        EXPECTED="$(awk -v f="$APP_NAME" '{ n = $2; sub(/^\*/, "", n); sub(/^\.\//, "", n); if (n == f) { print $1; exit } }' "$WORK_DIR/SHA256SUMS" | tr 'A-F' 'a-f')"
        [ -n "$EXPECTED" ] || die "SHA256SUMS has no entry for $APP_NAME"
        ACTUAL="$(sha256_of "$PART_FILE")" || die "sha256sum/shasum not found: cannot verify the download"
        [ "$EXPECTED" = "$ACTUAL" ] || die "SHA-256 mismatch for $APP_NAME (expected $EXPECTED, got $ACTUAL): download discarded"
        echo "SHA-256 OK: $ACTUAL"
        ;;
    404)
        [ "$REQUIRE_CHECKSUM" != "1" ] || die "release $TAG publishes no SHA256SUMS and REDOUBT_REQUIRE_CHECKSUM=1 is set"
        echo "Warning: release $TAG publishes no SHA256SUMS: the download could NOT be verified." >&2
        ;;
    *)
        die "cannot fetch SHA256SUMS (HTTP $SUMS_CODE): refusing to install an unverified download"
        ;;
esac

# Download icon
echo "Downloading icon..."
fetch "$ICON_URL" "$ICON_FILE"

# Make AppImage executable and move it in place
chmod +x "$PART_FILE"
mv -f "$PART_FILE" "$APP_FILE"

# Install MesloLGS Nerd Font
echo "Installing MesloLGS Nerd Font..."

printf '%s\n' "$FONT_FILES" | while IFS= read -r FONT_FILE; do
    [ -n "$FONT_FILE" ] || continue

    FONT_URL="$FONT_BASE_URL/$(printf '%s' "$FONT_FILE" | sed 's/ /%20/g')"

    echo "Downloading $FONT_FILE..."

    fetch "$FONT_URL" "$FONTS_DIR/$FONT_FILE"
done

# Refresh font cache
if [ -n "$DESTDIR" ]; then
    echo "DESTDIR set: skipping font cache refresh"
elif command -v fc-cache >/dev/null 2>&1; then
    echo "Refreshing font cache..."
    fc-cache -f "$FONTS_DIR"
else
    echo "Warning: fc-cache not found. Install fontconfig to refresh the font cache."
fi

# Create desktop entry
echo "Creating desktop entry..."

cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Redoubt
Comment=A peer-to-peer messaging app with end-to-end message encryption and hardened client runtime
Exec=$INSTALL_DIR/$APP_NAME
Icon=$INSTALL_DIR/redoubt.png
Terminal=true
Categories=Network;
StartupNotify=false
EOF

# Refresh application database if available
if [ -z "$DESTDIR" ] && command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPLICATIONS_DIR" 2>/dev/null || true
fi

echo ""
echo "Redoubt installed successfully!"
echo "Launcher: $DESKTOP_FILE"
echo "AppImage: $APP_FILE"
echo "Fonts: $FONTS_DIR"
echo ""
echo "Restart your terminal to use MesloLGS Nerd Font."
