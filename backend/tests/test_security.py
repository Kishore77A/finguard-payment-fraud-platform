import uuid

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_roundtrip():
    hashed = hash_password("correct horse battery")
    assert hashed != "correct horse battery"
    assert hashed.startswith("$argon2")
    assert verify_password("correct horse battery", hashed)
    assert not verify_password("wrong password", hashed)


def test_token_roundtrip():
    user_id = uuid.uuid4()
    payload = decode_access_token(create_access_token(user_id, "CUSTOMER"))
    assert payload["sub"] == str(user_id)
    assert payload["role"] == "CUSTOMER"
