# Redoubt v2.3.5-rc.2

This release candidate is a bugfix and robustness release on top of v2.3.5-rc.1. It contains no new application features and no database schema or wire-format changes: existing identities, databases, settings and contacts continue to work.

## Security

No known exploited vulnerability fixes. Hardening:

- Vault migration now uses a persistent, crash-safe journal and a single atomic database swap: a partial identity migration, database build, or rename window can no longer leave the vault in a mixed state or silently start with an empty database. The journal stores only file basenames and phase metadata, never key material, salts or passphrases.
- Pre-migration backups now include the SQLCipher `-wal`/`-shm` sidecars, the old WAL is checkpointed before the swap, and stale sidecars are removed so they can never be paired with the migrated database.
- The migrated `.migrating` database is verified to open with the new database subkey and contain all required tables before it replaces the live database. Any skipped or undecryptable rows are reported without destroying the original database or its backup.
- Master-key derivations are cached only for the duration of a single `migrate_if_needed()` call, keyed on the salt and actual Argon2id parameters, reducing worst-case KDF work (up to 8 derivations to at most 2) without keeping keys in module-level state or logs.
- Release builds now generate GitHub/Sigstore build provenance attestations for the AppImage, Windows ZIP and `SHA256SUMS`, and the attestation runs before the release is created so publication is blocked if provenance generation fails.
- CI coverage gates in PR tests and release builds were raised from 75% to 90%.

## Improvements

### Vault migration

- Added a versioned, atomically written `redoubt.db.migration-journal` (mode `0600`, temp file + `fsync` + `os.replace` + best-effort directory `fsync`) with monotonic phases: `started` → `backups_created` → `identity_migrated` → `migrating_built` → `db_swapped` → `complete`.
- Startup recovery is now phase-driven: an unswapped `.migrating` database is discarded, a verified swapped database is finalized with the usual confirmation prompt, and backups/artifacts are restored or cleaned deterministically. A missing, corrupt, or misleading journal falls back to artifact heuristics and never deletes a valid database or backup.
- Database migration streams rows in bounded batches instead of loading whole tables into memory, re-encrypting and copying them into a freshly built database.
- Backup names use microsecond timestamps with collision checks so rapid consecutive migration attempts cannot overwrite an earlier backup.
- Identity and database migrations clean up temporary files and sidecars on failure and preserve the journal when rollback cannot fully restore the original files.

### Network and storage

- Outgoing messages are now persisted atomically: the outgoing history row and the outbox entry share one message id and millisecond timestamp in a single transaction. A failure on either write rolls back both, and `ON CONFLICT(id) DO NOTHING` makes duplicate-id retries idempotent without masking `NOT NULL` or other constraint violations.
- The UI handles outgoing storage and send-start failures without crashing or leaving an orphan history row: a failed enqueue is reported in the status bar, while a failure to start delivery leaves the message pending and retryable with the UI still updated.
- The outbox flush reuses the stored history timestamp when creating the history row from legacy outbox-only entries, and `created_at` now uses millisecond precision while preserving insertion order.
- The ACK watchdog now verifies that a pending entry is still current before retransmitting, updating retry counters, or removing it. A stale snapshot can no longer delete a newer session's pending entry for the same message id, which could leave an already-resolved message stuck in the outbox.

### Tor/onion and UI

- Onion key state is now distinguished as `missing`, `valid`, or `invalid`. When a stored onion seed is invalid, Settings explains that the stored key is unusable, stops suggesting a toggle off/on retry, and enables **New onion address** so the user can generate a replacement.
- Regenerating the onion key clears the stored-key error state and returns the settings dialog to a valid state.

### Packaging, CI and documentation

- `RELEASE_NOTES.md` and the version declarations were updated for `v2.3.5-rc.2`.
- The release workflow generates build provenance before publishing the GitHub Release, with `id-token: write` and `attestations: write` permissions.
- Added an advisory LLM-assisted pull-request review workflow (`LLM_PR_review.yml` / `scripts/llm_pr_review.py`) for repository pull requests; it posts review comments and never approves.
- Added community and governance documentation: `CODE_OF_CONDUCT.md`, `GOVERNANCE.md`, and `docs/INDEX.md`. Expanded `CONTRIBUTING.md` with coding-style standards and the DCO requirement.
- Updated `README.md` with OpenSSF and sponsor badges, a documentation index, V2.x roadmap and explicit non-goals, and build-from-source instructions for both Linux and Windows (including prerequisites and the Windows ZIP build procedure).
- Expanded `ARCHITECTURE.md` with the vault migration design, atomic outgoing enqueue, and dependency-management policy.
- Updated CI coverage references in documentation to the new 90% threshold and documented build provenance in the release workflow.

## Testing

- Added regression tests for migration journal phases, forced crashes at every phase, sidecar backup/restore, backup collision handling, streamed migration batches, per-call KDF caching, corrupt/misleading journals, atomic outgoing enqueue rollback and constraint handling, UI error paths, ACK watchdog stale entries, and onion key status handling.
- Full test suite: **900 passed** (836 baseline tests plus 64 new regression tests). No new test dependencies were introduced.

## Bug Fixes

- Fixed crash-partial migration states that could lock out the user, leave `.migrating` artifacts, or silently start with a fresh empty database.
- Fixed backups that could omit WAL/SHM data or be overwritten by rapid retries, and fixed stale sidecars surviving a database swap.
- Fixed a failed migration leaving temporary files or leaked SQLCipher connections behind.
- Fixed the ACK watchdog removing a newer pending entry for the same message id and keeping resolved messages stuck in the outbox; retry status messages now report the correct attempt count.
- Fixed outgoing messages being stored in two separate writes, which could leave an orphan history row or outbox entry on failure, and fixed send failures escaping the UI.
- Fixed invalid stored onion keys being treated as indistinguishable from nonexistent keys, preventing creation of a replacement onion address from Settings.

## Compatibility

**Full backward compatibility with 2.3.5-rc.1 and 2.3.4:**

- No application feature, database schema change or wire-format change. Existing identities, databases, settings and contacts continue to work.
- Runtime and build dependency versions are unchanged.
- Release artifact names follow the release candidate version: `Redoubt-2.3.5-rc.2-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.5-rc.2-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
