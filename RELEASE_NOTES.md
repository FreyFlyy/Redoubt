# Redoubt v2.3.5

This stable release rolls up the v2.3.5 release candidates on top of v2.3.4. It hardens crash recovery, networking, the Windows installer and the release supply chain. There are no new messaging features and no database schema or wire-format changes.

## Security

Hardening:

- Release tags must be SSH-signed; the release workflow verifies them against a pinned key.
- Releases now include a signed SLSA v1 build provenance bundle.
- Python dependencies used by CI and builds are pinned with SHA-256 hashes and installed with `--require-hashes`.
- `packaging/install.ps1` verifies the archive against `SHA256SUMS` before extracting it, and takes auxiliary files from the release tag instead of `main`.
- The AppImage runtime is pinned and checksum-verified.
- The identity and backup directories are restricted to `0700`; identity files are written atomically with mode `0600`.
- Packet validation rejects non-string packet types and normalizes sender fingerprints to lowercase.

## Improvements

### Reliability

- Database migration is now recoverable after interruption: a migration journal records each phase, backups are verified before the database is replaced, and the swap is atomic. Rows are migrated in batches.
- Outgoing messages are stored and queued in a single transaction. Storage errors are reported in the UI, and an undecryptable outbox row is skipped instead of blocking the others.
- Fixed retransmission and session races, including a stale or repeated ratchet commit.
- Shutdown handles each component's errors separately and stops background loops promptly.

### Tor/Onion

- Tor is stopped gracefully, giving queued offline presence and close data time to be sent.
- Onion contacts without a live session are retried every 15 seconds (previously 60).
- An invalid stored onion key is reported, and a new address can be generated.
- Sessions completing after Onion has been disabled are discarded.

### Packaging, installation and CI

- AppImage and Windows ZIP builds are reproducible, and the release workflow checks it.
- The Windows installer stages the new files and restores the previous installation on failure.
- `install.sh` honors `DESTDIR` and `XDG_DATA_HOME`; the AppImage forwards command-line arguments when started without a terminal.
- PR Tests and releases run the same Ruff, compile, test, fuzzing and SonarCloud checks. The coverage gate rises from 75% to 90%, and Bandit fails on all severities.
- Added dependency audit, deprecation, OpenSSF Scorecard and LLM PR review workflows, and Dependabot configuration.

### Documentation

- Added a Quick Start, `pipx` instructions, a governance document and a code of conduct.
- Updated architecture, security, contribution and release documentation.

## Testing

- Extended tests for migration recovery, networking, Tor, UI, storage, installers and tag verification.
- Added Atheris fuzz targets for the packet and text parsers.

## Bug Fixes

- The selected theme is saved as soon as it changes, preserving other settings.
- Escape dismisses the confirmation dialogs.
- The chat view handles a contact that no longer exists.
- Tor is restarted if it was re-enabled while being disabled.
- Standard input is read as UTF-8 where the stream supports reconfiguration, and the application exit code is propagated.

## Compatibility

**Compatible with v2.3.4 data:**

- Existing identities, databases, settings and contacts continue to work. No database schema or wire-format change.
- New outbox entries record `created_at` in milliseconds instead of seconds. Existing rows are left unchanged and need no migration: the column is only used for ordering, and older second-based values still sort before newer ones.
- Downgrade caveat: if v2.3.4 queues messages while millisecond-based entries are still pending, it sends the new messages before the older ones for that contact.
- The minimum `textual` version in `pyproject.toml` is now `8.2.8` (previously `0.60.0`).
- Release artifacts: `Redoubt-2.3.5-x86_64.AppImage` (x86_64, glibc baseline 2.35) and `Redoubt-2.3.5-windows-x86_64.zip` (`redoubt/Redoubt.exe` + `redoubt/_internal/...`), with `SHA256SUMS` and `Redoubt-2.3.5-provenance.intoto.jsonl`.
