#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# Usage: ./developers/PR_a_release.sh X.Y.Z[-rc.N]
# Requires: tests already run, current branch prepare/vX.Y.Z[-rc.N], clean tree
# except the three release files. Does NOT merge and does NOT tag.
set -euo pipefail
fail() { echo "PR FAIL: $*" >&2; exit 1; }

[[ $# -eq 1 ]] || fail "usage: $0 X.Y.Z[-rc.N]"
VER="${1#v}"
[[ "$VER" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-rc\.[1-9][0-9]*)?$ ]] || fail "invalid version: $VER"
cd "$(dirname "$0")/.."

BRANCH="prepare/v$VER"
FILES=(RELEASE_NOTES.md pyproject.toml redoubt/__init__.py)
EXCL=()
for f in "${FILES[@]}"; do EXCL+=(":(exclude)$f"); done

# Preconditions (nothing is modified until all of them pass)
[[ "$(git branch --show-current)" == "$BRANCH" ]] || fail "expected branch $BRANCH"
DIRTY="$(git status --porcelain -- . "${EXCL[@]}")"
[[ -z "$DIRTY" ]] || fail "unexpected changes:"$'\n'"$DIRTY"

git fetch -q --tags origin main
git merge-base --is-ancestor origin/main HEAD || fail "branch is behind origin/main"
EXTRA="$(git diff --name-only origin/main HEAD -- . "${EXCL[@]}")"
[[ -z "$EXTRA" ]] || fail "branch has commits on other files:"$'\n'"$EXTRA"
for f in "${FILES[@]}"; do
  git diff --quiet origin/main -- "$f" && fail "$f not updated"
done

TAGS="$(git ls-remote --tags origin "refs/tags/v$VER")"
[[ -z "$TAGS" ]] || fail "tag v$VER already exists"
./developers/verify_versions.sh "$VER"
[[ "$(head -n1 RELEASE_NOTES.md)" == "# Redoubt v$VER" ]] || fail "wrong RELEASE_NOTES.md heading"

# RC notes start from the previous RC or stable; stable notes from the previous stable
if [[ "$VER" == *-rc.* ]]; then
  PREV="$(git describe --tags --abbrev=0 --match 'v[0-9]*' origin/main)" || fail "no previous tag"
else
  git tag --points-at origin/main | grep -q "^v${VER//./\\.}-rc\\." || fail "origin/main is not at a v$VER RC"
  PREV="$(git describe --tags --abbrev=0 --match 'v[0-9]*' --exclude '*-rc.*' origin/main)" || fail "no previous stable tag"
fi
LABELS="$(gh label list --limit 200 --json name --jq '.[].name')"
grep -qx release <<<"$LABELS" || fail "label 'release' does not exist"

git add -- "${FILES[@]}"
if git diff --cached --quiet; then
  # Nothing to commit: accept only a rerun after a previous successful commit
  [[ "$(git log -1 --format=%s)" == "Prepare v$VER" ]] \
    || fail "files already committed, but HEAD is not 'Prepare v$VER'"
else
  git commit -m "Prepare v$VER"
fi
git push -u origin "$BRANCH"

BODY="* Updated \`RELEASE_NOTES.md\` to reflect changes from $PREV
* Updated versions in \`redoubt/__init__.py\` and \`pyproject.toml\`

Code diffs are already implemented through other PRs: this only prepares the release"

gh pr create --base main --head "$BRANCH" \
  --title "Prepare v$VER" --body "$BODY" --label release
