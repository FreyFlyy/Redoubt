# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
Storage module for Redoubt
"""

import json
import os
import threading
import time

from sqlcipher3 import dbapi2 as sqlcipher

from . import contact_validation, crypto, ghost, migration
from . import logger as logger_mod
from . import onion as onion_mod

logger = logger_mod.get_logger(__name__)


## Path variables and DB schema

DB_DIR = os.path.join(os.path.expanduser("~"), ".redoubt")
DB_FILE = os.path.join(DB_DIR, "redoubt.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    fingerprint TEXT PRIMARY KEY,      -- contact id: hash of PubKey for IPv4 contacts,
                                       -- hash + "-onion" for onion contacts (saved once per transport)
    ip TEXT,                           -- plaintext, for identification: IPv4 address or xxxx.onion address
    encrypted_blob BLOB NOT NULL       -- encrypted {name, ip, port, public_key_b64}
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,               -- casual UUID4
    contact_fingerprint TEXT NOT NULL, -- plain, needed for identification
    direction TEXT NOT NULL,           -- 'out' or 'in' (direction of the message)
    timestamp INTEGER NOT NULL,        -- plain, needed for ORDER BY
    encrypted_blob BLOB NOT NULL,      -- encrypted {text, peer_ip}
    unreceived INTEGER NOT NULL DEFAULT 0  -- plain: 1 = received from the peer but not yet read by us
);

CREATE TABLE IF NOT EXISTS secrets (
    name TEXT PRIMARY KEY,             -- plain, e.g. "onion_service_seed"
    encrypted_blob BLOB NOT NULL       -- encrypted (the name is authenticated inside the blob)
);

CREATE TABLE IF NOT EXISTS outbox (
    id TEXT PRIMARY KEY,               -- casual UUID4
    contact_fingerprint TEXT NOT NULL, -- plain, needed for identification
    message_at_rest BLOB NOT NULL,   -- encrypted
    created_at INTEGER NOT NULL,       -- timestamp of original send, for ORDER_BY
    attempts INTEGER NOT NULL DEFAULT 0 -- number of retransmission attempts
);

CREATE TABLE IF NOT EXISTS ghost_contacts (
    contact_fingerprint TEXT PRIMARY KEY, -- contacts with per-contact Ghost mode enabled
    interval_seconds INTEGER NOT NULL DEFAULT 10 -- fixed seconds between scheduled packets
);
"""


## Storage class


