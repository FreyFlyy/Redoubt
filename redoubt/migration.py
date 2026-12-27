### migration.py

"""
Migration module for Redoubt v2.1.1+ key separation.

Handles transparent migration from the old single-key format (pre-v2.1.1)
to the new HKDF-separated subkey format.

The migration is NOT a single atomic operation across both files: identity.enc and redoubt.db are migrated in
separate steps, each with a pre-migration backup and best-effort rollback on failure (the existing branches cover
already-migrated / partially migrated combinations).

Also handles Argon2id parameter migration: legacy used time_cost=3, new uses time_cost=4.
"""

import json
import os
import shutil
import sys
import uuid
from datetime import datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlcipher3 import dbapi2 as sqlcipher

from . import crypto, secure_memory
from . import logger as logger_mod

logger = logger_mod.get_logger(__name__)


class WrongPassphraseError(InvalidTag, ValueError):
    """Wrong passphrase or corrupted identity file. Both an InvalidTag (what the interactive loader catches to print the
    right message) and a ValueError (what existing callers and tests of migrate_if_needed expect): no text parsing needed"""


# Argon2id parameters for legacy (v2.1.0 and earlier) - MUST match original values
ARGON2ID_LEGACY_TIME_COST = 3
ARGON2ID_MEMORY_COST_KIB = 262144
ARGON2ID_PARALLELISM = 4

# Migration journal: records the phase of an in-progress migration so a crash can be
# recovered deterministically on the next launch. Lives next to the real DB path.
JOURNAL_VERSION = 1
JOURNAL_SUFFIX = ".migration-journal"
JOURNAL_PHASES = (
    "started",
    "backups_created",
    "identity_migrated",
    "migrating_built",
    "db_swapped",
    "complete",
)
_PHASE_RANK = {phase: i for i, phase in enumerate(JOURNAL_PHASES)}
_UNSET = object()

# Rows are migrated in bounded batches instead of fetchall() so large vaults do not
# require holding the entire table in memory during migration.
STREAM_BATCH_SIZE = 500


def _journal_path(db_path: str | None = None) -> str:
    return (db_path or _get_db_file()) + JOURNAL_SUFFIX


def _fsync_dir(path: str):
    """Best-effort fsync of the directory containing `path` so a rename is durable. Skipped on Windows."""
    if os.name == "nt":
        return
    directory = os.path.dirname(os.path.abspath(path)) or "."
    try:
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _journal_read(db_path: str | None = None):
    """Read the migration journal. Returns a dict or None. Never raises: corrupt/unknown journals are ignored."""
    path = _journal_path(db_path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except FileNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001 - corrupt/unreadable journal must never block startup
        logger.warning(f"Ignoring unreadable migration journal {path}: {e}")
        return None
    if not isinstance(payload, dict) or payload.get("version") != JOURNAL_VERSION:
        logger.warning(
            f"Ignoring migration journal {path}: unsupported version or format"
        )
        return None
    if payload.get("phase") not in _PHASE_RANK:
        logger.warning(
            f"Ignoring migration journal {path}: unknown phase {payload.get('phase')!r}"
        )
        return None
    return payload


def _journal_write(
    db_path: str,
    phase: str,
    attempt_id: str | None = None,
    identity_migrated: bool | None = None,
    legacy_time_cost=_UNSET,
):
    """Atomically persist the migration journal phase (0600, fsync file + dir). Never raises."""
    db_file = db_path or _get_db_file()
    path = _journal_path(db_file)
    tmp_path = path + ".tmp"
    try:
        existing = _journal_read(db_file) or {}
        if attempt_id is None:
            attempt_id = existing.get("attempt_id") or uuid.uuid4().hex[:16]
        if identity_migrated is None:
            identity_migrated = bool(existing.get("identity_migrated", False))
        if legacy_time_cost is _UNSET:
            legacy_time_cost = existing.get("legacy_time_cost")
        payload = {
            "version": JOURNAL_VERSION,
            "attempt_id": attempt_id,
            "phase": phase,
            "identity_migrated": bool(identity_migrated),
            "legacy_time_cost": legacy_time_cost,
            "db_path": os.path.basename(db_file),
            "identity_path": os.path.basename(_get_identity_file()),
        }
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, path)
        _fsync_dir(path)
    except Exception as e:  # noqa: BLE001 - journal failures must never lock the user out
        # Journal failures must never block the user or lock them out of the vault.
        logger.warning(f"Could not write migration journal {path} (phase {phase}): {e}")
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        return
    # _journal_write intentionally logs nothing sensitive: only basenames and phase are stored.


def _journal_advance(db_path: str, phase: str, **kwargs):
    """Write `phase` only if it advances the journal (never moves backwards)."""
    existing = _journal_read(db_path)
    if existing is not None:
        current_rank = _PHASE_RANK.get(existing.get("phase"), -1)
        if _PHASE_RANK.get(phase, -1) <= current_rank:
            return
    _journal_write(db_path, phase, **kwargs)


def _journal_delete(db_path: str | None = None):
    """Best-effort removal of the journal (and its temp file)."""
    path = _journal_path(db_path)
    removed = False
    for p in (path, path + ".tmp"):
        try:
            if os.path.exists(p):
                os.unlink(p)
                removed = removed or p == path
        except OSError as e:
            logger.warning(f"Could not remove migration journal {p}: {e}")
    if removed:
        _fsync_dir(path)


def _journal_complete_and_delete(db_path: str):
    """Mark the attempt complete (if a journal exists) and remove it."""
    if _journal_read(db_path) is not None:
        _journal_write(db_path, "complete")
    _journal_delete(db_path)


def _derive_cached_key(
    passphrase: str, salt: bytes, time_cost, key_cache, current: bool
) -> bytes:
    """Derive (or reuse within the current migrate_if_needed call) an Argon2id master key.

    SECURITY: the cache is strictly per-call (a local dict cleared on exit) and never module-level,
    never journaled and never logged. Key bytes cannot be zeroized reliably in Python; keeping the
    cache scoped to a single call limits their lifetime, matching ARCHITECTURE.md's key-lifetime stance.
    The cache key includes the actual Argon2id parameters so bytes derived under different
    monkeypatched/module constant sources are never confused.
    """
    if current:
        cache_key = (
            bytes(salt),
            crypto.ARGON2ID_TIME_COST,
            crypto.ARGON2ID_MEMORY_COST_KIB,
            crypto.ARGON2ID_PARALLELISM,
        )
    else:
        cache_key = (
            bytes(salt),
            time_cost,
            ARGON2ID_MEMORY_COST_KIB,
            ARGON2ID_PARALLELISM,
        )
    if key_cache is not None:
        cached = key_cache.get(cache_key)
        if cached is not None:
            return cached
    if current:
        key = crypto.derive_vault_key(passphrase, salt)
    else:
        key = _derive_vault_key_with_time_cost(passphrase, salt, time_cost)
    if key_cache is not None:
        key_cache[cache_key] = key
    return key


def _derive_current_key(passphrase: str, salt: bytes, key_cache=None) -> bytes:
    return _derive_cached_key(passphrase, salt, None, key_cache, current=True)


