from __future__ import annotations

import base64
import hashlib
import secrets

SCHEME = "pbkdf2-sha256"
ITERATIONS = 600_000
SALT_LENGTH = 16
KEY_LENGTH = 32


def _b64encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    padded = value + "=" * (-len(value) % 4)
    return base64.b64decode(padded, validate=True)


def hash_password(password: str, iterations: int = ITERATIONS) -> str:
    salt = secrets.token_bytes(SALT_LENGTH)
    key = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, KEY_LENGTH
    )
    return (
        f"{SCHEME}${iterations}${_b64encode(salt)}${_b64encode(key)}"
    )


def verify_password(encoded: str, password: str) -> bool:
    try:
        parts = encoded.split("$")
        if len(parts) != 4 or parts[0] != SCHEME:
            return False
        iterations = int(parts[1])
        if iterations < 10_000 or iterations > 2_000_000:
            return False
        salt = _b64decode(parts[2])
        expected = _b64decode(parts[3])
        if len(salt) < 8 or len(salt) > 64:
            return False
        if len(expected) < 16 or len(expected) > 128:
            return False
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, iterations, len(expected)
        )
        return secrets.compare_digest(actual, expected)
    except Exception:
        return False
