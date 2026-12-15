from __future__ import annotations

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class SettingsCipher:
    def __init__(self, admin_token: str) -> None:
        if not admin_token:
            raise ValueError("admin token is required for settings encryption")
        key = hashlib.sha256(
            b"luanti-timebox-mqtt-settings-v1\x00" + admin_token.encode("utf-8")
        ).digest()
        self._aead = AESGCM(key)

    def encrypt(self, plaintext: str) -> str:
        nonce = os.urandom(12)
        encrypted = self._aead.encrypt(nonce, plaintext.encode("utf-8"), None)
        return base64.b64encode(nonce + encrypted).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            raw = base64.b64decode(token, validate=True)
            if len(raw) < 13:
                raise ValueError("invalid ciphertext")
            return self._aead.decrypt(raw[:12], raw[12:], None).decode("utf-8")
        except (InvalidTag, ValueError, UnicodeDecodeError) as exc:
            raise ValueError("could not decrypt MQTT settings password") from exc
