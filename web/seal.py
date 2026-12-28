"""Encrypts what a browser keeps for BioEZ, so only this server can read it and nobody can change it."""
from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class Seal:
    def __init__(self, secret: str):
        if len(secret) < 32:
            raise RuntimeError('Set BIOEZ_WEB_SECRET to 32 or more random characters.')
        self.box = AESGCM(hashlib.sha256(b'bioez-web\n' + secret.encode()).digest())

    def close(self, purpose: str, value) -> str:
        """`purpose` must match when it is opened again, so one kind of value can never stand in for another."""
        nonce = os.urandom(12)
        return base64.urlsafe_b64encode(nonce + self.box.encrypt(nonce, json.dumps(value).encode(), purpose.encode())).decode().rstrip('=')

    def open(self, purpose: str, text) -> dict:
        try:
            raw = base64.urlsafe_b64decode((text or '') + '=' * (-len(text or '') % 4))
            return json.loads(self.box.decrypt(raw[:12], raw[12:], purpose.encode()))
        except (ValueError, InvalidTag):
            return {}
