"""Sealing provider tokens with AES-256-GCM and a row-bound AAD (0111)."""

import base64
from uuid import uuid4

import pytest
from flowpilot_api.token_crypto import Sealed, TokenKeys, TokenUnreadable, token_aad


def key_text(byte: int, length: int = 32) -> str:
    return base64.urlsafe_b64encode(bytes([byte]) * length).decode().rstrip("=")


K1 = f"k1:{key_text(1)}"
K2 = f"k2:{key_text(2)}"
TOKEN = "1//synthetic-refresh-token-value"


def aad(connection=None, user=None):
    return token_aad(connection or uuid4(), user or uuid4(), "gmail")


def test_round_trip_and_ciphertext_hides_the_token():
    keys = TokenKeys.parse(K1)
    binding = aad()
    sealed = keys.seal(TOKEN, binding)
    assert sealed.key_id == "k1" and len(sealed.nonce) == 12
    assert TOKEN.encode() not in sealed.ciphertext
    assert keys.unseal(sealed, binding) == TOKEN
    # A fresh nonce each time: the same token never seals to the same bytes.
    assert keys.seal(TOKEN, binding).ciphertext != sealed.ciphertext


def test_tampering_and_moving_a_ciphertext_to_another_row_are_refused():
    keys = TokenKeys.parse(K1)
    connection, user = uuid4(), uuid4()
    sealed = keys.seal(TOKEN, aad(connection, user))
    flipped = bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
    for broken, binding in (
        (Sealed("k1", sealed.nonce, flipped), aad(connection, user)),
        (Sealed("k1", bytes(12), sealed.ciphertext), aad(connection, user)),
        (Sealed("k1", sealed.nonce, sealed.ciphertext[:-1]), aad(connection, user)),
        (sealed, aad(uuid4(), user)),  # Copied to another connection row.
        (sealed, aad(connection, uuid4())),  # Or to another account.
        (sealed, token_aad(connection, user, "slack")),
        (Sealed("k9", sealed.nonce, sealed.ciphertext), aad(connection, user)),
        (Sealed("k1", sealed.nonce[:8], sealed.ciphertext), aad(connection, user)),
    ):
        with pytest.raises(TokenUnreadable):
            keys.unseal(broken, binding)


def test_rotation_seals_with_the_first_key_and_opens_with_any():
    binding = aad()
    old = TokenKeys.parse(K1).seal(TOKEN, binding)
    rotated = TokenKeys.parse(f"{K2},{K1}")
    assert rotated.active_id == "k2"
    assert rotated.unseal(old, binding) == TOKEN
    assert rotated.seal(TOKEN, binding).key_id == "k2"
    with pytest.raises(TokenUnreadable):
        TokenKeys.parse(K2).unseal(old, binding)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "k1",
        f"k1{key_text(1)}",
        f"K1:{key_text(1)}",
        f"k1:{key_text(1, 31)}",
        f"k1:{key_text(1, 33)}",
        f"k1:{key_text(1)}=",
        f"k1:{key_text(1)[:-1]}+",
        f"{K1},{K1}",
        f"{'a' * 17}:{key_text(1)}",
        ",".join(f"k{i}:{key_text(i)}" for i in range(9)),
    ],
)
def test_bad_key_settings_fail_without_echoing_the_key(raw):
    with pytest.raises(ValueError) as caught:
        TokenKeys.parse(raw)
    assert key_text(1) not in str(caught.value)


def test_environment_requires_keys_and_repr_hides_them():
    with pytest.raises(ValueError):
        TokenKeys.from_environment({})
    keys = TokenKeys.from_environment({"FLOWPILOT_TOKEN_KEYS": K1})
    assert key_text(1) not in repr(keys)
    sealed = keys.seal(TOKEN, aad())
    assert TOKEN not in repr(sealed) and "ciphertext" not in repr(sealed)


def test_empty_or_oversized_tokens_are_not_sealed():
    keys = TokenKeys.parse(K1)
    for token in ("", "x" * 2049):
        with pytest.raises(ValueError):
            keys.seal(token, aad())


def test_one_key_under_two_ids_is_refused_without_showing_it():
    with pytest.raises(ValueError, match="same key under two IDs") as caught:
        TokenKeys.parse("k2:" + "A" * 43 + ",k1:" + "A" * 43)
    assert "AAAA" not in str(caught.value)
