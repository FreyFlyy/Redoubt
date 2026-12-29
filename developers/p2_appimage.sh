#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# P2 — Static checks on a Linux AppImage.
# Implements RELEASE_WORKFLOW.md procedure P2 (static checks on the Linux AppImage).
#
# Usage: ./p2_appimage.sh APPIMAGE [MAX_GLIBC]
#   APPIMAGE   path to the .AppImage file
#   MAX_GLIBC  highest allowed GLIBC_* version, default 2.35 (release baseline)
#
# Checks performed:
#   1. file exists and is executable
#   2. `file` reports x86-64 architecture
#   3. filename carries the expected version pattern (Redoubt-<ver>-x86_64.AppImage)
#   4. --appimage-extract succeeds; squashfs-root/ contains AppRun + usr/bin/Redoubt
#   5. hygiene: no __pycache__/, *.pyc, .pytest_cache, *.pyo (dev debris)
#   6. glibc ceiling: highest GLIBC_* symbol across all ELF files <= MAX_GLIBC
#
# Exit codes: 0 = all OK; 1 = a check failed; 2 = usage / missing tool.
set -euo pipefail

APPIMAGE="${1:-}"
MAX_GLIBC="${2:-2.35}"

[[ -n "$APPIMAGE" ]] || {
    echo "Usage: $0 APPIMAGE [MAX_GLIBC]" >&2
    exit 2
}
[[ -f "$APPIMAGE" ]] || { echo "Error: not found: $APPIMAGE" >&2; exit 1; }

# Resolve to an absolute path: the extraction below changes directory to a temporary dir.
APPIMAGE="$(cd "$(dirname "$APPIMAGE")" && pwd)/$(basename "$APPIMAGE")"

command -v file >/dev/null 2>&1 || { echo "Error: 'file' not found" >&2; exit 2; }
command -v objdump >/dev/null 2>&1 || { echo "Error: 'objdump' (binutils) not found" >&2; exit 2; }

fail() { echo "P2 FAIL: $*" >&2; exit 1; }
ok() { echo "P2 OK: $*"; }

# 1. executable
[[ -x "$APPIMAGE" ]] || fail "$APPIMAGE is not executable (chmod +x)"

# 2. architecture: x86-64
ARCH_LINE="$(file "$APPIMAGE")"
case "$ARCH_LINE" in
    *x86-64*) ok "architecture: x86_64 ($APPIMAGE)" ;;
    *) fail "expected x86-64 AppImage, file reports: $ARCH_LINE" ;;
esac

# 3. filename version pattern
BASE="$(basename "$APPIMAGE")"
case "$BASE" in
    Redoubt-*-x86_64.AppImage) ok "filename: $BASE" ;;
    *) fail "filename does not match Redoubt-<version>-x86_64.AppImage: $BASE" ;;
esac

# 4. extract and runtime files
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

(
    cd "$WORK"
    "$APPIMAGE" --appimage-extract >/dev/null 2>&1 || fail "--appimage-extract failed"
    [[ -d squashfs-root ]] || fail "squashfs-root/ not created after extraction"
    [[ -x squashfs-root/AppRun ]] || fail "AppRun missing or not executable"
    [[ -x squashfs-root/usr/bin/Redoubt ]] || fail "usr/bin/Redoubt missing or not executable"
) || exit $?
ok "extraction + runtime files present"

# 5. hygiene: no prohibited content
DIRTY="$(cd "$WORK/squashfs-root" && { find . \( -name '__pycache__' -o -name '*.pyc' -o -name '.pytest_cache' -o -name '*.pyo' \) -print 2>/dev/null; } || true)"
if [[ -n "$DIRTY" ]]; then
    echo "P2 FAIL: prohibited content found in AppImage:" >&2
    echo "$DIRTY" >&2
    exit 1
fi
ok "hygiene: no __pycache__ / *.pyc / .pytest_cache / *.pyo"

# 6. glibc ceiling: highest GLIBC_* symbol <= MAX_GLIBC
SYMS="$(cd "$WORK/squashfs-root" && find . -type f -exec file {} + 2>/dev/null \
    | grep -i ELF | cut -d: -f1 \
    | while read -r f; do objdump -T "$f" 2>/dev/null | grep -oE 'GLIBC_[0-9.]+' || true; done \
    | sort -uV || true)"
if [[ -z "$SYMS" ]]; then
    fail "no GLIBC_* symbols found (unexpected for a dynamically linked AppImage)"
fi
HIGHEST="$(printf '%s\n' "$SYMS" | tail -n1 | sed 's/GLIBC_//')"
TOP="$(printf '%s\n' "$HIGHEST" "$MAX_GLIBC" | sort -V | tail -n1)"
if [[ "$TOP" != "$MAX_GLIBC" ]]; then
    fail "glibc ceiling violated: highest GLIBC_* symbol is GLIBC_$HIGHEST, allowed maximum is GLIBC_$MAX_GLIBC"
fi
ok "glibc: highest symbol GLIBC_$HIGHEST <= GLIBC_$MAX_GLIBC"

echo "== P2: all static checks passed for $APPIMAGE =="
exit 0
