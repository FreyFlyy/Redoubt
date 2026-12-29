#!/usr/bin/env bash
# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only
# P6 — Verify a git tag: annotated, SSH-signed, remote object exists, peeled commit == local intent.
# Implements RELEASE_WORKFLOW.md procedure P6 (verify a tag).
#
# Usage: ./developers/p6_verify_tag.sh TAG [EXPECTED_COMMIT]
#   TAG             tag name, e.g. v2.3.0-rc.3 or v2.3.0
#   EXPECTED_COMMIT  full SHA you intend the tag to point to (default: git rev-parse HEAD)
#
# Checks:
#   1. tag exists locally and is annotated (object type == tag)
#   2. tag carries a valid SSH signature from the pinned release signing key
#   3. peeled commit == EXPECTED_COMMIT
#   4. remote origin has the tag (tag object + peeled commit)
#   5. remote peeled commit == local peeled commit
#
# The trust anchor is the public key pinned below (same key documented in
# docs/release-signing-key.pub), NOT the copy in the checked-out tree: a tag
# commit can replace its own docs file, so reading it would be circular.
#
# Environment overrides (key rotation / testing):
#   REDOUBT_SIGNING_KEY        public key file replacing the pinned key
#   REDOUBT_SIGNING_PRINCIPAL  allowed-signers principal (default: francesco.scolz@gmail.com)
#   REDOUBT_P6_LOCAL_ONLY=1    verify the local tag + signature only (no remote checks)
#
# Exit codes: 0 = OK; 1 = mismatch / not annotated / invalid signature / missing; 2 = usage.
set -euo pipefail

TAG="${1:-}"

[[ -n "$TAG" ]] || { echo "Usage: $0 TAG [EXPECTED_COMMIT]" >&2; exit 2; }

fail() { echo "P6 FAIL: $*" >&2; exit 1; }
ok() { echo "P6 OK: $*"; }

command -v git >/dev/null 2>&1 || { echo "Error: git not found" >&2; exit 2; }

# Pinned release signing key (public part only). Keep in sync with
# docs/release-signing-key.pub and .github/workflows/build-release.yml.
RELEASE_SIGNING_PUBKEY="ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHc85SKQgIgAqdeqJZEATqOmOpnpiJY+DJSy/Ij1ScOd"
RELEASE_SIGNING_PRINCIPAL="francesco.scolz@gmail.com"

EXPECTED="${2:-$(git rev-parse HEAD)}"

# 1. local annotated tag
TYPE="$(git cat-file -t "refs/tags/$TAG" 2>/dev/null || true)"
[[ "$TYPE" = "tag" ]] || fail "refs/tags/$TAG is not an annotated tag locally (type: ${TYPE:-missing})"

LOCAL_TAG_OBJ="$(git rev-parse "refs/tags/$TAG")"
LOCAL_PEELED="$(git rev-parse "refs/tags/$TAG^{}")"
ok "local annotated tag -> peeled commit $LOCAL_PEELED"

# 2. valid SSH signature from the pinned release signing key
SIGNING_PRINCIPAL="${REDOUBT_SIGNING_PRINCIPAL:-$RELEASE_SIGNING_PRINCIPAL}"
if [[ -n "${REDOUBT_SIGNING_KEY:-}" ]]; then
  [[ -f "$REDOUBT_SIGNING_KEY" ]] || fail "release signing key not found: $REDOUBT_SIGNING_KEY"
  SIGNING_PUBKEY="$(tr '\n' ' ' < "$REDOUBT_SIGNING_KEY")"
else
  SIGNING_PUBKEY="$RELEASE_SIGNING_PUBKEY"
fi
SIGNING_PUBKEY="${SIGNING_PUBKEY% }"
command -v ssh-keygen >/dev/null 2>&1 || fail "ssh-keygen not found (required to verify SSH tag signatures)"

ALLOWED_SIGNERS="$(mktemp)"
trap 'rm -f "$ALLOWED_SIGNERS"' EXIT
printf '%s %s\n' "$SIGNING_PRINCIPAL" "$SIGNING_PUBKEY" > "$ALLOWED_SIGNERS"

if ! SIGNATURE_OUTPUT="$(git -c gpg.ssh.allowedSignersFile="$ALLOWED_SIGNERS" verify-tag "$TAG" 2>&1)"; then
  printf '%s\n' "$SIGNATURE_OUTPUT" >&2
  fail "tag $TAG does not have a valid SSH signature from $SIGNING_PRINCIPAL"
fi
ok "SSH signature verified for $SIGNING_PRINCIPAL"

# 3. peeled == intended commit
[[ "$LOCAL_PEELED" = "$EXPECTED" ]] || fail "peeled commit $LOCAL_PEELED != intended $EXPECTED"

if [[ "${REDOUBT_P6_LOCAL_ONLY:-0}" == "1" ]]; then
  echo "== P6: local tag $TAG verified (annotated, signed, commit $LOCAL_PEELED) =="
  exit 0
fi

# 4 & 5. remote origin
REMOTE="$(git ls-remote origin "refs/tags/$TAG" "refs/tags/$TAG^{}" 2>/dev/null || true)"
[[ -n "$REMOTE" ]] || fail "tag $TAG not found on remote origin"

REMOTE_TAG_OBJ="$(printf '%s\n' "$REMOTE" | sed -n '1p' | cut -f1)"
REMOTE_PEELED="$(printf '%s\n' "$REMOTE" | sed -n '2p' | cut -f1)"

[[ -n "$REMOTE_TAG_OBJ" ]] || fail "remote tag object missing for $TAG"
[[ -n "$REMOTE_PEELED" ]] || fail "remote peeled commit missing for $TAG"
[[ "$REMOTE_TAG_OBJ" = "$LOCAL_TAG_OBJ" ]] || fail "remote tag object differs from local"
[[ "$REMOTE_PEELED" = "$LOCAL_PEELED" ]] || fail "remote peeled commit differs from local"

ok "remote peeled commit $REMOTE_PEELED matches intended commit $EXPECTED"
echo "== P6: tag $TAG verified (annotated, signed, remote matches, commit $LOCAL_PEELED) =="
exit 0
