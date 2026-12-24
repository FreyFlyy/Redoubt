# Redoubt v2.3.5-rc.1

This release candidate is a bugfix and robustness release on top of v2.3.4. It contains no new features and no database or wire-format changes: existing identities, databases, settings and contacts continue to work.

## Security

No known exploited vulnerability fixes. Hardening:

- Identity creation now writes `identity.enc` atomically (temp file + `os.replace`) and creates `~/.redoubt` with `0700` permissions instead of `0755`.
- Network: one corrupt stored public key no longer aborts the whole shared-IP inbound handshake candidate loop; `PeerMismatch` from unknown IPs is now handled through the clean handshake-failure path instead of being logged as an unexpected error with a traceback.
- The Windows installer now verifies the downloaded ZIP against the release `SHA256SUMS` before extraction, downloads auxiliary assets (icon, fonts) from the release tag instead of the moving `main` branch, stages the new files next to the installation and swaps them into place so a mid-install failure does not leave a broken installation, and resolves the latest release through the `/releases/latest` redirect instead of the unauthenticated GitHub API.
- The release workflow's Windows ZIP hygiene checks materialize the archive listing once instead of piping `unzip -Z1` into `grep -q`, removing the risk of SIGPIPE-induced false passes or failures under `set -euo pipefail`.
- `pyproject.toml` raises the `textual` floor from `>=0.60.0` to `>=8.2.8`, matching the APIs actually imported at module import time (`textual.theme.Theme`, etc.).

## Improvements

### Vault migration

- Migration recovery: two crash-partial states (identity migrated to the current cost, database still on the legacy-derived key) no longer lock the user out with `WrongPassphraseError`; a legacy-key fallback was added.
- Migration recovery: a crash between the database rename steps no longer silently starts with a fresh empty database: pre-migration backup/`.migrating` artifacts are detected at startup and recovery/completion runs, and database-open probes no longer create missing database files.
- SQLCipher connections are now reliably closed when a migration fails, avoiding leaked connections on the failure path (especially on Windows).

### Network and storage

- Per-contact connect-lock and flush-lock wait budgets now match the true worst-case handshake duration (connect + wire-key exchange + two handshake reads + margin), avoiding spurious "Timed out connecting"/flush-lock skips for concurrent operations.
- Network shutdown: `stop()` now closes the presence loop and in-flight onion handshakes deterministically, so no post-stop dials or onion sessions are installed after `stop_onion`.
- Storage: a corrupt outbox row no longer wedges all pending messages for a contact (per-row decrypt error handling), and contacts whose stored JSON is missing fields render the existing decrypt-error placeholder instead of raising.
- Ratchet: removed an unreachable skipped-key eviction loop and tightened the `commit_skipped` stale/destroyed-state contract.
- Protocol/storage cleanups: `unb64()` now raises `TypeError` on non-string input as documented; fingerprint hex validation normalizes case so uppercase fingerprints match; `Storage`'s `db_path` default no longer freezes the import-time database path.

### Tor/onion and UI

- UI: the Tor off→on toggle race is reconciled — when a pending disable completes and the saved `use_tor_onion` setting is on while Tor is not ready, the onion service is restarted.
- `OnionService.enable()` cancellation and Tor-failure window fixed: cancellation is cleared inside the operation lock, cancellation during startup aborts cleanly, and a Tor failure between `wait_ready()` and the READY transition is reported as an error instead of leaving the service READY over a dead Tor.
- UI: regenerating the onion key clears the stale stored-key error state, so the settings dialog no longer suggests toggling the switch off and on to retry.
- UI: the theme choice is persisted immediately on toggle instead of only on confirmed quit, and the byte counter warning color is refreshed for the current input.
- UI: `render_history` no longer crashes with `KeyError` when the selected contact disappears; stale selection and the chat log are cleared on contact reload.
- UI: Escape now cancels the clear-screen, quit and revoke confirmation dialogs like every other modal.

