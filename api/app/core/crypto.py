"""Crypto-shredding: each customer's personal answers are locked with their own key.

Envelope encryption, all in this process (the database never sees a key or a plain
answer):

- Master key: DATA_MASTER_KEY, 32 random bytes, held only by the API. It locks
  ("wraps") every customer's data key. Versioned, so it can be rotated: the
  current one is DATA_MASTER_KEY_VERSION (default 1); older ones stay readable as
  DATA_MASTER_KEY_V<n> until scripts/rotate_master_key.py has re-wrapped every key.
- Data key: 32 random bytes per customer, created on their first submit, stored
  wrapped in user_keys (bound to the user id).
- Each assessment's personal part: locked with the customer's data key, bound to
  the assessment id and user id, so a locked blob only opens on its own row.

AES-256-GCM throughout, with a fresh 12-byte random nonce per lock. GCM refuses any
changed byte and any other binding (wrong row, user or key) with InvalidTag.

Deleting a customer's user_keys row ("erasing" them) makes every personal part of
theirs unreadable for good, while the rows themselves never change.
"""

import base64
import binascii
import os
import secrets
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
PERSONAL_SCHEME = "personal/v1"
WRAP_SCHEME = "user-key/v1"

__all__ = ["InvalidTag", "Keyring", "keyring_from_env", "new_data_key"]


def _decode_key(name: str, value: str) -> bytes:
    try:
        key = base64.b64decode(value.strip(), validate=True)
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != KEY_BYTES:
        raise RuntimeError(
            f"{name} must be 32 random bytes in base64 (`openssl rand -base64 32`)."
        )
    return key


@dataclass(frozen=True)
class Keyring:
    """The master keys: the current one, which wraps new data keys, and any older
    ones still needed to unwrap keys not yet re-wrapped."""

    current_version: int
    keys: dict[int, bytes]

    def __post_init__(self) -> None:
        if self.current_version not in self.keys:
            raise RuntimeError("The current master key version has no key.")

    def wrap(self, user_id: str, data_key: bytes) -> tuple[bytes, int]:
        """The data key locked with the current master key: (wrapped, version)."""
        nonce = secrets.token_bytes(NONCE_BYTES)
        aad = f"{WRAP_SCHEME}|{user_id}".encode()
        wrapped = nonce + AESGCM(self.keys[self.current_version]).encrypt(nonce, data_key, aad)
        return wrapped, self.current_version

    def unwrap(self, user_id: str, wrapped: bytes, version: int) -> bytes:
        """The data key; raises InvalidTag if it isn't this user's or was changed, and
        KeyError if that master key version isn't configured."""
        aad = f"{WRAP_SCHEME}|{user_id}".encode()
        return AESGCM(self.keys[version]).decrypt(wrapped[:NONCE_BYTES], wrapped[NONCE_BYTES:], aad)


def keyring_from_env(env: dict[str, str] | os._Environ = os.environ) -> Keyring:
    current = env.get("DATA_MASTER_KEY", "")
    if not current:
        raise RuntimeError(
            "DATA_MASTER_KEY must be set: 32 random bytes in base64 (`openssl rand -base64 32`). "
            "It locks every customer's answers; keep it outside the database and its backups."
        )
    try:
        version = int(env.get("DATA_MASTER_KEY_VERSION", "1"))
    except ValueError:
        raise RuntimeError("DATA_MASTER_KEY_VERSION must be a whole number.") from None
    keys = {version: _decode_key("DATA_MASTER_KEY", current)}
    for name, value in env.items():
        if name.startswith("DATA_MASTER_KEY_V") and name[len("DATA_MASTER_KEY_V"):].isdigit():
            old = int(name[len("DATA_MASTER_KEY_V"):])
            if old != version:
                keys[old] = _decode_key(name, value)
    return Keyring(version, keys)


def new_data_key() -> bytes:
    return secrets.token_bytes(KEY_BYTES)


def _personal_aad(assessment_id: str, user_id: str) -> bytes:
    return f"{PERSONAL_SCHEME}|{assessment_id}|{user_id}".encode()


def lock(data_key: bytes, assessment_id: str, user_id: str, plaintext: bytes) -> bytes:
    """The personal part, locked to its row: nonce + ciphertext + tag."""
    nonce = secrets.token_bytes(NONCE_BYTES)
    return nonce + AESGCM(data_key).encrypt(nonce, plaintext, _personal_aad(assessment_id, user_id))


def unlock(data_key: bytes, assessment_id: str, user_id: str, locked: bytes) -> bytes:
    """Raises InvalidTag for the wrong key, row or user, or any changed byte."""
    return AESGCM(data_key).decrypt(
        locked[:NONCE_BYTES], locked[NONCE_BYTES:], _personal_aad(assessment_id, user_id)
    )