def _open_db_with_migration(master_vault_key: bytes, db_path: str):
    """Open database, migrating from old format if needed."""
    # If database file doesn't exist, it's fresh - use new format
    if not os.path.exists(db_path):
        db_key = crypto.derive_subkey(master_vault_key, crypto.VAULT_KEY_DATABASE_LABEL)
        conn = sqlcipher.connect(db_path, check_same_thread=False)
        conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
        return conn, db_key

    # Try new format first (db subkey)
    db_key = crypto.derive_subkey(master_vault_key, crypto.VAULT_KEY_DATABASE_LABEL)
    conn = sqlcipher.connect(db_path, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
    try:
        conn.execute("SELECT count(*) FROM sqlite_master")
        return conn, db_key  # Success with new format
    except Exception:  # noqa: BLE001 # nosec B110 # probe failed; try the legacy key format
        pass

    # Try old format (master key directly)
    conn.close()
    conn = sqlcipher.connect(db_path, check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master_vault_key.hex()}'\"")
    try:
        conn.execute("SELECT count(*) FROM sqlite_master")
        # Old format works - migrate
        logger.info("Database in old format detected, migrating to key-separated format...")
        migration._migrate_database(conn, master_vault_key, master_vault_key, db_path)
        # Reopen with new key
        conn.close()
        conn = sqlcipher.connect(db_path, check_same_thread=False)
        conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master")
        return conn, db_key
    except Exception:  # noqa: BLE001 # nosec B110 # probe failed; report a wrong key/corruption below
        pass

    # Neither format works - corrupted or wrong key
    conn.close()
    raise ValueError("Cannot open database: wrong passphrase or corrupted data")


class Storage:
    def __init__(self, master_vault_key: bytes, db_path: str | None = None):
        if db_path is None:
            db_path = DB_FILE
        parent = os.path.dirname(db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self.conn, self.db_key = _open_db_with_migration(master_vault_key, db_path)

        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")

        self._lock = (
            threading.RLock()
        )  # serializes EVERY access to self.conn (shared across threads, check_same_thread=False)
        self.conn.executescript(SCHEMA)
        self._migrate_ghost_interval_column()
        self.conn.commit()

    def _migrate_ghost_interval_column(self):
        """Add interval_seconds to ghost_contacts created by older builds (old rows become 10s)."""
        columns = {row[1] for row in self.conn.execute("PRAGMA table_info(ghost_contacts)").fetchall()}
        if "interval_seconds" not in columns:
            self.conn.execute(
                "ALTER TABLE ghost_contacts ADD COLUMN interval_seconds INTEGER NOT NULL DEFAULT 10"
            )

    ## Encryption / Decryption

    def _encrypt_contact(self, name, ip, port, public_key_b64) -> bytes:
        """Encrypts a contact entry for storage"""
        payload = json.dumps(
            {
                "name": name,
                "ip": ip,
                "port": port,
                "public_key_b64": public_key_b64,
            }
        ).encode("utf-8")
        return crypto.vault_encrypt(self.db_key, payload)

    def _decrypt_contact(self, fingerprint, blob):
        """Decrypts a contact entry for reading"""
        try:
            data = json.loads(crypto.vault_decrypt(self.db_key, blob).decode("utf-8"))
            return (
                fingerprint,
                data["name"],
                data["ip"],
                data["port"],
                data["public_key_b64"],
            )
        except Exception:
            logger.exception(
                f"Contact {fingerprint[:12]}... impossible to decrypt (wrong vault_key or corrupted database)"
            )
            return (fingerprint, "[CONTACT DECRYPT ERROR]", "?", 0, "")

    def _encrypt_message(self, text: str, peer_ip) -> bytes:
        """Encrypts a message entry for storage"""
        payload = json.dumps({"text": text, "peer_ip": peer_ip}).encode("utf-8")
        return crypto.vault_encrypt(self.db_key, payload)

    def _decrypt_message(self, blob):
        """Decrypts a message entry for reading"""
        try:
            data = json.loads(crypto.vault_decrypt(self.db_key, blob).decode("utf-8"))
            return data["text"], data.get("peer_ip")
        except Exception:  # noqa: BLE001 - corrupted row must render placeholder, never crash
            return "[MESSAGE DECRYPTION ERROR]", None

    ## Contacts

    def add_contact(self, fingerprint, name, ip, port, public_key_b64):
        """Add contact passing Name, IP (or .onion address), port (default), PubKey b64 and contact id
        (the Fingerprint for IPv4 contacts, contact_validation.make_contact_id(fp, onion=True) for onion contacts)"""
        if contact_validation.is_onion_contact_id(fingerprint) != onion_mod.is_onion_address(ip):
            raise ValueError("Contact id and address disagree about the transport (onion vs IPv4)")
        blob = self._encrypt_contact(name, ip, port, public_key_b64)
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
                (fingerprint, ip, blob),
            )
            self.conn.commit()

    def close(self):
        """Close the database connection. ALWAYS use this instead of `storage.conn.close()`: the connection is shared by
        several threads (check_same_thread=False) and closing it while another thread is inside a query crashes the
        interpreter (segmentation fault in SQLCipher). Taking the same lock as every query serializes the two: a query
        that starts afterwards fails with a normal sqlite error instead. Idempotent"""
        with self._lock:
            try:
                self.conn.close()
            except Exception:
                logger.exception("Error closing the database")

    def delete_contact(self, fingerprint):
        """Remove contact by passing its Fingerprint"""
        with self._lock:
            self.conn.execute("DELETE FROM contacts WHERE fingerprint = ?", (fingerprint,))
            self.conn.execute("DELETE FROM messages WHERE contact_fingerprint = ?", (fingerprint,))
            self.conn.execute("DELETE FROM outbox WHERE contact_fingerprint = ?", (fingerprint,))
            self.conn.execute("DELETE FROM ghost_contacts WHERE contact_fingerprint = ?", (fingerprint,))
            self.conn.commit()

    def get_contact(self, fingerprint):
        """Get contact from Fingerprint"""
        with self._lock:
            cur = self.conn.execute(
                "SELECT fingerprint, encrypted_blob FROM contacts WHERE fingerprint = ?",
                (fingerprint,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        fp, blob = row
        return self._decrypt_contact(fp, blob)

    def get_last_message(self, contact_fingerprint):
        """Get last message from a contact"""
        with self._lock:
            cur = self.conn.execute(
                """
                SELECT direction, timestamp, encrypted_blob
                FROM messages
                WHERE contact_fingerprint = ?
                ORDER BY timestamp DESC, rowid DESC
                LIMIT 1
                """,
                (contact_fingerprint,),
            )
            row = cur.fetchone()
        if row is None:  # no messages
            return None

        direction, timestamp, blob = row
        text, _peer_ip = self._decrypt_message(blob)

        return {"direction": direction, "timestamp": timestamp, "text": text}

    def list_contacts(self):
        """List all contacts"""
        with self._lock:
            fetched = self.conn.execute("SELECT fingerprint, encrypted_blob FROM contacts").fetchall()
        rows = [self._decrypt_contact(fp, blob) for fp, blob in fetched]
        rows.sort(
            key=lambda row: (
                row[1].lower(),
                contact_validation.is_onion_contact_id(row[0]),
            )
        )  # same name: IPv4 contact first
        return rows

    def get_contact_by_ip(self, ip):
        """Get all contact rows matching an IP (can be >1 in LANs and special NATs)"""
        with self._lock:
            fetched = self.conn.execute(
                "SELECT fingerprint, encrypted_blob FROM contacts WHERE ip = ?", (ip,)
            ).fetchall()
        return [self._decrypt_contact(fp, blob) for fp, blob in fetched]

    def get_onion_contacts(self):
        """Get every onion contact (an inbound onion connection carries no source address: the sender is found
        among all of them)"""
        with self._lock:
            fetched = self.conn.execute(
                "SELECT fingerprint, encrypted_blob FROM contacts WHERE fingerprint LIKE ?",
                ("%" + contact_validation.ONION_CID_SUFFIX,),
            ).fetchall()
        return [self._decrypt_contact(fp, blob) for fp, blob in fetched]

    ## Per-contact Ghost mode

    def set_ghost_interval(self, contact_fingerprint, interval_seconds):
        """Persist the per-contact Ghost interval (0/OFF, 10, 5, 2 or 1 seconds)."""
        interval = ghost.normalize_interval(interval_seconds)
        with self._lock:
            if interval:
                self.conn.execute(
                    "INSERT INTO ghost_contacts (contact_fingerprint, interval_seconds) VALUES (?, ?) "
                    "ON CONFLICT(contact_fingerprint) DO UPDATE SET interval_seconds = excluded.interval_seconds",
                    (contact_fingerprint, interval),
                )
            else:
                self.conn.execute(
                    "DELETE FROM ghost_contacts WHERE contact_fingerprint = ?",
                    (contact_fingerprint,),
                )
            self.conn.commit()

    def set_ghost_mode(self, contact_fingerprint, enabled):
        """Compatibility helper: bool toggles ON (10s)/OFF, numeric values set the interval."""
        if isinstance(enabled, bool):
            enabled = ghost.DEFAULT_GHOST_INTERVAL if enabled else 0
        self.set_ghost_interval(contact_fingerprint, enabled)

    def get_ghost_interval(self, contact_fingerprint) -> int:
        """Fixed Ghost interval in seconds for this contact, or 0 when OFF."""
        with self._lock:
            cur = self.conn.execute(
                "SELECT interval_seconds FROM ghost_contacts WHERE contact_fingerprint = ? LIMIT 1",
                (contact_fingerprint,),
            )
            row = cur.fetchone()
        return ghost.normalize_interval(row[0]) if row else 0

    def is_ghost_mode(self, contact_fingerprint) -> bool:
        """True if Ghost mode is enabled for this contact"""
        return self.get_ghost_interval(contact_fingerprint) > 0

    def list_ghost_contacts(self) -> set:
        """Contact ids with Ghost mode enabled"""
        with self._lock:
            rows = self.conn.execute(
                "SELECT contact_fingerprint, interval_seconds FROM ghost_contacts"
            ).fetchall()
        return {row[0] for row in rows if ghost.normalize_interval(row[1]) > 0}

    ## Secrets (additional encryption on top of SQLCipher, same as the sensitive fields above)

    def set_secret(self, name: str, value: bytes):
        """Store a named secret (e.g. the onion service seed)"""
        blob = crypto.vault_encrypt(self.db_key, name.encode("utf-8") + b"\x00" + value)
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO secrets (name, encrypted_blob) VALUES (?, ?)",
                (name, blob),
            )
            self.conn.commit()

    def get_secret(self, name: str):
        """The stored secret, or None if there is none (or it cannot be authenticated)"""
        with self._lock:
            row = self.conn.execute("SELECT encrypted_blob FROM secrets WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        try:
            plain = crypto.vault_decrypt(self.db_key, row[0])
        except Exception:
            logger.exception(f"Secret '{name}' cannot be decrypted (wrong vault key or corrupted database)")
            return None
        head, sep, value = plain.partition(b"\x00")
        if not sep or head != name.encode("utf-8"):
            logger.error(f"Secret '{name}' does not authenticate its own name")
            return None
        return value

    def delete_secret(self, name: str):
        with self._lock:
            self.conn.execute("DELETE FROM secrets WHERE name = ?", (name,))
            self.conn.commit()

    ## Messages

    def count_unread_messages(self, contact_fingerprint) -> int:
        """Number of messages received from a contact but not yet read by us"""
        with self._lock:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM messages WHERE contact_fingerprint = ? AND unreceived = 1",
                (contact_fingerprint,),
            )
            return cur.fetchone()[0]

    def mark_messages_as_read(self, contact_fingerprint):
        """Mark as read all received-but-unread messages of a contact"""
        with self._lock:
            self.conn.execute(
                "UPDATE messages SET unreceived = 0 WHERE contact_fingerprint = ? AND unreceived = 1",
                (contact_fingerprint,),
            )
            self.conn.commit()

    def store_message(
        self,
        msg_id,
        contact_fingerprint,
        direction,
        timestamp,
        plaintext,
        peer_ip=None,
        unreceived=0,
    ):
        """Store a message with its received status"""
        blob = self._encrypt_message(plaintext, peer_ip)
        with self._lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO messages "
                "(id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (msg_id, contact_fingerprint, direction, timestamp, blob, unreceived),
            )
            self.conn.commit()

    def message_exists(self, msg_id) -> bool:
        """Returns True if the same message already exists (using ID not text), else False"""
        with self._lock:
            cur = self.conn.execute("SELECT 1 FROM messages WHERE id = ? LIMIT 1", (msg_id,))
            return cur.fetchone() is not None

    def get_message_timestamp(self, msg_id):
        """Return the stored timestamp (ms) of a message, or None if it does not exist"""
        with self._lock:
            cur = self.conn.execute("SELECT timestamp FROM messages WHERE id = ? LIMIT 1", (msg_id,))
            row = cur.fetchone()
        return row[0] if row else None

    def get_history(self, contact_fingerprint, limit=200):
        """Get message history for a specific contact (last N messages, oldest first)"""
        with self._lock:
            # get in descending order (to get last 200); rowid breaks ties inside the same millisecond
            cur = self.conn.execute(
                "SELECT id, direction, timestamp, encrypted_blob FROM messages "
                "WHERE contact_fingerprint = ? ORDER BY timestamp DESC, rowid DESC LIMIT ?",
                (contact_fingerprint, limit),
            )
            rows = cur.fetchall()
        out = []
        for mid, direction, ts, blob in reversed(rows):  # reverse to mantain timestamp order
            text, peer_ip = self._decrypt_message(blob)
            out.append(
                {
                    "id": mid,
                    "direction": direction,
                    "timestamp": ts,
                    "text": text,
                    "peer_ip": peer_ip,
                }
            )
        return out

    def clear_history(self, contact_fingerprint):
        """Clear message history AND outbox of a specific contact (one transaction): messages sent but never
        acknowledged are discarded too, so they will not be sent (again). The contact itself is kept"""
        with self._lock:
            self.conn.execute(
                "DELETE FROM messages WHERE contact_fingerprint = ?",
                (contact_fingerprint,),
            )
            self.conn.execute(
                "DELETE FROM outbox WHERE contact_fingerprint = ?",
                (contact_fingerprint,),
            )
            self.conn.commit()

    ## Outbox

    def enqueue_outgoing_message(self, msg_id, contact_fingerprint, timestamp, plaintext):
        """Atomically store an outgoing history row and enqueue it in the outbox.

        Both writes share the same message id and timestamp and are committed in
        a single transaction. ON CONFLICT(id) DO NOTHING keeps duplicate-id retries
        idempotent without masking NOT NULL or other constraint violations. If
        either write fails, the transaction is rolled back so no orphan history
        row remains.
        """
        message_blob = self._encrypt_message(plaintext, None)
        outbox_blob = crypto.vault_encrypt(self.db_key, plaintext.encode("utf-8"))
        with self._lock:
            try:
                self.conn.execute(
                    "INSERT INTO messages "
                    "(id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
                    "VALUES (?, ?, 'out', ?, ?, 0) "
                    "ON CONFLICT(id) DO NOTHING",
                    (msg_id, contact_fingerprint, timestamp, message_blob),
                )
                self.conn.execute(
                    "INSERT INTO outbox "
                    "(id, contact_fingerprint, message_at_rest, created_at, attempts) "
                    "VALUES (?, ?, ?, ?, 0) "
                    "ON CONFLICT(id) DO NOTHING",
                    (msg_id, contact_fingerprint, outbox_blob, timestamp),
                )
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    def enqueue_outbox(self, msg_id, contact_fingerprint, plaintext):
        """Enqueue a message for a contact in the "outbox" table"""
        blob = crypto.vault_encrypt(self.db_key, plaintext.encode("utf-8"))
        with self._lock:
            self.conn.execute(
                "INSERT INTO outbox (id, contact_fingerprint, message_at_rest, created_at, attempts) "
                "VALUES (?, ?, ?, ?, 0)",
                (msg_id, contact_fingerprint, blob, int(time.time() * 1000)),
            )
            self.conn.commit()

    def pending_for(self, contact_fingerprint):
        """Get "pending" messages for a specific contact (a row exists in outbox <=> it's pending)"""
        with self._lock:
            # created_at has 1-ms resolution: rowid keeps the insertion order inside the same millisecond
            fetched = self.conn.execute(
                "SELECT id, message_at_rest FROM outbox "
                "WHERE contact_fingerprint = ? ORDER BY created_at ASC, rowid ASC",
                (contact_fingerprint,),
            ).fetchall()
        out = []
        for mid, blob in fetched:
            try:
                text = crypto.vault_decrypt(self.db_key, blob).decode("utf-8")
            except Exception:
                logger.exception(
                    f"Outbox message {mid} impossible to decrypt (wrong vault_key or corrupted database), skipped"
                )
                continue
            out.append((mid, text))
        return out

    def delete_outbox(self, msg_id):
        """Delete a message from the "pending" outbox"""
        with self._lock:
            self.conn.execute("DELETE FROM outbox WHERE id = ?", (msg_id,))
            self.conn.commit()

    def outbox_has(self, msg_id) -> bool:
        """True if the message is still in the outbox (not acknowledged and not discarded)"""
        with self._lock:
            cur = self.conn.execute("SELECT 1 FROM outbox WHERE id = ? LIMIT 1", (msg_id,))
            return cur.fetchone() is not None

    def outbox_contact(self, msg_id):
        """Contact id owning an outbox message, or None if it is not in the outbox"""
        with self._lock:
            row = self.conn.execute("SELECT contact_fingerprint FROM outbox WHERE id = ? LIMIT 1", (msg_id,)).fetchone()
        return row[0] if row else None

    def bump_attempts(self, msg_id):
        """Increase retransmission attempts by one for a specific message"""
        with self._lock:
            self.conn.execute("UPDATE outbox SET attempts = attempts + 1 WHERE id = ?", (msg_id,))
            self.conn.commit()

    def has_pending(self, contact_fingerprint) -> bool:
        """Check for pending messages for a specific contact"""
        with self._lock:
            cur = self.conn.execute(
                "SELECT COUNT(*) FROM outbox WHERE contact_fingerprint = ?",
                (contact_fingerprint,),
            )
            return cur.fetchone()[0] > 0

    def get_pending_ids(self, contact_fingerprint) -> set:
        """Return the set of message IDs for a contact still awaiting an ACK
        (still present in outbox, no decryption needed)"""
        with self._lock:
            cur = self.conn.execute(
                "SELECT id FROM outbox WHERE contact_fingerprint = ?",
                (contact_fingerprint,),
            )
            return {row[0] for row in cur.fetchall()}