def _derive_legacy_key(
    passphrase: str, salt: bytes, time_cost: int, key_cache=None
) -> bytes:
    return _derive_cached_key(passphrase, salt, time_cost, key_cache, current=False)


def _confirm_migration(description: str) -> bool:
    """
    Ask user for confirmation before performing migration.
    Returns True if user confirms, False otherwise.
    """
    # Skip confirmation if not in interactive mode (e.g., tests, piped input)
    if not sys.stdin.isatty():
        logger.info(f"Non-interactive mode: auto-confirming migration: {description}")
        return True

    print("\n⚠️  MIGRATION NEEDED")
    print(f"   {description}")
    print("   Backups will be created in ~/.redoubt/backups/")
    print("   Continue? [y/N]: ", end="", flush=True)

    try:
        response = sys.stdin.readline().strip().lower()
        return response in ("y", "yes", "s", "si", "sì")
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        return False


def _derive_vault_key_with_time_cost(
    passphrase: str, salt: bytes, time_cost: int
) -> bytes:
    """Derive master vault key with specific Argon2id time_cost (for legacy compatibility)."""
    kdf = Argon2id(
        salt=salt,
        length=32,
        iterations=time_cost,
        lanes=ARGON2ID_PARALLELISM,
        memory_cost=ARGON2ID_MEMORY_COST_KIB,
        ad=None,
        secret=None,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def _derive_subkey(master_key: bytes, label: bytes) -> bytes:
    """Derive a purpose-specific subkey from the master vault key using HKDF-SHA256."""
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=label)
    return hkdf.derive(master_key)


def _vault_decrypt(key: bytes, blob: bytes) -> bytes:
    """Decrypt using AES-GCM."""
    aesgcm = AESGCM(key)
    nonce, ct = blob[:12], blob[12:]
    return aesgcm.decrypt(nonce, ct, None)


def _vault_encrypt(key: bytes, plaintext: bytes) -> bytes:
    """Encrypt using AES-GCM."""
    aesgcm = AESGCM(key)
    nonce = os.urandom(12)
    return nonce + aesgcm.encrypt(nonce, plaintext, None)


# Lazy path getters to avoid circular imports
def _get_identity_file():
    from .identity import IDENTITY_FILE

    return IDENTITY_FILE


def _get_db_file():
    from .storage import DB_FILE

    return DB_FILE


def _try_load_identity_new_format(
    vault_passphrase: str, time_cost: int | None = None, key_cache=None
):
    """
    Try loading identity with new format (subkey).
    Returns (priv, master_key, time_cost_used) or None.
    If time_cost is None, uses current crypto.ARGON2ID_TIME_COST.
    """
    try:
        with open(_get_identity_file(), "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return None
    if len(data) < 16:
        return None
    salt, blob = data[:16], data[16:]
    try:
        if time_cost is None:
            master_vault_key = _derive_current_key(vault_passphrase, salt, key_cache)
            used_time_cost = crypto.ARGON2ID_TIME_COST
        else:
            master_vault_key = _derive_legacy_key(
                vault_passphrase, salt, time_cost, key_cache
            )
            used_time_cost = time_cost
        identity_vault_key = _derive_subkey(
            master_vault_key, crypto.VAULT_KEY_IDENTITY_LABEL
        )
        raw_priv = bytearray(_vault_decrypt(identity_vault_key, blob))
        priv = crypto.private_key_from_raw(bytes(raw_priv))
        secure_memory.zero_bytearray(raw_priv)
        return priv, master_vault_key, used_time_cost
    except (InvalidTag, ValueError, OSError):
        return None


def _try_load_identity_old_format(
    vault_passphrase: str, time_cost: int | None = None, key_cache=None
):
    """
    Try loading identity with old format (direct master key).
    Returns (priv, master_key, time_cost_used) or None.
    If time_cost is None, uses current crypto.ARGON2ID_TIME_COST.
    """
    try:
        with open(_get_identity_file(), "rb") as f:
            data = f.read()
    except FileNotFoundError:
        return None
    if len(data) < 16:
        return None
    salt, blob = data[:16], data[16:]
    try:
        if time_cost is None:
            master_vault_key = _derive_current_key(vault_passphrase, salt, key_cache)
            used_time_cost = crypto.ARGON2ID_TIME_COST
        else:
            master_vault_key = _derive_legacy_key(
                vault_passphrase, salt, time_cost, key_cache
            )
            used_time_cost = time_cost
        # Old format: vault_key used directly for AES-GCM
        raw_priv = bytearray(_vault_decrypt(master_vault_key, blob))
        priv = crypto.private_key_from_raw(bytes(raw_priv))
        secure_memory.zero_bytearray(raw_priv)
        return priv, master_vault_key, used_time_cost
    except (InvalidTag, ValueError, OSError):
        return None


def _close_connection_quietly(conn):
    """Close a database connection without letting errors (or an already closed one) escape"""
    if conn is None:
        return
    try:
        conn.close()
    except Exception:  # best-effort cleanup
        logger.debug("Ignoring error while closing database connection", exc_info=True)


def _conn_has_required_tables(conn) -> bool:
    """Check the tables every Redoubt database must contain (secrets is optional in old schemas)."""
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('contacts', 'messages', 'outbox')"
            ).fetchall()
        }
        return len(tables) >= 3
    except Exception:  # noqa: BLE001 - probe helper: any failure means unusable
        return False


def _verify_db_file(db_path: str, db_key: bytes, require_secrets: bool = False) -> bool:
    """Probe-open a database with `db_key` and verify the required tables exist."""
    conn = None
    try:
        conn = sqlcipher.connect(db_path, check_same_thread=False)
        conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master")
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        required = {"contacts", "messages", "outbox"}
        if require_secrets:
            required.add("secrets")
        return required <= tables
    except Exception:  # noqa: BLE001 - probe helper: any failure means unusable
        return False
    finally:
        _close_connection_quietly(conn)


def _best_effort_unlink(path: str):
    try:
        if os.path.exists(path):
            os.unlink(path)
    except OSError as e:
        logger.warning(f"Could not remove stale migration artifact {path}: {e}")


def _clean_migrating_artifacts(db_file: str):
    for suffix in ("", "-wal", "-shm"):
        _best_effort_unlink(db_file + ".migrating" + suffix)


def _clean_pre_migration_backup_tmp(backup_path: str):
    for suffix in ("", "-wal", "-shm"):
        _best_effort_unlink(backup_path + suffix + ".tmp")


def _try_open_db_new_format(master_vault_key: bytes, db_path: str | None = None):
    """Try opening database with new format (db subkey). Returns (connection, db_key) or (None, None)."""
    path = db_path or _get_db_file()
    if not os.path.exists(path):
        return None, None
    conn = None
    try:
        db_key = _derive_subkey(master_vault_key, crypto.VAULT_KEY_DATABASE_LABEL)
        conn = sqlcipher.connect(path, check_same_thread=False)
        conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master")  # Test query
        return conn, db_key
    except Exception:  # noqa: BLE001 - probe helper: any failure means unusable
        _close_connection_quietly(conn)
        return None, None


