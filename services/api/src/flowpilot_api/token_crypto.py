"""Seal provider OAuth tokens with AES-256-GCM before they reach the database (0111).

Keys come from ``FLOWPILOT_TOKEN_KEYS`` as ``id:base64url[,id:base64url...]``. The
first key seals new tokens; every listed key can open old ones. Removing a key makes
the tokens it sealed unreadable, so first move them to another key with
``python -m flowpilot_api.reseal_tokens`` (0115).
The additional authenticated data binds a ciphertext to its own connection row and
account, so a ciphertext copied to another row cannot be opened there.
"""

import base64
import binascii
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ENVIRONMENT_NAME = "FLOWPILOT_TOKEN_KEYS"
_KEY_ID = re.compile(r"[a-z0-9]{1,16}")
_KEY_TEXT = re.compile(r"[A-Za-z0-9_-]{43}")
NONCE_BYTES = 12
MAX_KEYS = 8
MAX_TOKEN_CHARS = 2048


class TokenUnreadable(Exception):
    """An unknown key ID, a wrong key, or a ciphertext altered or moved to another row."""


@dataclass(frozen=True)
class Sealed:
    key_id: str
    nonce: bytes = field(repr=False)
    ciphertext: bytes = field(repr=False)


def token_aad(connection_id: UUID, user_id: UUID, provider: str) -> bytes:
    return (
        b"flowpilot/provider-token/v1|"
        + connection_id.bytes
        + user_id.bytes
        + b"|"
        + provider.encode("ascii")
    )


@dataclass(frozen=True)
class TokenKeys:
    keys: tuple[tuple[str, bytes], ...] = field(repr=False)

    def __post_init__(self):
        ids = [key_id for key_id, _ in self.keys]
        if not 1 <= len(ids) <= MAX_KEYS or len(set(ids)) != len(ids):
            raise ValueError(f"Set {ENVIRONMENT_NAME} to 1 to {MAX_KEYS} keys with unique IDs")
        for key_id, key in self.keys:
            if not _KEY_ID.fullmatch(key_id) or len(key) != 32:
                raise ValueError(f"Each {ENVIRONMENT_NAME} entry needs an ID and a 32-byte key")
        if len({key for _, key in self.keys}) != len(self.keys):
            raise ValueError(f"{ENVIRONMENT_NAME} lists the same key under two IDs")

    @classmethod
    def parse(cls, raw: str) -> "TokenKeys":
        keys = []
        for entry in raw.split(","):
            key_id, separator, encoded = entry.strip().partition(":")
            if not separator or not _KEY_ID.fullmatch(key_id) or not _KEY_TEXT.fullmatch(encoded):
                raise ValueError(
                    f"Each {ENVIRONMENT_NAME} entry must be id:key, with a 43-character"
                    " base64url key"
                )
            try:
                key = base64.urlsafe_b64decode(encoded + "=")
            except (binascii.Error, ValueError) as exc:
                raise ValueError(f"A {ENVIRONMENT_NAME} key is not valid base64url") from exc
            keys.append((key_id, key))
        return cls(tuple(keys))

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "TokenKeys":
        env = os.environ if environ is None else environ
        raw = env.get(ENVIRONMENT_NAME, "")
        if not raw:
            raise ValueError(f"{ENVIRONMENT_NAME} is required to store provider tokens")
        return cls.parse(raw)

    @property
    def active_id(self) -> str:
        return self.keys[0][0]

    def seal(self, plaintext: str, aad: bytes) -> Sealed:
        if not plaintext or len(plaintext) > MAX_TOKEN_CHARS:
            raise ValueError("Token length out of range")
        key_id, key = self.keys[0]
        nonce = os.urandom(NONCE_BYTES)
        return Sealed(key_id, nonce, AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), aad))

    def unseal(self, sealed: Sealed, aad: bytes) -> str:
        key = dict(self.keys).get(sealed.key_id)
        if key is None or len(sealed.nonce) != NONCE_BYTES:
            raise TokenUnreadable
        try:
            return AESGCM(key).decrypt(sealed.nonce, sealed.ciphertext, aad).decode("utf-8")
        except (InvalidTag, UnicodeDecodeError, ValueError):
            raise TokenUnreadable from None
