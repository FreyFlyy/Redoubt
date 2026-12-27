"""Rollback of a failed legacy migration: the user must never be locked out by a half-migrated vault."""

import json
import os
import shutil
import stat
import subprocess
import sys
from datetime import datetime as _real_datetime
from pathlib import Path

import pytest
import sqlcipher3.dbapi2 as sqlcipher
from cryptography.exceptions import InvalidTag

from redoubt import crypto, identity, migration, storage

SECRET_NAME = "onion_service_seed"


def _point_vault_paths(tmp_path, monkeypatch):
    """Fast migration KDF params + module paths pointing to a fresh ~/.redoubt under tmp_path."""
    monkeypatch.setattr(migration, "ARGON2ID_MEMORY_COST_KIB", 64)
    monkeypatch.setattr(migration, "ARGON2ID_PARALLELISM", 1)
    root = tmp_path / ".redoubt"
    root.mkdir()
    identity_file = root / "identity.enc"
    db_file = root / "redoubt.db"
    monkeypatch.setattr(identity, "IDENTITY_DIR", str(root))
    monkeypatch.setattr(identity, "IDENTITY_FILE", str(identity_file))
    monkeypatch.setattr(storage, "DB_DIR", str(root))
    monkeypatch.setattr(storage, "DB_FILE", str(db_file))
    return identity_file, db_file


def _seed_legacy_vault(
    tmp_path, monkeypatch, passphrase="migration-recovery-pass", secret=None
):
    """Create pre-v2.1.1 (single-key) identity.enc + redoubt.db and point the modules at them."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)

    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_file.write_bytes(salt + crypto.vault_encrypt(master_key, bytes(raw_priv)))
    os.chmod(identity_file, 0o600)

    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(
        master_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.1", contact_blob),
    )
    if secret is not None:
        secret_blob = crypto.vault_encrypt(
            master_key, SECRET_NAME.encode("utf-8") + b"\x00" + secret
        )
        conn.execute(
            "INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)",
            (SECRET_NAME, secret_blob),
        )
    conn.commit()
    conn.close()

    return identity_file, db_file, salt, master_key, fp


def _seed_new_format_legacy_time_cost_vault(
    tmp_path, monkeypatch, passphrase, with_secret=False
):
    """New key-separated format, but Argon2id time_cost=3 (legacy): identity and DB are derived from the legacy master key."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    identity_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_IDENTITY_LABEL)
    identity_file.write_bytes(
        salt + crypto.vault_encrypt(identity_key, bytes(raw_priv))
    )
    os.chmod(identity_file, 0o600)

    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    db_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_DATABASE_LABEL)
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(
        db_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.1", contact_blob),
    )
    msg_blob = crypto.vault_encrypt(
        db_key, json.dumps({"text": "Kept message", "peer_ip": "10.0.0.1"}).encode()
    )
    conn.execute(
        "INSERT INTO messages (id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("m1", fp, "in", 1000, msg_blob, 0),
    )
    secret_value = bytes(range(32))
    if with_secret:
        secret_blob = crypto.vault_encrypt(
            db_key, SECRET_NAME.encode("utf-8") + b"\x00" + secret_value
        )
        conn.execute(
            "INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)",
            (SECRET_NAME, secret_blob),
        )
    conn.commit()
    conn.close()
    return identity_file, db_file, salt, fp, secret_value


def _backup_names(db_file):
    backup_dir = db_file.parent / "backups"
    return sorted(p.name for p in backup_dir.iterdir()) if backup_dir.exists() else []


def test_failed_database_migration_restores_legacy_identity_and_allows_retry(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "migration-recovery-pass"
    identity_file, db_file, salt, master_key, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )

    real_migrate_db = migration._migrate_database

    def boom(old_conn, old_db_key, current_key):
        raise RuntimeError("disk full during migration")

    monkeypatch.setattr(migration, "_migrate_database", boom)
    with pytest.raises(RuntimeError, match="disk full"):
        migration.migrate_if_needed(passphrase)

    # The failed attempt migrated identity.enc first: it must have been rolled back to the old format
    assert migration._try_load_identity_new_format(passphrase) is None
    old = migration._try_load_identity_old_format(passphrase)
    assert old is not None and old[1] == master_key
    old_conn, _old_db_key = migration._try_open_db_old_format(master_key)
    assert old_conn is not None
    old_conn.close()
    assert not (identity_file.parent / (identity_file.name + ".tmp")).exists()

    # A fresh attempt with the same passphrase must succeed end-to-end and keep the data
    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated is True and new_key == crypto.derive_vault_key(passphrase, salt)
    assert migration._try_load_identity_new_format(passphrase) is not None
    new_conn, _ = migration._try_open_db_new_format(new_key)
    assert new_conn is not None
    new_conn.close()

    store = storage.Storage(new_key, db_path=str(db_file))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Old Contact"
    finally:
        store.close()


def test_new_format_identity_with_old_format_database_migrates_instead_of_wrong_passphrase(
    tmp_path, monkeypatch, fast_kdf
):
    """A half-migrated vault (new identity + old single-key database) must unlock and migrate, not report wrong passphrase."""
    passphrase = "half-migrated-pass"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)

    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_key = crypto.derive_subkey(master_key, crypto.VAULT_KEY_IDENTITY_LABEL)
    identity_file.write_bytes(
        salt + crypto.vault_encrypt(identity_key, bytes(raw_priv))
    )
    os.chmod(identity_file, 0o600)

    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(
        master_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.1", contact_blob),
    )
    conn.commit()
    conn.close()

    migrated, returned_key = migration.migrate_if_needed(passphrase)
    assert migrated is True and returned_key == master_key

    store = storage.Storage(returned_key, db_path=str(db_file))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Old Contact"
    finally:
        store.close()


def test_migrate_database_swap_failure_leaves_original_db_and_backup_intact(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "rename-failure-pass"
    _identity_file, db_file, _salt, master_key, _fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )

    old_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    old_conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    assert old_conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] > 0

    migrating = str(db_file) + ".migrating"
    real_replace = os.replace

    def flaky_replace(src, dst):
        if os.fspath(src) == migrating and os.fspath(dst) == str(db_file):
            raise OSError("simulated swap failure")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", flaky_replace)
    with pytest.raises(OSError, match="simulated swap failure"):
        migration._migrate_database(old_conn, master_key, master_key)

    # The atomic swap failed, so the original DB was never moved and is still intact/readable.
    assert db_file.exists()
    check = sqlcipher.connect(str(db_file), check_same_thread=False)
    check.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    try:
        assert check.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    finally:
        check.close()

    # The verified pre-migration backup copy also remains readable, and the journal records
    # migrating_built so the next launch discards .migrating and retries cleanly.
    backup = str(db_file) + ".pre-migration-backup"
    assert os.path.exists(backup)
    backup_conn = sqlcipher.connect(backup, check_same_thread=False)
    backup_conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    try:
        assert backup_conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    finally:
        backup_conn.close()
    journal = migration._journal_read(str(db_file))
    assert journal is not None and journal["phase"] == "migrating_built"


def test_new_format_legacy_time_cost_migrates_identity_and_database_with_backups(
    tmp_path, monkeypatch, fast_kdf
):
    """Identity new-format with time_cost=3 used to re-encrypt only identity.enc, leaving the database
    encrypted with the legacy-derived subkey (unreadable afterwards). Both files must be re-keyed and backed up."""
    passphrase = "legacy-time-cost-pass"
    _identity_file, db_file, salt, fp, secret_value = (
        _seed_new_format_legacy_time_cost_vault(
            tmp_path, monkeypatch, passphrase, with_secret=True
        )
    )
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated is True and new_key == crypto.derive_vault_key(passphrase, salt)

    store = storage.Storage(new_key, db_path=str(db_file))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Old Contact"
        assert [m["text"] for m in store.get_history(fp)] == ["Kept message"]
        assert store.get_secret(SECRET_NAME) == secret_value
    finally:
        store.close()

    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)
    assert any(n.startswith("redoubt.db.") for n in names)


def test_migrate_database_reencrypts_secrets(tmp_path, monkeypatch, fast_kdf):
    """The secrets table (e.g. onion_service_seed) must be re-encrypted just like contacts/messages/outbox."""
    passphrase = "secrets-migration-pass"
    secret_value = bytes(range(32, 64))
    _identity_file, db_file, salt, _master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase, secret=secret_value
    )
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated is True and new_key == crypto.derive_vault_key(passphrase, salt)

    store = storage.Storage(new_key, db_path=str(db_file))
    try:
        assert store.get_secret(SECRET_NAME) == secret_value
        assert store.get_contact(fp)[1] == "Old Contact"
    finally:
        store.close()

    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)
    assert any(n.startswith("redoubt.db.") for n in names)


def test_identity_only_migration_creates_identity_backup(
    tmp_path, monkeypatch, fast_kdf
):
    """The identity-only branch promises backups in the confirmation; it must create them."""
    passphrase = "identity-only-pass"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_file.write_bytes(salt + crypto.vault_encrypt(master_key, bytes(raw_priv)))
    os.chmod(identity_file, 0o600)
    assert not db_file.exists()

    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated is True and new_key == master_key
    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)


def test_half_migrated_new_identity_old_db_creates_backups(
    tmp_path, monkeypatch, fast_kdf
):
    """The new-identity + old-database branch must create backups of both existing files."""
    passphrase = "half-backup-pass"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_key = crypto.derive_subkey(master_key, crypto.VAULT_KEY_IDENTITY_LABEL)
    identity_file.write_bytes(
        salt + crypto.vault_encrypt(identity_key, bytes(raw_priv))
    )
    os.chmod(identity_file, 0o600)
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    blob = crypto.vault_encrypt(
        master_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.1", blob),
    )
    conn.commit()
    conn.close()

    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master_key
    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)
    assert any(n.startswith("redoubt.db.") for n in names)