def _try_open_db_old_format(master_vault_key: bytes, db_path: str | None = None):
    """Try opening database with old format (master key directly). Returns (connection, db_key) or (None, None)."""
    path = db_path or _get_db_file()
    if not os.path.exists(path):
        return None, None
    conn = None
    try:
        conn = sqlcipher.connect(path, check_same_thread=False)
        conn.execute(f"PRAGMA key = \"x'{master_vault_key.hex()}'\"")
        conn.execute("SELECT count(*) FROM sqlite_master")  # Test query
        # Verify expected tables exist
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('contacts', 'messages', 'outbox')"
        ).fetchall()
        if len(tables) < 3:
            conn.close()
            return None, None
        return conn, master_vault_key
    except Exception:  # noqa: BLE001 - probe helper: any failure means unusable
        _close_connection_quietly(conn)
        return None, None


def _migrate_identity_file(
    vault_passphrase: str,
    salt: bytes,
    legacy_time_cost: int | None = None,
    key_cache=None,
):
    """
    Re-encrypt identity.enc with new format (subkey) using current Argon2id parameters.
    If legacy_time_cost is provided, also updates the Argon2id time_cost from legacy to current.
    """
    identity_file = _get_identity_file()
    # Read the old file, decrypt with old key, re-encrypt with new key
    with open(identity_file, "rb") as f:
        data = f.read()
    old_salt, blob = data[:16], data[16:]

    # Derive current master key (time_cost=4)
    master_vault_key = _derive_current_key(vault_passphrase, salt, key_cache)

    # If legacy_time_cost is provided, derive legacy master key to decrypt
    if legacy_time_cost is not None:
        legacy_master_key = _derive_legacy_key(
            vault_passphrase, salt, legacy_time_cost, key_cache
        )
    else:
        legacy_master_key = master_vault_key

    # Decrypt with legacy key (old format: direct master key)
    # Also try new format with legacy key (identity subkey) in case it was already partially migrated
    raw_priv = None

    # Try old format (direct master key with legacy time_cost)
    try:
        raw_priv = bytearray(_vault_decrypt(legacy_master_key, blob))
    except InvalidTag:
        pass

    # Try new format (identity subkey with legacy time_cost)
    if raw_priv is None:
        legacy_identity_vault_key = _derive_subkey(
            legacy_master_key, crypto.VAULT_KEY_IDENTITY_LABEL
        )
        try:
            raw_priv = bytearray(_vault_decrypt(legacy_identity_vault_key, blob))
        except InvalidTag:
            pass

    # Also try current master key directly (in case time_cost wasn't actually changed)
    if raw_priv is None:
        try:
            raw_priv = bytearray(_vault_decrypt(master_vault_key, blob))
        except InvalidTag:
            pass

    # Try new format with current master key
    if raw_priv is None:
        identity_vault_key = _derive_subkey(
            master_vault_key, crypto.VAULT_KEY_IDENTITY_LABEL
        )
        try:
            raw_priv = bytearray(_vault_decrypt(identity_vault_key, blob))
        except InvalidTag:
            pass

    if raw_priv is None:
        raise ValueError("Cannot decrypt identity file with either format")

    # Re-encrypt with new key (identity subkey) using CURRENT parameters
    identity_vault_key = _derive_subkey(
        master_vault_key, crypto.VAULT_KEY_IDENTITY_LABEL
    )
    new_blob = _vault_encrypt(identity_vault_key, bytes(raw_priv))
    secure_memory.zero_bytearray(raw_priv)

    # Atomic write: write to temp, then rename.
    # Keep the existing random salt (it is independent of time_cost); the new master_vault_key
    # was derived with the current Argon2id time_cost above.
    tmp_file = identity_file + ".tmp"
    try:
        fd = os.open(tmp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            try:
                os.chmod(tmp_file, 0o600)
            except OSError:
                pass
            f.write(old_salt + new_blob)  # Same salt, new encryption
        os.replace(tmp_file, identity_file)
    except BaseException:
        # Mirror identity.create_identity's cleanup: never leave a temp half-write behind.
        try:
            if os.path.exists(tmp_file):
                os.unlink(tmp_file)
        except OSError:
            pass
        raise

    # Journal stays at the previous phase if the write above failed (identity still unmigrated).
    db_file = _get_db_file()
    journal_kwargs = {"identity_migrated": True}
    if legacy_time_cost is not None:
        journal_kwargs["legacy_time_cost"] = legacy_time_cost
    _journal_advance(db_file, "identity_migrated", **journal_kwargs)

    if legacy_time_cost is not None:
        logger.info(
            f"Migrated identity.enc to new key-separated format (Argon2id time_cost {legacy_time_cost} -> {crypto.ARGON2ID_TIME_COST})"
        )
    else:
        logger.info("Migrated identity.enc to new key-separated format")


def _create_pre_migration_backup(db_file: str, backup_path: str, old_db_key: bytes):
    """Copy the old database (and its WAL/SHM sidecars) to `.pre-migration-backup` atomically.

    Copies into `.tmp` files, verifies the temp copy opens with the old key, and only then
    publishes it via os.replace. On any failure the previous valid backup is left untouched.
    """
    tmp_main = backup_path + ".tmp"
    tmp_sidecars = (tmp_main + "-wal", tmp_main + "-shm")
    for stale in (tmp_main,) + tmp_sidecars:
        _best_effort_unlink(stale)
    try:
        shutil.copy2(db_file, tmp_main)
        for suffix in ("-wal", "-shm"):
            src = db_file + suffix
            if os.path.exists(src):
                shutil.copy2(src, tmp_main + suffix)
        # Verify the copy BEFORE publishing it over a possibly previous good backup.
        if not _verify_db_file(tmp_main, old_db_key):
            raise ValueError("Pre-migration database backup could not be verified")
        os.replace(tmp_main, backup_path)
        for suffix in ("-wal", "-shm"):
            src_tmp = tmp_main + suffix
            dst = backup_path + suffix
            if os.path.exists(src_tmp):
                os.replace(src_tmp, dst)
            else:
                # Do not leave a stale sidecar from an earlier backup paired with the new main file.
                _best_effort_unlink(dst)
        _fsync_dir(backup_path)
    except Exception:
        for p in (tmp_main,) + tmp_sidecars:
            _best_effort_unlink(p)
        raise


def _migrate_database(
    old_conn, old_db_key, master_vault_key: bytes, db_path: str | None = None
):
    """Migrate database from old key to new db subkey by re-encrypting all encrypted blobs."""
    new_db_key = _derive_subkey(master_vault_key, crypto.VAULT_KEY_DATABASE_LABEL)

    db_file = db_path or _get_db_file()
    new_db_path = db_file + ".migrating"
    backup_path = db_file + ".pre-migration-backup"

    _journal_advance(db_file, "started")

    skipped = {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}
    has_secrets = False
    new_conn = None
    try:
        # (a/b) Snapshot the old DB and verify the backup before anything is changed or swapped.
        _create_pre_migration_backup(db_file, backup_path, old_db_key)
        _journal_advance(db_file, "backups_created")

        # Remove stale partial migration artifacts while old_conn is guaranteed to be closed in finally.
        for stale in (new_db_path, new_db_path + "-wal", new_db_path + "-shm"):
            if os.path.exists(stale):
                os.unlink(stale)

        # (c) Flush the old WAL into its main file now that a verified snapshot exists.
        old_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        # (d) Build the new database.
        new_conn = sqlcipher.connect(new_db_path, check_same_thread=False)
        new_conn.execute(f"PRAGMA key = \"x'{new_db_key.hex()}'\"")
        new_conn.execute("PRAGMA journal_mode=WAL")
        new_conn.execute("PRAGMA synchronous=NORMAL")

        # Recreate schema
        from .storage import SCHEMA

        new_conn.executescript(SCHEMA)

        # Migrate contacts (streamed: bounded memory even for large tables)
        old_cur = old_conn.execute(
            "SELECT fingerprint, ip, encrypted_blob FROM contacts"
        )
        while True:
            rows = old_cur.fetchmany(STREAM_BATCH_SIZE)
            if not rows:
                break
            for fp, ip, blob in rows:
                # Decrypt with old key
                try:
                    data = json.loads(_vault_decrypt(old_db_key, blob).decode("utf-8"))
                except Exception:
                    logger.exception(
                        f"Failed to decrypt contact {fp[:12]}... during migration"
                    )
                    skipped["contacts"] += 1
                    continue
                # Re-encrypt with new key
                new_blob = _vault_encrypt(new_db_key, json.dumps(data).encode("utf-8"))
                new_conn.execute(
                    "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
                    (fp, ip, new_blob),
                )

        # Migrate messages
        old_cur = old_conn.execute(
            "SELECT id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived FROM messages"
        )
        while True:
            rows = old_cur.fetchmany(STREAM_BATCH_SIZE)
            if not rows:
                break
            for mid, cfp, direction, ts, blob, unreceived in rows:
                try:
                    data = json.loads(_vault_decrypt(old_db_key, blob).decode("utf-8"))
                except Exception:
                    logger.exception(
                        f"Failed to decrypt message {mid} during migration"
                    )
                    skipped["messages"] += 1
                    continue
                new_blob = _vault_encrypt(new_db_key, json.dumps(data).encode("utf-8"))
                new_conn.execute(
                    "INSERT INTO messages (id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) VALUES (?, ?, ?, ?, ?, ?)",
                    (mid, cfp, direction, ts, new_blob, unreceived),
                )

        # Migrate outbox
        old_cur = old_conn.execute(
            "SELECT id, contact_fingerprint, message_at_rest, created_at, attempts FROM outbox"
        )
        while True:
            rows = old_cur.fetchmany(STREAM_BATCH_SIZE)
            if not rows:
                break
            for mid, cfp, blob, created_at, attempts in rows:
                try:
                    text = _vault_decrypt(old_db_key, blob).decode("utf-8")
                except Exception:
                    logger.exception(
                        f"Failed to decrypt outbox message {mid} during migration"
                    )
                    skipped["outbox"] += 1
                    continue
                new_blob = _vault_encrypt(new_db_key, text.encode("utf-8"))
                new_conn.execute(
                    "INSERT INTO outbox (id, contact_fingerprint, message_at_rest, created_at, attempts) VALUES (?, ?, ?, ?, ?)",
                    (mid, cfp, new_blob, created_at, attempts),
                )

        # Migrate secrets (older schemas may not have the table: check for compatibility)
        has_secrets = (
            old_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='secrets'"
            ).fetchone()
            is not None
        )
        if has_secrets:
            old_cur = old_conn.execute("SELECT name, encrypted_blob FROM secrets")
            while True:
                rows = old_cur.fetchmany(STREAM_BATCH_SIZE)
                if not rows:
                    break
                for name, blob in rows:
                    try:
                        plain = _vault_decrypt(old_db_key, blob)
                    except Exception:
                        logger.exception(
                            f"Failed to decrypt secret '{name}' during migration"
                        )
                        skipped["secrets"] += 1
                        continue
                    new_blob = _vault_encrypt(new_db_key, plain)
                    new_conn.execute(
                        "INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)",
                        (name, new_blob),
                    )

        new_conn.commit()
        # WAL + synchronous=NORMAL protects against process kill, not power loss (accepted residual risk).
        # Flush the new WAL into .migrating's main file so no sidecar has to be moved across the swap.
        new_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        _close_connection_quietly(new_conn)
        _close_connection_quietly(old_conn)

    # (e) Verify `.migrating` opens with the new key and contains all required tables.
    if not _verify_db_file(new_db_path, new_db_key, require_secrets=has_secrets):
        _clean_migrating_artifacts(db_file)
        raise ValueError("Migrated database failed verification")

    # Journal phase is written AFTER commit/close/verify: recovery knows `.migrating` is complete
    # but was never swapped, so it can safely discard it and redo the migration.
    _journal_advance(db_file, "migrating_built")

    # (f) Old sidecars are checkpointed and backed up; remove them so they can never be paired
    # with the new database. Then swap with a SINGLE atomic os.replace (no renames in sequence).
    for suffix in ("-wal", "-shm"):
        old_sidecar = db_file + suffix
        if os.path.exists(old_sidecar):
            os.unlink(old_sidecar)
    os.replace(new_db_path, db_file)

    _journal_advance(db_file, "db_swapped")

    # (g) Clean any residual .migrating sidecars (checkpointed, hence empty/safe to drop).
    for suffix in ("-wal", "-shm"):
        _best_effort_unlink(new_db_path + suffix)

    _journal_complete_and_delete(db_file)
    logger.info("Migrated redoubt.db to new key-separated format")

    total_skipped = sum(skipped.values())
    if (
        total_skipped
    ):  # never lose data silently: the untouched original stays in backup_path
        msg = (
            f"{skipped['contacts']} contact(s), {skipped['messages']} message(s), {skipped['outbox']} "
            f"pending message(s) and {skipped['secrets']} secret(s) could NOT be decrypted and were NOT migrated. "
            f"The original database is kept at: {backup_path}"
        )
        logger.error(f"Migration skipped records: {msg}")
        print(f"\n[WARNING] {msg}\n", file=sys.stderr)
    return skipped


