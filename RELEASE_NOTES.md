# Redoubt v2.3.3

## Security

No known exploited vulnerability fixes. Hardening:

- Contact fingerprints are validated as exactly 64 hexadecimal characters before the constant-time comparison. A non-ASCII fingerprint previously crashed with an unhandled `TypeError` instead of the documented, user-presentable `ValueError`.
- The chat heading now renders the contact name escaped, like the sidebar and the message log already did: a contact name containing bracket sequences (`[...]`) can no longer be interpreted as Rich markup in the chat log.
- Presence packets are validated with the same timestamp upper bound as message packets (`0 <= ts <= 2^42`), closing an inconsistency in packet validation.
- `SecureBuffer.__enter__` refuses a buffer that has already been zeroed, like `view()` and `__bytes__()`, preventing silent use of a wiped buffer.
- `create_identity` refuses to overwrite an existing `identity.enc` (`FileExistsError`) instead of silently destroying it when called directly.
- `SecureBuffer` memory locking no longer crashes when no locking backend is available (defensive; unreachable through the public API today).

## Improvements

### Vault migration

- Vaults whose identity was already key-separated but still used the legacy Argon2id `time_cost=3` now migrate **both** `identity.enc` and `redoubt.db` in one run, with a confirmation prompt that states both files are re-encrypted, backups of both files and rollback on failure. Previously only `identity.enc` was re-keyed, leaving the database encrypted with the legacy-derived key and permanently unreadable.
- The `secrets` table (for example the onion service seed) is now migrated and re-encrypted like contacts, messages and outbox. A migrated database previously lost the stored onion seed silently, and the onion address changed at the next start.
- Every migration branch now creates the legacy backups the confirmation prompt promises. The "identity already migrated, database still old format" branch now asks for confirmation, creates backups of both files and restores them on failure, like the other database-migration branches.
- `create_storage_with_migration` and the internal `Storage` migration path honor a custom `db_path` instead of checking and migrating the global default database location.

### Tor/onion service

- `OnionService` tracks the state of its Tor process: when Tor dies after the service went online, the service no longer keeps reporting READY/online, and a new `enable()` verifies the Tor process first and restarts from scratch instead of short-circuiting to success on a dead service.

### Message delivery and session handling

- When a session dies while waiting for an ACK, the status-bar message now states what actually happens: the message remains in the outbox and is retried on the next connection (the retransmission itself was already correct; only the message was wrong).
- A session replacement that is already dead no longer suppresses the "offline" report for its contact.
- Misleading log message in `_install_session` corrected (it reported a `proto.frame(...)` call that is never made).

### Contact validation

- `validate_new_contact` returns the canonical base64 form of the public key: pasted keys containing internal whitespace or newlines are accepted but stored canonically.
- Removing a contact compares the decoded public keys instead of raw base64 strings, and reports separate, accurate errors for a fingerprint mismatch and a mismatch with the saved key.

### Connection rate limiting

- The idle-prune step of the inbound connection flood guard is now reachable when the prune threshold equals the hard cap (the defaults): idle entries are pruned before the LRU eviction removes a recent one.

### Release automation and scripts

- `verify_versions.sh` accepts the expected version with or without the leading `v` and validates the argument count (exit code 2 on usage error), so `release_checks.sh preflight v2.3.3` (or a `v`-prefixed tag) works as documented; `p6_verify_tag.sh` performs its usage and `git` checks before resolving `HEAD`.
- `p1_checksums.sh` checks that the checksum manifest does not list itself by exact entry (basename match) instead of a substring search that could produce false positives and false negatives.
- `promote_rc_to_stable.sh`: corrected the staged-content verification comment and the "nothing to commit" message.
- Documentation corrections: README platform description (Linux and Windows) and update-check scope; ARCHITECTURE crypto inventory (HKDF-SHA256 for root/wire/vault keys, HMAC-SHA256 for the ratchet chains; X25519 for identity/sessions, Ed25519 for the onion service key) and the clear-chat delivery guarantee; RELEASE_WORKFLOW release-failure history, build-info status and automation scope; developer documentation examples (`preflight`/`full` invocations, AppImage name matching the tag).

### Testing

- Expanded `tests/test_migration_recovery.py` (added interactive confirmation, identity loader, key-format fallback, database/outbox/secrets migration, backup/restore, double-fault and full `migrate_if_needed` branch-matrix cases) and added `tests/test_ui.py` (modal screens, settings, contact form, UTF-8 message limits, history rendering, callbacks/workers, version check and Tor/onion state transitions). Both `redoubt/migration.py` and `redoubt/ui.py` are now covered at 100% of statements and branches.
- Full test suite: **788 passed** (was 665 at v2.3.2), with no new test dependencies.

## Bug Fixes

- Fixed vaults becoming permanently locked out when the identity was already in the new format but still used the legacy Argon2id `time_cost=3`: the database was left encrypted with the legacy-derived key and could no longer be opened after the migration.
- Fixed silent loss of the `secrets` table during database migration, which changed the onion address after a migrated database was reopened.
- Fixed migration branches that promised backups in the confirmation prompt but created none, and one database-migration branch that ran without confirmation or backups.
- Fixed `TypeError` (instead of the documented `ValueError`) when adding a contact with a non-ASCII fingerprint.
- Fixed pasted public keys containing internal whitespace/newlines being stored non-canonically, which could block contact removal even when the key was correct.
- Fixed a misleading "Public key does not match Fingerprint" error shown when only the saved key differed.
- Fixed the inbound connection flood guard never pruning idle entries with the default settings.
- Fixed a contact name containing `[...]` being interpreted as Rich markup in the chat heading.
- Fixed a dead replacement session suppressing the offline report for its contact.
- Fixed the onion service staying READY/online after its Tor process died, and `enable()` returning success on a dead service.
- Fixed presence packets accepting arbitrarily large timestamps (the bound now matches message validation).
- Fixed the `SecureBuffer` context manager returning a zeroed buffer silently instead of raising like the other accessors.
- Fixed `_lock_memory` raising `AttributeError` when no memory-locking backend is available.
- Fixed `release_checks.sh preflight` failing with a `v`-prefixed tag (or a bare version) because the two phase-1 scripts disagreed on the expected tag format.

## Compatibility

**Full backward compatibility with 2.3.2, with stricter input validation:**

- No database schema change and no wire format change. Existing identities, databases and settings continue to work. A database already migrated by a previous version keeps working; the `secrets` fix affects databases not yet migrated.
- Adding a contact is stricter: the fingerprint field must now be exactly 64 hexadecimal characters (after normalization). Fingerprints produced by other Redoubt clients always satisfy this.
- Presence timestamps above `2^42` are now rejected; valid Redoubt peers never produce them.
- `create_identity` (API used by tools and tests, not by normal startup) raises `FileExistsError` on an existing identity instead of overwriting it.
- `validate_new_contact` returns the canonical base64 of the public key; callers comparing raw pasted text may notice the normalized form.
- The status-bar message shown when the connection is lost while waiting for an ACK has new wording ("message remains in outbox, will be retried on reconnect").
- Release artifact names and formats are unchanged: `Redoubt-2.3.3-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.3-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
