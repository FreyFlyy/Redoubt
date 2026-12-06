# Redoubt v2.3.2-rc.1

## Improvements

### Message delivery

- New safety net for the outbox: every 30 seconds (`OUTBOX_RETRY_INTERVAL`) the ACK watchdog re-flushes the outbox of each contact that has a live session. Before, a flush skipped because the per-contact flush lock timed out, or a message enqueued just after a running flush had listed the outbox, stayed queued until the next presence packet, handshake or new send. The retry never opens connections by itself and does not re-encrypt messages already sent on the session.
- The flush-lock timeout is now written to the log (it was only shown in the status bar) and the status bar message no longer refers to a worker that did not exist.
- Retransmission on a live session is still unbounded **by design** (no message may be lost; a message can only be deleted before it is acknowledged). This is now documented in `ARCHITECTURE.md`.

### Clear chat (`Ctrl+L`)

- Clearing a chat now also discards **the whole outbox of that contact**: messages that were sent but never acknowledged, and messages still queued for an offline peer, are no longer sent or retransmitted. Before, only the local history was deleted and the outbox kept being delivered (and re-inserted into the history of the cleared chat).
- Implemented by `NetworkManager.clear_chat()` (history + outbox in one transaction, pending ACKs dropped). `Storage.clear_history()` now also deletes the contact's outbox rows. A flush already running re-checks the outbox before storing or sending each message, so it cannot resurrect a cleared message.
- The confirmation dialog now says that undelivered messages are discarded.
- Limits: a message already on the wire at the moment of the clear may still reach the peer once; the peer's ratchet tolerates the resulting gap.

### Settings file

- `settings.json` is written atomically (temp file with mode `0600` + rename).

## Bug Fixes

- **Reader thread could die silently.** An exception raised while handling a packet (typically a UI callback, e.g. a screen already closed during shutdown) ended the reader thread without the cleanup. The session stayed in `sessions` with `alive = True`, the contact stayed shown as online and the ratchet keys were not zeroed. UI callbacks are now guarded (an error is logged and ignored, and the `MESSAGE_ACK` of a stored message is still sent); any other unexpected error closes the session through the normal cleanup. `_read_loop` dispatch is split into `_dispatch_packet`.
- **ACK watchdog could die silently.** An exception in the watchdog thread stopped all retransmissions until restart. Each scan and each message is now isolated: errors are logged and the loop continues.
- `save_settings` truncated `settings.json` before writing, so a failed write (e.g. disk full) left a corrupted file that was then read as empty settings. It no longer touches the old file until the new one is complete.
- `load_settings` returned any valid JSON, so a `settings.json` containing a list, string or number crashed the Settings screen with `AttributeError`. A file that is not a JSON object, or is not valid UTF-8, is now treated as empty settings.

### Testing / storage

- New `Storage.close()`: closes the shared SQLCipher connection under the same lock as every query. Closing it with `storage.conn.close()` while another thread was inside a query crashed the interpreter (segmentation fault in `sqlite3_column_decltype`). It showed up as a random crash of the test suite when a handshake thread outlived its test (reported on Python 3.14 with the system `sqlcipher3`). Test teardowns now use `Storage.close()`; a subprocess regression test reproduces the crash. The application itself never closed the connection while running, so users were not affected.

## Compatibility

**Full backward compatibility with 2.3.1**

- No database schema change and no wire format change.
- Behaviour changes: `Ctrl+L` now also deletes the outbox of the contact (undelivered messages are lost on purpose); a `MESSAGE_ACK` is now sent even if the UI callback for that message raises; queued messages for a connected peer can be delivered up to 30 s after a skipped flush instead of waiting for the next event; a `settings.json.tmp` file may exist briefly next to `settings.json`.

## Known limitations

- Key material held in immutable `bytes` objects (message keys, the wire key) cannot be zeroed in Python and may remain in memory until garbage collection. Unchanged, see `ARCHITECTURE.md` (Secure memory).