def _unique_backup_path(backup_dir: str, prefix: str, timestamp: str) -> str:
    candidate = os.path.join(backup_dir, f"{prefix}.{timestamp}.bak")
    counter = 1
    while os.path.exists(candidate):
        candidate = os.path.join(backup_dir, f"{prefix}.{timestamp}_{counter}.bak")
        counter += 1
    return candidate


def _create_legacy_backups(identity_file: str, db_file: str) -> tuple[str, str]:
    """
    Create backups of legacy files before migration.

    Returns:
        Tuple of (identity_backup_path, db_backup_path) - paths may be empty if files don't exist
    """
    backup_dir = os.path.join(os.path.dirname(identity_file), "backups")
    os.makedirs(backup_dir, mode=0o700, exist_ok=True)
    try:
        os.chmod(
            backup_dir, 0o700
        )  # best-effort on exotic filesystems, like identity._ensure_dir
    except OSError:
        pass

    # Microsecond timestamp plus collision check: rapid consecutive attempts never overwrite a previous backup.
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")

    identity_backup = ""
    db_backup = ""

    # Backup identity.enc if it exists
    if os.path.exists(identity_file):
        identity_backup = _unique_backup_path(backup_dir, "identity.enc", timestamp)
        shutil.copy2(identity_file, identity_backup)
        logger.info(f"Created identity backup: {identity_backup}")

    # Backup redoubt.db if it exists (including -wal and -shm if present)
    if os.path.exists(db_file):
        db_backup = _unique_backup_path(backup_dir, "redoubt.db", timestamp)
        shutil.copy2(db_file, db_backup)
        logger.info(f"Created database backup: {db_backup}")

        # Also backup WAL and SHM files if they exist
        for suffix in ("-wal", "-shm"):
            src = db_file + suffix
            if os.path.exists(src):
                dst = db_backup + suffix
                shutil.copy2(src, dst)
                logger.info(f"Created database {suffix} backup: {dst}")

    return identity_backup, db_backup


