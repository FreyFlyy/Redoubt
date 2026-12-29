#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# Phase 1.2 — Version consistency: redoubt/__init__.py == pyproject.toml == tag.
#
# Usage: ./verify_versions.sh [EXPECTED_VERSION]
#   EXPECTED_VERSION  e.g. 2.3.0-rc.3 or v2.3.0-rc.3 (a leading "v" is accepted)
#                     (default: only checks __init__.py == pyproject.toml)
#
# Reads:
#   redoubt/__init__.py   (__version__ = "...")
#   pyproject.toml        (version = "..." under [project])
#
# Exit codes: 0 = all equal; 1 = mismatch / missing; 2 = usage.
set -euo pipefail

[[ $# -le 1 ]] || { echo "Usage: $0 [EXPECTED_VERSION]" >&2; exit 2; }

EXPECTED="${1:-}"
EXPECTED="${EXPECTED#v}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

fail() { echo "VERSIONS FAIL: $*" >&2; exit 1; }
ok() { echo "VERSIONS OK: $*"; }

[[ -f "$ROOT/redoubt/__init__.py" ]] || fail "redoubt/__init__.py not found"
[[ -f "$ROOT/pyproject.toml" ]] || fail "pyproject.toml not found"

# __version__ from redoubt/__init__.py
INIT_VER="$(grep '^__version__' "$ROOT/redoubt/__init__.py" | head -n1 | cut -d= -f2 | tr -d ' "' | tr -d "'")"
[[ -n "$INIT_VER" ]] || fail "could not read __version__ from redoubt/__init__.py"

# version from pyproject.toml (tomllib is available on Python >= 3.11; project requires >= 3.12)
TOML_VER="$(python3 -c 'import tomllib,sys; print(tomllib.load(open(sys.argv[1],"rb"))["project"]["version"])' "$ROOT/pyproject.toml" 2>/dev/null)" \
    || TOML_VER="$(grep '^version' "$ROOT/pyproject.toml" | head -n1 | cut -d= -f2 | tr -d ' "' | tr -d "'")"
[[ -n "$TOML_VER" ]] || fail "could not read version from pyproject.toml"

[[ "$INIT_VER" = "$TOML_VER" ]] || fail "__init__.py ($INIT_VER) != pyproject.toml ($TOML_VER)"
ok "__init__.py == pyproject.toml == $INIT_VER"

if [[ -n "$EXPECTED" ]]; then
    [[ "$INIT_VER" = "$EXPECTED" ]] || fail "version $INIT_VER != expected tag version $EXPECTED"
    ok "matches expected tag version $EXPECTED"
fi

exit 0
