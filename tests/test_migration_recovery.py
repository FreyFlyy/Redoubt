"""Rollback of a failed legacy migration: the user must never be locked out by a half-migrated vault."""
import json
import os

import pytest
import sqlcipher3.dbapi2 as sqlcipher

from redoubt import crypto, identity, migration, storage


def _seed_legacy_vault(tmp_path, monkeypatch, fast_kdf, passphrase="migration-recovery-pass"):
    """Create pre-v2.1.1 (single-key) identity.enc + redoubt.db and point the modules at them."""
    monkeypatch.setattr(migration, "ARGON2ID_MEMORY_COST_KIB", 64)
    monkeypatch.setattr(migration, "ARGON2ID_PARALLELISM", 1)

    root = tmp_path / ".redoubt"
    root.mkdir()
    identity_file = root / "identity.enc"
    db_file = root / "redoubt.db"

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
    contact_blob = crypto.vault_encrypt(master_key, json.dumps(
        {"name": "Old Contact", "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.1", contact_blob))
    conn.commit()
    conn.close()

    monkeypatch.setattr(identity, "IDENTITY_DIR", str(root))
    monkeypatch.setattr(identity, "IDENTITY_FILE", str(identity_file))
    monkeypatch.setattr(storage, "DB_DIR", str(root))
    monkeypatch.setattr(storage, "DB_FILE", str(db_file))
    return identity_file, db_file, salt, master_key, fp


def test_failed_database_migration_restores_legacy_identity_and_allows_retry(tmp_path, monkeypatch, fast_kdf):
    passphrase = "migration-recovery-pass"
    identity_file, db_file, salt, master_key, fp = _seed_legacy_vault(tmp_path, monkeypatch, fast_kdf, passphrase)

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
    old_conn, old_db_key = migration._try_open_db_old_format(master_key)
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

    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_key = crypto.derive_vault_key(passphrase, salt)
    identity_key = crypto.derive_subkey(master_key, crypto.VAULT_KEY_IDENTITY_LABEL)
    identity_file.write_bytes(salt + crypto.vault_encrypt(identity_key, bytes(raw_priv)))
    os.chmod(identity_file, 0o600)

    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(master_key, json.dumps(
        {"name": "Old Contact", "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.1", contact_blob))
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


def test_migrate_database_second_rename_failure_restores_the_original_db(tmp_path, monkeypatch, fast_kdf):
    passphrase = "rename-failure-pass"
    _identity_file, db_file, _salt, master_key, _fp = _seed_legacy_vault(tmp_path, monkeypatch, fast_kdf, passphrase)

    old_conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    old_conn.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    assert old_conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] > 0

    real_rename = os.rename

    def flaky_rename(src, dst):
        if os.fspath(src) == str(db_file) + ".migrating":
            raise OSError("simulated rename failure")
        return real_rename(src, dst)

    monkeypatch.setattr(migration.os, "rename", flaky_rename)
    with pytest.raises(OSError, match="simulated rename failure"):
        migration._migrate_database(old_conn, master_key, master_key)

    # The first rename moved the original DB aside; the failed second rename must have put it back
    assert db_file.exists()
    assert not (db_file.parent / (db_file.name + ".pre-migration-backup")).exists()
    check = sqlcipher.connect(str(db_file), check_same_thread=False)
    check.execute(f"PRAGMA key = \"x'{master_key.hex()}'\"")
    try:
        assert check.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    finally:
        check.close()