def _restore_legacy_backups(
    identity_file: str, identity_backup: str, db_file: str, db_backup: str
) -> bool:
    """Best-effort rollback after a failed migration: put the legacy files back so the user is not locked out.

    Returns True when the rollback restored a consistent state, False if a restore failed and the
    journal should be kept for the next launch to recover.
    """
    ok = True
    if identity_backup and os.path.exists(identity_backup):
        try:
            os.replace(identity_backup, identity_file)
            logger.info(f"Restored legacy identity from backup: {identity_backup}")
        except OSError as e:
            ok = False
            logger.error(
                f"Could not restore legacy identity backup {identity_backup}: {e}"
            )
    if db_backup and os.path.exists(db_backup) and not os.path.exists(db_file):
        try:
            os.replace(db_backup, db_file)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(db_backup + suffix):
                    try:
                        os.replace(db_backup + suffix, db_file + suffix)
                    except OSError as e:
                        ok = False
                        logger.error(
                            f"Could not restore legacy database {suffix} backup {db_backup + suffix}: {e}"
                        )
            logger.info(f"Restored legacy database from backup: {db_backup}")
        except OSError as e:
            ok = False
            logger.error(f"Could not restore legacy database backup {db_backup}: {e}")
    new_db_path = db_file + ".migrating"
    for path in (new_db_path, new_db_path + "-wal", new_db_path + "-shm"):
        try:
            if os.path.exists(path):
                os.unlink(path)
        except OSError as e:
            logger.error(f"Could not remove partial migration database {path}: {e}")
    return ok


def _recover_missing_db(db_file: str, master_key: bytes):
    """
    A crash between the two renames of _migrate_database leaves db_file missing while
    .pre-migration-backup and/or .migrating remain. Recover the vault instead of treating it
    as a fresh, empty database. Never continues silently when recovery is not possible.
    """
    if os.path.exists(db_file):
        return
    backup_path = db_file + ".pre-migration-backup"
    migrating_path = db_file + ".migrating"
    if not os.path.exists(backup_path) and not os.path.exists(migrating_path):
        return

    if os.path.exists(backup_path):
        # The original database was moved aside but never replaced: put it back and let the
        # normal migration path run again.
        try:
            os.replace(backup_path, db_file)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(backup_path + suffix):
                    os.replace(backup_path + suffix, db_file + suffix)
            logger.info(
                f"Recovered database after interrupted migration from backup: {backup_path}"
            )
        except OSError as e:
            logger.error(f"Could not restore database backup {backup_path}: {e}")
            raise
        return

    # Only the half-migrated database remains: finalize it if it is already a valid
    # new-format database for the master key.
    conn, _ = _try_open_db_new_format(master_key, migrating_path)
    if conn is not None:
        _close_connection_quietly(conn)
        if not _confirm_migration(
            "Finalize an interrupted database migration (the migrated redoubt.db was not moved "
            "into place yet)."
        ):
            raise ValueError("Migration cancelled by user")
        try:
            os.replace(migrating_path, db_file)
            for suffix in ("-wal", "-shm"):
                if os.path.exists(migrating_path + suffix):
                    os.replace(migrating_path + suffix, db_file + suffix)
            logger.info(f"Finalized interrupted database migration: {migrating_path}")
        except OSError as e:
            logger.error(
                f"Could not finalize interrupted migration database {migrating_path}: {e}"
            )
            raise
        return

    logger.error(
        f"Cannot recover {db_file}: found only an invalid partial migration database {migrating_path}"
    )
    raise ValueError(
        "Corrupted or incomplete database migration: cannot recover database"
    )


def _finalize_interrupted_migrating(db_file: str, master_key: bytes) -> bool:
    """Finalize `.migrating` into `db_file` if it is a valid new-format DB, with confirmation prompt.

    Returns True if finalized, False if `.migrating` is not a valid new-format database.
    Raises ValueError if the user declines the confirmation.
    """
    migrating_path = db_file + ".migrating"
    conn, _ = _try_open_db_new_format(master_key, migrating_path)
    if conn is not None:
        ok = _conn_has_required_tables(conn)
        _close_connection_quietly(conn)
        if not ok:
            conn = None
    if conn is None:
        return False
    if not _confirm_migration(
        "Finalize an interrupted database migration (the migrated redoubt.db was not moved "
        "into place yet)."
    ):
        raise ValueError("Migration cancelled by user")
    try:
        os.replace(migrating_path, db_file)
        for suffix in ("-wal", "-shm"):
            if os.path.exists(migrating_path + suffix):
                os.replace(migrating_path + suffix, db_file + suffix)
        logger.info(f"Finalized interrupted database migration: {migrating_path}")
    except OSError as e:
        logger.error(
            f"Could not finalize interrupted migration database {migrating_path}: {e}"
        )
        raise
    return True


def _db_opens_expected_format(
    db_file: str,
    master_key: bytes,
    journal: dict,
    passphrase: str | None = None,
    salt: bytes | None = None,
    key_cache=None,
) -> bool:
    """True if db_file opens (with required tables) under any key format plausible for this vault."""
    conn, _ = _try_open_db_new_format(master_key, db_file)
    if conn is not None:
        ok = _conn_has_required_tables(conn)
        _close_connection_quietly(conn)
        if ok:
            return True
    conn, _ = _try_open_db_old_format(master_key, db_file)
    if conn is not None:
        _close_connection_quietly(conn)
        return True
    # Legacy-Argon2id vaults use a key derived with a different time_cost; if the journal
    # recorded it and we have the passphrase/salt, check that key too so recovery does not
    # mistake a valid legacy database for an unreadable one.
    legacy_tc = journal.get("legacy_time_cost")
    if passphrase is not None and salt is not None and isinstance(legacy_tc, int):
        legacy_master = _derive_legacy_key(passphrase, salt, legacy_tc, key_cache)
        conn, _ = _try_open_db_new_format(legacy_master, db_file)
        if conn is not None:
            ok = _conn_has_required_tables(conn)
            _close_connection_quietly(conn)
            if ok:
                return True
        conn, _ = _try_open_db_old_format(legacy_master, db_file)
        if conn is not None:
            _close_connection_quietly(conn)
            return True
    return False


