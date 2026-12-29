# Copyright the Redoubt contributors.
# SPDX-License-Identifier: AGPL-3.0-only

"""
Identity management module for Redoubt
"""

import getpass
import os

from cryptography.exceptions import InvalidTag

from . import crypto, migration, secure_memory
from . import logger as logger_mod

logger = logger_mod.get_logger(__name__)


## Identity paths

IDENTITY_DIR = os.path.join(os.path.expanduser("~"), ".redoubt")
IDENTITY_FILE = os.path.join(IDENTITY_DIR, "identity.enc")


## Identity class


class Identity:
    def __init__(self, private_key, vault_key: bytes):
        self.private_key = private_key
        self.public_key = private_key.public_key()
        self.public_key_raw = crypto.public_key_to_raw(self.public_key)
        self.fingerprint = crypto.fingerprint_of(self.public_key_raw)
        self._vault_key_buf = secure_memory.SecureBuffer(vault_key)

    @property
    def vault_key(self) -> bytes:
        """Immutable copy for storage.py/crypto.vault_encrypt/decrypt"""
        return bytes(self._vault_key_buf.view())

    @property
    def name_short_fp(self) -> str:
        """Return shortened fingerprint (can be logged, as only part of the entire sha256)"""
        return self.fingerprint[:16]

    def wipe(self):
        """Call when closing the app: zeroes the mlocked vault key"""
        self._vault_key_buf.zero()


## Identity creation and loading


def _ensure_dir():
    """Ensures the existence of the identity/storage folder exists (~/.redoubt)"""
    os.makedirs(IDENTITY_DIR, mode=0o700, exist_ok=True)
    try:
        os.chmod(IDENTITY_DIR, 0o700)
    except OSError:
        pass  # best-effort on exotic filesystems, where chmod may be unsupported


def identity_exists() -> bool:
    """Checks for any identity in the folder"""
    return os.path.exists(IDENTITY_FILE)


def create_identity(vault_passphrase: str) -> Identity:
    """Creates identity if no other identity is found. Takes a passphrase and generates Priv/Pub X25519 key pair"""
    if identity_exists():
        raise FileExistsError(f"Identity already exists: {IDENTITY_FILE}")
    _ensure_dir()
    # Generate private key
    priv = crypto.generate_x25519_keypair()
    raw_priv = bytearray(crypto.private_key_to_raw(priv))

    salt = os.urandom(16)
    # Generate master vault key from password
    master_vault_key = crypto.derive_vault_key(vault_passphrase, salt)
    # Derive identity-specific subkey for identity.enc encryption
    identity_vault_key = crypto.derive_subkey(master_vault_key, crypto.VAULT_KEY_IDENTITY_LABEL)
    encrypted = crypto.vault_encrypt(identity_vault_key, bytes(raw_priv))
    secure_memory.zero_bytearray(raw_priv)  # zeroing of raw_private key

    # Atomic write: write to a private temp file in the same directory, then replace.
    tmp_file = IDENTITY_FILE + ".tmp"
    try:
        fd = os.open(tmp_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            try:
                os.chmod(tmp_file, 0o600)
            except OSError:
                pass  # best-effort on Windows, where chmod has limited effect
            f.write(salt + encrypted)
        os.replace(tmp_file, IDENTITY_FILE)
    except BaseException:
        try:
            if os.path.exists(tmp_file):
                os.unlink(tmp_file)
        except OSError:
            pass
        raise

    return Identity(priv, master_vault_key)


def load_identity(vault_passphrase: str) -> Identity:
    """Loads identity from previously created file, migrating if needed."""
    return migration.load_identity_with_migration(vault_passphrase)


def load_or_create_identity_interactive() -> Identity:
    """Interactive create/load identity from CLI"""
    if identity_exists():
        pw = getpass.getpass("Vault passphrase (unlocks local identity): ")
        try:
            return load_identity(pw)
        except InvalidTag:  # Specific exception, either passphrase is wrong or the identity was corrupted
            print("Wrong passphrase (or corrupted identity file)")
            raise SystemExit(1) from None
        except (
            OSError,
            ValueError,
        ) as e:  # Other exceptions (permission denied, full disk...)
            logger.exception(
                "System Error loading identity (not a wrong password or corrupted file). "
                "Could be wrong permissions, full disk or other issues)"
            )
            print(
                "System Error loading identity (not a wrong password or corrupted file). "
                f"Could be wrong permissions, full disk or other issues): {e}"
            )
            raise SystemExit(1) from e
    else:
        print("No identity found. Creating a new one...")
        pw1 = getpass.getpass(
            "Choose a passphrase (protects the identity and the contacts/messages database, minimum 8 characters): "
        )
        pw2 = getpass.getpass("Confirm passphrase: ")
        if pw1 != pw2:
            print("Passphrases do not match. ABORTING!")
            raise SystemExit(1)
        if len(pw1) < 8:
            print("Short passphrase, security risk. ABORTING!")
            raise SystemExit(1)
        return create_identity(pw1)
