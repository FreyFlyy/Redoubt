#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# Orchestrator: runs bundles of release verification steps.
# Implements read-only checks only; nothing is published, tagged or modified.
#
# Usage: ./release_checks.sh <command> [args...]
#
# Commands:
#   preflight TAG        version consistency (verify_versions.sh) + tag verify (p6_verify_tag.sh)
#   postflight APPIMAGE [SUMS]   checksums (p1_checksums.sh) + AppImage static checks (p2_appimage.sh)
#   full TAG APPIMAGE [SUMS]     preflight + postflight
#
# Exit codes: 0 = all OK; non-zero = the failing sub-script's code.
set -euo pipefail

DEV_DIR="$(cd "$(dirname "$0")" && pwd)"

cmd="${1:-}"
shift || true

case "$cmd" in
    preflight)
        TAG="${1:-}"
        [[ -n "$TAG" ]] || { echo "Usage: $0 preflight TAG" >&2; exit 2; }
        "$DEV_DIR/verify_versions.sh" "$TAG"
        "$DEV_DIR/p6_verify_tag.sh" "$TAG"
        ;;
    postflight)
        APPIMAGE="${1:-}"
        [[ -n "$APPIMAGE" ]] || { echo "Usage: $0 postflight APPIMAGE [SUMS]" >&2; exit 2; }
        SUMS="${2:-SHA256SUMS}"
        "$DEV_DIR/p1_checksums.sh" "$SUMS" "$APPIMAGE"
        "$DEV_DIR/p2_appimage.sh" "$APPIMAGE"
        ;;
    full)
        TAG="${1:-}"; APPIMAGE="${2:-}"
        [[ -n "$TAG" && -n "$APPIMAGE" ]] || { echo "Usage: $0 full TAG APPIMAGE [SUMS]" >&2; exit 2; }
        SUMS="${3:-SHA256SUMS}"
        "$DEV_DIR/verify_versions.sh" "$TAG"
        "$DEV_DIR/p6_verify_tag.sh" "$TAG"
        "$DEV_DIR/p1_checksums.sh" "$SUMS" "$APPIMAGE"
        "$DEV_DIR/p2_appimage.sh" "$APPIMAGE"
        ;;
    *)
        echo "Usage: $0 {preflight|postflight|full} ..." >&2
        exit 2
        ;;
esac