def _recover_with_journal(
    db_file: str,
    master_key: bytes,
    passphrase: str | None = None,
    salt: bytes | None = None,
    key_cache=None,
):
    """Use the persistent migration journal (if any) to recover a crash deterministically.

    Falls back to the legacy heuristic recovery (and never locks the user out) when the journal is
    absent, corrupt or has an unknown version/phase.
    """
    journal = _journal_read(db_file)
    if journal is None:
        return
    phase = journal.get("phase")
    backup_path = db_file + ".pre-migration-backup"
    migrating_path = db_file + ".migrating"

    def _finish_cleanup():
        _clean_migrating_artifacts(db_file)
        _clean_pre_migration_backup_tmp(backup_path)
        _journal_delete(db_file)

    if phase in ("started", "backups_created", "identity_migrated"):
        if os.path.exists(db_file):
            if _db_opens_expected_format(
                db_file, master_key, journal, passphrase, salt, key_cache
            ):
                # Nothing destructive touched the DB; discard partial .migrating artifacts and let
                # the normal migration/startup flow continue.
                _finish_cleanup()
            else:
                # DB exists but does not open: do not delete it or any backup. Leave the journal in
                # place; the normal flow will report the appropriate error.
                logger.warning(
                    f"Migration journal at phase '{phase}' but {db_file} could not be opened; leaving files untouched"
                )
            return
        if os.path.exists(backup_path) or os.path.exists(migrating_path):
            # Same heuristic recovery as today: restore backup / finalize .migrating.
            _recover_missing_db(db_file, master_key)
            if os.path.exists(db_file):
                _finish_cleanup()
            return
        # No DB and no artifacts (e.g. identity-only migration): nothing left to recover.
        _journal_delete(db_file)
        return

    if phase == "migrating_built":
        # DB was never swapped. Old DB should still be intact; discard the unswapped .migrating.
        if os.path.exists(db_file):
            _finish_cleanup()
            return
        if os.path.exists(backup_path):
            try:
                os.replace(backup_path, db_file)
                for suffix in ("-wal", "-shm"):
                    if os.path.exists(backup_path + suffix):
                        os.replace(backup_path + suffix, db_file + suffix)
                logger.info(
                    f"Recovered database after interrupted migration from backup: {backup_path}"
                )
            except OSError as e:
                logger.error(f"Could not restore database backup {backup_path}: {e}")
                raise
            _finish_cleanup()
            return
        # Unexpected: DB missing and no old backup. Fall back to the heuristic (may finalize a
        # verified .migrating rather than losing the only remaining copy).
        if os.path.exists(migrating_path):
            _recover_missing_db(db_file, master_key)
            if os.path.exists(db_file):
                _finish_cleanup()
            return
        _journal_delete(db_file)
        return

    if phase in ("db_swapped", "complete"):
        if os.path.exists(db_file):
            conn, _ = _try_open_db_new_format(master_key, db_file)
            if conn is not None:
                ok = _conn_has_required_tables(conn)
                _close_connection_quietly(conn)
                if ok:
                    _finish_cleanup()
                    return
            # Journal claims the swap happened but the DB is not the expected new format.
            # Never delete a valid DB or backup because of a misleading journal.
            logger.warning(
                f"Migration journal at phase '{phase}' but {db_file} is not a valid new-format database; leaving files untouched"
            )
            _journal_delete(db_file)
            return
        # DB missing: prefer finalizing .migrating (the swap's target), otherwise restore via heuristic.
        if os.path.exists(migrating_path) and _finalize_interrupted_migrating(
            db_file, master_key
        ):
            _finish_cleanup()
            return
        if os.path.exists(backup_path):
            _recover_missing_db(db_file, master_key)
            if os.path.exists(db_file):
                _finish_cleanup()
            return
        if os.path.exists(migrating_path):
            # Invalid .migrating and no backup: keep the existing heuristic error/prompt semantics.
            _recover_missing_db(db_file, master_key)
            return
        logger.warning(
            f"Migration journal at phase '{phase}' but neither {db_file} nor recovery artifacts exist"
        )
        _journal_delete(db_file)
        return

    # Unknown phase should already have been rejected by _journal_read; be defensive.
    _journal_delete(db_file)


def _migrate_identity_with_backups(
    vault_passphrase: str,
    salt: bytes,
    description: str,
    log_message: str | None = None,
    legacy_time_cost: int | None = None,
    key_cache=None,
):
    """Confirm, back up and migrate only identity.enc (no database involved)."""
    identity_file = _get_identity_file()
    db_file = _get_db_file()
    if not _confirm_migration(description):
        raise ValueError("Migration cancelled by user")
    if log_message:
        logger.info(log_message)
    _journal_write(
        db_file,
        "started",
        attempt_id=None,
        identity_migrated=False,
        legacy_time_cost=legacy_time_cost,
    )
    try:
        identity_backup, db_backup = _create_legacy_backups(identity_file, db_file)
    except Exception:
        # Nothing destructive happened before backups existed; clean the journal and propagate.
        _journal_delete(db_file)
        raise
    _journal_advance(db_file, "backups_created")
    try:
        _migrate_identity_file(
            vault_passphrase,
            salt,
            legacy_time_cost=legacy_time_cost,
            key_cache=key_cache,
        )
        _journal_complete_and_delete(db_file)
    except Exception as e:
        logger.error(
            f"Migration failed: {e}. "
            f"Legacy backups are available at: {identity_backup}, {db_backup}"
        )
        restored = _restore_legacy_backups(
            identity_file, identity_backup, db_file, db_backup
        )
        if restored:
            _journal_delete(db_file)
        raise


def _migrate_database_with_backups(
    vault_passphrase: str,
    salt: bytes,
    old_conn,
    old_db_key,
    master_key: bytes,
    description: str,
    log_message: str,
    migrate_identity: bool = False,
    legacy_time_cost: int | None = None,
    key_cache=None,
):
    """Confirm, back up and migrate the database (optionally re-keying identity first). Always closes old_conn."""
    identity_file = _get_identity_file()
    db_file = _get_db_file()
    try:
        if not _confirm_migration(description):
            raise ValueError("Migration cancelled by user")
        logger.info(log_message)
        _journal_write(
            db_file,
            "started",
            attempt_id=None,
            identity_migrated=False,
            legacy_time_cost=legacy_time_cost,
        )
        try:
            identity_backup, db_backup = _create_legacy_backups(identity_file, db_file)
        except Exception:
            # Nothing destructive happened before backups existed; clean the journal and propagate.
            _journal_delete(db_file)
            raise
        _journal_advance(db_file, "backups_created")
        try:
            if migrate_identity:
                _migrate_identity_file(
                    vault_passphrase,
                    salt,
                    legacy_time_cost=legacy_time_cost,
                    key_cache=key_cache,
                )
            _migrate_database(old_conn, old_db_key, master_key)
            logger.info("Migration completed successfully")
            _journal_complete_and_delete(db_file)
        except Exception as e:
            logger.error(
                f"Migration failed: {e}. "
                f"Legacy backups are available at: {identity_backup}, {db_backup}"
            )
            restored = _restore_legacy_backups(
                identity_file, identity_backup, db_file, db_backup
            )
            if restored:
                _journal_delete(db_file)
            raise
    finally:
        _close_connection_quietly(old_conn)


