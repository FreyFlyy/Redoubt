# Architecture

Internals referenced from the main [README](./README.md#security-model): layers, identity, trust model, protocol, message cryptography, storage, rate limiting, operational parameters and secure memory.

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

**Vault key separation:** the master vault key (derived from the passphrase via Argon2id) is **not used directly** for encryption. Instead, two independent subkeys are derived via HKDF-SHA256 with distinct `info` labels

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

Revocation: from the UI (`Settings` → `Contact list` → `Revoke`, with a confirmation dialog) or via `--remove-contact` (which additionally requires the public key as proof of possession, not just the name). Both paths delete the contact along with its history and outbox. The UI path also calls `NetworkManager.drop_contact()`: it closes the live session, wipes the Double Ratchet state, drops pending ACKs and in-RAM presence, and any handshake still in flight for that contact is discarded (`_install_session`).

---

## Protocol

Packet types: `HELLO`, `HELLO_ACK`, `MESSAGE`, `MESSAGE_ACK`, `PRESENCE`, `PRESENCE_ACK`, `CLOSE`.

### Framing

```text
[4-byte big-endian length] [AES-GCM nonce, 12 bytes] [ciphertext + tag]
```

The packet's JSON (type included) is never visible in plaintext on the wire: it is encrypted with the session wire key before touching the socket.

### Padding

Fixed 4096-byte block for every packet, regardless of type: each frame (nonce + ciphertext + tag) is padded up to that size before transport encryption.

A message at the `MAX_MESSAGE_BYTES` limit (2500 bytes) comfortably stays under the threshold once encrypted and base64-encoded.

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

1. `prepare_receive()`: validates and prepares message decryption without committing ratchet state.
2. `commit()`: advances the ratchet state after successful processing.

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

SQLite via SQLCipher: the entire `.db` file (schema, indexes and WAL included) is encrypted until the **database subkey** (derived from the master vault key via HKDF-SHA256 with label `VAULT_KEY_DATABASE_LABEL`) is supplied (`PRAGMA key` in `Storage.__init__`, explicitly verified with a check query before proceeding).

On top of that, per-field encryption (`crypto.vault_encrypt` using the same database subkey) protects sensitive content (contact name, IP, public key and message text).

Columns that stay in plaintext **inside** the unlocked database (fingerprint, timestamp, direction, unread): needed for SQLite indexing and querying without decrypting every row.

This is not an external-facing plaintext exposure: the entire database file remains encrypted at the SQLCipher level.

**At-rest protection model:** all persistent secrets (identity private key, contacts, messages) are ultimately protected by the **vault passphrase**. The Argon2id KDF (256 MiB, 4 iterations, 4 lanes) slows brute-force, but a weak passphrase remains the single point of failure. If an attacker obtains `~/.redoubt/identity.enc` and `~/.redoubt/redoubt.db` and cracks the passphrase (or extracts the master vault key from a live process), **all stored data is compromised**. The Double Ratchet does not protect messages already stored in the database against vault key compromise.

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

**Outbound.** Onion contacts are dialed through the SOCKS5 port of Redoubt's private Tor with the hostname sent as a domain name (Tor resolves it; the machine never does). Timeouts are longer (60 s connect, 30 s handshake). A SOCKS reply meaning "service offline" is silent; other errors reach the status bar. Presence retries to an onion contact without a live session are limited to one per 60 s.

**Inbound.** The onion service forwards to a **loopback-only** listener on a random port. Tor connects from 127.0.0.1, so there is no source address to narrow candidates: the handshake tries every onion contact's key (the same trial decryption already used for IP contacts), and the winning candidate must match the fingerprint claimed in HELLO. A peer saved only as an IP contact is refused on this listener. All inbound onion connections share one flood-guard bucket (20 per 10 s) and the global session cap.

**Onion service key.** 32-byte Ed25519 seed in the `secrets` table (SQLCipher plus field-level encryption, name authenticated inside the blob). It is handed to Tor at runtime with `ADD_ONION ED25519-V3` over the control port, so Tor never persists it. Redoubt checks that the ServiceID returned by Tor equals the address it derived itself, and refuses to continue otherwise.

**Tor process.** `tor_manager.py` writes a torrc (`ClientOnly`, `NoExec`, `SocksPort auto`, `ControlPort auto`, cookie auth), authenticates with SAFECOOKIE (so a rogue listener on the control port cannot impersonate Tor or learn the cookie), and sets `__OwningControllerProcess` so Tor exits when Redoubt does, even after a crash. When running from a PyInstaller/AppImage build the bundled `LD_LIBRARY_PATH` is not passed to the system `tor`.

**Not covered.** Onion client authorization and proof-of-work DoS defenses are not used; an attacker who knows your address can open connections to it. Descriptor publication is reported from Tor's `HS_DESC UPLOADED` event.

## Update check (optional)

`update_check.py`: stdlib-only module (`urllib`), no dependency on the rest of the package. Runs only if `check_version_at_launch` is `true` in `~/.redoubt/settings.json` (toggle: `Menu` → `Settings`); missing, `false` or non-boolean values mean off.

- **Request:** one HTTPS `GET` to `https://api.github.com/repos/FreyFlyy/Redoubt/releases/latest`, 5 s timeout, TLS certificate verification on, generic `User-Agent` (no version or OS), response capped at 1 MiB. Runs in a worker thread: the UI never waits for it.
- **Parsing:** the tag must be `MAJOR.MINOR.PATCH` (optional leading `v`); anything else (pre-release suffixes included) is rejected, not guessed. Versions are compared as integer tuples.
- **Outcome:** remote > local shows an "update available" popup; local > remote shows a "possible regression" popup (withdrawn release, rollback or development build: the check cannot tell them apart); equal stable versions show nothing. For a local pre-release (`X.Y.Z-rc.N`), an update is offered only when the latest stable release is `>= X.Y.Z` (i.e. `X.Y.Z` is actually public); if it is lower, the rc is effectively the latest available and nothing is shown (not a regression). Any failure (offline, HTTP error, bad payload) is logged and reported only as a dim status-bar line.
- **No automatic update:** the check never downloads or installs anything and never touches contacts, identity or database.
- **Metadata:** GitHub (and network observers) learn the user's IP address and launch time. This traffic is outside the P2P protocol and not covered by its padding or wire encryption.

---

## Operational parameters (network.py)

| Parameter | Value | Meaning |
|---|---:|---|
| `DEFAULT_PORT` | 60717 | Default listening port |
| `CONNECT_TIMEOUT` | 10s | Outbound TCP connection timeout |
| `HANDSHAKE_TIMEOUT` / `WIRE_KEY_EXCHANGE_TIMEOUT` | 10s | Timeout to complete the handshake and ephemeral key exchange |
| `PRESENCE_INTERVAL` | 15s | Cadence of online/offline presence broadcast to every contact |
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

The protection covers the vault key's internal identity buffer and ratchet chain keys. Core dumps are disabled (`RLIMIT_CORE=0`) as the first instruction in `main()`.

**Stated limits:**

- Python immutable `bytes` objects cannot be reliably zeroized.
- Derived message keys (`mk`) and other sensitive values represented as ordinary `bytes` may remain in process memory until released by the runtime.
- Consumers receiving plaintext key copies may retain them outside the protected buffers.
- `mlock()` is best-effort and does not guarantee protection against a privileged attacker with access to the running process.

Secure memory reduces exposure to offline forensics and accidental core dumps. It does not provide protection against a compromised live process.
