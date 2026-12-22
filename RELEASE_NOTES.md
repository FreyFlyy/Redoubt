# Redoubt v2.3.3-rc.2

No production code changes have been made since v2.3.3-rc.1: this candidate only adds tests to the suite. Application behaviour, database schema, wire format, dependencies and artifacts are unchanged.

## Testing

- Expanded `tests/test_migration_recovery.py` (8 → 54 collected tests) to cover `redoubt/migration.py` at **100% (statements and branches)**:
  - interactive confirmation (TTY yes/no variants, EOF/KeyboardInterrupt, non-TTY auto-confirm);
  - identity loader edge cases: missing/short files, salt-only files, corrupted ciphertexts, valid AEAD with wrong-length plaintext, and every supported key format (current/legacy `time_cost`, direct key and identity subkey);
  - `_migrate_identity_file` fallback decryption paths, undecryptable file error, ignored `chmod` failure, salt preservation;
  - database migration: outbox and `secrets` entries that cannot be decrypted (counted as skipped, original kept as backup), legacy schemas without the `secrets` table, stale `.migrating`/`.pre-migration-backup` artifacts, double rename/restore failure;
  - legacy backups: WAL/SHM files, missing files, restore failures for `os.replace`/`os.unlink`;
  - complete `migrate_if_needed` branch matrix: old/new key-separated identity with and without legacy `time_cost=3`, old/new/missing/corrupted databases, cancellation, migration failure with rollback and retry, `finally` close errors, `load_identity_with_migration` / `create_storage_with_migration` paths.
- Added `tests/test_ui.py` (40 collected tests) to cover `redoubt/ui.py` at **100% (statements and branches)**:
  - settings save/load failure cleanup and permissions, `ContactItem` preview truncation (including very large unread badges) and markup escaping;
  - all modal screens and their button/escape/outside-click paths (confirm clear/quit/generic/revoke, menu, about, settings, Tor setup, identity card, version notice, contact list);
  - Add-contact form enter-key navigation, submit, storage failure and cancel paths;
  - message composition: trimmed submission, empty/too-long/over-limit cases, and exact UTF-8 byte limits for 2-byte and 4-byte characters;
  - sidebar reload/selection/preview updates, history rendering (pending/acked/outgoing/incoming, escaped markup, duplicate IDs), and network/UI callback guards including worker exceptions and callbacks arriving after the app closed;
  - version-check worker and popup decision paths (same version, failure, popup already open, update, regression) and Tor/onion enable/disable status transitions.
- Full suite: **788 passed** (was 702 at rc.1), verified across repeated runs. No test requires new dependencies.

## Compatibility

**Full backward compatibility with 2.3.3-rc.1**

- No application behaviour change, no database schema change and no wire format change; only test files were added/changed.
- Release artifact names follow the candidate version: `Redoubt-2.3.3-rc.2-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.3-rc.2-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