def migrate_if_needed(vault_passphrase: str) -> tuple[bool, bytes]:
    """
    Check if migration is needed and perform it.

    Returns:
        (migration_performed, master_vault_key)

    Raises:
        ValueError: If the passphrase is incorrect or files are corrupted
        FileNotFoundError: If the identity file does not exist (fresh identity)
    """
    # Per-call Argon2id key cache: avoids re-deriving the same (salt, params) master key across
    # the identity/DB branches. Local only and cleared on exit (see ARCHITECTURE.md key-lifetime stance).
    key_cache = {}
    try:
        identity_file = _get_identity_file()
        # Check if identity file exists
        if not os.path.exists(identity_file):
            raise FileNotFoundError("Identity file not found")

        with open(identity_file, "rb") as f:
            data = f.read()
        if len(data) < 16:
            raise ValueError("Corrupted identity file")
        salt = data[:16]
        db_file = _get_db_file()

        # Try loading with current parameters - already migrated users
        result = _try_load_identity_new_format(vault_passphrase, key_cache=key_cache)
        if result is not None:
            _priv, master_key, _used_time_cost = result
            # Recover a crash recorded in the persistent journal before deciding the DB is fresh.
            _recover_with_journal(
                db_file,
                master_key,
                passphrase=vault_passphrase,
                salt=salt,
                key_cache=key_cache,
            )
            # Also run the legacy heuristic recovery (journal absent/corrupt fallback).
            _recover_missing_db(db_file, master_key)
            # Also verify that the database opens with the new format
            conn, _ = _try_open_db_new_format(master_key)
            if conn is not None:
                _close_connection_quietly(conn)
                return False, master_key  # Already migrated with the current time_cost
            # The identity is already in the new format but the database is still in the old
            # single-key format (e.g. an interrupted/partial legacy migration): migrate it now,
            # as storage._open_db_with_migration already does. Without this branch the user is
            # wrongly told "wrong passphrase".
            old_conn, old_db_key = _try_open_db_old_format(master_key)
            if old_conn is not None:
                _migrate_database_with_backups(
                    vault_passphrase,
                    salt,
                    old_conn,
                    old_db_key,
                    master_key,
                    "Migration of redoubt.db from the legacy single-key format to the new format "
                    "(separate HKDF-derived keys). The database will be re-encrypted.",
                    "Detected database in old format with new-format identity. Migrating redoubt.db...",
                    key_cache=key_cache,
                )
                return True, master_key
            if not os.path.exists(db_file):
                # Fresh identity with no database yet: nothing to migrate, Storage will create it
                return False, master_key

            # Crash-partial states: the identity was already migrated to the current format/time_cost
            # but the database is still encrypted with the legacy time_cost derived key.
            legacy_master = _derive_legacy_key(
                vault_passphrase, salt, ARGON2ID_LEGACY_TIME_COST, key_cache
            )
            old_conn, old_db_key = _try_open_db_old_format(legacy_master)
            if old_conn is not None:
                _migrate_database_with_backups(
                    vault_passphrase,
                    salt,
                    old_conn,
                    old_db_key,
                    master_key,
                    f"Migration of redoubt.db from the legacy single-key format "
                    f"(time_cost={ARGON2ID_LEGACY_TIME_COST}) to the new format "
                    f"(time_cost={crypto.ARGON2ID_TIME_COST}, separate HKDF-derived keys). "
                    f"The database will be re-encrypted.",
                    f"Detected legacy-time-cost database with current-format identity. "
                    f"Migrating redoubt.db to time_cost={crypto.ARGON2ID_TIME_COST}...",
                    key_cache=key_cache,
                )
                return True, master_key
            conn, legacy_db_key = _try_open_db_new_format(legacy_master)
            if conn is not None:
                _migrate_database_with_backups(
                    vault_passphrase,
                    salt,
                    conn,
                    legacy_db_key,
                    master_key,
                    f"Migration of redoubt.db from the legacy Argon2id "
                    f"time_cost={ARGON2ID_LEGACY_TIME_COST} to time_cost={crypto.ARGON2ID_TIME_COST} "
                    f"(key-separated format already in use). The database will be re-encrypted.",
                    f"Detected key-separated database with legacy Argon2id "
                    f"time_cost={ARGON2ID_LEGACY_TIME_COST}. "
                    f"Updating to time_cost={crypto.ARGON2ID_TIME_COST}...",
                    key_cache=key_cache,
                )
                return True, master_key

        # Try loading with legacy parameters (time_cost=3) - legacy users
        result = _try_load_identity_new_format(
            vault_passphrase,
            time_cost=ARGON2ID_LEGACY_TIME_COST,
            key_cache=key_cache,
        )

        if result is not None:
            _priv, master_key_legacy, _used_time_cost = result
            # Derive the master key using the current parameters for migration
            master_vault_key_current = _derive_current_key(
                vault_passphrase, salt, key_cache
            )
            _recover_with_journal(
                db_file,
                master_vault_key_current,
                passphrase=vault_passphrase,
                salt=salt,
                key_cache=key_cache,
            )
            # Also verify that the database opens with the legacy master key (old format)
            old_conn, old_db_key = _try_open_db_old_format(master_key_legacy)
            if old_conn is not None:
                # Legacy format with time_cost=3 - full migration required
                _migrate_database_with_backups(
                    vault_passphrase,
                    salt,
                    old_conn,
                    old_db_key,
                    master_vault_key_current,
                    f"Migration from legacy format (time_cost={ARGON2ID_LEGACY_TIME_COST}, single key) "
                    f"to the new format (time_cost={crypto.ARGON2ID_TIME_COST}, separate HKDF-derived keys). "
                    f"Both identity.enc and redoubt.db will be re-encrypted.",
                    f"Detected legacy format with Argon2id time_cost={ARGON2ID_LEGACY_TIME_COST}. "
                    f"Migrating to time_cost={crypto.ARGON2ID_TIME_COST} and key-separated format...",
                    migrate_identity=True,
                    legacy_time_cost=ARGON2ID_LEGACY_TIME_COST,
                    key_cache=key_cache,
                )
                return True, master_vault_key_current
            else:
                # Try opening the database with the new format but legacy time_cost
                conn, old_db_key = _try_open_db_new_format(master_key_legacy)
                if conn is not None:
                    # Identity is already in the new format but both files use the legacy time_cost:
                    # both identity.enc and redoubt.db must be re-keyed to the current master key.
                    _migrate_database_with_backups(
                        vault_passphrase,
                        salt,
                        conn,
                        old_db_key,
                        master_vault_key_current,
                        f"Upgrade Argon2id time_cost from {ARGON2ID_LEGACY_TIME_COST} "
                        f"to {crypto.ARGON2ID_TIME_COST} "
                        f"(key-separated format already in use). "
                        f"Both identity.enc and redoubt.db will be re-encrypted.",
                        f"Detected new key-separated format with legacy Argon2id "
                        f"time_cost={ARGON2ID_LEGACY_TIME_COST}. "
                        f"Updating to time_cost={crypto.ARGON2ID_TIME_COST}...",
                        migrate_identity=True,
                        legacy_time_cost=ARGON2ID_LEGACY_TIME_COST,
                        key_cache=key_cache,
                    )
                    return True, master_vault_key_current
                if not os.path.exists(db_file):
                    # Fresh identity with no database yet: migrate only the identity file
                    _migrate_identity_with_backups(
                        vault_passphrase,
                        salt,
                        f"Migration of identity.enc from the legacy format "
                        f"(time_cost={ARGON2ID_LEGACY_TIME_COST}, separate keys) "
                        f"to the new format "
                        f"(time_cost={crypto.ARGON2ID_TIME_COST}, separate HKDF-derived keys). "
                        f"No database file was found.",
                        legacy_time_cost=ARGON2ID_LEGACY_TIME_COST,
                        key_cache=key_cache,
                    )
                    return True, master_vault_key_current

        # Try old format (pre-v2.1.1) with current time_cost
        result = _try_load_identity_old_format(vault_passphrase, key_cache=key_cache)
        if result is not None:
            _priv, master_key, _used_time_cost = result
            _recover_with_journal(
                db_file,
                master_key,
                passphrase=vault_passphrase,
                salt=salt,
                key_cache=key_cache,
            )
            # Try opening the database with the old format
            old_conn, old_db_key = _try_open_db_old_format(master_key)
            if old_conn is None:
                # No database exists yet (fresh identity): migrate only the identity file
                _migrate_identity_with_backups(
                    vault_passphrase,
                    salt,
                    "Migration of identity.enc from the legacy format (single key) "
                    "to the new format (separate HKDF-derived keys). "
                    "No database file was found.",
                    key_cache=key_cache,
                )
                return True, master_key

            # Both identity and database exist in the old format - migrate both
            _migrate_database_with_backups(
                vault_passphrase,
                salt,
                old_conn,
                old_db_key,
                master_key,
                "Migration from the pre-v2.1.1 format (single key for identity.enc and redoubt.db) "
                "to the new format (separate HKDF-derived keys for identity and database). "
                "Both identity.enc and the entire redoubt.db database will be re-encrypted.",
                "Detected pre-v2.1.1 format. Migrating to the key-separated format...",
                migrate_identity=True,
                key_cache=key_cache,
            )
            return True, master_key

        # Try old format with legacy time_cost
        result = _try_load_identity_old_format(
            vault_passphrase,
            time_cost=ARGON2ID_LEGACY_TIME_COST,
            key_cache=key_cache,
        )

        if result is not None:
            _priv, master_key_legacy, _used_time_cost = result
            master_vault_key_current = _derive_current_key(
                vault_passphrase, salt, key_cache
            )
            _recover_with_journal(
                db_file,
                master_vault_key_current,
                passphrase=vault_passphrase,
                salt=salt,
                key_cache=key_cache,
            )
            old_conn, old_db_key = _try_open_db_old_format(master_key_legacy)
            if old_conn is None:
                # No database exists yet (fresh identity): migrate only the identity file
                _migrate_identity_with_backups(
                    vault_passphrase,
                    salt,
                    f"Migration of identity.enc from the legacy format "
                    f"(time_cost={ARGON2ID_LEGACY_TIME_COST}, single key) "
                    f"to the new format "
                    f"(time_cost={crypto.ARGON2ID_TIME_COST}, separate HKDF-derived keys). "
                    f"No database file was found.",
                    legacy_time_cost=ARGON2ID_LEGACY_TIME_COST,
                    key_cache=key_cache,
                )
                return True, master_vault_key_current

            _migrate_database_with_backups(
                vault_passphrase,
                salt,
                old_conn,
                old_db_key,
                master_vault_key_current,
                f"Migration from the pre-v2.1.1 format with Argon2id "
                f"time_cost={ARGON2ID_LEGACY_TIME_COST} "
                f"to the new format (time_cost={crypto.ARGON2ID_TIME_COST}, "
                f"separate HKDF-derived keys). "
                f"Both identity.enc and the entire redoubt.db database will be re-encrypted.",
                f"Detected pre-v2.1.1 format with legacy Argon2id "
                f"time_cost={ARGON2ID_LEGACY_TIME_COST}. "
                f"Migrating to time_cost={crypto.ARGON2ID_TIME_COST} "
                f"and key-separated format...",
                migrate_identity=True,
                legacy_time_cost=ARGON2ID_LEGACY_TIME_COST,
                key_cache=key_cache,
            )
            return True, master_vault_key_current

        raise WrongPassphraseError("Incorrect passphrase or corrupted identity file")
    finally:
        key_cache.clear()