### Shutdown, launcher and Tor manager

- Application shutdown cleanup is exception-isolated: each step is guarded and the database close and identity wipe always run even if an earlier cleanup step raises.
- Launcher: the application exit code is now propagated (`sys.exit(main())`), and the Windows console encoding (including stdin) is configured before importing the application.
- `tor_manager`: an unexpected control-connection close now terminates the Tor process, the final post-kill wait handles `TimeoutExpired` instead of letting it escape, and a failed control send closes the connection/socket before raising `TorError`.

### Packaging, build and documentation

- The Windows build script's cache cleanup now removes files before their containing directories (and tolerates already-removed paths), keeping the remaining-content verification intact.
- Documentation: corrected the wire-frame size description (4-byte length prefix + 4124-byte `MAX_FRAME_SIZE` = 4128-byte wire frame) and the contact-revocation UI path (`Menu` → `Contact list`).
- `themes.py`: moved the module docstring above the `textual.theme` import so the module documentation is preserved.

## Testing

- Added regression tests covering the Tor toggle reconciliation, `OnionService` cancellation/failure windows, onion key regeneration state cleanup, immediate theme persistence, stale-contact history rendering, Escape cancellation on confirmation modals, shutdown cleanup isolation, launcher source ordering/exit code, Tor manager control-close/termination/send failure paths, and the updated core fixes.
- Full test suite: **836 passed** (788 baseline tests, 43 new regression tests from this release and 5 from the merged high-delay/onion-fix work). No new test dependencies were introduced.

## Bug Fixes

- Fixed vaults being permanently locked out when the identity was already migrated but the database remained on the legacy-derived key.
- Fixed a crash between database rename steps silently starting with a fresh empty database instead of recovering from pre-migration artifacts.
- Fixed leaked SQLCipher connections when a migration fails.
- Fixed identity file creation not being atomic and `~/.redoubt` permissions being too permissive.
- Fixed a single corrupt stored public key aborting the shared-IP inbound handshake candidate loop, and `PeerMismatch` from unknown IPs being logged as an unexpected error.
- Fixed spurious connect/flush-lock timeouts under concurrent operations and non-deterministic network shutdown.
- Fixed a corrupt outbox row wedging pending messages and contacts with incomplete JSON raising instead of showing the decrypt-error placeholder.
- Fixed `OnionService` reporting READY over a dead Tor, losing cancellation during startup, and leaving a stale error after key regeneration.
- Fixed the Tor off→on toggle race leaving Tor off despite `use_tor_onion=true`.
- Fixed UI theme changes not being saved without a confirmed quit and stale theme colors in the byte counter.
- Fixed `render_history` raising `KeyError` when the selected contact disappeared and stale selection surviving contact reload.
- Fixed Escape not cancelling the clear-history, quit and revoke confirmation dialogs.
- Fixed shutdown cleanup skipping database close and identity wipe if an earlier step raised.
- Fixed the launcher discarding the application exit code and configuring Windows encoding too late.
- Fixed `tor_manager` leaving the Tor process alive on an unexpected control close, letting a final wait timeout escape, and leaking the control socket on a failed send.
- Fixed the Windows installer trusting a moving branch for assets and installing non-atomically without checksum verification.
- Fixed the release workflow ZIP hygiene check risking SIGPIPE-induced false results under `pipefail`.
- Fixed the Windows build script cache cleanup failing on the caches it removes.
- Fixed the declared `textual` dependency floor being incompatible with imported APIs.
- Fixed documentation describing the wire-frame size and contact-revocation UI path incorrectly.

## Compatibility

**Full backward compatibility with 2.3.4:**

- No new features, no database schema change and no wire-format change. Existing identities, databases, settings and contacts continue to work.
- Runtime dependency versions are unchanged; only the declared `textual` floor is raised to the version already pinned by the packaging constraints.
- Release artifact names follow the release candidate version: `Redoubt-2.3.5-rc.1-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.5-rc.1-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS`.
