# Redoubt v2.3.2

## Security

No known exploited vulnerability fixes. Hardening:

- Packet field validation now rejects malformed base64 strictly (while still accepting pasted base64 containing whitespace/newlines) and caps message timestamps at `2^42` to avoid overflow.
- `settings.json` is written atomically through a private temporary file (`0600`) and renamed into place, so a failed write can no longer leave a truncated or partial settings file. Non-object or invalid UTF-8/JSON settings content is ignored safely.
- Database shutdown now closes the shared SQLCipher connection under the same lock used by all queries, preventing a race between closing the connection and another thread executing a query.
- A failed or partial database migration now restores the legacy identity/database backups and removes the `.migrating` file instead of leaving the user locked out.

## Improvements

### Message delivery and connection handling

- Added an outbox safety net: every 30 seconds the ACK watchdog re-flushes the outbox of contacts with a live session, covering flushes skipped because of lock timeouts or messages enqueued after a flush started. Already-sent messages are skipped and nothing is duplicated.
- The ACK watchdog no longer exits on an unexpected error: errors are logged and the next scan continues. One bad pending entry no longer prevents retransmission of the others.
- UI callback failures (`on_message`, `on_ack`, `on_status`, status-bar messages) are logged and ignored instead of killing a reader thread; an already stored message still sends its `MESSAGE_ACK`.
- Unexpected errors while handling a packet close the session through the normal cleanup path, leaving queued messages in the outbox.
- Outbound connection attempts are serialized per contact, preventing concurrent dials from installing conflicting sessions that could both be closed.
- Inbound handshake failures and discarded sessions now always close their socket. Session shutdown uses `shutdown()` before `close()` so reader threads blocked in `recv()` wake up.
- `MESSAGE_ACK` handling validates sender and contact ownership: duplicate or cross-contact ACKs cannot delete another contact's outbox row. RTT is sampled only for sends that were never retransmitted (Karn).
- **Clear chat** (`Ctrl+L`) now deletes the contact's history **and its entire outbox** in one transaction and cancels pending retransmissions. Undelivered messages are discarded and will not be sent afterward; the confirmation dialog states this explicitly. The contact itself is kept.
- `read_packet` accepts an explicit timeout used for both length and body reads (used by the handshake timeout); resetting a socket timeout after concurrent close no longer raises.

### Storage, migration and settings

- Added a thread-safe, idempotent `Storage.close()`; the application now closes storage before wiping the identity on both normal and error exits.
- `Storage` supports database paths without a parent directory component.
- Migration recovery handles the "identity already new format, database still old format" state by migrating the database instead of reporting a wrong passphrase.
- If the final database rename fails during migration, the original database is restored in place.
- Failed migrations restore legacy identity/database backups and clean up partial migration files.
- Settings loading tolerates invalid UTF-8, invalid JSON and valid JSON that is not an object.

### Update check

- Pre-release versions (e.g. `2.3.2-rc.N`) are compared by their numeric base against the latest published stable release. An RC is no longer reported as a regression when the stable release does not exist yet; an update is offered only once the latest stable is at or above the RC base.
- Remote pre-release versions are never offered as updates.

### Tor control connection

- A timeout while waiting for a Tor control reply now closes the connection so a late reply cannot be consumed by the next command.
- Closing the control connection sets the closed flag and closes the underlying file object promptly, releasing its file descriptor.

### Build, packaging and release automation

- Added `.github/workflows/build-release.yml`: on every `v*` tag push the workflow validates the annotated tag and versions, runs the full test suite and security scans (`pip-audit`, `bandit`), builds the Linux AppImage and Windows ZIP from the tagged commit, verifies their structure and glibc/PE requirements, generates and verifies `SHA256SUMS`, and publishes the GitHub Release with the three assets automatically.
- Added `packaging/build-windows.ps1` (PyInstaller `--onedir`, ZIP layout `redoubt/Redoubt.exe` + `redoubt/_internal/...`), pinned dependency constraints for Linux and Windows (`packaging/constraints-linux.txt`, `packaging/constraints-windows.txt`), and pinned appimagetool 1.9.1.
- Added release automation scripts under `developers/`: `promote_rc_to_stable.sh`, `p1_checksums.sh`, `p2_appimage.sh`, `p6_verify_tag.sh`, `verify_versions.sh`, `release_checks.sh`, and their documentation in `developers/DOCUMENTATION.md`.
- Added `RELEASE_STRUCTURE.md` and updated `RELEASE_WORKFLOW.md` to document the automated tag-to-Release process. Removed the redundant `release-tests.yml` workflow (its tests and security checks are part of the release workflow).
- `packaging/build-appimage.sh` now uses the Linux constraints file automatically and prints `pip freeze` for traceability.
- Added a README comparison table and updated `ARCHITECTURE.md` with delivery, database-connection and settings-write behavior.

## Bug Fixes

- Fixed a segmentation fault caused by closing the shared SQLCipher connection while another thread was still using it.
- Fixed half-migrated states where the identity was in the new format but the database remained in the old format, which was incorrectly reported as a wrong passphrase.
- Fixed migration failures that could leave the original database missing or the legacy files not restored.
- Fixed cancellation/clear-chat races where a running outbox flush could store or send a message that had just been cleared.
- Fixed a stale outbox flush dialing a contact even when no pending messages remained.
- Fixed UI callback exceptions killing session reader threads and preventing message acknowledgements.
- Fixed outbound connection races caused by simultaneous dials to the same contact.
- Fixed leaked inbound sockets on failed handshakes and discarded sessions.
- Fixed ACK watchdog termination on unexpected exceptions and one bad entry starving other retransmissions.
- Fixed Tor control connections consuming a late reply after a timeout, and delayed file-descriptor release on close.
- Fixed `settings.json` being truncated when saving failed halfway.
- Fixed false "possible regression" notices for pre-release builds when the latest stable was older than the RC base.
- Fixed protocol acceptance of malformed base64 and timestamps exceeding the supported range.
- Fixed `recv_exact` raising `OSError` when resetting a timeout on a socket closed concurrently.

## Compatibility

**Full backward compatibility with 2.3.1**

- No database schema change and no wire format change.
- Existing identities, databases and settings continue to work; migration changes only improve recovery from interrupted or failed migrations.
- Input validation is stricter only for malformed packets (invalid base64 and timestamps above `2^42`), which valid Redoubt peers do not produce.
- Release artifact names and formats are unchanged: `Redoubt-2.3.2-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.2-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