def load_identity_with_migration(vault_passphrase: str):
    """
    Load identity, performing migration if needed.

    This is the new entry point that replaces load_identity().
    Raises InvalidTag for wrong passphrase (for backward compatibility with tests).
    """
    try:
        _migrated, master_vault_key = migrate_if_needed(vault_passphrase)
    except FileNotFoundError:
        # No identity file - this shouldn't happen in normal flow
        # but tests might call this directly
        raise InvalidTag("Identity file not found")

    # Now load with new format (guaranteed to work after migration)
    identity_file = _get_identity_file()
    with open(identity_file, "rb") as f:
        data = f.read()
    _salt, blob = data[:16], data[16:]
    identity_vault_key = _derive_subkey(
        master_vault_key, crypto.VAULT_KEY_IDENTITY_LABEL
    )
    raw_priv = bytearray(_vault_decrypt(identity_vault_key, blob))
    priv = crypto.private_key_from_raw(bytes(raw_priv))
    secure_memory.zero_bytearray(raw_priv)

    from .identity import Identity

    return Identity(priv, master_vault_key)


def create_storage_with_migration(master_vault_key: bytes, db_path: str | None = None):
    """
    Create Storage instance, handling migration if needed.

    This should be called AFTER load_identity_with_migration().
    """
    if db_path is None:
        db_path = _get_db_file()
    # Recover a database left missing/swapped by a crash before treating it as fresh.
    _recover_with_journal(db_path, master_vault_key)
    _recover_missing_db(db_path, master_vault_key)
    # Try new format first
    conn, _db_key = _try_open_db_new_format(master_vault_key, db_path)
    if conn is not None:
        _close_connection_quietly(conn)
        from .storage import Storage

        return Storage(master_vault_key, db_path)

    # If we reach here, something is wrong (migration should have happened)
    # But handle gracefully: try old format as last resort
    conn, old_db_key = _try_open_db_old_format(master_vault_key, db_path)
    if conn is not None:
        # Migration was skipped somehow, do it now
        logger.warning(
            "Database still in old format after identity migration, migrating now..."
        )
        _migrate_database(conn, old_db_key, master_vault_key, db_path)
        from .storage import Storage

        return Storage(master_vault_key, db_path)

    # Neither format works - fresh database
    from .storage import Storage

    return Storage(master_vault_key, db_path)
