from timeboxd.passwords import hash_password, verify_password


def test_hash_and_verify_password():
    encoded = hash_password("correct horse battery")
    assert encoded.startswith("pbkdf2-sha256$600000$")
    assert verify_password(encoded, "correct horse battery")
    assert not verify_password(encoded, "wrong password")


def test_hash_uses_unique_salt():
    first = hash_password("same password", iterations=10_000)
    second = hash_password("same password", iterations=10_000)
    assert first != second
    assert verify_password(first, "same password")
    assert verify_password(second, "same password")


def test_malformed_hash_is_rejected():
    for encoded in ("", "pbkdf2-sha256$1$bad$bad", "not-a-hash", "md5$1$a$b"):
        assert not verify_password(encoded, "password")
