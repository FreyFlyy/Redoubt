# Architecture

Internals referenced from the main [README](./README.md#security-model): layers, identity, trust model, protocol, message cryptography, storage, rate limiting, operational parameters, secure memory and CI/CD workflow architecture (including Ruff and SonarCloud integration).

Describes implemented behavior, not planned design (that belongs in the README's [Roadmap](./README.md#roadmap)).

---

## Layered architecture

```text
┌─────────────────────────────────────────┐
│  UI (Textual)                           │  ui.py
├─────────────────────────────────────────┤
│  Application layer: contacts, outbox,   │  network.py, app.py
│  presence, retry/ACK                    │
├─────────────────────────────────────────┤
│  Message layer: Double Ratchet,         │  ratchet.py, crypto.py,
│  AES-256-GCM per message + AAD          │  protocol.py
├─────────────────────────────────────────┤
│  Wire layer: opaque framing,            │  protocol.py, network.py
│  authenticated wire key, fixed padding  │
├─────────────────────────────────────────┤
│  Transport: raw TCP                     │
└─────────────────────────────────────────┘
     │
┌─────────────────────────────────────────┐
│  Persistence: SQLCipher (whole file) +  │  storage.py
│  per-field encryption (vault key)       │
└─────────────────────────────────────────┘
```

The wire encryption and message encryption are independent cryptographic layers:

- **Wire layer:** protects packets in transit between connected peers.
- **Message layer:** provides per-message encryption, forward secrecy and post-compromise security through the Double Ratchet.
- **Persistence layer:** protects locally stored data at rest.

Wire keys, root keys and chain keys use distinct HKDF/HMAC `info` labels (domain separation), preventing direct cross-protocol key reuse between derivation contexts.

**Vault key separation:** the master vault key (derived from the passphrase via Argon2id) is **not used directly** for encryption. Instead, two independent subkeys are derived via HKDF-SHA256 with distinct `info` labels (see [Identity](#identity)).

---

## Identity

- Permanent X25519 keypair per installation, generated on first run.
- Fingerprint = SHA-256 of the raw public key, hex, 64 characters.
- Private key encrypted at rest with a local **vault passphrase** (never transmitted over the network), derived via Argon2id (256 MiB, 4 iterations, 4 lanes).
- The master vault key is **not used directly** for encryption. Two independent subkeys are derived via HKDF-SHA256 with distinct `info` labels:
  - Identity subkey (`VAULT_KEY_IDENTITY_LABEL`) → encrypts `identity.enc` (AES-256-GCM)
  - Database subkey (`VAULT_KEY_DATABASE_LABEL`) → passed to SQLCipher as `PRAGMA key` for `redoubt.db`
- One secret (the passphrase) protects both files, but the encryption keys are cryptographically separated. Compromise of the master vault key (via passphrase brute-force or live process access) exposes both subkeys and therefore both `identity.enc` and `redoubt.db`.

---

## Trust model (contacts)

Adding a contact: name, IP, base64 public key and claimed fingerprint. Automatic verification that `SHA-256(pubkey) == fingerprint` before saving, through the shared `contact_validation.py` used by both the CLI and the UI form. The CLI additionally asks for an explicit yes/no confirmation before saving.

There is no separate "verified/unverified" state per contact: a contact is either present in the list (added after a successful fingerprint verification) or absent.

Connections, in both directions, require the peer to already be a saved contact:

| Direction | Behavior |
|---|---|
| Outbound | Authenticated handshake against the static key saved for that contact. If the peer responds with a fingerprint different from the expected one, the connection is dropped (`PeerMismatch`). |
| Inbound | The sender's IP must match at least one saved contact's IP, otherwise the handshake fails immediately. If several contacts share the same IP, every matching static key is tried against the incoming HELLO (`_establish_wire_key_candidates`); the fingerprint claimed inside the HELLO payload is then checked against the fingerprint of the specific candidate whose key actually decrypted it (`_read_packet_multi_key` → `_do_handshake_inbound`). A mismatch is a `PeerMismatch`, and no session is created. |

Revocation: from the UI (`Menu` → `Contact list` → `Revoke`, with a confirmation dialog) or via `--remove-contact` (which additionally requires the contact's fingerprint and public key as an anti-mistake confirmation, not as a security check, since a public key is not secret). Both paths delete the contact along with its history and outbox. The UI path also calls `NetworkManager.drop_contact()`: it closes the live session, wipes the Double Ratchet state, drops pending ACKs and in-RAM presence, and any handshake still in flight for that contact is discarded (`_install_session`).

---

## Protocol

Packet types: `HELLO`, `HELLO_ACK`, `MESSAGE`, `MESSAGE_ACK`, `PRESENCE`, `PRESENCE_ACK`, `CLOSE`.

### Framing

```text
[4-byte big-endian length] [AES-GCM nonce, 12 bytes] [ciphertext + tag]
```

The packet's JSON (type included) is never visible in plaintext on the wire: it is encrypted with the session wire key before touching the socket.

### Padding

Fixed 4096-byte block for every packet, regardless of type: the serialized JSON packet is padded up to 4096 bytes before transport encryption. The encrypted body is 4124 bytes (`MAX_FRAME_SIZE`): 12-byte nonce + 4096-byte ciphertext + 16-byte GCM tag. With the 4-byte big-endian length prefix, the full wire frame is 4128 bytes.

A message at the `MAX_MESSAGE_BYTES` limit (2500 bytes) comfortably stays under the threshold once encrypted and base64-encoded.

### Ghost mode (dummy traffic)

Ghost mode is opt-in and per-contact (`Ctrl+G` in the UI, persisted in the `ghost_contacts` table with its `interval_seconds`). While the session is live, `NetworkManager` sends dummy `MESSAGE` packets using the same Double Ratchet step, packet fields, fixed 4096-byte padding and `MESSAGE_ACK` flow as real messages. On the wire an observer sees the same frame size and schema. The dummy payload carries a private sentinel (`ghost.GHOST_MARKER`) inside the message-layer ciphertext; the receiver advances the ratchet, ACKs it and drops it without storing it in history/outbox or invoking UI callbacks. Dummies are never written to the local database and are not retransmitted after a session dies.

Dummy bookkeeping is kept out of persistent and outbox state: the sender tracks dummy ids only in `pending_acks` (`"dummy": True`), does not add them to `session.sent_msg_ids`, and skips `delete_outbox()` on their ACK. On the receiver, the dummy id is kept only in a bounded in-memory dedup window (`MAX_SEEN_DUMMY_IDS = 1024`, FIFO) so retransmissions can be re-ACKed without advancing the ratchet again.

Timing uses fixed per-contact intervals (`ghost.GHOST_INTERVALS = (0, 10, 5, 2, 1)` seconds, where `0` is OFF); `Ctrl+G` cycles through them. At each scheduled slot, `NetworkManager` sends one pending real message from the outbox if there is one, otherwise it sends a dummy packet. Real messages queued while Ghost mode is active wait for the next slot, and the scheduler keeps one packet per slot rather than bursting the outbox.

With Ghost mode enabled on both peers, kept permanently active, and both peers continuously connected, each direction carries wire-identical packets at a fixed interval. Under those conditions, a passive network observer cannot distinguish real messages from dummy packets, so real-message timing cannot be derived from packet timing. This property is limited to the scenario where both peers are permanently online and using Ghost mode.

### Wire key

Always authenticated (Noise-KK-style): two cross static-ephemeral DHs plus one ephemeral-ephemeral DH, requiring both sides to possess and know the other's static key (see [Trust model](#trust-model-contacts)).

If the candidate for the static key is not available, the handshake always fails (fail-closed). There is no unauthenticated fallback mode in this version.

When more than one static key is tried as a candidate (shared-IP case), a successful decrypt only proves the sender holds one of the candidates' private keys, not which one.

The fingerprint the sender claims inside the HELLO/HELLO_ACK payload is therefore cross-checked against the fingerprint of the specific candidate that won the match, before the session is created.

This binding is what actually authenticates the sender's identity in the shared-IP case; successful decryption alone is not sufficient.

---

## Message cryptography

### Session establishment

Each session initializes its message ratchet using an ephemeral Diffie-Hellman key exchange.

The root key is derived from three DH contributions:

- `DH-EE`: ephemeral-to-ephemeral.
- `DH-SE`: static-to-ephemeral.
- `DH-ES`: ephemeral-to-static.

The three contributions are combined and passed through the root key derivation function.

The previous static-static-only root derivation has been removed. Session root keys therefore depend on ephemeral secrets rather than solely on permanent identity keys.

The resulting root key initializes the Double Ratchet.

### Double Ratchet

Each session maintains an independent Double Ratchet state, implemented in `ratchet.py`.

It combines two mechanisms:

**Symmetric-key ratchet**

- A separate sending chain and receiving chain are maintained.
- Each chain advances independently using a one-way HMAC-SHA256-based KDF.
- Every message receives an independently derived message key.
- Previous chain keys are explicitly zeroized when no longer needed.

**Diffie-Hellman ratchet**

- Fresh DH key material is introduced during ratchet transitions.
- DH outputs are mixed into the root key derivation.
- Root key evolution establishes new sending and receiving chains.
- Previously consumed DH private keys are discarded when no longer needed.

**Skipped message keys**

- Temporarily stores message keys required to decrypt out-of-order messages.
- Skipped keys are bounded by `MAX_CHAIN_SKIP = 200`.
- An additional global storage limit of 1000 skipped keys prevents unbounded accumulation.

### Message encryption

- **AES-256-GCM per message**, using a unique derived message key.
- **AAD authentication:** binds message metadata, including type, ID, sender, timestamp, chain index and DH ratchet metadata (`dh`, `pn`).
- Ratchet metadata is validated before being accepted.
- Invalid or forged packets do not advance ratchet state.

### Two-phase message reception

The ratchet uses a two-phase receive API:

1. `prepare_receive()`: validates and prepares message decryption without committing ratchet state, returning a one-shot `commit` callback.
2. `commit()`: the returned callback advances the ratchet state after successful processing.

Commits are one-time operations and reject stale state transitions.

This prevents invalid packets or stale receive operations from advancing or corrupting the ratchet state.

### Security properties

**Forward Secrecy (FS)**

Previously consumed message keys cannot be recovered from subsequent ratchet state. Compromise of the current ratchet state does not automatically expose messages whose keys have already been consumed and discarded.

**Post-Compromise Security (PCS)**

Fresh DH ratchet material can restore confidentiality after a temporary compromise, provided the attacker no longer controls the endpoint or its current state.

**Message Key Isolation**

Compromise of an individual message key does not reveal previous or subsequent message keys derived from the same chain.

**Identity Key Compromise Resistance**

Stealing a static identity key alone is insufficient to reconstruct previously established session root keys because those keys depend on ephemeral DH secrets.

**Post-Quantum Readiness (Store-Now-Decrypt-Later)**

The implementation does not provide post-quantum security. Asymmetric cryptography uses X25519 (identity keys and session handshakes, ECDH over Curve25519) and Ed25519 (the onion service key seed handed to Tor). Key derivation uses HKDF-SHA256 (root keys, wire keys and vault subkeys) and HMAC-SHA256 (the Double Ratchet chains), and symmetric encryption uses AES-256-GCM. A future Cryptographically Relevant Quantum Computer (CRQC) running Shor's algorithm can break X25519 (and Ed25519), recovering static identity keys and all ephemeral DH secrets from recorded handshakes. This enables **harvest-now-decrypt-later** attacks: a passive network observer who records today's encrypted traffic can, once a CRQC exists, retroactively decrypt all past communications (wire layer, message layer, and—if the vault passphrase is also compromised or brute-forced—the at-rest database). No hybrid PQC KEM (e.g., ML-KEM/X25519) or PQC signatures are currently implemented. This is a known limitation; migration to post-quantum cryptography is planned for v3.0.0 (see README Roadmap).

Each TCP handshake establishes a new session and initializes a fresh Double Ratchet.

Ratchet state is not persistently maintained across separate TCP sessions.

Unconfirmed outbox messages are re-encrypted using the new session ratchet after reconnection. Within an established session, retransmissions reuse the already-encrypted packet rather than consuming additional ratchet steps.

**Delivery guarantee and failure handling (`network.py`)**

- **Atomic outgoing persistence:** sending a message calls `Storage.enqueue_outgoing_message()`, which writes the outgoing `messages` row and the `outbox` row in a single transaction with the same message id and timestamp. If either write fails the transaction is rolled back, so no orphan history row can remain outside the outbox. `ON CONFLICT(id) DO NOTHING` makes duplicate-id retries idempotent without suppressing NOT NULL or other constraint errors, and the UI keeps an outgoing message visibly dimmed while its id is still in `outbox` (`get_pending_ids()`). The flush reuses the stored history timestamp when sending and still calls idempotent `store_message()` for legacy outbox-only rows.
- A message is removed from the outbox only when its `MESSAGE_ACK` arrives (or the user deletes it before that). Retransmission on a live session has **no retry limit by design**: only the backoff grows (capped by `RTO_BACKOFF_CAP`), so a silent but connected peer is retried until the session ends, after which the message is re-encrypted on the next session.
- Outbox safety net: every `OUTBOX_RETRY_INTERVAL` the ACK watchdog re-flushes the outbox of each contact with a live session (never dials by itself). It covers a flush skipped because the per-contact flush lock timed out, or a message enqueued after a running flush had already listed the outbox. Already-sent messages are skipped, so it does not duplicate.
- A UI callback (`on_message`, `on_ack`, `on_status`, retransmission status) that raises is logged and ignored: it does not stop the reader thread and does not prevent the `MESSAGE_ACK` of an already stored message.
- Any other unexpected exception while handling a packet closes that session through the normal cleanup (ratchet destroyed, session removed, contact reported offline). The queued messages stay in the outbox.
- The ACK watchdog never exits on an error: an exception is logged and the next scan runs.
- **Clear chat (`Ctrl+L`)** is the only user action that discards undelivered messages. `NetworkManager.clear_chat()` deletes the contact's history **and its whole outbox** in one transaction and drops its `pending_acks`, so nothing sent-but-never-acknowledged or still queued is sent (or retransmitted) afterwards. The contact is kept. It is serialized with the store/encrypt/register step of a flush by `_outbox_state_lock` (held only for database and CPU work, never during socket I/O), and a flush re-checks that each message is still in the outbox before storing or sending it, so a flush that listed the outbox just before the clear cannot resurrect a message. Limits: a message already past the last outbox check when the chat is cleared may still be delivered once (it is neither retransmitted nor stored locally); if the peer never received a message that had already been encrypted, its ratchet sees a gap in the chain, which the skipped-key mechanism tolerates (`MAX_CHAIN_SKIP`).

The ratchet protects message traffic, not historical messages stored in the local database. Database confidentiality continues to depend on the vault key.

A compromise of the complete live ratchet state can expose the current communication window until fresh DH material is introduced.

Double Ratchet does not prevent an attacker possessing a compromised identity key from impersonating that identity.

---

## Storage

SQLite via SQLCipher: the entire `.db` file (schema, indexes and WAL included) is encrypted until the **database subkey** (derived from the master vault key via HKDF-SHA256 with label `VAULT_KEY_DATABASE_LABEL`) is supplied (`PRAGMA key` in `_open_db_with_migration`, called by `Storage.__init__`, explicitly verified with a check query before proceeding).

On top of that, per-field encryption (`crypto.vault_encrypt` using the same database subkey) protects sensitive fields (contact name, public key, message text, outbox text and the `ip`/`peer_ip` copies inside the encrypted blobs). Note that `contacts.ip` is also stored in a plaintext column for lookups (`get_contact_by_ip`).

Columns that stay in plaintext **inside** the unlocked database (contact `fingerprint` and `ip`, message/outbox `contact_fingerprint`, `ghost_contacts.contact_fingerprint` and `interval_seconds`, ids, timestamps, direction, unread flag, attempts, secret names): needed for SQLite indexing and querying without decrypting every row.

This is not an external-facing plaintext exposure: the entire database file remains encrypted at the SQLCipher level.

**Atomic outgoing enqueue.** `Storage.enqueue_outgoing_message()` inserts the outgoing `messages` history row and the corresponding `outbox` row in one transaction with one message id and timestamp; conflicts are ignored only for duplicate ids (`ON CONFLICT(id) DO NOTHING`), and a failure on either write rolls back both. `store_message()` remains idempotent (`INSERT OR IGNORE`) for incoming messages, retries and legacy outbox-only callers, while pending state is derived exclusively from the `outbox` table (`get_pending_ids()`).

**At-rest protection model:** all persistent secrets (identity private key, contacts, messages) are ultimately protected by the **vault passphrase**. The Argon2id KDF (256 MiB, 4 iterations, 4 lanes) slows brute-force, but a weak passphrase remains the single point of failure. If an attacker obtains `~/.redoubt/identity.enc` and `~/.redoubt/redoubt.db` and cracks the passphrase (or extracts the master vault key from a live process), **all stored data is compromised**. The Double Ratchet does not protect messages already stored in the database against vault key compromise.

### Vault migration

Legacy vault formats (the pre-v2.1.1 single-key format and the legacy Argon2id `time_cost=3` derivation) are migrated automatically to the current key-separated format (identity subkey and database subkey derived from the master vault key, see the storage key model above) with the current KDF parameters. The user confirms the migration interactively; in non-interactive contexts it is auto-confirmed.

- **Persistent journal.** Progress is recorded in `redoubt.db.migration-journal` next to the database (mode `0600`) as versioned JSON with a monotonic phase: `started` → `backups_created` → `identity_migrated` → `migrating_built` → `db_swapped` → `complete`. Each checkpoint is written atomically (temp file + `fsync` + `os.replace` + best-effort directory `fsync`) after the step completes. The journal contains file basenames and phase metadata only, never key material, salts or passphrases. It is deleted on successful completion or clean rollback/cancel.
- **Crash-atomic swap.** The current database is *copied* (never moved) to a verified `.pre-migration-backup`, including its `-wal`/`-shm` sidecars; the old WAL is then checkpointed (`PRAGMA wal_checkpoint(TRUNCATE)`). The replacement `.migrating` database is built with streamed, re-encrypted row copies, committed, and verified to open with the database subkey and contain all required tables. The live path is updated by a single atomic `os.replace`, after removing the old sidecars, so there is no moment when `redoubt.db` is missing or paired with foreign WAL/SHM files. Any skipped/undecryptable rows are reported on stderr and the backup is retained.
- **Startup recovery.** On the next launch the journal is read first and recovery is phase-driven: discard an unswapped `.migrating`, finalize a verified swapped database (with the usual confirmation prompt) and move its sidecars, restore a backup, or clean up artifacts. If the journal is missing, corrupt, or has an unknown version/phase, recovery falls back to artifact-presence heuristics; a corrupt or misleading journal never deletes a valid database or backup or locks the user out.
- **KDF cost control.** Master-key derivations are cached per `migrate_if_needed()` call, keyed on the salt and actual Argon2id parameters, reducing worst-case derivations from up to 8 to 2. The cache is strictly per-call and cleared on exit, consistent with the key-lifetime stance in **Secure memory**.

**Residual risks:** WAL with `synchronous=NORMAL` protects against process kill, not sudden power loss. Concurrent app instances are not serialized by a migration lock (a concurrent-launch guard is a possible follow-up).

---

## Rate limiting

Sliding window, three distinct uses:

- `ByteRateLimiter`: byte budget per already-established session (anti-flood/spam), weighted by bytes exchanged.
- `ConnectionFloodGuard`: limit on new TCP connections per source IP before the handshake.
- `GlobalSessionCap`: global cap on the number of concurrently active sessions (all contacts), independent of the number of distinct IPs used.

---

## Onion network (optional)

Everything here is inert unless *Use Tor/Onion network* is on (`settings.json`, off by default).

**Contact ids.** A contact is identified by a contact id: the fingerprint for IPv4 contacts (so contacts saved before this feature are unchanged) and `<fingerprint>-onion` for onion contacts. Messages, outbox, sessions, ratchets and presence are all keyed by contact id, so the same key can be saved once per transport with fully independent state. `Session.peer_fingerprint` is always the real fingerprint (authentication, sender checks, session tie-break); `Session.contact_id` is the storage/UI key.

**Outbound.** Onion contacts are dialed through the SOCKS5 port of Redoubt's private Tor with the hostname sent as a domain name (Tor resolves it; the machine never does). Timeouts are longer (60 s connect, 30 s handshake). A SOCKS reply meaning "service offline" is silent; other errors reach the status bar. Presence retries to an onion contact without a live session are limited to one per 15 s (same cadence as `PRESENCE_INTERVAL`); the retry clock starts only when a dial is actually launched.

**Inbound.** The onion service forwards to a **loopback-only** listener on a random port. Tor connects from 127.0.0.1, so there is no source address to narrow candidates: the handshake tries every onion contact's key (the same trial decryption already used for IP contacts), and the winning candidate must match the fingerprint claimed in HELLO. A peer saved only as an IP contact is refused on this listener. All inbound onion connections share one flood-guard bucket (20 per 10 s) and the global session cap.

**Onion service key.** 32-byte Ed25519 seed in the `secrets` table (SQLCipher plus field-level encryption, name authenticated inside the blob). It is handed to Tor at runtime with `ADD_ONION ED25519-V3` over the control port, so Tor never persists it. Redoubt checks that the ServiceID returned by Tor equals the address it derived itself, and refuses to continue otherwise.

**Tor process.** `tor_manager.py` writes a torrc (`ClientOnly`, `NoExec`, `SocksPort auto`, `ControlPort auto`, cookie auth), authenticates with SAFECOOKIE (so a rogue listener on the control port cannot impersonate Tor or learn the cookie), and sets `__OwningControllerProcess` so Tor exits when Redoubt does, even after a crash. On a normal stop Redoubt sends `SIGNAL SHUTDOWN` and gives Tor a short grace period to flush pending stream data and `END` cells before forcing `SIGNAL HALT`, so the peer receives offline/CLOSE promptly instead of waiting for its idle timeout. When running from a PyInstaller/AppImage build the bundled `LD_LIBRARY_PATH` is not passed to the system `tor`.

**Not covered.** Onion client authorization and proof-of-work DoS defenses are not used; an attacker who knows your address can open connections to it. Descriptor publication is reported from Tor's `HS_DESC UPLOADED` event.

## Update check (optional)

`update_check.py`: stdlib-only module (`urllib`), no dependency on the rest of the package. Runs only if `check_version_at_launch` is `true` in `~/.redoubt/settings.json` (toggle: `Menu` → `Settings`); missing, `false` or non-boolean values mean off.

- **Request:** one HTTPS `GET` to `https://api.github.com/repos/FreyFlyy/Redoubt/releases/latest`, 5 s timeout, TLS certificate verification on, generic `User-Agent` (no version or OS), response capped at 1 MiB. Runs in a worker thread: the UI never waits for it.
- **Parsing:** the tag must be `MAJOR.MINOR.PATCH` (optional leading `v`); anything else (pre-release suffixes included) is rejected, not guessed. Versions are compared as integer tuples.
- **Outcome:** remote > local shows an "update available" popup; local > remote shows a "possible regression" popup (withdrawn release, rollback or development build: the check cannot tell them apart); equal stable versions show nothing. For a local pre-release (`X.Y.Z-rc.N`), an update is offered only when the latest stable release is `>= X.Y.Z` (i.e. `X.Y.Z` is actually public); if it is lower, the rc is effectively the latest available and nothing is shown (not a regression). Any failure (offline, HTTP error, bad payload) is logged and reported only as a dim status-bar line.
- **No automatic update:** the check never downloads or installs anything and never touches contacts, identity or database.
- **Metadata:** GitHub (and network observers) learn the user's IP address and launch time. This traffic is outside the P2P protocol and not covered by its padding or wire encryption.

---

## Operational parameters (`network.py`, `protocol.py`, `ratchet.py`)

| Parameter | Value | Meaning |
|---|---:|---|
| `DEFAULT_PORT` | 60717 | Default listening port |
| `CONNECT_TIMEOUT` | 10s | Outbound TCP connection timeout |
| `HANDSHAKE_TIMEOUT` / `WIRE_KEY_EXCHANGE_TIMEOUT` | 10s | Timeout to complete the handshake and ephemeral key exchange |
| `PRESENCE_INTERVAL` | 15s | Cadence of online/offline presence broadcast to every contact |
| `ONION_RETRY_INTERVAL` | 15s | Minimum interval between onion dial attempts without a live session |
| `ACK_WATCHDOG_INTERVAL` | 1s | Cadence of the scan for overdue `MESSAGE_ACK`s |
| `OUTBOX_RETRY_INTERVAL` | 30s | Cadence of the outbox re-flush for contacts with a live session |
| `CONN_MAX_PER_IP` / `CONN_WINDOW_SECONDS` | 5 / 10s | Limit on inbound connections per source IP |
| `MAX_GLOBAL_SESSIONS` | 200 | Global cap on concurrently active sessions |
| `SESSION_MAX_BYTES_PER_WINDOW` / `SESSION_WINDOW_SECONDS` | 1 MB / 10s | Byte budget per established session |
| `RTO_MIN` / `RTO_MAX` / `INITIAL_RTO` / `RTO_BACKOFF_CAP` | 1s / 60s / 5s / 6 | Bounds of the adaptive retransmission timeout |
| `MAX_CHAIN_SKIP` | 200 | Maximum tolerated ratchet gap before closing the session |
| `MAX_SKIPPED_KEYS` | 1000 | Global skipped-message-key storage limit |

**Database connection.** One SQLCipher connection (`check_same_thread=False`) is shared by the UI, network, watchdog and presence threads; every access goes through `Storage._lock`. It must be closed with `Storage.close()` (same lock), never with `storage.conn.close()`: closing it while another thread is inside a query is undefined behaviour in SQLCipher and crashes the process.

**Settings file.** `~/.redoubt/settings.json` is written atomically (temp file created with mode `0600`, then renamed over the old one), so a failed write leaves the previous file intact. Content that is not a JSON object (or not valid UTF-8/JSON) is treated as empty settings.

---

## Secure memory

`secure_memory.py`: best-effort `mlock()` and explicit zeroization through `SecureBuffer`.

`SecureBuffer` (mlock/VirtualLock + zeroization) is used for the identity object's vault-key buffer. Ratchet root and chain keys are mutable `bytearray` objects that are explicitly zeroized when consumed or destroyed, but they are not mlocked. Core dumps are disabled (`RLIMIT_CORE=0` on POSIX; best-effort crash-report suppression only on Windows) at the start of `_run()`.

**Stated limits:**

- Python immutable `bytes` objects cannot be reliably zeroized.
- Derived message keys (`mk`) and other sensitive values represented as ordinary `bytes` may remain in process memory until released by the runtime.
- Consumers receiving plaintext key copies may retain them outside the protected buffers.
- `mlock()` is best-effort and does not guarantee protection against a privileged attacker with access to the running process.

Secure memory reduces exposure to offline forensics and accidental core dumps. It does not provide protection against a compromised live process.

---

## CI/CD workflows

Repository automation is defined in `.github/workflows/`. Third-party GitHub Actions are pinned to full commit SHAs. Python dependencies are pinned to exact versions and SHA-256 hashes in the committed requirements files (`requirements-dev.txt`, `requirements-lint.txt`, `requirements-security.txt`, `requirements-fuzz.txt`, `packaging/constraints-linux.txt`, `packaging/constraints-windows.txt`) and installed with `--require-hashes`; Linux test/build installs also use `--only-binary :all:`.

### PR Tests (`.github/workflows/pr_tests.yml`)

Runs the same `Test suite` and `Security scans` checks as the release workflow for pull requests targeting `main` and for pushes to `main`. On a push, the `detect` job applies the file relevance filter only when the pushed commit belongs to a merged PR; direct pushes with no associated merged PR are not filtered and still run all checks.

**Triggers:**

- `pull_request` targeting `main` with types `opened`, `synchronize`, `reopened`.
- `push` to `main`: the `detect` job queries the GitHub API for the merged PR associated with the pushed commit, applies the same relevance filter when one is found, and runs all checks when none is found (direct push).
- `workflow_dispatch`: manual run, always enables the checks.

**Jobs:**

- `detect` (`Detect relevant changes`): evaluates whether the run should execute checks. For `workflow_dispatch` it sets `run-tests=true`. For `pull_request` and `push` it lists the changed files (including `previous_filename` for renames) and sets `run-tests=false` only when every changed file is in the ignored documentation/asset denylist. On `push` only merged PRs associated with the commit are considered; if there is no merged PR (for example a direct push) `run-tests` remains `true`. An error leaves `run-tests` empty, which also runs the checks.
- `test` (`Test suite`, needs `detect`, condition `!cancelled() && run-tests != 'false'`): runs on `ubuntu-22.04` with Python `3.12.16` x64 and executes the same core steps as the `build-release.yml` `Test suite` job, but enforces coverage on new code instead of whole-project coverage. Because the condition is fail-open, a failed or skipped `detect` leaves the output empty and the tests still run:
  - Checks out the repository with `fetch-depth: 0` (full history for SonarCloud blame/new-code detection) and `persist-credentials: false`.
  - Verifies the exact Python version (`3.12.16`).
  - Installs the hashed `requirements-lint.txt` (`ruff==0.14.10`) and runs `ruff check .` and `ruff format --check .` before installing system libraries or running tests; any lint or formatting violation fails the job.
  - Installs system libraries/dev headers (`build-essential`, `python3-dev`, `libsqlcipher-dev`, `libssl-dev`, `libffi-dev`) and Tor.
  - Installs the exact pinned runtime and test dependencies from hashed `requirements-dev.txt` with `--only-binary :all: --require-hashes` (including `pytest`, `pytest-cov`, `coverage`). Tests run against the checked-out source via `PYTHONPATH="$PWD"` rather than an editable install.
  - Prints the cryptography OpenSSL and SQLCipher versions.
  - Compiles all Python files with warnings treated as errors (`python -W error -m compileall -q -f redoubt tests scripts launcher.py`).
  - Runs `python -m pytest tests -v -rs --cov=redoubt --cov-branch --cov-report=term-missing --cov-report=xml:coverage.xml --cov-report=json:coverage.json --junitxml=junit.xml`.
  - Immediately after the tests, determines the base revision (`origin/<base_ref>` for PRs, `github.event.before` for pushes, `origin/main` for manual runs) and runs `python scripts/check_new_code_coverage.py coverage.json --base <base> --head HEAD --diff-mode <mode>` (three-dot for PRs/manual, two-dot for pushes), enforcing at least 90% statement coverage and 80% branch coverage on lines added/modified under `redoubt/*.py`. On push events the job fails closed if `github.event.before` is missing, unavailable, or not an ancestor of `HEAD`; changed files missing from `coverage.json` also fail the check instead of being skipped.
  - Installs hashed `requirements-fuzz.txt` and runs the Atheris fuzz targets `tests/fuzz/fuzz_protocol.py` and `tests/fuzz/fuzz_parsers.py` for 30 seconds each, with a seed corpus for the packet parser.
  - Runs the SonarCloud scan after a green test step (see below). Fork PRs skip the scan because they do not receive the `SONAR_TOKEN` secret.
  - Uploads `junit.xml`, `coverage.xml`, and `coverage.json` as the `test-reports` artifact (`if: always()`, 7-day retention).
- `security` (`Security scans`, needs `detect`, condition `!cancelled() && run-tests != 'false'`): runs the same `pip-audit` and `bandit` checks as the release workflow (see below). It shares the fail-open condition with `test`, so a failed or skipped `detect` still runs the scans.

**Permissions and concurrency:** workflow permissions are `contents: read` and `pull-requests: read`. Concurrency is grouped per PR number (or per commit SHA on `main`/manual runs) with `cancel-in-progress: true`, so superseded runs are cancelled.

### Deprecation check (`.github/workflows/deprecation-check.yml`)

Runs weekly (`schedule`) and on manual `workflow_dispatch` to detect deprecated Python and dependency APIs without waiting for a PR or release. It uses Python `3.12.16`, installs the same system libraries/Tor and hashed `requirements-dev.txt` as PR Tests, then runs the full pytest suite with `DeprecationWarning` and `PendingDeprecationWarning` treated as errors (`python -m pytest -W error::DeprecationWarning -W error::PendingDeprecationWarning ...`; the filters are passed to pytest itself so they are applied per test item). Workflow permissions are `contents: read`.

### Dependency audit (`.github/workflows/dependency-audit.yml`)

Runs as a separate workflow from `PR Tests` and release builds, and also runs on pull requests that change dependency inputs. It audits pinned dependencies against known vulnerabilities with `pip-audit`. Workflow permissions are `contents: read`; the `audit` job runs on `ubuntu-22.04` with a 10-minute timeout and Python `3.12`.

**Triggers:**

- `schedule`: weekly on Tuesdays at 07:10 UTC (`cron: "10 7 * * 2"`).
- `pull_request`: runs when a pull request changes dependency inputs matching `requirements*.txt`, `pyproject.toml`, or `packaging/constraints-*.txt`.
- `workflow_dispatch`: manual run.

**Executed commands:** after checking out the repository with `persist-credentials: false`, it installs the pinned scanners from hashed `requirements-security.txt` with `pip install --only-binary :all: --require-hashes`, then runs `pip-audit -r` against `requirements.txt`, `packaging/constraints-linux.txt`, and `packaging/constraints-windows.txt`, followed by `pip-audit .` to audit the version ranges declared in `pyproject.toml` as resolved today. Every audit is attempted even if an earlier one fails, and the job exits non-zero if any audit reported findings.

### Ruff linting and formatting

- **Configuration:** `pyproject.toml` defines `[tool.ruff]` with `line-length = 120` and `target-version = "py312"`, `[tool.ruff.lint]` enabling the `E`, `F`, `I`, `UP`, `B`, `BLE`, `C4`, `PIE`, `PERF`, and `RUF` rule families, and `[tool.ruff.format]` with `quote-style = "double"` and `indent-style = "space"`.
- **CI enforcement:** both `PR Tests` and `build-release` `Test suite` jobs install hashed `requirements-lint.txt` (`ruff==0.14.10`) and run before system dependencies and pytest:
  ```bash
  ruff check .
  ruff format --check .
  ```
  A lint or formatting failure stops the job before tests and SonarCloud analysis.

### Build and publish release assets (`.github/workflows/build-release.yml`)

Builds, verifies and publishes the release artifacts for a release tag.

**Triggers:**

- `push` of tags matching `v*` (e.g. `v2.3.4-rc.1`, `v2.3.4`).
- `workflow_dispatch` with the required `tag` input, allowing an existing tag to be rebuilt/verified through the same pipeline.

Concurrency is grouped per tag (`release-build-<tag>`) with `cancel-in-progress: false` to avoid interrupting a release build.

**Job graph:**

```text
validate
 ├── test ──────┐
 └── security ──┤
                ├── build-linux ───┐
                └── build-windows ─┴── package ── publish
```

`test` and `security` run in parallel after `validate`; both artifact builds need `validate`, `test` and `security`; `package` needs `validate` and both builds; `publish` needs `validate` and `package`.

**Jobs:**

- `validate` (`Validate tag and versions`): checks the tag format (`vMAJOR.MINOR.PATCH[-rc.N]`), confirms the tag is annotated, verifies its SSH signature against the release signing key pinned in the workflow, confirms it points to the checked-out commit, runs `developers/verify_versions.sh` to require `redoubt/__init__.py` and `pyproject.toml` to match the tag version, and exports `version` and `commit` outputs.
- `test` (`Test suite`, needs `validate`): on `ubuntu-22.04` with Python `3.12.16` x64, executes the same core steps as the `PR Tests` `Test suite` job: exact Python version assertion; hashed Ruff install with `ruff check .` and `ruff format --check .`; system libraries + Tor; hashed `requirements-dev.txt` runtime/test dependency set; cryptography OpenSSL and SQLCipher version output; compile check with warnings as errors; full pytest suite with `-v -rs --cov=redoubt --cov-branch --cov-report=term-missing --cov-report=xml:coverage.xml --cov-report=json:coverage.json --junitxml=junit.xml`; `python scripts/check_coverage.py coverage.json` enforcement of at least 90% statement coverage and 80% branch coverage on the whole project; hashed `requirements-fuzz.txt` Atheris parser fuzzers for 30 seconds each; pinned SonarCloud scan with `-Dsonar.branch.name=main` (tag builds are release builds of `main`); and `junit.xml`/`coverage.xml`/`coverage.json` upload as the `test-reports` artifact (`if: always()`, 7-day retention).
- `security` (`Security scans`, needs `validate`): installs hashed `requirements-security.txt` (`pip-audit`, `bandit`, and their dependencies) with `--only-binary :all: --require-hashes`, runs `pip-audit -r requirements.txt` against the fully pinned runtime dependency list, and runs `bandit -r redoubt --skip B104` (all severities fail; B104 bind `0.0.0.0` is intentional for the P2P listener and intentional false positives are annotated with `# nosec` and a justification). The `PR Tests` `security` job runs the same commands.
- `build-linux` (`Build Linux AppImage`, needs `validate`, `test`, `security`): on `ubuntu-22.04` with Python `3.12.16` x64, installs build/AppImage system packages, downloads and checksum-verifies pinned `appimagetool` `1.9.1`, runs `packaging/build-appimage.sh` which installs hashed `packaging/constraints-linux.txt` with `--only-binary :all: --require-hashes`, then installs the project itself with `--no-deps --no-build-isolation`, verifies the AppImage with `developers/p2_appimage.sh` (glibc ceiling `2.35`), installs checksum-verified pinned Syft `1.58.0`, extracts the built AppImage and generates and validates a CycloneDX SBOM from the extracted contents, and uploads `Redoubt-<version>-x86_64.AppImage` plus `Redoubt-<version>-x86_64.AppImage.sbom.cdx.json` as the `linux-appimage` artifact (14-day retention).
- `build-windows` (`Build Windows ZIP`, needs `validate`, `test`, `security`): on `windows-2022` with Python `3.12.10` x64, runs `packaging/build-windows.ps1` which installs hashed `packaging/constraints-windows.txt` with `--require-hashes`, then installs the project itself with `--no-deps --no-build-isolation`, verifies ZIP structure (`redoubt/Redoubt.exe`, `redoubt/_internal/...`), hygiene (no `__pycache__`, `*.pyc`, `*.pyo`, `.pytest_cache`) and x86_64 PE architecture, installs checksum-verified pinned Syft `1.58.0`, extracts the built ZIP and generates and validates a CycloneDX SBOM from the extracted contents, and uploads `Redoubt-<version>-windows-x86_64.zip` plus `Redoubt-<version>-windows-x86_64.zip.sbom.cdx.json` as the `windows-zip` artifact (14-day retention).
- `package` (`Assemble release assets`, needs `validate`, `build-linux`, `build-windows`): downloads both artifacts, verifies there are exactly the four expected files (two compiled assets and their SBOMs), validates both CycloneDX SBOMs, re-checks the Windows ZIP from Linux, generates `SHA256SUMS` covering the assets and SBOMs, validates it with `developers/p1_checksums.sh` and `sha256sum -c`, and uploads the AppImage, its SBOM, the ZIP, its SBOM and `SHA256SUMS` as the `release-assets` artifact.
- `publish` (`Publish GitHub Release`, needs `validate`, `package`): has `contents: write`, `id-token: write`, and `attestations: write` (the only job in this workflow with write permissions), refuses if a GitHub Release for the tag already exists, creates an `actions/attest-build-provenance` SLSA v1 build provenance attestation for the AppImage, its SBOM, the Windows ZIP, its SBOM and `SHA256SUMS`, validates the signed Sigstore bundle and stages it as `Redoubt-<version>-provenance.intoto.jsonl`, creates the Release with `RELEASE_NOTES.md` as its description and the AppImage, its SBOM, Windows ZIP, its SBOM, `SHA256SUMS` and SLSA provenance attached, and marks `-rc.*` tags as pre-releases and other tags as latest.

### SonarCloud integration

- **Project:** `FreyFlyy_Redoubt` in organization `freyflyy`; configuration is committed in `sonar-project.properties` at the repository root:
  - `sonar.sources=redoubt`, `sonar.tests=tests`, `sonar.python.version=3.12`, `sonar.sourceEncoding=UTF-8`
  - `sonar.python.coverage.reportPaths=coverage.xml`
- **Analysis mode:** CI-based analysis via `SonarSource/sonarqube-scan-action` pinned to `v9.0.0`. Automatic Analysis does not support Python coverage import, so it must remain off for this project.
- **Authentication:** the `SONAR_TOKEN` GitHub Actions secret. The scan step runs only after a green test step; fork PRs skip it because repository secrets are not exposed to fork workflows.
- **Coverage report:** `pytest-cov` writes coverage XML `coverage.xml` (`--cov-report=xml:coverage.xml`) and JSON `coverage.json` (`--cov-report=json:coverage.json`) after the test step. `pyproject.toml` sets `[tool.coverage.run] relative_files = true` and `branch = true` so paths are repository-relative and branch coverage is measured. `PR Tests` enforces at least 90% statement coverage and 80% branch coverage only on new code via `scripts/check_new_code_coverage.py`, run in the `test` job immediately after `Run tests`; total project coverage is not enforced on PRs. `build-release` still enforces at least 90% statement coverage and 80% branch coverage on the whole project via `scripts/check_coverage.py`. The scanner imports the XML report on both PR runs (`PR Tests`) and release tag builds (`build-release`); release builds pass `-Dsonar.branch.name=main` because they analyze tagged commits from `main`.
- **Badges:** `README.md` displays SonarCloud Quality Gate and Reliability Rating badges, plus a coverage badge fed from the SonarCloud API via Shields.io (green value color).

## Dependency Management

- **Selection:** Direct runtime dependencies (`cryptography`, `sqlcipher3`, `textual`, `rich`) are kept minimal and restricted to established, actively maintained FLOSS libraries (`pyproject.toml`).
- **Acquisition & Pinning:** All direct and transitive build/runtime dependencies are pinned to exact versions with SHA-256 hashes in `requirements.txt`, `requirements-dev.txt`, `requirements-lint.txt`, `requirements-security.txt`, `packaging/constraints-linux.txt`, and `packaging/constraints-windows.txt`, and installed with `--require-hashes` (build/Linux installs also use `--only-binary :all:`) over HTTPS.
- **Tracking & Auditing:** Dependencies are audited with `pip-audit` weekly, on dependency changes, and manually via `.github/workflows/dependency-audit.yml` (covering `requirements.txt`, `packaging/constraints-linux.txt`, `packaging/constraints-windows.txt`, and `pyproject.toml`), and automatically before every release via the `security` job in `.github/workflows/build-release.yml`. Dependencies are updated deliberately after reviewing upstream changelogs and running the full test suite. This matches the dependency monitoring policy in `SECURITY.md`.
- **Update automation:** `.github/dependabot.yml` disables routine version-update PRs with `open-pull-requests-limit: 0` while Dependabot alerts and security updates remain enabled in repository settings. Security-update PRs must include regenerated requirement hashes and pass the full CI suite before merge. Dependabot does not provide a deprecation filter; deprecated dependencies are handled manually when upstream announces them.
