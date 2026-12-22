"""Rollback of a failed legacy migration: the user must never be locked out by a half-migrated vault."""
import json
import os

import pytest
import sqlcipher3.dbapi2 as sqlcipher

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


def _seed_legacy_vault(tmp_path, monkeypatch, passphrase="migration-recovery-pass", secret=None):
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
    contact_blob = crypto.vault_encrypt(master_key, json.dumps(
        {"name": "Old Contact", "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.1", contact_blob))
    if secret is not None:
        secret_blob = crypto.vault_encrypt(master_key, SECRET_NAME.encode("utf-8") + b"\x00" + secret)
        conn.execute("INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)", (SECRET_NAME, secret_blob))
    conn.commit()
    conn.close()

    return identity_file, db_file, salt, master_key, fp


def _seed_new_format_legacy_time_cost_vault(tmp_path, monkeypatch, passphrase, with_secret=False):
    """New key-separated format, but Argon2id time_cost=3 (legacy): identity and DB are derived from the legacy master key."""
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))
    salt = os.urandom(16)
    master_legacy = migration._derive_vault_key_with_time_cost(
        passphrase, salt, migration.ARGON2ID_LEGACY_TIME_COST
    )
    identity_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_IDENTITY_LABEL)
    identity_file.write_bytes(salt + crypto.vault_encrypt(identity_key, bytes(raw_priv)))
    os.chmod(identity_file, 0o600)

    fp = crypto.fingerprint_of(crypto.public_key_to_raw(priv.public_key()))
    db_key = crypto.derive_subkey(master_legacy, crypto.VAULT_KEY_DATABASE_LABEL)
    conn = sqlcipher.connect(str(db_file), check_same_thread=False)
    conn.execute(f"PRAGMA key = \"x'{db_key.hex()}'\"")
    conn.executescript(storage.SCHEMA)
    contact_blob = crypto.vault_encrypt(db_key, json.dumps(
        {"name": "Old Contact", "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.1", contact_blob))
    msg_blob = crypto.vault_encrypt(db_key, json.dumps({"text": "Kept message", "peer_ip": "10.0.0.1"}).encode())
    conn.execute(
        "INSERT INTO messages (id, contact_fingerprint, direction, timestamp, encrypted_blob, unreceived) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        ("m1", fp, "in", 1000, msg_blob, 0),
    )
    secret_value = bytes(range(32))
    if with_secret:
        secret_blob = crypto.vault_encrypt(db_key, SECRET_NAME.encode("utf-8") + b"\x00" + secret_value)
        conn.execute("INSERT INTO secrets (name, encrypted_blob) VALUES (?, ?)", (SECRET_NAME, secret_blob))
    conn.commit()
    conn.close()
    return identity_file, db_file, salt, fp, secret_value


def _backup_names(db_file):
    backup_dir = db_file.parent / "backups"
    return sorted(p.name for p in backup_dir.iterdir()) if backup_dir.exists() else []


def test_failed_database_migration_restores_legacy_identity_and_allows_retry(tmp_path, monkeypatch, fast_kdf):
    passphrase = "migration-recovery-pass"
    identity_file, db_file, salt, master_key, fp = _seed_legacy_vault(tmp_path, monkeypatch, passphrase)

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
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)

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
    _identity_file, db_file, _salt, master_key, _fp = _seed_legacy_vault(tmp_path, monkeypatch, passphrase)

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


def test_new_format_legacy_time_cost_migrates_identity_and_database_with_backups(tmp_path, monkeypatch, fast_kdf):
    """Identity new-format with time_cost=3 used to re-encrypt only identity.enc, leaving the database
    encrypted with the legacy-derived subkey (unreadable afterwards). Both files must be re-keyed and backed up."""
    passphrase = "legacy-time-cost-pass"
    identity_file, db_file, salt, fp, secret_value = _seed_new_format_legacy_time_cost_vault(
        tmp_path, monkeypatch, passphrase, with_secret=True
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


def test_identity_only_migration_creates_identity_backup(tmp_path, monkeypatch, fast_kdf):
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


def test_half_migrated_new_identity_old_db_creates_backups(tmp_path, monkeypatch, fast_kdf):
    """The new-identity + old-database branch must create backups of both existing files."""
    passphrase = "half-backup-pass"
    identity_file, db_file = _point_vault_paths(tmp_path, monkeypatch)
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
    blob = crypto.vault_encrypt(master_key, json.dumps(
        {"name": "Old Contact", "ip": "10.0.0.1", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.1", blob))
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
    blob = crypto.vault_encrypt(key, json.dumps(
        {"name": "Custom Contact", "ip": "10.0.0.2", "port": 60717, "public_key_b64": "cHVi"}
    ).encode())
    conn.execute("INSERT INTO contacts (fingerprint, ip, encrypted_blob) VALUES (?, ?, ?)", (fp, "10.0.0.2", blob))
    conn.commit()
    conn.close()

    store = migration.create_storage_with_migration(key, db_path=str(custom))
    try:
        contact = store.get_contact(fp)
        assert contact is not None and contact[1] == "Custom Contact"
    finally:
        store.close()
    assert not default_db.exists()
