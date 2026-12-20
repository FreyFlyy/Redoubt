# Redoubt v2.3.2-rc.2

## Bug Fixes

### Migration (identity / database)

- **Migration failure no longer locks the user out.** Previously, if the database migration failed after `identity.enc` had already been re-encrypted to the new key-separated format, the next launch would reject the correct passphrase with `WrongPassphraseError` (new-format identity + old-format database). `migrate_if_needed` now rolls back both legacy backups (identity and database) on any migration failure, and `_migrate_database` restores the original database if the final atomic rename fails. Migration is once again safe to interrupt.
- **`Storage.close()` is now called by the application on exit** (`app.py` `finally` block, before `ident.wipe()`), so the shared SQLCipher connection is always closed cleanly instead of being left open until process exit.
- **Half-migrated vaults no longer report "wrong passphrase".** If `identity.enc` is already in the new key-separated format but `redoubt.db` is still in the old single-key format (e.g. from a partial legacy migration), `migrate_if_needed` now detects the old database and migrates it instead of failing with `WrongPassphraseError` (after SQLCipher HMAC errors on page 1).

### Networking and session lifecycle

- **Socket-close race fixed (`OSError: EBADF`).** `recv_exact` no longer raises `Bad file descriptor` when another thread closes the socket concurrently (the `finally: sock.settimeout(None)` is now guarded). `_install_session` and `stop()` call `shutdown(SHUT_RDWR)` before `close()` to wake a reader blocked in `recv()`.
- **Superseded session no longer reports the contact offline.** `_read_loop` only emits the `offline` status callback when the torn-down session was actually the current one; a replacement live session keeps the contact shown as online.
- **Concurrent outbound connects are serialized per contact.** `_get_or_connect` now holds a per-contact connect lock through connect + handshake + install, so two parallel dials to the same peer can no longer make each side keep a different connection and close both. A connect that cannot acquire the lock within the configured timeout raises a clear `RuntimeError`.
- **Stale outbox flushes no longer dial after `clear_chat`.** `_flush_outbox_for_locked` returns early when there are no pending messages, so a flush thread spawned before a chat clear cannot open a connection to a peer that no longer has queued messages.

### Clear chat / revoke vs. watchdog and flush

- **ACK watchdog never retransmits a cleared message.** Before sending a resend packet, the watchdog re-checks under `pending_acks_lock` that the entry still exists; messages cleared by `clear_chat`/`drop_contact` after the snapshot are skipped.
- **Flush never sends a cleared message.** After releasing `_outbox_state_lock` and just before `session.send`, the flush re-checks `outbox_has(msg_id)`; a message removed by `clear_chat` in between is not transmitted.
- **Revoked contact history is not resurrected.** Inside the outbox state lock, the flush also verifies the contact still exists (`get_contact`); a contact deleted by `revoke_contact` mid-flush does not get a fresh history row stored for it.
- **MESSAGE_ACK ownership is enforced.** An ACK for a message belonging to another contact (or no pending message at all) no longer deletes that contact's outbox row; only the owning contact's ACK is processed.

### Protocol and message handling

- **MESSAGE timestamp is capped.** `validate_packet` rejects `timestamp > 2**42` (~year 2108). An authenticated peer could previously send an absurd timestamp that was stored and then crashed the UI thread (`OverflowError` in `datetime.fromtimestamp`) on every render of that chat.
- **Outbound handshake respects the configured timeout.** `read_packet` now accepts an optional `timeout` used for both the length and body reads; `_do_handshake_outbound` passes `hello_timeout` (10 s, 30 s onion) instead of the previous hard-coded 60 s / 30 s. Default (`None`) keeps the legacy limits for existing callers (`_read_loop`).
- **Base64 validation is strict.** `unb64` rejects malformed input (e.g. `!!!!`, `QUJD!`) via `validate=True` while still tolerating pasted internal whitespace/newlines, matching its docstring.
- **All UI callbacks are routed through `_safe_callback`** (presence, status bar, sender-mismatch, ratchet errors, store failures, flush, watchdog), and inbound handshake failures always close their socket in a `finally`, so a raising callback can no longer leak sockets or leave zombie sessions.

### Tor / onion

- **Control-connection timeout no longer leaks stale replies.** `ControlConnection.request` closes (poisons) the connection on timeout, so a late reply cannot be consumed by the next command (e.g. a timed-out `ADD_ONION` followed by `DEL_ONION` no longer reports a bogus success). `close()` also closes the buffered file object, releasing the file descriptor promptly instead of waiting for GC.

### Update check

- **Local pre-release versions no longer false-report "version check failed".** `classify` compares the numeric base of the local version (stripping a `-...` pre-release suffix, e.g. `2.3.2-rc.1`) while keeping remote version parsing strict. A local pre-release is offered an update only when its stable release (or a newer stable release) is publicly available: with `2.3.2-rc.2` installed and `2.3.2` as the latest release the "update available" popup is shown; if `2.3.2` is not yet published, nothing is shown because the rc is effectively the latest available.

## Testing

- New regression tests for every fix above: `tests/test_migration_recovery.py` (new), plus additions to `test_protocol.py`, `test_network_integration.py`, `test_app.py`, `test_tor_manager.py`, `test_update_check.py`, `test_storage.py`. The previously flaky `test_clear_chat_discards_messages_queued_for_an_unreachable_peer` now passes 25/25 in a loop.
- Full suite: **665 passed** (was 629 at rc.1), stable across repeated runs.

## Compatibility

**Full backward compatibility with 2.3.2-rc.1**

- No database schema change and no wire format change.
- Behaviour changes since rc.1: none that break interoperability; the fixes above only harden error paths and close race windows.

## Known limitations

- Key material held in immutable `bytes` objects (message keys, the wire key) cannot be zeroed in Python and may remain in memory until garbage collection. Unchanged, see `ARCHITECTURE.md` (Secure memory).
