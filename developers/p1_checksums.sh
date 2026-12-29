#!/usr/bin/env sh
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# P1 — Verify SHA-256 checksums of release assets against SHA256SUMS.
# Implements RELEASE_WORKFLOW.md procedure P1 (checksums, always before launching anything).
#
# Usage: ./p1_checksums.sh [SUMS_FILE] [FILE ...]
#   SUMS_FILE  default: SHA256SUMS
#   FILE ...   assets to verify; if omitted, every entry listed in SUMS_FILE is verified.
#
# Exit codes: 0 = all OK; 1 = checksum or manifest problem; 2 = usage / missing tool.
set -eu

SUMS="${1:-SHA256SUMS}"
shift || true

command -v sha256sum >/dev/null 2>&1 || {
    echo "Error: sha256sum not found" >&2
    exit 2
}

[ -f "$SUMS" ] || {
    echo "Error: $SUMS not found" >&2
    exit 2
}

# The manifest must not list itself (exact entry match, not a substring grep).
SELF_NAME="$(basename "$SUMS")"
if awk -v base="$SELF_NAME" -v sums="$SUMS" '
    {
        line = $0
        sub(/^[0-9A-Fa-f]+[[:space:]]+/, "", line)
        sub(/^\*/, "", line)
        sub(/^\.\//, "", line)
        if (line == base || line == sums) found = 1
    }
    END { exit !found }
' "$SUMS"; then
    echo "Error: $SUMS lists itself (a manifest must not contain its own entry)" >&2
    exit 1
fi

echo "== P1: verifying checksums against $SUMS =="

if [ $# -gt 0 ]; then
    # Explicit file list: each must exist and be covered by the manifest.
    TMP_SUMS="$(mktemp)" || {
        echo "Error: mktemp failed" >&2
        exit 2
    }
    trap 'rm -f "$TMP_SUMS"' 0 1 2 3 15
    : > "$TMP_SUMS"

    for f in "$@"; do
        [ -f "$f" ] || { echo "Error: asset not found: $f" >&2; exit 1; }
        MATCHES="$(awk -v target="$f" '
            {
                line = $0
                sub(/^[0-9A-Fa-f]+[[:space:]]+/, "", line)
                sub(/^\*/, "", line)
                sub(/^\.\//, "", line)
                if (line == target) print
            }
        ' "$SUMS")"
        if [ -z "$MATCHES" ]; then
            echo "Error: $SUMS has no entry for $f" >&2
            exit 1
        fi
        printf '%s\n' "$MATCHES" >> "$TMP_SUMS"
    done

    # Verify only the entries for the explicitly requested files.
    sha256sum -c "$TMP_SUMS" || {
        echo "Error: checksum verification failed for one or more assets" >&2
        exit 1
    }
else
    # Verify every entry the manifest lists.
    sha256sum -c "$SUMS" || {
        echo "Error: checksum verification failed (see FAILED / missing lines above)" >&2
        exit 1
    }
fi

echo "OK: all listed checksums match"
exit 0
