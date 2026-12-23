#!/usr/bin/env bash
# Promote a ready stable preparation to a stable release:
#   - RELEASE_NOTES.md must already be final for vX.Y.Z
#   - redoubt/__init__.py and pyproject.toml must both declare X.Y.Z (no -rc suffix)
#   - commits all pending changes as "Prepare vX.Y.Z"
#   - pushes main
#   - creates and pushes the annotated tag vX.Y.Z (which triggers the release workflow)
#
# Usage:
#   ./developers/promote_rc_to_stable.sh                  # target version read from pyproject.toml
#   ./developers/promote_rc_to_stable.sh vX.Y.Z           # verify it matches X.Y.Z
#   ./developers/promote_rc_to_stable.sh vX.Y.Z-rc.N      # same, and records Validated-RC in the tag message
#
# Exit codes: 0 = OK; 1 = check/command failed; 2 = usage.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

fail() { echo "PROMOTE FAIL: $*" >&2; exit 1; }
ok() { echo "PROMOTE OK: $*"; }

ARG="${1:-}"
[[ $# -le 1 ]] || { echo "Usage: $0 [vX.Y.Z | vX.Y.Z-rc.N]" >&2; exit 2; }

RC_TAG=""
if [[ -n "$ARG" ]]; then
    case "$ARG" in
        v*) RAW="${ARG#v}" ;;
        *)  RAW="$ARG" ;;
    esac
    if printf '%s\n' "$RAW" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+-rc\.[1-9][0-9]*$'; then
        VERSION="${RAW%-rc.*}"
        RC_TAG="v${RAW}"
    elif printf '%s\n' "$RAW" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
        VERSION="$RAW"
    else
        fail "invalid version/tag '$ARG' (expected vX.Y.Z or vX.Y.Z-rc.N)"
    fi
else
    [[ -f "$ROOT/pyproject.toml" ]] || fail "pyproject.toml not found"
    command -v python3 >/dev/null 2>&1 || fail "python3 not found"
    VERSION="$(python3 -c 'import tomllib; print(tomllib.load(open("pyproject.toml","rb"))["project"]["version"])')" \
        || fail "could not read project version from pyproject.toml"
    if ! printf '%s\n' "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
        fail "declared version '$VERSION' is not a stable X.Y.Z version (no -rc.N allowed)"
    fi
fi

TAG="v${VERSION}"

# The stable version must not be a pre-release and must match both declarations.
if ! printf '%s\n' "$VERSION" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; then
    fail "version '$VERSION' is not stable X.Y.Z (without -rc.N)"
fi
[[ -x "$ROOT/developers/verify_versions.sh" ]] || fail "developers/verify_versions.sh not found"
"$ROOT/developers/verify_versions.sh" "$VERSION"
ok "version declarations both equal $VERSION"

# RELEASE_NOTES.md must already be the final stable release note.
[[ -f "$ROOT/RELEASE_NOTES.md" ]] || fail "RELEASE_NOTES.md not found"
FIRST_LINE="$(grep -m1 '^# ' "$ROOT/RELEASE_NOTES.md" || true)"
if [[ "$FIRST_LINE" != "# Redoubt v${VERSION}" ]]; then
    fail "RELEASE_NOTES.md must start with '# Redoubt v${VERSION}' (found: '${FIRST_LINE:-missing}')"
fi
ok "RELEASE_NOTES.md heading matches # Redoubt v$VERSION"

# Git state checks.
command -v git >/dev/null 2>&1 || fail "git not found"
git rev-parse --is-inside-work-tree >/dev/null 2>&1 || fail "not inside a git repository"

BRANCH="$(git branch --show-current)"
[[ "$BRANCH" = "main" ]] || fail "current branch is '${BRANCH:-detached HEAD}', expected 'main'"

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null 2>&1; then
    fail "local tag $TAG already exists"
fi
if [[ -n "$(git ls-remote --tags origin "refs/tags/$TAG" 2>/dev/null || true)" ]]; then
    fail "remote tag $TAG already exists (published tags are immutable)"
fi

# Stage everything as requested by the release procedure.
git add .
if git diff --cached --quiet; then
    fail "nothing to commit (the working tree already matches HEAD: prepare the stable version bump and final RELEASE_NOTES.md before running)"
fi

# Re-verify the version declarations in the working tree and the staged RELEASE_NOTES.md heading from the index.
"$ROOT/developers/verify_versions.sh" "$VERSION" >/dev/null
STAGED_NOTES="$(git show :RELEASE_NOTES.md | grep -m1 '^# ' || true)"
if [[ "$STAGED_NOTES" != "# Redoubt v${VERSION}" ]]; then
    fail "staged RELEASE_NOTES.md heading is not '# Redoubt v${VERSION}'"
fi

git commit -m "Prepare v${VERSION}"
ok "committed: Prepare v${VERSION}"

# Push main first, then create and push the tag that triggers the release workflow.
git push origin main
ok "pushed main"

if [[ -n "$RC_TAG" ]]; then
    TAG_MESSAGE="Release ${TAG} (Validated-RC: ${RC_TAG})"
else
    TAG_MESSAGE="Release ${TAG}"
fi
git tag -a "$TAG" -m "$TAG_MESSAGE"
git push origin "$TAG"
ok "pushed annotated tag $TAG"

if [[ -x "$ROOT/developers/p6_verify_tag.sh" ]]; then
    "$ROOT/developers/p6_verify_tag.sh" "$TAG" "$(git rev-parse HEAD)"
fi

echo "== Stable release $TAG promoted; the release workflow is now triggered =="
