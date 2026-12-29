#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# Tag the stable release after its PR has been squash-merged into main.
# Usage: ./developers/promote_rc_to_stable.sh vX.Y.Z-rc.N   (the VALIDATED RC)
# Creates and pushes only the annotated, SSH-signed tag; never commits or pushes main.
set -euo pipefail
fail() { echo "PROMOTE FAIL: $*" >&2; exit 1; }

[[ $# -eq 1 ]] || fail "usage: $0 vX.Y.Z-rc.N"
RC="v${1#v}"
[[ "$RC" =~ ^v[0-9]+\.[0-9]+\.[0-9]+-rc\.[1-9][0-9]*$ ]] || fail "invalid RC tag: $RC"
TAG="${RC%-rc.*}"
VER="${TAG#v}"
cd "$(dirname "$0")/.."

[[ "$(git branch --show-current)" == main ]] || fail "expected branch main"
[[ -z "$(git status --porcelain)" ]] || fail "working tree not clean"
git fetch -q --tags origin main
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || fail "HEAD differs from origin/main"
RC_COMMIT="$(git rev-parse -q --verify "$RC^{commit}")" || fail "tag $RC not found"
[[ "$(git rev-list --parents -n1 HEAD | cut -d' ' -f2-)" == "$RC_COMMIT" ]] \
  || fail "HEAD is not a single commit on top of $RC (squash merge required)"

FILES="$(git diff --name-only "$RC" HEAD | LC_ALL=C sort)"
[[ "$FILES" == $'RELEASE_NOTES.md\npyproject.toml\nredoubt/__init__.py' ]] || fail "unexpected diff:"$'\n'"$FILES"
for f in pyproject.toml redoubt/__init__.py; do
  [[ "$(git diff --numstat "$RC" HEAD -- "$f" | cut -f1,2)" == $'1\t1' ]] || fail "more than the version line changed in $f"
done
./developers/verify_versions.sh "$VER"
[[ "$(head -n1 RELEASE_NOTES.md)" == "# Redoubt $TAG" ]] || fail "wrong RELEASE_NOTES.md heading"

REMOTE="$(git ls-remote --tags origin "refs/tags/$TAG")"
[[ -z "$REMOTE" ]] || fail "tag $TAG already exists"
GPG_FORMAT="$(git config --get gpg.format 2>/dev/null || true)"
[[ "$GPG_FORMAT" == "ssh" ]] || fail "gpg.format must be ssh for SSH-signed release tags (run: git config gpg.format ssh)"
git tag -s "$TAG" -m "Release $TAG (Validated-RC: $RC)"
if ! REDOUBT_P6_LOCAL_ONLY=1 ./developers/p6_verify_tag.sh "$TAG" "$(git rev-parse HEAD)"; then
  git tag -d "$TAG" >/dev/null 2>&1 || true
  fail "local tag $TAG failed pre-push signature verification; tag removed and not pushed"
fi
git push origin "$TAG"
./developers/p6_verify_tag.sh "$TAG" "$(git rev-parse HEAD)"
