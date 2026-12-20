# Redoubt v2.3.2-rc.3

## Bug Fixes

### Migration (identity / database)

- **Half-migrated vaults no longer report "wrong passphrase".** If `identity.enc` is already in the new key-separated format but `redoubt.db` is still in the old single-key format (e.g. from a partial legacy migration), `migrate_if_needed` now detects the old database and migrates it automatically instead of failing with `WrongPassphraseError` (after SQLCipher HMAC errors on page 1). The existing contact and message data is preserved.

## Testing

- New regression test in `tests/test_migration_recovery.py` reproducing a new-format identity with an old-format database and verifying that the vault unlocks, migrates and keeps the stored contacts.
- Full suite: **665 passed** (was 664 at rc.2).

## Compatibility

**Full backward compatibility with 2.3.2-rc.2**

- No database schema change and no wire format change.
- Behaviour changes since rc.2: none; the fix only repairs the unlock path for half-migrated vaults.