def test_create_storage_with_migration_uses_the_given_db_path(tmp_path, monkeypatch):
    """create_storage_with_migration must migrate/use db_path, not the global default DB_FILE."""
    default_db = tmp_path / "default" / "redoubt.db"
    monkeypatch.setattr(storage, "DB_FILE", str(default_db))
    custom = tmp_path / "custom" / "vault.db"
    custom.parent.mkdir()
    key = os.urandom(32)
    fp = "a" * 64
    conn = sqlcipher.connect(str(custom), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    blob = crypto.vault_encrypt(
        key,
        json.dumps(
            {
                "name": "Custom Contact",
                "ip": "10.0.0.2",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.2", blob),
    )
    conn.commit()
    conn.close()

    store = migration.create_storage_with_migration(key, db_path=str(custom))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Custom Contact"
    finally:
        store.close()
    assert not default_db.exists()


## ---------------------------------------------------------------- helpers for the expanded migration matrix

FP = "a" * 64


class _FakeStdin:
    def __init__(self, line="", exc=None, tty=True):
        self._line = line
        self._exc = exc
        self._tty = tty

    def isatty(self):
        return self._tty

    def readline(self):
        if self._exc is not None:
            raise self._exc
        return self._line


class _ExplodingConn:
    """Connection whose query and close both fail (for the exception-cleanup paths)"""

    def execute(self, *args, **kwargs):
        raise RuntimeError("query boom")

    def close(self):
        raise RuntimeError("close boom")


def _write_raw_identity(identity_file, salt, key, plaintext=None):
    if plaintext is None:
        plaintext = crypto.private_key_to_raw(crypto.generate_x25519_keypair())
    identity_file.write_bytes(salt + crypto.vault_encrypt(key, bytes(plaintext)))
    os.chmod(identity_file, 0o600)
    return plaintext


def _seed_raw_db(
    db_file, key, *, contacts=(), messages=(), outbox=(), secrets=(), drop_secrets=False
):
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    if drop_secrets:
        conn.execute("DROP TABLE secrets")
    for row in contacts:
        conn.execute(
            "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
            row,
        )
    for row in messages:
        conn.execute(
            "INSERT INTO messages (id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            row,
        )
    for row in outbox:
        conn.execute(
            "INSERT INTO outbox (id, contact_fingerprint, message_at_rest, created_at, attempts) "
            "VALUES (?, ?, ?, ?, ?)",
            row,
        )
    for row in secrets:
        conn.execute("INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)", row)
    conn.commit()
    conn.close()


def _seed_db_with_contact(db_file, key, fingerprint=FP, name="Old Contact"):
    blob = crypto.vault_encrypt(
        key,
        json.dumps(
            {"name": name, "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
        ).encode(),
    )
    _seed_raw_db(db_file, key, contacts=[(fingerprint, "10.0.0.1", blob)])
    return blob


def _seed_half_migrated_vault(tmp_path, monkeypatch, passphrase):
    """New-format identity (current time_cost) + old single-key database."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = crypto.private_key_to_raw(priv)
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_key = crypto.derive_subkey(master_key, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(identity_file, salt, identity_key, raw_priv)
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    _seed_db_with_contact(db_file, master_key, fp)
    return identity_file, db_file, salt, master_key, fp


def _seed_new_format_legacy_tc_identity(tmp_path, monkeypatch, passphrase):
    """Identity already in key-separated format, but derived with legacy time_cost=3."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = crypto.private_key_to_raw(priv)
    salt = os.urandom(16)
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    identity_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(identity_file, salt, identity_key, raw_priv)
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    return identity_file, db_file, salt, master_legacy, fp


def _seed_old_format_legacy_tc_identity(
    tmp_path, monkeypatch, passphrase, with_db=False
):
    """Pre-v2.1.1 identity (direct key), also using legacy time_cost=3."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = crypto.private_key_to_raw(priv)
    salt = os.urandom(16)
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    _write_raw_identity(identity_file, salt, master_legacy, raw_priv)
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    if with_db:
        _seed_db_with_contact(db_file, master_legacy, fp)
    return identity_file, db_file, salt, master_legacy, fp


def _confirm_false(description):
    return False


def _confirm_true(description):
    return True


def _db_has_contact(db_file, key, fingerprint=FP):
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{key.hex()}'\"")
    try:
        return (
            conn.execute(
                "SELECT count(*) FROM contacts WHERE fingerprint = ?", (fingerprint,)
            ).fetchone()[0]
            == 1
        )
    finally:
        conn.close()


## ---------------------------------------------------------------- interactive confirmation


@pytest.mark.parametrize("answer", ["y\n", "Y\n", "yes\n", " si \n", "sì\n"])
def test_confirm_migration_accepts_interactive_yes_variants(
    monkeypatch, capsys, answer
):
    monkeypatch.setattr(sys, "stdin", _FakeStdin(answer))
    assert migration._confirm_migration("upgrade the vault") is True
    out = capsys.readouterr().out
    assert "MIGRATION NEEDED" in out and "upgrade the vault" in out
    assert "~/.redoubt/backups/" in out


@pytest.mark.parametrize("answer", ["n\n", "\n", "no\n", "yep\n", "   \n"])
def test_confirm_migration_rejects_interactive_no_variants(monkeypatch, capsys, answer):
    monkeypatch.setattr(sys, "stdin", _FakeStdin(answer))
    assert migration._confirm_migration("upgrade the vault") is False


@pytest.mark.parametrize("exc", [EOFError, KeyboardInterrupt])
def test_confirm_migration_handles_eof_and_keyboard_interrupt(monkeypatch, capsys, exc):
    monkeypatch.setattr(sys, "stdin", _FakeStdin(exc=exc))
    assert migration._confirm_migration("upgrade the vault") is False
    assert "Aborted." in capsys.readouterr().out


def test_confirm_migration_auto_confirms_when_stdin_is_not_a_tty(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", _FakeStdin("n\n", tty=False))
    assert migration._confirm_migration("upgrade the vault") is True
    assert capsys.readouterr().out == ""


## ---------------------------------------------------------------- identity loaders edge cases


def test_identity_loaders_handle_missing_short_and_garbage_files(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    # missing file
    assert migration._try_load_identity_new_format("pw") is None
    assert migration._try_load_identity_old_format("pw") is None
    # shorter than the 16-byte salt
    identity_file.write_bytes(b"short")
    assert migration._try_load_identity_new_format("pw") is None
    assert migration._try_load_identity_old_format("pw") is None
    # salt only, no ciphertext
    identity_file.write_bytes(os.urandom(16))
    assert migration._try_load_identity_new_format("pw") is None
    assert migration._try_load_identity_old_format("pw") is None
    # salt + garbage ciphertext (authentication failure)
    identity_file.write_bytes(os.urandom(16) + b"not-a-valid-ciphertext" * 3)
    assert migration._try_load_identity_new_format("pw") is None
    assert migration._try_load_identity_old_format("pw") is None


def test_identity_loaders_valid_new_format_current_and_legacy_time_cost(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "pw", os.urandom(16)

    # new format with current time_cost
    master = crypto.derive_vault_key(passphrase, salt)
    key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
    raw = _write_raw_identity(identity_file, salt, key)
    loaded = migration._try_load_identity_new_format(passphrase)
    assert loaded is not None
    priv, returned_key, used_tc = loaded
    assert returned_key == master and used_tc == crypto.ARGON2ID_TIME_COST
    assert crypto.private_key_to_raw(priv) == raw
    assert (
        migration._try_load_identity_old_format(passphrase) is None
    )  # direct-key loader must not accept subkey format

    # new format with legacy time_cost=3
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    key_legacy = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_IDENTITY_LABEL)
    raw2 = _write_raw_identity(identity_file, salt, key_legacy)
    loaded = migration._try_load_identity_new_format(
        passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
    )
    assert (
        loaded is not None
        and loaded[1] == master_legacy
        and loaded[2] == migration.ARGON2ID_LEGACY_TIME_COST
    )
    assert crypto.private_key_to_raw(loaded[0]) == raw2
    assert migration._try_load_identity_new_format(passphrase) is None


def test_identity_loaders_valid_old_format_current_and_legacy_time_cost(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "pw", os.urandom(16)

    master = crypto.derive_vault_key(passphrase, salt)
    raw = _write_raw_identity(identity_file, salt, master)
    loaded = migration._try_load_identity_old_format(passphrase)
    assert (
        loaded is not None
        and loaded[1] == master
        and loaded[2] == crypto.ARGON2ID_TIME_COST
    )
    assert crypto.private_key_to_raw(loaded[0]) == raw
    assert migration._try_load_identity_new_format(passphrase) is None

    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    raw2 = _write_raw_identity(identity_file, salt, master_legacy)
    loaded = migration._try_load_identity_old_format(
        passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
    )
    assert (
        loaded is not None
        and loaded[1] == master_legacy
        and loaded[2] == migration.ARGON2ID_LEGACY_TIME_COST
    )
    assert crypto.private_key_to_raw(loaded[0]) == raw2
    assert migration._try_load_identity_old_format(passphrase) is None


def test_identity_loaders_reject_decrypted_plaintext_of_wrong_length(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    salt = os.urandom(16)
    # valid AEAD encryption, but the plaintext is not a 32-byte X25519 private key
    master = crypto.derive_vault_key("pw", salt)
    new_key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(identity_file, salt, new_key, b"too-short")
    assert migration._try_load_identity_new_format("pw") is None
    _write_raw_identity(identity_file, salt, master, b"x" * 33)
    assert migration._try_load_identity_old_format("pw") is None


## ---------------------------------------------------------------- _migrate_identity_file fallbacks


@pytest.mark.parametrize("encrypted_with", ["current-direct", "current-subkey"])
def test_migrate_identity_file_accepts_current_key_format_fallbacks(
    tmp_path, monkeypatch, fast_kdf, encrypted_with
):
    """A mislabelled legacy_time_cost and a file already using the current key must still migrate (not raise)."""
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "pw", os.urandom(16)
    current_master = crypto.derive_vault_key(passphrase, salt)
    key = (
        current_master
        if encrypted_with == "current-direct"
        else crypto.derive_subkey(current_master, crypto.VAULT_KEY_IDENTITY_LABEL)
    )
    raw = _write_raw_identity(identity_file, salt, key)

    migration._migrate_identity_file(
        passphrase, salt, legacy_time_cost=migration.ARGON2ID_LEGACY_TIME_COST
    )

    loaded = migration._try_load_identity_new_format(passphrase)
    assert loaded is not None and crypto.private_key_to_raw(loaded[0]) == raw
    assert loaded[1] == current_master
    assert identity_file.read_bytes()[:16] == salt  # salt preserved


def test_migrate_identity_file_raises_on_undecryptable_file(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    salt = os.urandom(16)
    identity_file.write_bytes(salt + os.urandom(64))
    with pytest.raises(
        ValueError, match="Cannot decrypt identity file with either format"
    ):
        migration._migrate_identity_file(
            "pw", salt, legacy_time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )


def test_migrate_identity_file_ignores_chmod_failure(tmp_path, monkeypatch, fast_kdf):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "pw", os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    raw = _write_raw_identity(identity_file, salt, master)

    def boom(path, mode):
        raise OSError("chmod not supported")

    monkeypatch.setattr(migration.os, "chmod", boom)
    migration._migrate_identity_file(passphrase, salt)
    loaded = migration._try_load_identity_new_format(passphrase)
    assert loaded is not None and crypto.private_key_to_raw(loaded[0]) == raw
    assert not (identity_file.parent / (identity_file.name + ".tmp")).exists()


## ---------------------------------------------------------------- _try_open_db_* edge cases


def test_try_open_db_handles_query_and_close_failures(tmp_path, monkeypatch, fast_kdf):
    monkeypatch.setattr(
        migration.sqlcipher, "connect", lambda *a, **k: _ExplodingConn()
    )
    assert migration._try_open_db_new_format(b"k" * 32) == (None, None)
    assert migration._try_open_db_old_format(b"k" * 32) == (None, None)
    # an invalid path (a directory) makes connect() itself fail before `conn` exists
    assert migration._try_open_db_new_format(b"k" * 32, db_path=str(tmp_path)) == (
        None,
        None,
    )
    assert migration._try_open_db_old_format(b"k" * 32, db_path=str(tmp_path)) == (
        None,
        None,
    )


def test_try_open_db_old_format_requires_the_expected_tables(tmp_path, fast_kdf):
    db_file = tmp_path / "partial.db"
    master = os.urandom(32)
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master.hex()}'\"")
    conn.execute(
        "CREATE TABLE contacts (fingerprint TEXT PRIMARY KEY, ip TEXT, encrypted_blob BLOB NOT NULL)"
    )
    conn.commit()
    conn.close()
    assert migration._try_open_db_old_format(master, str(db_file)) == (None, None)


def test_try_open_db_new_and_old_format_open_valid_databases(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "vault.db"
    master = os.urandom(32)
    db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(db_file, db_key)

    conn, key = migration._try_open_db_new_format(master, str(db_file))
    assert conn is not None and key == db_key
    conn.close()
    assert migration._try_open_db_new_format(os.urandom(32), str(db_file)) == (
        None,
        None,
    )
    assert migration._try_open_db_old_format(master, str(db_file)) == (None, None)

    old_db = tmp_path / "legacy.db"
    _seed_db_with_contact(old_db, master)
    conn, key = migration._try_open_db_old_format(master, str(old_db))
    assert conn is not None and key == master
    conn.close()
    assert migration._try_open_db_old_format(os.urandom(32), str(old_db)) == (
        None,
        None,
    )

    # missing path: new-format helper may open/create an empty database (sqlcipher creates the file)
    missing = tmp_path / "missing.db"
    conn, key = migration._try_open_db_new_format(master, str(missing))
    if conn is not None:
        conn.close()


## ---------------------------------------------------------------- _migrate_database edge cases


def test_migrate_database_skips_corrupt_outbox_and_secret_entries(
    tmp_path, monkeypatch, fast_kdf, capsys
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    good_contact = crypto.vault_encrypt(
        old_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    good_outbox = crypto.vault_encrypt(old_key, b"pending text")
    _seed_raw_db(
        db_file,
        old_key,
        contacts=[(FP, "10.0.0.1", good_contact)],
        outbox=[("o1", FP, good_outbox, 123, 2), ("o2", FP, b"garbage" * 4, 124, 0)],
        secrets=[("bad_secret", b"garbage" * 4)],
    )
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(conn, old_key, master, str(db_file))

    assert skipped == {"contacts": 0, "messages": 0, "outbox": 1, "secrets": 1}
    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "1 pending message(s) and 1 secret(s)" in err

    new_db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    new_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    new_conn.execute(f"PRAGMA key = \"x'{new_db_key.hex()}'\"")
    try:
        assert new_conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
        outbox = new_conn.execute("SELECT id, message_at_rest FROM outbox").fetchall()
        assert [r[0] for r in outbox] == ["o1"]
        assert crypto.vault_decrypt(new_db_key, outbox[0][1]) == b"pending text"
        assert new_conn.execute("SELECT count(*) FROM secrets").fetchone()[0] == 0
    finally:
        new_conn.close()
    # untouched original kept as backup and still readable with the old key
    backup = str(db_file) + ".pre-migration-backup"
    assert os.path.exists(backup)
    backup_conn = sqlcipher.connect(backup, check_same_thread=False)
    backup_conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    try:
        assert backup_conn.execute("SELECT count(*) FROM outbox").fetchone()[0] == 2
    finally:
        backup_conn.close()


def test_migrate_database_handles_old_schema_without_secrets_table(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "old-schema.db"
    old_key, master = os.urandom(32), os.urandom(32)
    blob = crypto.vault_encrypt(
        old_key,
        json.dumps(
            {"name": "Old", "ip": "10.0.0.1", "port": 1, "public_key_b64": "k"}
        ).encode(),
    )
    _seed_raw_db(db_file, old_key, contacts=[(FP, "10.0.0.1", blob)], drop_secrets=True)
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}
    new_db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    new_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    new_conn.execute(f"PRAGMA key = \"x'{new_db_key.hex()}'\"")
    try:
        tables = {
            r[0]
            for r in new_conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert {"contacts", "messages", "outbox", "secrets"} <= tables
        assert new_conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    finally:
        new_conn.close()


def test_migrate_database_removes_stale_artifacts(tmp_path, monkeypatch, fast_kdf):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key)
    stale_migrating = tmp_path / "redoubt.db.migrating"
    stale_backup = tmp_path / "redoubt.db.pre-migration-backup"
    stale_migrating.write_bytes(b"stale partial database")
    stale_backup.write_bytes(b"stale backup")

    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    migration._migrate_database(conn, old_key, master, str(db_file))

    assert not stale_migrating.exists()
    new_db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    assert _db_has_contact(db_file, new_db_key)
    # the old backup was replaced by the real pre-migration database
    assert stale_backup.read_bytes() != b"stale backup"
    assert _db_has_contact(stale_backup, old_key)


def test_migrate_database_double_fault_leaves_backup_intact(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key)
    backup = str(db_file) + ".pre-migration-backup"
    migrating = str(db_file) + ".migrating"
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    real_replace = migration.os.replace

    def bad_replace(src, dst):
        s, d = os.fspath(src), os.fspath(dst)
        if s == migrating and d == str(db_file):
            raise OSError("swap failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", bad_replace)
    with pytest.raises(OSError, match="swap failed"):
        migration._migrate_database(conn, old_key, master, str(db_file))
    # Both the original DB and the verified backup remain intact/readable after a failed swap.
    assert db_file.exists() and os.path.exists(backup)
    assert _db_has_contact(db_file, old_key)
    assert _db_has_contact(backup, old_key)
    journal = migration._journal_read(str(db_file))
    assert journal is not None and journal["phase"] == "migrating_built"


## ---------------------------------------------------------------- backups / restore edge cases


def test_create_legacy_backups_copies_wal_and_shm_and_tolerates_missing_files(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    identity_file.write_bytes(b"identity-bytes")
    db_file.write_bytes(b"db-bytes")
    wal, shm = db_file.parent / "redoubt.db-wal", db_file.parent / "redoubt.db-shm"
    wal.write_bytes(b"wal-bytes")
    shm.write_bytes(b"shm-bytes")

    identity_backup, db_backup = migration._create_legacy_backups(
        str(identity_file), str(db_file)
    )
    assert Path(identity_backup).read_bytes() == b"identity-bytes"
    assert Path(db_backup).read_bytes() == b"db-bytes"
    assert Path(str(db_backup) + "-wal").read_bytes() == b"wal-bytes"
    assert Path(str(db_backup) + "-shm").read_bytes() == b"shm-bytes"

    missing_dir = tmp_path / "empty"
    missing_dir.mkdir()
    identity_backup2, db_backup2 = migration._create_legacy_backups(
        str(missing_dir / "identity.enc"), str(missing_dir / "redoubt.db")
    )
    assert (identity_backup2, db_backup2) == ("", "")
    assert (missing_dir / "backups").is_dir()


def test_restore_legacy_backups_restores_and_handles_failures(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file = tmp_path / "identity.enc"
    identity_backup = tmp_path / "identity.bak"
    db_file = tmp_path / "redoubt.db"
    db_backup = tmp_path / "redoubt.bak"
    partial = tmp_path / "redoubt.db.migrating"

    # success path: identity replaced, missing db restored, partial migration file removed
    identity_file.write_text("new")
    identity_backup.write_text("old")
    db_backup.write_text("old-db")
    partial.write_text("partial")
    migration._restore_legacy_backups(
        str(identity_file), str(identity_backup), str(db_file), str(db_backup)
    )
    assert identity_file.read_text() == "old"
    assert db_file.read_text() == "old-db"
    assert not partial.exists()

    # failure path: replace() fails for both files and unlink() fails for the partial DB (no exception escapes)
    identity_file.write_text("new")
    identity_backup.write_text("old")
    db_file.unlink()
    db_backup.write_text("old-db")
    partial.write_text("partial")
    real_replace = migration.os.replace
    real_unlink = migration.os.unlink

    def fail_replace(src, dst):
        raise OSError("replace failed")

    def fail_unlink(path):
        if os.fspath(path) == str(partial):
            raise OSError("unlink failed")
        return real_unlink(path)

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    monkeypatch.setattr(migration.os, "unlink", fail_unlink)
    migration._restore_legacy_backups(
        str(identity_file), str(identity_backup), str(db_file), str(db_backup)
    )
    assert identity_file.read_text() == "new"
    assert not db_file.exists()
    assert partial.exists()

    # db restore replace failure only (identity backup missing, db file missing)
    monkeypatch.setattr(migration.os, "replace", real_replace)
    monkeypatch.setattr(
        migration.os,
        "replace",
        lambda src, dst: (_ for _ in ()).throw(OSError("db restore failed")),
    )
    db_backup.write_text("old-db")
    migration._restore_legacy_backups(
        str(identity_file), "", str(db_file), str(db_backup)
    )
    assert not db_file.exists()


## ---------------------------------------------------------------- migrate_if_needed branches


def test_migrate_if_needed_missing_and_corrupted_identity_files(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    with pytest.raises(FileNotFoundError, match="Identity file not found"):
        migration.migrate_if_needed("pw")
    identity_file.write_bytes(b"tiny")
    with pytest.raises(ValueError, match="Corrupted identity file"):
        migration.migrate_if_needed("pw")
    identity_file.write_bytes(os.urandom(16))  # salt only
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed("pw")
    identity_file.write_bytes(os.urandom(16) + os.urandom(32))
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed("pw")


def test_migrate_if_needed_rejects_identity_that_decrypts_to_wrong_key_length(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, _ = _point_vault_paths(tmp_path, monkeypatch)
    salt = os.urandom(16)
    master = crypto.derive_vault_key("pw", salt)
    key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(identity_file, salt, key, b"short")
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed("pw")


def test_half_migrated_branch_cancel_and_failure_restore_then_retry(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "half-migrated-edge"
    _identity_file, db_file, _salt, master_key, fp = _seed_half_migrated_vault(
        tmp_path, monkeypatch, passphrase
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_key, fp)
    assert migration._try_load_identity_new_format(passphrase) is not None

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_db = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_key, fp)  # original db still readable
    assert migration._try_load_identity_new_format(passphrase) is not None

    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated and key == master_key
    assert _db_has_contact(
        db_file, crypto.derive_subkey(key, crypto.VAULT_KEY_DATABASE_LABEL), fp
    )


def test_half_migrated_branch_ignores_close_error(tmp_path, monkeypatch, fast_kdf):
    passphrase = "half-close"
    _identity_file, _db_file, _salt, master_key, _fp = _seed_half_migrated_vault(
        tmp_path, monkeypatch, passphrase
    )
    monkeypatch.setattr(
        migration, "_try_open_db_old_format", lambda *a, **k: (_ExplodingConn(), b"old")
    )
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0},
    )
    monkeypatch.setattr(migration, "_create_legacy_backups", lambda *a, **k: ("", ""))
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated and key == master_key


def test_full_legacy_new_identity_old_db_branch_migrates_and_handles_cancel_and_failure(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "legacy-newid-olddb"
    _identity_file, db_file, salt, master_legacy, fp = (
        _seed_new_format_legacy_tc_identity(tmp_path, monkeypatch, passphrase)
    )
    _seed_db_with_contact(db_file, master_legacy, fp)

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_legacy, fp)
    assert (
        migration._try_load_identity_new_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_db = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_legacy, fp)
    assert (
        migration._try_load_identity_new_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )
    assert (
        migration._try_load_identity_new_format(passphrase) is None
    )  # identity rolled back to the legacy time_cost

    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated and new_key == crypto.derive_vault_key(passphrase, salt)
    assert _db_has_contact(
        db_file, crypto.derive_subkey(new_key, crypto.VAULT_KEY_DATABASE_LABEL), fp
    )
    assert migration._try_load_identity_new_format(passphrase) is not None
    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)
    assert any(n.startswith("redoubt.db.") for n in names)


def test_new_format_legacy_tc_new_db_branch_cancel_failure_and_close_error(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "legacy-tc-newdb"
    _identity_file, db_file, salt, master_legacy, fp = (
        _seed_new_format_legacy_tc_identity(tmp_path, monkeypatch, passphrase)
    )
    db_key_legacy = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(db_file, db_key_legacy, fp)

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, db_key_legacy, fp)
    assert (
        migration._try_load_identity_new_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_db = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, db_key_legacy, fp)
    assert (
        migration._try_load_identity_new_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated and new_key == crypto.derive_vault_key(passphrase, salt)
    assert _db_has_contact(
        db_file, crypto.derive_subkey(new_key, crypto.VAULT_KEY_DATABASE_LABEL), fp
    )

    # finally-block close() raising must be swallowed
    passphrase2 = "legacy-tc-close"
    close_dir = tmp_path / "close"
    close_dir.mkdir()
    _identity2, _db2, salt2, _mlegacy2, _fp2 = _seed_new_format_legacy_tc_identity(
        close_dir, monkeypatch, passphrase2
    )
    monkeypatch.setattr(
        migration, "_try_open_db_old_format", lambda *a, **k: (None, None)
    )
    monkeypatch.setattr(
        migration,
        "_try_open_db_new_format",
        lambda *a, **k: (_ExplodingCloseOnly(), b"key"),
    )
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0},
    )
    migrated, key = migration.migrate_if_needed(passphrase2)
    assert migrated and key == crypto.derive_vault_key(passphrase2, salt2)


class _ExplodingCloseOnly:
    def close(self):
        raise RuntimeError("close boom")


def test_old_format_identity_only_cancel_failure_and_success(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "old-id-only"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    salt = os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    raw = _write_raw_identity(identity_file, salt, master)

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert migration._try_load_identity_old_format(passphrase) is not None

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_identity = migration._migrate_identity_file
    monkeypatch.setattr(
        migration,
        "_migrate_identity_file",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("id boom")),
    )
    with pytest.raises(RuntimeError, match="id boom"):
        migration.migrate_if_needed(passphrase)
    restored = migration._try_load_identity_old_format(passphrase)
    assert restored is not None and restored[1] == master
    assert crypto.private_key_to_raw(restored[0]) == raw
    assert not (identity_file.parent / (identity_file.name + ".tmp")).exists()

    monkeypatch.setattr(migration, "_migrate_identity_file", real_migrate_identity)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated and key == master
    loaded = migration._try_load_identity_new_format(passphrase)
    assert loaded is not None and crypto.private_key_to_raw(loaded[0]) == raw
    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)


def test_old_format_both_files_cancel_leaves_files_untouched(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "old-both-cancel"
    identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    before = identity_file.read_bytes()
    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert identity_file.read_bytes() == before
    assert _db_has_contact(db_file, master, fp)
    assert not (db_file.parent / "backups").exists()


def test_old_format_legacy_tc_identity_only_cancel_failure_and_success(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "old-legacy-id-only"
    _identity_file, _db_file, salt, _master_legacy, _fp = (
        _seed_old_format_legacy_tc_identity(
            tmp_path, monkeypatch, passphrase, with_db=False
        )
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert (
        migration._try_load_identity_old_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_identity = migration._migrate_identity_file
    monkeypatch.setattr(
        migration,
        "_migrate_identity_file",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("id boom")),
    )
    with pytest.raises(RuntimeError, match="id boom"):
        migration.migrate_if_needed(passphrase)
    assert (
        migration._try_load_identity_old_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )
    assert migration._try_load_identity_old_format(passphrase) is None

    monkeypatch.setattr(migration, "_migrate_identity_file", real_migrate_identity)
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated and new_key == crypto.derive_vault_key(passphrase, salt)
    assert migration._try_load_identity_new_format(passphrase) is not None
    assert (
        migration._try_load_identity_old_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is None
    )


def test_old_format_legacy_tc_both_files_cancel_failure_and_success(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "old-legacy-both"
    _identity_file, db_file, salt, master_legacy, fp = (
        _seed_old_format_legacy_tc_identity(
            tmp_path, monkeypatch, passphrase, with_db=True
        )
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_legacy, fp)
    assert (
        migration._try_load_identity_old_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_migrate_db = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    assert _db_has_contact(db_file, master_legacy, fp)
    assert (
        migration._try_load_identity_old_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is not None
    )

    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, new_key = migration.migrate_if_needed(passphrase)
    assert migrated and new_key == crypto.derive_vault_key(passphrase, salt)
    assert _db_has_contact(
        db_file, crypto.derive_subkey(new_key, crypto.VAULT_KEY_DATABASE_LABEL), fp
    )
    assert migration._try_load_identity_new_format(passphrase) is not None
    names = _backup_names(db_file)
    assert any(n.startswith("identity.enc.") for n in names)
    assert any(n.startswith("redoubt.db.") for n in names)

    store = storage.Storage(new_key, db_path=str(db_file))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Old Contact"
    finally:
        store.close()


## ---------------------------------------------------------------- load_identity_with_migration / create_storage_with_migration


def test_load_identity_with_migration_missing_file_raises_invalid_tag(
    tmp_path, monkeypatch, fast_kdf
):
    _point_vault_paths(tmp_path, monkeypatch)
    with pytest.raises(InvalidTag, match="Identity file not found"):
        migration.load_identity_with_migration("pw")


def test_create_storage_with_migration_default_path_opens_new_format(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    master = os.urandom(32)
    db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(db_file, db_key, FP, "Default Contact")

    store = migration.create_storage_with_migration(master)
    try:
        contact = store.get_contact(FP)
        assert contact is not None and contact[1] == "Default Contact"
    finally:
        store.close()


def test_create_storage_with_migration_fresh_fallback_uses_given_path(
    tmp_path, monkeypatch, fast_kdf
):
    created = []

    class FakeStorage:
        def __init__(self, key, db_path=None):
            self.key, self.db_path = key, db_path
            created.append((key, db_path))

    monkeypatch.setattr(storage, "Storage", FakeStorage)
    monkeypatch.setattr(
        migration, "_try_open_db_new_format", lambda *a, **k: (None, None)
    )
    monkeypatch.setattr(
        migration, "_try_open_db_old_format", lambda *a, **k: (None, None)
    )
    key = b"k" * 32
    result = migration.create_storage_with_migration(key, db_path="/custom/fresh.db")
    assert isinstance(result, FakeStorage)
    assert created == [(key, "/custom/fresh.db")]

    created.clear()
    _point_vault_paths(tmp_path, monkeypatch)
    result = migration.create_storage_with_migration(key)
    assert isinstance(result, FakeStorage) and created[0][1].endswith("redoubt.db")


def test_create_storage_with_migration_rejects_corrupted_db(
    tmp_path, monkeypatch, fast_kdf
):
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"definitely not a sqlcipher database" * 10)
    with pytest.raises(ValueError, match="Cannot open database"):
        migration.create_storage_with_migration(os.urandom(32), db_path=str(corrupt))


## ---------------------------------------------------------------- branch-complete edge cases


def test_new_format_identity_with_corrupt_database_is_wrong_passphrase(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "new-id-corrupt-db"
    _identity_file, db_file, _salt, _master, _fp = _seed_half_migrated_vault(
        tmp_path, monkeypatch, passphrase
    )
    db_file.write_bytes(b"garbage database bytes" * 20)
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed(passphrase)


def test_new_format_legacy_tc_identity_with_corrupt_database_is_wrong_passphrase(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "new-legacy-id-corrupt-db"
    _identity_file, db_file, _salt, _master, _fp = _seed_new_format_legacy_tc_identity(
        tmp_path, monkeypatch, passphrase
    )
    db_file.write_bytes(b"garbage database bytes" * 20)
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed(passphrase)


## ---------------------------------------------------------------- crash-partial legacy key recovery (FIX 1)


def _seed_payloads(key, fp):
    contact = crypto.vault_encrypt(
        key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    message = crypto.vault_encrypt(
        key, json.dumps({"text": "Kept message", "peer_ip": "10.0.0.1"}).encode()
    )
    secret_value = bytes(range(64, 96))
    secret = crypto.vault_encrypt(
        key, SECRET_NAME.encode("utf-8") + b"\x00" + secret_value
    )
    return contact, message, secret, secret_value


@pytest.mark.parametrize("db_format", ["old-single-key", "new-legacy-subkey"])
def test_current_identity_with_legacy_keyed_db_recovers_migrates_and_second_launch_is_noop(
    tmp_path, monkeypatch, fast_kdf, db_format
):
    passphrase = f"crash-partial-{db_format}"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    salt = os.urandom(16)
    master_current = crypto.derive_vault_key(passphrase, salt)
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    identity_key = crypto.derive_subkey(master_current, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(
        identity_file, salt, identity_key, crypto.private_key_to_raw(priv)
    )
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))

    if db_format == "old-single-key":
        db_key = payload_key = master_legacy
    else:
        db_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_DATABASE_LABEL)
        payload_key = db_key
    contact, message, secret, secret_value = _seed_payloads(payload_key, fp)
    _seed_raw_db(
        db_file,
        db_key,
        contacts=[(fp, "10.0.0.1", contact)],
        messages=[("m1", fp, "in", 1000, message, 0)],
        secrets=[(SECRET_NAME, secret)],
    )

    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master_current

    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert store.get_contact(fp)[1] == "Old Contact"
        assert [m["text"] for m in store.get_history(fp)] == ["Kept message"]
        assert store.get_secret(SECRET_NAME) == secret_value
    finally:
        store.close()
    names = _backup_names(db_file)
    assert any(n.startswith("redoubt.db.") for n in names)

    # Next launches are a no-op
    assert migration.migrate_if_needed(passphrase) == (False, master_current)


## ---------------------------------------------------------------- crash window in the database rename (FIX 2)


def test_try_open_db_does_not_create_a_missing_database(tmp_path, fast_kdf):
    missing = tmp_path / "missing.db"
    assert migration._try_open_db_new_format(os.urandom(32), str(missing)) == (
        None,
        None,
    )
    assert not missing.exists()
    assert migration._try_open_db_old_format(os.urandom(32), str(missing)) == (
        None,
        None,
    )
    assert not missing.exists()


def test_crash_in_db_rename_window_recovers_original_data_from_backup(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "rename-window-backup"
    _identity_file, db_file, salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    migration._migrate_identity_file(
        passphrase, salt
    )  # identity current format, DB still legacy
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    migrating = db_file.parent / (db_file.name + ".migrating")
    os.rename(db_file, backup)  # crash after the first rename
    new_db_key = crypto.derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(migrating, new_db_key, fp, "Migrated Contact")
    assert not db_file.exists()

    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master

    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert (
            store.get_contact(fp)[1] == "Old Contact"
        )  # original data, not the empty/new DB
    finally:
        store.close()
    assert migration.migrate_if_needed(passphrase) == (False, master)


def test_crash_after_db_migration_only_migrating_exists_is_finalized(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "rename-window-migrating"
    _identity_file, db_file, salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    migration._migrate_identity_file(passphrase, salt)
    db_file.unlink()
    migrating = db_file.parent / (db_file.name + ".migrating")
    new_db_key = crypto.derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(migrating, new_db_key, fp, "Migrated Contact")

    _migrated, key = migration.migrate_if_needed(passphrase)
    assert key == master
    assert db_file.exists() and not migrating.exists()
    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert store.get_contact(fp)[1] == "Migrated Contact"
    finally:
        store.close()


def test_crash_with_only_invalid_migrating_artifact_raises_instead_of_creating_empty_db(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "rename-window-invalid"
    _identity_file, db_file, salt, _master, _fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    migration._migrate_identity_file(passphrase, salt)
    db_file.unlink()
    (db_file.parent / (db_file.name + ".migrating")).write_bytes(b"not a database")

    with pytest.raises(ValueError):
        migration.migrate_if_needed(passphrase)
    assert not db_file.exists()


def test_create_storage_with_migration_recovers_missing_db_from_backup(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "create-storage-recover"
    _identity_file, db_file, salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    migration._migrate_identity_file(passphrase, salt)
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    os.rename(db_file, backup)
    assert not db_file.exists()

    store = migration.create_storage_with_migration(master, db_path=str(db_file))
    try:
        assert store.get_contact(fp)[1] == "Old Contact"
    finally:
        store.close()


## ---------------------------------------------------------------- connection cleanup on failure (FIX 3)


class _CountingConn:
    def __init__(self, conn):
        self._conn = conn
        self.close_calls = 0
        self.closed = False

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        self.close_calls += 1
        if not self.closed:
            self._conn.close()
            self.closed = True


def test_migrate_if_needed_closes_db_connection_on_failure_and_retry_succeeds(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "close-leak-pass"
    _identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    real_open = migration._try_open_db_old_format
    opened = []

    def spy_open(key, *args, **kwargs):
        conn, db_key = real_open(key, *args, **kwargs)
        if conn is None:
            return None, None
        wrapped = _CountingConn(conn)
        opened.append(wrapped)
        return wrapped, db_key

    monkeypatch.setattr(migration, "_try_open_db_old_format", spy_open)
    real_migrate = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("mid migration boom")),
    )
    with pytest.raises(RuntimeError, match="mid migration boom"):
        migration.migrate_if_needed(passphrase)
    assert opened and opened[-1].closed and opened[-1].close_calls >= 1

    monkeypatch.setattr(migration, "_migrate_database", real_migrate)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master
    assert all(w.closed for w in opened)
    assert _db_has_contact(
        db_file, crypto.derive_subkey(key, crypto.VAULT_KEY_DATABASE_LABEL), fp
    )


def test_migrate_database_closes_both_connections_on_mid_migration_failure(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key, FP, "Old Contact")
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    old_spy = _CountingConn(conn)

    real_connect = migration.sqlcipher.connect
    created = []

    def tracked_connect(path, *args, **kwargs):
        real = real_connect(path, *args, **kwargs)
        if os.fspath(path) == str(db_file) + ".migrating":
            wrapped = _CountingConn(real)
            created.append(wrapped)
            return wrapped
        return real

    monkeypatch.setattr(migration.sqlcipher, "connect", tracked_connect)
    real_encrypt = migration._vault_encrypt
    monkeypatch.setattr(
        migration,
        "_vault_encrypt",
        lambda key, plaintext: (_ for _ in ()).throw(RuntimeError("encrypt boom")),
    )
    with pytest.raises(RuntimeError, match="encrypt boom"):
        migration._migrate_database(old_spy, old_key, master, str(db_file))
    assert old_spy.closed and old_spy.close_calls >= 1
    assert created and created[0].closed and created[0].close_calls >= 1

    # Remove the injected fault and verify a retry succeeds
    monkeypatch.setattr(migration.sqlcipher, "connect", real_connect)
    monkeypatch.setattr(migration, "_vault_encrypt", real_encrypt)
    retry_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    retry_conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(retry_conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}
    assert _db_has_contact(
        db_file, crypto.derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    )


## ---------------------------------------------------------------- persistent journal and crash-atomicity


def _journal_file(db_file):
    return db_file.parent / (db_file.name + ".migration-journal")


def test_journal_write_mode_content_and_delete(tmp_path, monkeypatch, fast_kdf):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    migration._journal_write(str(db_file), "started", legacy_time_cost=None)
    journal_path = _journal_file(db_file)
    assert journal_path.exists()
    assert stat.S_IMODE(os.stat(journal_path).st_mode) == 0o600
    raw = journal_path.read_text()
    data = json.loads(raw)
    assert data["version"] == migration.JOURNAL_VERSION
    assert data["phase"] == "started"
    assert data["attempt_id"]
    assert data["identity_migrated"] is False
    assert data["legacy_time_cost"] is None
    assert data["db_path"] == db_file.name
    assert data["identity_path"] == identity_file.name
    # journal stores names/metadata only, never key material
    assert "key" not in data and "salt" not in data and "passphrase" not in data
    migration._journal_delete(str(db_file))
    assert not journal_path.exists()


@pytest.mark.parametrize(
    "payload",
    [
        b"{not json",
        b'{"version": 1, "phase":',
        json.dumps({"version": 999, "phase": "started"}).encode(),
        json.dumps({"version": 1, "phase": "not-a-phase"}).encode(),
        json.dumps(["not", "a", "dict"]).encode(),
    ],
)
def test_corrupt_or_unknown_journal_falls_back_without_lockout(
    tmp_path, monkeypatch, fast_kdf, payload
):
    passphrase = "corrupt-journal-pass"
    _identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    journal = _journal_file(db_file)
    journal.write_bytes(payload)
    assert migration._journal_read(str(db_file)) is None
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed("definitely-wrong")
    # Fallback to the legacy heuristic path must still migrate normally (no lockout)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master
    assert not journal.exists()
    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert store.get_contact(fp)[1] == "Old Contact"
    finally:
        store.close()


def test_misleading_journal_phase_never_deletes_valid_db_or_backup(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "misleading-journal-pass"
    _identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    shutil.copy2(db_file, backup)
    before_db = db_file.read_bytes()
    before_backup = backup.read_bytes()
    # Journal claims the swap completed, but the DB is still the valid old-format one.
    migration._journal_write(str(db_file), "db_swapped")
    migration._recover_with_journal(str(db_file), master)
    assert db_file.read_bytes() == before_db
    assert backup.read_bytes() == before_backup
    assert _db_has_contact(db_file, master, fp)
    assert not _journal_file(db_file).exists()


def test_recovery_pre_swap_phase_cleans_stale_migrating_artifacts(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "pre-swap-cleanup-pass"
    _identity_file, db_file, salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    migrating = db_file.parent / (db_file.name + ".migrating")
    migrating.write_bytes(b"partial")
    (db_file.parent / (db_file.name + ".migrating-wal")).write_bytes(b"stale-wal")
    (db_file.parent / (db_file.name + ".migrating-shm")).write_bytes(b"stale-shm")
    migration._journal_write(
        str(db_file), "identity_migrated", identity_migrated=True, legacy_time_cost=None
    )
    migration._recover_with_journal(
        str(db_file), master, passphrase=passphrase, salt=salt
    )
    assert _db_has_contact(db_file, master, fp)
    assert not migrating.exists()
    assert not (db_file.parent / (db_file.name + ".migrating-wal")).exists()
    assert not (db_file.parent / (db_file.name + ".migrating-shm")).exists()
    assert not _journal_file(db_file).exists()


def test_migrate_database_swap_drops_old_sidecars_and_backs_up_wal_data(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key)

    # Add a second contact inside an un-checkpointed WAL while the old connection stays open.
    old_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    old_conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    old_conn.execute("PRAGMA journal_mode=WAL")
    old_conn.execute("PRAGMA wal_autocheckpoint=0")
    second_fp = "b" * 64
    wal_blob = crypto.vault_encrypt(
        old_key,
        json.dumps(
            {"name": "Wal Contact", "ip": "10.0.0.3", "port": 1, "public_key_b64": "k"}
        ).encode(),
    )
    old_conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (second_fp, "10.0.0.3", wal_blob),
    )
    old_conn.commit()
    assert os.path.exists(str(db_file) + "-wal")

    migrating = str(db_file) + ".migrating"
    for suffix in ("-wal", "-shm"):
        with open(migrating + suffix, "wb") as f:
            f.write(b"stale migrating sidecar")

    skipped = migration._migrate_database(old_conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}

    # Old sidecars must never be left beside the new DB, and stale .migrating sidecars are gone.
    assert not os.path.exists(str(db_file) + "-wal")
    assert not os.path.exists(str(db_file) + "-shm")
    assert not os.path.exists(migrating + "-wal")
    assert not os.path.exists(migrating + "-shm")

    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    assert _db_has_contact(db_file, new_key, FP)
    assert _db_has_contact(db_file, new_key, second_fp)
    backup = str(db_file) + ".pre-migration-backup"
    assert _db_has_contact(backup, old_key, FP)
    assert _db_has_contact(backup, old_key, second_fp)


def test_restore_legacy_backups_restores_and_consumes_sidecars(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file = tmp_path / "identity.enc"
    identity_backup = tmp_path / "identity.bak"
    db_file = tmp_path / "redoubt.db"
    db_backup = tmp_path / "redoubt.bak"
    identity_file.write_text("new")
    identity_backup.write_text("old")
    db_backup.write_text("old-db")
    (tmp_path / "redoubt.bak-wal").write_text("old-wal")
    (tmp_path / "redoubt.bak-shm").write_text("old-shm")
    (tmp_path / "redoubt.db.migrating").write_text("partial")
    (tmp_path / "redoubt.db.migrating-wal").write_text("partial-wal")
    (tmp_path / "redoubt.db.migrating-shm").write_text("partial-shm")

    assert (
        migration._restore_legacy_backups(
            str(identity_file), str(identity_backup), str(db_file), str(db_backup)
        )
        is True
    )
    assert identity_file.read_text() == "old"
    assert db_file.read_text() == "old-db"
    assert (tmp_path / "redoubt.db-wal").read_text() == "old-wal"
    assert (tmp_path / "redoubt.db-shm").read_text() == "old-shm"
    assert not (tmp_path / "redoubt.bak-wal").exists()
    assert not (tmp_path / "redoubt.bak-shm").exists()
    assert not (tmp_path / "redoubt.db.migrating").exists()
    assert not (tmp_path / "redoubt.db.migrating-wal").exists()
    assert not (tmp_path / "redoubt.db.migrating-shm").exists()


def test_create_legacy_backups_never_overwrites_previous_backup(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    identity_file.write_bytes(b"identity-bytes")
    db_file.write_bytes(b"db-bytes")

    fixed = _real_datetime(2026, 1, 1, 12, 0, 0, 123456)

    class _FixedDatetime:
        @classmethod
        def now(cls):
            return fixed

    monkeypatch.setattr(migration, "datetime", _FixedDatetime)
    first_id, first_db = migration._create_legacy_backups(
        str(identity_file), str(db_file)
    )
    backup_dir = db_file.parent / "backups"
    assert stat.S_IMODE(os.stat(backup_dir).st_mode) == 0o700

    identity_file.write_bytes(b"identity-bytes-2")
    db_file.write_bytes(b"db-bytes-2")
    second_id, second_db = migration._create_legacy_backups(
        str(identity_file), str(db_file)
    )

    assert first_id != second_id and first_db != second_db
    assert Path(first_id).read_bytes() == b"identity-bytes"
    assert Path(first_db).read_bytes() == b"db-bytes"
    assert Path(second_id).read_bytes() == b"identity-bytes-2"
    assert Path(second_db).read_bytes() == b"db-bytes-2"


def test_migrate_identity_file_cleans_temp_file_when_replace_fails(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "id-tmp-pass", os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    _write_raw_identity(identity_file, salt, master)
    tmp_file = identity_file.parent / (identity_file.name + ".tmp")
    real_replace = os.replace

    def fail_identity_replace(src, dst):
        if os.fspath(dst) == str(identity_file):
            raise OSError("replace failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", fail_identity_replace)
    with pytest.raises(OSError, match="replace failed"):
        migration._migrate_identity_file(passphrase, salt)
    assert not tmp_file.exists()
    assert not _journal_file(db_file).exists()
    assert migration._try_load_identity_old_format(passphrase) is not None


def test_journal_deleted_after_success_and_after_clean_rollback(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "journal-lifecycle-pass"
    _identity_file, db_file, _salt, master, _fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    journal = _journal_file(db_file)

    real_migrate_db = migration._migrate_database
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    assert not journal.exists()
    assert migration._try_load_identity_old_format(passphrase) is not None

    monkeypatch.setattr(migration, "_migrate_database", real_migrate_db)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == master
    assert not journal.exists()
    assert not (db_file.parent / (db_file.name + ".migrating")).exists()


def test_journal_kept_when_rollback_cannot_restore_identity(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "keep-journal-pass"
    identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    _journal_file(db_file)
    monkeypatch.setattr(
        migration,
        "_migrate_database",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db boom")),
    )
    real_replace = os.replace

    def fail_identity_restore(src, dst):
        s = os.fspath(src)
        if (
            "backups" in s
            and "identity.enc" in s
            and os.fspath(dst) == str(identity_file)
        ):
            raise OSError("restore failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", fail_identity_restore)
    with pytest.raises(RuntimeError, match="db boom"):
        migration.migrate_if_needed(passphrase)
    # Identity migration succeeded but rollback could not restore it: journal must survive.
    journal_data = migration._journal_read(str(db_file))
    assert journal_data is not None
    assert journal_data["phase"] == "identity_migrated"
    assert migration._try_load_identity_new_format(passphrase) is not None
    assert _db_has_contact(db_file, master, fp)


def _install_kdf_spies(monkeypatch):
    calls = {"crypto": [], "legacy": []}
    real_crypto = crypto.derive_vault_key
    real_legacy = migration._derive_vault_key_with_time_cost

    def spy_crypto(passphrase, salt):
        calls["crypto"].append(
            (
                bytes(salt),
                crypto.ARGON2ID_TIME_COST,
                crypto.ARGON2ID_MEMORY_COST_KIB,
                crypto.ARGON2ID_PARALLELISM,
            )
        )
        return real_crypto(passphrase, salt)

    def spy_legacy(passphrase, salt, time_cost):
        calls["legacy"].append(
            (
                bytes(salt),
                time_cost,
                migration.ARGON2ID_MEMORY_COST_KIB,
                migration.ARGON2ID_PARALLELISM,
            )
        )
        return real_legacy(passphrase, salt, time_cost)

    monkeypatch.setattr(crypto, "derive_vault_key", spy_crypto)
    monkeypatch.setattr(migration, "_derive_vault_key_with_time_cost", spy_legacy)
    return calls


def test_kdf_cache_wrong_passphrase_does_exactly_two_derivations(
    tmp_path, monkeypatch, fast_kdf
):
    _seed_legacy_vault(tmp_path, monkeypatch, "right-pass")
    calls = _install_kdf_spies(monkeypatch)
    with pytest.raises(migration.WrongPassphraseError):
        migration.migrate_if_needed("wrong-pass")
    assert len(calls["crypto"]) == 1
    assert len(calls["legacy"]) == 1
    assert len(calls["crypto"]) + len(calls["legacy"]) == 2


def test_kdf_cache_worst_correct_branch_uses_at_most_two_unique_derivations(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "legacy-both-kdf-pass"
    _identity_file, _db_file, salt, _master_legacy, _fp = (
        _seed_old_format_legacy_tc_identity(
            tmp_path, monkeypatch, passphrase, with_db=True
        )
    )
    expected = crypto.derive_vault_key(passphrase, salt)
    calls = _install_kdf_spies(monkeypatch)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is True and key == expected
    unique_keys = set(calls["crypto"]) | set(calls["legacy"])
    assert len(unique_keys) <= 2
    assert len(calls["crypto"]) == 1 and len(calls["legacy"]) == 1


def test_kdf_cache_is_per_call_and_cleared(tmp_path, monkeypatch, fast_kdf):
    _seed_legacy_vault(tmp_path, monkeypatch, "right-pass")
    calls = _install_kdf_spies(monkeypatch)
    for _ in range(2):
        with pytest.raises(migration.WrongPassphraseError):
            migration.migrate_if_needed("wrong-pass")
    # Each migrate_if_needed call derives again: nothing is cached across calls/module-level.
    assert len(calls["crypto"]) == 2
    assert len(calls["legacy"]) == 2


def test_migrate_database_streams_more_than_one_batch(tmp_path, monkeypatch, fast_kdf):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    total = migration.STREAM_BATCH_SIZE * 2 + 17
    rows = []
    for i in range(total):
        if i == 700:
            blob = b"corrupt-message-blob"
        else:
            blob = crypto.vault_encrypt(
                old_key, json.dumps({"text": f"m{i}", "peer_ip": "10.0.0.1"}).encode()
            )
        rows.append((f"m{i}", FP, "in", i, blob, 0))
    _seed_raw_db(db_file, old_key, messages=rows)

    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 1, "outbox": 0, "secrets": 0}

    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    check = sqlcipher.connect(str(db_file), check_same_thread=False)
    check.execute(f"PRAGMA key = \"x'{new_key.hex()}'\"")
    try:
        assert check.execute("SELECT count(*) FROM messages").fetchone()[0] == total - 1
        assert (
            check.execute("SELECT 1 FROM messages WHERE id = 'm700'").fetchone() is None
        )
        for idx in (
            0,
            migration.STREAM_BATCH_SIZE - 1,
            migration.STREAM_BATCH_SIZE,
            total - 1,
        ):
            row = check.execute(
                "SELECT encrypted_blob FROM messages WHERE id = ?", (f"m{idx}",)
            ).fetchone()
            assert row is not None
            assert (
                json.loads(crypto.vault_decrypt(new_key, row[0]))["text"] == f"m{idx}"
            )
    finally:
        check.close()


## ---------------------------------------------------------------- forced-crash subprocess tests

_CRASH_MIGRATION_SCRIPT = """
import os, sys
sys.path.insert(0, {root!r})
os.environ["HOME"] = {home!r}
from redoubt import crypto, migration
crypto.ARGON2ID_TIME_COST = 1
crypto.ARGON2ID_MEMORY_COST_KIB = 64
crypto.ARGON2ID_PARALLELISM = 1
migration.ARGON2ID_MEMORY_COST_KIB = 64
migration.ARGON2ID_PARALLELISM = 1
{crash_hook}
migration.migrate_if_needed({passphrase!r})
print("completed")
"""

_PHASE_CRASH_HOOK = """
_orig_write = migration._journal_write
def _crash_write(db_path, phase, *args, **kwargs):
    _orig_write(db_path, phase, *args, **kwargs)
    if phase == {target!r}:
        os._exit(99)
migration._journal_write = _crash_write
"""

_ENCRYPT_CRASH_HOOK = """
_orig_encrypt = migration._vault_encrypt
_seen = [0]
def _crash_encrypt(key, plaintext):
    _seen[0] += 1
    if _seen[0] >= {target_count!r}:
        os._exit(99)
    return _orig_encrypt(key, plaintext)
migration._vault_encrypt = _crash_encrypt
"""


def _point_modules_at_vault(monkeypatch, home):
    vault = home / ".redoubt"
    monkeypatch.setattr(migration, "ARGON2ID_MEMORY_COST_KIB", 64)
    monkeypatch.setattr(migration, "ARGON2ID_PARALLELISM", 1)
    monkeypatch.setattr(identity, "IDENTITY_DIR", str(vault))
    monkeypatch.setattr(identity, "IDENTITY_FILE", str(vault / "identity.enc"))
    monkeypatch.setattr(storage, "DB_DIR", str(vault))
    monkeypatch.setattr(storage, "DB_FILE", str(vault / "redoubt.db"))
    return vault


def _seed_crash_vault(home, passphrase, kind):
    vault = home / ".redoubt"
    vault.mkdir(parents=True, exist_ok=True)
    identity_file = vault / "identity.enc"
    db_file = vault / "redoubt.db"
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytes(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    secret_value = bytes(range(32))

    if kind == "legacy-single":
        master = crypto.derive_vault_key(passphrase, salt)
        identity_file.write_bytes(salt + crypto.vault_encrypt(master, raw_priv))
        db_key = master
    elif kind == "new-legacy-time-cost":
        master = migration._derive_vault_key_with_time_cost(
            passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
        )
        identity_key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
        identity_file.write_bytes(salt + crypto.vault_encrypt(identity_key, raw_priv))
        db_key = crypto.derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    else:
        raise ValueError(kind)
    os.chmod(identity_file, 0o600)

    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(
        db_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    message_blob = crypto.vault_encrypt(
        db_key, json.dumps({"text": "Kept message", "peer_ip": "10.0.0.1"}).encode()
    )
    secret_blob = crypto.vault_encrypt(
        db_key, SECRET_NAME.encode("utf-8") + b"\x00" + secret_value
    )
    conn.execute(
        "INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)",
        (fp, "10.0.0.1", contact_blob),
    )
    conn.execute(
        "INSERT INTO messages (id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("m1", fp, "in", 1000, message_blob, 0),
    )
    conn.execute(
        "INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)",
        (SECRET_NAME, secret_blob),
    )
    conn.commit()
    conn.close()
    return {"salt": salt, "fp": fp, "secret_value": secret_value}


def _run_crashing_migration_child(home, passphrase, crash_hook):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = _CRASH_MIGRATION_SCRIPT.format(
        root=root, home=str(home), passphrase=passphrase, crash_hook=crash_hook
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 99, (
        f"child did not crash at checkpoint rc={result.returncode}\n"
        f"stdout={result.stdout[-500:]}\nstderr={result.stderr[-1000:]}"
    )


def _assert_recovered_vault(
    home, passphrase, salt, fp, secret_value, expected_migrated
):
    vault = home / ".redoubt"
    db_file = vault / "redoubt.db"
    journal = _journal_file(db_file)
    migrated, key = migration.migrate_if_needed(passphrase)
    assert migrated is expected_migrated
    assert key == crypto.derive_vault_key(passphrase, salt)

    assert not journal.exists()
    for suffix in ("", "-wal", "-shm"):
        assert not (vault / ("redoubt.db.migrating" + suffix)).exists()
    assert not (vault / "redoubt.db.migration-journal.tmp").exists()
    assert not (vault / "redoubt.db.pre-migration-backup.tmp").exists()

    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert store.get_contact(fp)[1] == "Old Contact"
        assert [m["text"] for m in store.get_history(fp)] == ["Kept message"]
        assert store.get_secret(SECRET_NAME) == secret_value
    finally:
        store.close()

    # Third launch is a complete no-op
    assert migration.migrate_if_needed(passphrase) == (False, key)


@pytest.mark.parametrize(
    "phase,kind,expected_migrated",
    [
        ("backups_created", "legacy-single", True),
        ("identity_migrated", "new-legacy-time-cost", True),
        ("migrating_built", "legacy-single", True),
        ("db_swapped", "legacy-single", False),
    ],
)
def test_forced_crash_at_journal_phase_recovers_cleanly(
    tmp_path, monkeypatch, fast_kdf, phase, kind, expected_migrated
):
    home = tmp_path / "home"
    _point_modules_at_vault(monkeypatch, home)
    passphrase = f"crash-{phase}-pass"
    seeded = _seed_crash_vault(home, passphrase, kind)
    hook = _PHASE_CRASH_HOOK.format(target=phase)
    _run_crashing_migration_child(home, passphrase, hook)
    _assert_recovered_vault(
        home,
        passphrase,
        seeded["salt"],
        seeded["fp"],
        seeded["secret_value"],
        expected_migrated,
    )


def test_forced_crash_during_database_copy_discards_partial_migrating(
    tmp_path, monkeypatch, fast_kdf
):
    home = tmp_path / "home"
    _point_modules_at_vault(monkeypatch, home)
    passphrase = "crash-mid-copy-pass"
    seeded = _seed_crash_vault(home, passphrase, "legacy-single")
    # Call #1 is identity re-encryption; call #2 is the first contact re-encryption inside the DB copy.
    hook = _ENCRYPT_CRASH_HOOK.format(target_count=2)
    _run_crashing_migration_child(home, passphrase, hook)
    # Partial .migrating must exist immediately after the crash, before recovery.
    assert (home / ".redoubt" / "redoubt.db.migrating").exists()
    _assert_recovered_vault(
        home, passphrase, seeded["salt"], seeded["fp"], seeded["secret_value"], True
    )


def test_journal_db_swapped_missing_db_finalizes_migrating_and_moves_sidecars(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    passphrase = "journal-finalize-pass"
    salt = os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    priv = crypto.generate_x25519_keypair()
    identity_key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(
        identity_file, salt, identity_key, crypto.private_key_to_raw(priv)
    )
    # Journal says the swap completed, DB is missing, and .migrating is the completed new-format DB.
    migrating = db_file.parent / (db_file.name + ".migrating")
    new_db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    _seed_db_with_contact(migrating, new_db_key, FP, "Finalized Contact")
    (db_file.parent / (db_file.name + ".migrating-wal")).write_bytes(b"")
    (db_file.parent / (db_file.name + ".migrating-shm")).write_bytes(b"")
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    backup.write_bytes(b"stale old backup")
    migration._journal_write(str(db_file), "db_swapped")

    _migrated, key = migration.migrate_if_needed(passphrase)
    assert key == master
    assert db_file.exists() and not migrating.exists()
    assert (db_file.parent / (db_file.name + "-wal")).exists()
    assert not (db_file.parent / (db_file.name + ".migrating-wal")).exists()
    assert not _journal_file(db_file).exists()
    store = storage.Storage(key, db_path=str(db_file))
    try:
        assert store.get_contact(FP)[1] == "Finalized Contact"
    finally:
        store.close()


## ---------------------------------------------------------------- low-level error-path hardening


def test_fsync_dir_windows_skip_and_posix_oserror_are_silent(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(migration.os, "name", "nt")
        migration._fsync_dir(str(tmp_path / "file"))

    def fail_open(*args, **kwargs):
        raise OSError("cannot open directory")

    monkeypatch.setattr(migration.os, "open", fail_open)
    migration._fsync_dir(str(tmp_path / "file"))


def test_journal_write_failure_never_raises_and_cleans_tmp(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    journal_path = _journal_file(db_file)
    tmp_path_journal = str(journal_path) + ".tmp"

    def fail_replace(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    migration._journal_write(str(db_file), "started")
    assert not journal_path.exists()
    assert not os.path.exists(tmp_path_journal)

    # Even when removing the temp file also fails, _journal_write must swallow the error.
    def fail_unlink(path):
        raise OSError("unlink failed")

    monkeypatch.setattr(migration.os, "unlink", fail_unlink)
    migration._journal_write(str(db_file), "started")
    assert not journal_path.exists()
    assert os.path.exists(tmp_path_journal)


def test_journal_delete_failure_logs_and_keeps_journal(tmp_path, monkeypatch, fast_kdf):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    migration._journal_write(str(db_file), "started")
    journal_path = _journal_file(db_file)
    real_unlink = os.unlink

    def fail_journal_unlink(path):
        if os.fspath(path) == str(journal_path):
            raise OSError("journal locked")
        return real_unlink(path)

    monkeypatch.setattr(migration.os, "unlink", fail_journal_unlink)
    migration._journal_delete(str(db_file))
    assert journal_path.exists()


def test_close_connection_none_and_required_tables_exception():
    migration._close_connection_quietly(None)

    class _BrokenConn:
        def execute(self, *args, **kwargs):
            raise RuntimeError("broken connection")

    assert migration._conn_has_required_tables(_BrokenConn()) is False


def test_verify_db_file_returns_false_on_unreadable_or_directory_path(
    tmp_path, fast_kdf
):
    bad_db = tmp_path / "garbage.db"
    bad_db.write_bytes(b"not a sqlcipher database" * 20)
    assert migration._verify_db_file(str(bad_db), os.urandom(32)) is False
    assert migration._verify_db_file(str(tmp_path), os.urandom(32)) is False


def test_best_effort_unlink_logs_oserror_and_leaves_file(tmp_path, monkeypatch):
    target = tmp_path / "artifact"
    target.write_bytes(b"x")

    def fail_unlink(path):
        raise OSError("permission denied")

    monkeypatch.setattr(migration.os, "unlink", fail_unlink)
    migration._best_effort_unlink(str(target))
    assert target.exists()


def test_migrate_identity_file_swallows_tmp_cleanup_unlink_failure(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "cleanup-fail-pass", os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    _write_raw_identity(identity_file, salt, master)
    tmp_file = identity_file.parent / (identity_file.name + ".tmp")
    real_replace = os.replace
    real_unlink = os.unlink

    def fail_replace(src, dst):
        if os.fspath(dst) == str(identity_file):
            raise OSError("replace failed")
        return real_replace(src, dst)

    def fail_unlink(path):
        if os.fspath(path) == str(tmp_file):
            raise OSError("cleanup unlink failed")
        return real_unlink(path)

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    monkeypatch.setattr(migration.os, "unlink", fail_unlink)
    with pytest.raises(OSError, match="replace failed"):
        migration._migrate_identity_file(passphrase, salt)
    assert tmp_file.exists()
    assert not _journal_file(db_file).exists()
    assert migration._try_load_identity_old_format(passphrase) is not None


def test_create_legacy_backups_ignores_backup_dir_chmod_failure(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    identity_file.write_bytes(b"identity-bytes")
    db_file.write_bytes(b"db-bytes")
    backup_dir = identity_file.parent / "backups"
    real_chmod = os.chmod

    def fail_chmod(path, mode, **kwargs):
        if os.fspath(path) == str(backup_dir):
            raise OSError("chmod unsupported")
        return real_chmod(path, mode, **kwargs)

    monkeypatch.setattr(migration.os, "chmod", fail_chmod)
    identity_backup, db_backup = migration._create_legacy_backups(
        str(identity_file), str(db_file)
    )
    assert Path(identity_backup).read_bytes() == b"identity-bytes"
    assert Path(db_backup).read_bytes() == b"db-bytes"


## ---------------------------------------------------------------- pre-migration backup / build verification failures


def test_migrate_database_backup_verification_failure_keeps_original_and_cleans_tmp(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key, FP, "Original Contact")
    old_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    old_conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    real_copy2 = shutil.copy2

    def corrupt_backup_copy(src, dst, *args, **kwargs):
        if os.fspath(dst).endswith(".pre-migration-backup.tmp"):
            with open(dst, "wb") as f:
                f.write(b"not a database")
            return dst
        return real_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(migration.shutil, "copy2", corrupt_backup_copy)
    with pytest.raises(
        ValueError, match="Pre-migration database backup could not be verified"
    ):
        migration._migrate_database(old_conn, old_key, master, str(db_file))

    assert _db_has_contact(db_file, old_key, FP)
    backup_base = str(db_file) + ".pre-migration-backup"
    assert not os.path.exists(backup_base)
    for suffix in (".tmp", "-wal.tmp", "-shm.tmp"):
        assert not os.path.exists(backup_base + suffix)
    # Nothing destructive reached the build/swap: the journal is still at "started".
    journal = migration._journal_read(str(db_file))
    assert journal is not None and journal["phase"] == "started"


def test_create_pre_migration_backup_publishes_sidecars(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key = os.urandom(32)
    _seed_db_with_contact(db_file, old_key, FP, "Main Contact")
    for suffix in ("-wal", "-shm"):
        with open(str(db_file) + suffix, "wb") as f:
            f.write(("sidecar" + suffix).encode())
    # Keep the copied sidecars in place: a real verify-open can checkpoint/consume them.
    monkeypatch.setattr(migration, "_verify_db_file", lambda *a, **k: True)

    backup_path = str(db_file) + ".pre-migration-backup"
    migration._create_pre_migration_backup(str(db_file), backup_path, old_key)
    assert os.path.exists(backup_path)
    assert Path(backup_path + "-wal").read_bytes() == b"sidecar-wal"
    assert Path(backup_path + "-shm").read_bytes() == b"sidecar-shm"
    assert _db_has_contact(backup_path, old_key, FP)


def test_migrate_database_verification_failure_cleans_migrating_and_allows_retry(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key, FP, "Original Contact")
    real_verify = migration._verify_db_file
    calls = []

    def verify_only_migrating_fails(db_path, key, require_secrets=False):
        ok = real_verify(db_path, key, require_secrets=require_secrets)
        if os.fspath(db_path).endswith(".migrating"):
            calls.append((db_path, require_secrets))
            return False
        return ok

    monkeypatch.setattr(migration, "_verify_db_file", verify_only_migrating_fails)
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    with pytest.raises(ValueError, match="Migrated database failed verification"):
        migration._migrate_database(conn, old_key, master, str(db_file))

    migrating = str(db_file) + ".migrating"
    assert calls
    for suffix in ("", "-wal", "-shm"):
        assert not os.path.exists(migrating + suffix)
    assert _db_has_contact(db_file, old_key, FP)
    journal = migration._journal_read(str(db_file))
    assert journal is not None and journal["phase"] == "backups_created"

    # Retry with verification restored succeeds and preserves the original data.
    monkeypatch.setattr(migration, "_verify_db_file", real_verify)
    retry_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    retry_conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(retry_conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    assert _db_has_contact(db_file, new_key, FP)
    assert not _journal_file(db_file).exists()


def test_migrate_database_removes_old_sidecars_before_atomic_swap(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    _seed_db_with_contact(db_file, old_key, FP, "Original Contact")
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    real_advance = migration._journal_advance

    def advance_and_create_sidecars(db_path, phase, **kwargs):
        real_advance(db_path, phase, **kwargs)
        if phase == "migrating_built":
            for suffix in ("-wal", "-shm"):
                with open(str(db_file) + suffix, "wb") as f:
                    f.write(b"old sidecar")

    monkeypatch.setattr(migration, "_journal_advance", advance_and_create_sidecars)
    skipped = migration._migrate_database(conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 0, "messages": 0, "outbox": 0, "secrets": 0}
    assert not os.path.exists(str(db_file) + "-wal")
    assert not os.path.exists(str(db_file) + "-shm")
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    assert _db_has_contact(db_file, new_key, FP)


def test_migrate_database_skips_corrupt_contact_entry(
    tmp_path, monkeypatch, fast_kdf, capsys
):
    db_file = tmp_path / "redoubt.db"
    old_key, master = os.urandom(32), os.urandom(32)
    good_contact = crypto.vault_encrypt(
        old_key,
        json.dumps(
            {
                "name": "Old Contact",
                "ip": "10.0.0.1",
                "port": 60717,
                "public_key_b64": "cHVi",
            }
        ).encode(),
    )
    _seed_raw_db(
        db_file,
        old_key,
        contacts=[
            (FP, "10.0.0.1", good_contact),
            ("b" * 64, "10.0.0.2", b"corrupt-contact-blob" * 4),
        ],
    )
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{old_key.hex()}'\"")
    skipped = migration._migrate_database(conn, old_key, master, str(db_file))
    assert skipped == {"contacts": 1, "messages": 0, "outbox": 0, "secrets": 0}
    err = capsys.readouterr().err
    assert "1 contact(s)" in err

    new_db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    new_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    new_conn.execute(f"PRAGMA key = \"x'{new_db_key.hex()}'\"")
    try:
        assert new_conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
        assert new_conn.execute("SELECT fingerprint FROM contacts").fetchone()[0] == FP
    finally:
        new_conn.close()


def test_restore_legacy_backups_sidecar_replace_failure_returns_false(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file = tmp_path / "identity.enc"
    db_file = tmp_path / "redoubt.db"
    db_backup = tmp_path / "redoubt.bak"
    db_backup.write_text("old-db")
    (tmp_path / "redoubt.bak-wal").write_text("old-wal")
    real_replace = migration.os.replace

    def fail_sidecar_replace(src, dst):
        if os.fspath(dst) == str(db_file) + "-wal":
            raise OSError("wal restore failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", fail_sidecar_replace)
    ok = migration._restore_legacy_backups(
        str(identity_file), "", str(db_file), str(db_backup)
    )
    assert ok is False
    assert db_file.read_text() == "old-db"
    assert not (tmp_path / "redoubt.db-wal").exists()
    assert (tmp_path / "redoubt.bak-wal").exists()


## ---------------------------------------------------------------- missing-DB recovery heuristics


def test_recover_missing_db_restores_backup_sidecars_and_raises_on_replace_failure(
    tmp_path, monkeypatch, fast_kdf
):
    db_file = tmp_path / "redoubt.db"
    backup = tmp_path / "redoubt.db.pre-migration-backup"
    backup.write_bytes(b"backup-main")
    (tmp_path / "redoubt.db.pre-migration-backup-wal").write_bytes(b"backup-wal")
    (tmp_path / "redoubt.db.pre-migration-backup-shm").write_bytes(b"backup-shm")

    migration._recover_missing_db(str(db_file), os.urandom(32))
    assert db_file.read_bytes() == b"backup-main"
    assert (tmp_path / "redoubt.db-wal").read_bytes() == b"backup-wal"
    assert (tmp_path / "redoubt.db-shm").read_bytes() == b"backup-shm"
    assert not backup.exists()

    fail_dir = tmp_path / "fail"
    fail_dir.mkdir()
    db_fail = fail_dir / "redoubt.db"
    backup_fail = fail_dir / "redoubt.db.pre-migration-backup"
    backup_fail.write_bytes(b"backup-bytes")

    def fail_replace(src, dst):
        raise OSError("restore failed")

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    with pytest.raises(OSError, match="restore failed"):
        migration._recover_missing_db(str(db_fail), os.urandom(32))
    assert backup_fail.read_bytes() == b"backup-bytes"
    assert not db_fail.exists()


def test_recover_missing_db_finalizes_migrating_sidecars_and_handles_decline_and_failure(
    tmp_path, monkeypatch, fast_kdf
):
    master = os.urandom(32)
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)

    ok_dir = tmp_path / "ok"
    ok_dir.mkdir()
    db_ok = ok_dir / "redoubt.db"
    migrating_ok = ok_dir / "redoubt.db.migrating"
    _seed_db_with_contact(migrating_ok, new_key, FP, "Migrated Contact")
    (ok_dir / "redoubt.db.migrating-wal").write_bytes(b"")
    (ok_dir / "redoubt.db.migrating-shm").write_bytes(b"")
    migration._recover_missing_db(str(db_ok), master)
    assert db_ok.exists() and not migrating_ok.exists()
    assert (ok_dir / "redoubt.db-wal").exists()
    assert (ok_dir / "redoubt.db-shm").exists()
    assert _db_has_contact(db_ok, new_key, FP)

    decline_dir = tmp_path / "decline"
    decline_dir.mkdir()
    db_decline = decline_dir / "redoubt.db"
    migrating_decline = decline_dir / "redoubt.db.migrating"
    _seed_db_with_contact(migrating_decline, new_key, FP, "Declined")
    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration._recover_missing_db(str(db_decline), master)
    assert migrating_decline.exists() and not db_decline.exists()

    fail_dir = tmp_path / "fail"
    fail_dir.mkdir()
    db_fail = fail_dir / "redoubt.db"
    migrating_fail = fail_dir / "redoubt.db.migrating"
    _seed_db_with_contact(migrating_fail, new_key, FP, "Fail")
    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_replace = os.replace

    def fail_replace(src, dst):
        if os.fspath(src) == str(migrating_fail) and os.fspath(dst) == str(db_fail):
            raise OSError("finalize failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    with pytest.raises(OSError, match="finalize failed"):
        migration._recover_missing_db(str(db_fail), master)
    assert migrating_fail.exists() and not db_fail.exists()


def test_finalize_interrupted_migrating_missing_tables_cancel_and_replace_failure(
    tmp_path, monkeypatch, fast_kdf
):
    master = os.urandom(32)
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)

    missing_dir = tmp_path / "missing"
    missing_dir.mkdir()
    db_missing = missing_dir / "redoubt.db"
    migrating_missing = missing_dir / "redoubt.db.migrating"
    conn = sqlcipher.connect(str(migrating_missing), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{new_key.hex()}'\"")
    conn.execute("CREATE TABLE contacts (fingerprint TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()
    assert migration._finalize_interrupted_migrating(str(db_missing), master) is False
    assert migrating_missing.exists() and not db_missing.exists()

    cancel_dir = tmp_path / "cancel"
    cancel_dir.mkdir()
    db_cancel = cancel_dir / "redoubt.db"
    migrating_cancel = cancel_dir / "redoubt.db.migrating"
    _seed_db_with_contact(migrating_cancel, new_key, FP, "Migrated Contact")
    monkeypatch.setattr(migration, "_confirm_migration", _confirm_false)
    with pytest.raises(ValueError, match="Migration cancelled by user"):
        migration._finalize_interrupted_migrating(str(db_cancel), master)
    assert migrating_cancel.exists() and not db_cancel.exists()

    fail_dir = tmp_path / "fail"
    fail_dir.mkdir()
    db_fail = fail_dir / "redoubt.db"
    migrating_fail = fail_dir / "redoubt.db.migrating"
    _seed_db_with_contact(migrating_fail, new_key, FP, "Migrated Contact")
    monkeypatch.setattr(migration, "_confirm_migration", _confirm_true)
    real_replace = os.replace

    def fail_replace(src, dst):
        if os.fspath(src) == str(migrating_fail) and os.fspath(dst) == str(db_fail):
            raise OSError("finalize failed")
        return real_replace(src, dst)

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    with pytest.raises(OSError, match="finalize failed"):
        migration._finalize_interrupted_migrating(str(db_fail), master)
    assert migrating_fail.exists() and not db_fail.exists()


def test_db_opens_expected_format_current_missing_tables_and_legacy_keys(
    tmp_path, monkeypatch, fast_kdf
):
    master = os.urandom(32)
    db_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)

    new_db = tmp_path / "new.db"
    _seed_db_with_contact(new_db, db_key, FP, "New Format")
    assert migration._db_opens_expected_format(str(new_db), master, {}) is True

    partial_db = tmp_path / "partial.db"
    conn = sqlcipher.connect(str(partial_db), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
    conn.execute("CREATE TABLE contacts (fingerprint TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()
    assert migration._db_opens_expected_format(str(partial_db), master, {}) is False

    monkeypatch.setattr(migration, "ARGON2ID_MEMORY_COST_KIB", 64)
    monkeypatch.setattr(migration, "ARGON2ID_PARALLELISM", 1)
    passphrase, salt = "legacy-format-check-pass", os.urandom(16)
    legacy_master = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    journal = {"legacy_time_cost": migration.ARGON2ID_LEGACY_TIME_COST}

    legacy_old_db = tmp_path / "legacy-old.db"
    _seed_db_with_contact(legacy_old_db, legacy_master, FP, "Legacy Old")
    assert (
        migration._db_opens_expected_format(
            str(legacy_old_db), master, journal, passphrase=passphrase, salt=salt
        )
        is True
    )

    legacy_new_db = tmp_path / "legacy-new.db"
    legacy_new_key = crypto.derive_subkey(
        legacy_master, crypto.VAULT_KEY_DATABASE_LABEL
    )
    _seed_db_with_contact(legacy_new_db, legacy_new_key, FP, "Legacy New")
    assert (
        migration._db_opens_expected_format(
            str(legacy_new_db), master, journal, passphrase=passphrase, salt=salt
        )
        is True
    )


## ---------------------------------------------------------------- journal recovery phases


def test_recover_with_journal_unreadable_db_leaves_files_untouched(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    original = b"garbage database bytes" * 10
    db_file.write_bytes(original)
    migrating = db_file.parent / (db_file.name + ".migrating")
    migrating.write_bytes(b"partial")
    migration._journal_write(str(db_file), "started")

    migration._recover_with_journal(str(db_file), os.urandom(32))

    assert db_file.read_bytes() == original
    assert migrating.exists()
    assert _journal_file(db_file).exists()


def test_recover_with_journal_migrating_built_restores_backup_with_sidecars(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    old_key = os.urandom(32)
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    _seed_db_with_contact(backup, old_key, FP, "Backup Contact")
    (db_file.parent / (db_file.name + ".pre-migration-backup-wal")).write_bytes(b"")
    (db_file.parent / (db_file.name + ".pre-migration-backup-shm")).write_bytes(b"")
    migrating = db_file.parent / (db_file.name + ".migrating")
    migrating.write_bytes(b"stale partial")
    (db_file.parent / (db_file.name + ".migrating-wal")).write_bytes(b"stale")
    (db_file.parent / (db_file.name + ".pre-migration-backup.tmp")).write_bytes(
        b"stale tmp"
    )
    migration._journal_write(str(db_file), "migrating_built")

    migration._recover_with_journal(str(db_file), os.urandom(32))

    assert _db_has_contact(db_file, old_key, FP)
    assert (db_file.parent / (db_file.name + "-wal")).exists()
    assert (db_file.parent / (db_file.name + "-shm")).exists()
    assert not backup.exists()
    assert not migrating.exists()
    for suffix in ("-wal", "-shm"):
        assert not (db_file.parent / (db_file.name + ".migrating" + suffix)).exists()
        assert not (
            db_file.parent / (db_file.name + ".pre-migration-backup" + suffix)
        ).exists()
    assert not (db_file.parent / (db_file.name + ".pre-migration-backup.tmp")).exists()
    assert not _journal_file(db_file).exists()


def test_recover_with_journal_migrating_built_restore_failure_raises_and_keeps_state(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    backup.write_bytes(b"backup-bytes")
    migration._journal_write(str(db_file), "migrating_built")

    def fail_replace(src, dst):
        raise OSError("restore failed")

    monkeypatch.setattr(migration.os, "replace", fail_replace)
    with pytest.raises(OSError, match="restore failed"):
        migration._recover_with_journal(str(db_file), os.urandom(32))
    assert backup.read_bytes() == b"backup-bytes"
    assert _journal_file(db_file).exists()
    assert not db_file.exists()


def test_recover_with_journal_migrating_built_finalizes_migrating_or_deletes_journal(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    master = os.urandom(32)
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    migrating = db_file.parent / (db_file.name + ".migrating")
    _seed_db_with_contact(migrating, new_key, FP, "Finalized Contact")
    migration._journal_write(str(db_file), "migrating_built")

    migration._recover_with_journal(str(db_file), master)
    assert _db_has_contact(db_file, new_key, FP)
    assert not migrating.exists()
    assert not _journal_file(db_file).exists()

    second = tmp_path / "second"
    second.mkdir()
    _id2, db2 = _point_vault_paths(second, monkeypatch)
    migration._journal_write(str(db2), "migrating_built")
    migration._recover_with_journal(str(db2), master)
    assert not _journal_file(db2).exists()
    assert not db2.exists()


def test_recover_with_journal_db_swapped_restores_backup_after_invalid_migrating(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    old_key = os.urandom(32)
    backup = db_file.parent / (db_file.name + ".pre-migration-backup")
    _seed_db_with_contact(backup, old_key, FP, "Backup Contact")
    migrating = db_file.parent / (db_file.name + ".migrating")
    migrating.write_bytes(b"not a valid new-format database")
    migration._journal_write(str(db_file), "db_swapped")

    migration._recover_with_journal(str(db_file), os.urandom(32))

    assert _db_has_contact(db_file, old_key, FP)
    assert not migrating.exists()
    assert not backup.exists()
    assert not _journal_file(db_file).exists()


def test_recover_with_journal_db_swapped_invalid_migrating_without_backup_raises(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    migrating = db_file.parent / (db_file.name + ".migrating")
    migrating.write_bytes(b"not a valid database")
    migration._journal_write(str(db_file), "complete")

    with pytest.raises(ValueError, match="cannot recover database"):
        migration._recover_with_journal(str(db_file), os.urandom(32))
    assert migrating.exists()
    assert _journal_file(db_file).exists()


def test_recover_with_journal_db_swapped_no_artifacts_and_unknown_phase_delete_journal(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    migration._journal_write(str(db_file), "db_swapped")
    migration._recover_with_journal(str(db_file), os.urandom(32))
    assert not _journal_file(db_file).exists()
    assert not db_file.exists()

    second = tmp_path / "second"
    second.mkdir()
    _id2, db2 = _point_vault_paths(second, monkeypatch)
    migration._journal_write(str(db2), "started")
    monkeypatch.setattr(
        migration, "_journal_read", lambda db_path=None: {"phase": "unexpected"}
    )
    migration._recover_with_journal(str(db2), os.urandom(32))
    assert not _journal_file(db2).exists()


## ---------------------------------------------------------------- backup-failure cleanup and remaining migration branches


def test_migrate_identity_with_backups_log_message_and_backup_failure_cleans_journal(
    tmp_path, monkeypatch, fast_kdf
):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "identity-backups-pass", os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    _write_raw_identity(identity_file, salt, master)

    migration._migrate_identity_with_backups(
        passphrase, salt, "identity only", log_message="starting identity migration"
    )
    assert migration._try_load_identity_new_format(passphrase) is not None
    assert not _journal_file(db_file).exists()

    second = tmp_path / "second"
    second.mkdir()
    identity2, db2 = _point_vault_paths(second, monkeypatch)
    passphrase2, salt2 = "identity-backups-fail", os.urandom(16)
    master2 = crypto.derive_vault_key(passphrase2, salt2)
    _write_raw_identity(identity2, salt2, master2)
    monkeypatch.setattr(
        migration,
        "_create_legacy_backups",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("backup boom")),
    )
    with pytest.raises(RuntimeError, match="backup boom"):
        migration._migrate_identity_with_backups(passphrase2, salt2, "identity only")
    assert not _journal_file(db2).exists()
    assert migration._try_load_identity_old_format(passphrase2) is not None
    assert migration._try_load_identity_new_format(passphrase2) is None


def test_migrate_database_with_backups_cleans_journal_on_backup_failure(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "db-backup-failure-pass"
    _identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )
    journal = _journal_file(db_file)
    monkeypatch.setattr(
        migration,
        "_create_legacy_backups",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("backup boom")),
    )
    with pytest.raises(RuntimeError, match="backup boom"):
        migration.migrate_if_needed(passphrase)
    assert not journal.exists()
    assert migration._try_load_identity_old_format(passphrase) is not None
    assert _db_has_contact(db_file, master, fp)


def test_new_format_identity_without_database_is_noop(tmp_path, monkeypatch, fast_kdf):
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    passphrase, salt = "fresh-identity-pass", os.urandom(16)
    master = crypto.derive_vault_key(passphrase, salt)
    identity_key = crypto.derive_subkey(master, crypto.VAULT_KEY_IDENTITY_LABEL)
    _write_raw_identity(identity_file, salt, identity_key)

    assert migration.migrate_if_needed(passphrase) == (False, master)
    assert not db_file.exists()
    assert not _journal_file(db_file).exists()


def test_new_format_legacy_tc_identity_only_migrates_and_second_launch_noop(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "legacy-tc-identity-only"
    _identity_file, db_file, salt, _master_legacy, _fp = (
        _seed_new_format_legacy_tc_identity(tmp_path, monkeypatch, passphrase)
    )
    assert not db_file.exists()

    migrated, key = migration.migrate_if_needed(passphrase)
    expected = crypto.derive_vault_key(passphrase, salt)
    assert migrated is True and key == expected
    assert migration._try_load_identity_new_format(passphrase) is not None
    assert (
        migration._try_load_identity_new_format(
            passphrase, time_cost=migration.ARGON2ID_LEGACY_TIME_COST
        )
        is None
    )
    assert any(n.startswith("identity.enc.") for n in _backup_names(db_file))
    assert migration.migrate_if_needed(passphrase) == (False, expected)


def test_load_identity_with_migration_migrates_legacy_vault_and_returns_identity(
    tmp_path, monkeypatch, fast_kdf
):
    passphrase = "load-identity-migration-pass"
    _identity_file, db_file, _salt, master, fp = _seed_legacy_vault(
        tmp_path, monkeypatch, passphrase
    )

    loaded = migration.load_identity_with_migration(passphrase)
    try:
        assert isinstance(loaded, identity.Identity)
        assert loaded.vault_key == master
        assert loaded.fingerprint == fp
    finally:
        loaded.wipe()

    assert not _journal_file(db_file).exists()
    new_db_key = crypto.derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    assert _db_has_contact(db_file, new_db_key, fp)


def test_recover_with_journal_identity_phase_without_db_or_artifacts_deletes_journal(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    migration._journal_write(str(db_file), "identity_migrated", identity_migrated=True)
    migration._recover_with_journal(str(db_file), os.urandom(32))
    assert not _journal_file(db_file).exists()
    assert not db_file.exists()


def test_recover_with_journal_db_swapped_heuristic_finalizes_partial_migrating(
    tmp_path, monkeypatch, fast_kdf
):
    _identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    master = os.urandom(32)
    new_key = migration._derive_subkey(master, crypto.VAULT_KEY_DATABASE_LABEL)
    migrating = db_file.parent / (db_file.name + ".migrating")
    conn = sqlcipher.connect(str(migrating), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{new_key.hex()}'\"")
    conn.execute("CREATE TABLE contacts (fingerprint TEXT PRIMARY KEY)")
    conn.commit()
    conn.close()
    migration._journal_write(str(db_file), "db_swapped")

    migration._recover_with_journal(str(db_file), master)

    assert db_file.exists() and not migrating.exists()
    assert _journal_file(db_file).exists()
