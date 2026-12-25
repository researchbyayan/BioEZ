import base64
import datetime as dt
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

cryptography = pytest.importorskip("cryptography")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from server.app import create_app, decrypt_key, encrypt_key

ISSUER = "https://auth.example.test/neondb/auth"
USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"


class FakeStore:
    def __init__(self):
        self.keys = {}
        self.usage = {}

    async def put_key(self, user_id, slot, provider, iv, ciphertext, last4):
        self.keys[(user_id, slot, provider)] = (iv, ciphertext, last4, dt.datetime.now(dt.timezone.utc).isoformat())

    async def list_keys(self, user_id):
        return [
            {"slot": s, "provider": p, "last4": v[2], "updated_at": v[3]}
            for (u, s, p), v in self.keys.items()
            if u == user_id
        ]

    async def get_key(self, user_id, slot, provider):
        row = self.keys.get((user_id, slot, provider))
        return (row[0], row[1]) if row else None

    async def delete_key(self, user_id, slot, provider):
        return self.keys.pop((user_id, slot, provider), None) is not None

    async def delete_account_keys(self, user_id):
        removed = [k for k in self.keys if k[0] == user_id]
        for k in removed:
            del self.keys[k]
        return len(removed)

    async def bump_daily_usage(self, user_id, limit=200):
        from fastapi import HTTPException

        today = dt.datetime.now(dt.timezone.utc).date()
        k = (user_id, today)
        self.usage[k] = self.usage.get(k, 0) + 1
        if self.usage[k] > limit:
            raise HTTPException(429, "Daily limit reached.", headers={"Retry-After": "3600"})


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _make_auth():
    priv = Ed25519PrivateKey.generate()
    pub_raw = priv.public_key().public_bytes_raw()
    jwks = {"keys": [{"kty": "OKP", "crv": "Ed25519", "kid": "test-kid", "x": _b64url(pub_raw)}]}

    def make_token(sub: str, exp_offset: int = 3600) -> str:
        header = _b64url(json.dumps({"alg": "EdDSA", "kid": "test-kid"}).encode())
        payload = _b64url(json.dumps({"sub": sub, "iss": "https://auth.example.test", "exp": int(time.time()) + exp_offset}).encode())
        sig = _b64url(priv.sign(f"{header}.{payload}".encode("ascii")))
        return f"{header}.{payload}.{sig}"

    return jwks, make_token


def test_encryption_roundtrip_and_aad():
    secret = os.urandom(32)
    iv, ct, last4 = encrypt_key(secret, USER_A, "chat", "openai", "sk-test-secret-1234")
    assert len(iv) == 12
    assert last4 == "1234"
    assert decrypt_key(secret, USER_A, "chat", "openai", iv, ct) == "sk-test-secret-1234"
    with pytest.raises(Exception):
        decrypt_key(secret, USER_B, "chat", "openai", iv, ct)


def test_auth_keys_isolation_and_limits():
    jwks, make_token = _make_auth()
    store = FakeStore()
    secret = os.urandom(32)
    app = create_app(store=store, secret_bytes=secret, neon_auth_base_url=ISSUER, jwks_fetcher=lambda: jwks, minute_limit=10, daily_limit=200)
    client = TestClient(app)

    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/keys").status_code == 401
    assert client.get("/keys", headers={"Authorization": "Bearer invalid.token.here"}).status_code == 401

    tok_a = make_token(USER_A)
    tok_b = make_token(USER_B)
    put_res = client.put("/keys/chat/openai", headers={"Authorization": f"Bearer {tok_a}"}, json={"api_key": "sk-fake-demo-a1b2"})
    assert put_res.status_code == 200

    # /keys must never return a full key
    list_res = client.get("/keys", headers={"Authorization": f"Bearer {tok_a}"})
    assert list_res.status_code == 200
    assert list_res.json()[0]["last4"] == "a1b2"
    assert "sk-fake-demo-a1b2" not in list_res.text

    # Owner can reveal; another user gets 404
    assert client.get("/keys/chat/openai/reveal", headers={"Authorization": f"Bearer {tok_a}"}).json()["api_key"] == "sk-fake-demo-a1b2"
    assert client.get("/keys/chat/openai/reveal", headers={"Authorization": f"Bearer {tok_b}"}).status_code == 404

    # Delete account keys
    assert client.delete("/account/keys", headers={"Authorization": f"Bearer {tok_a}"}).status_code == 204
    assert client.get("/keys", headers={"Authorization": f"Bearer {tok_a}"}).json() == []


def test_rate_limit_returns_429_with_retry_after():
    jwks, make_token = _make_auth()
    store = FakeStore()
    app = create_app(store=store, secret_bytes=os.urandom(32), neon_auth_base_url=ISSUER, jwks_fetcher=lambda: jwks, minute_limit=2, daily_limit=200)
    client = TestClient(app)
    tok = make_token(USER_A)
    assert client.get("/keys", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    assert client.get("/keys", headers={"Authorization": f"Bearer {tok}"}).status_code == 200
    r = client.get("/keys", headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 429
    assert "retry-after" in {k.lower() for k in r.headers}


def test_delete_keys_bypasses_daily_limit_but_keeps_minute_limit():
    jwks, make_token = _make_auth()
    store = FakeStore()
    app = create_app(store=store, secret_bytes=os.urandom(32), neon_auth_base_url=ISSUER, jwks_fetcher=lambda: jwks, minute_limit=4, daily_limit=1)
    client = TestClient(app)
    tok = make_token(USER_A)
    headers = {"Authorization": f"Bearer {tok}"}
    assert client.put("/keys/chat/openai", headers=headers, json={"api_key": "sk-test-demo-1234"}).status_code == 200
    assert client.get("/keys", headers=headers).status_code == 429
    assert client.delete("/keys/chat/openai", headers=headers).status_code == 204
    assert client.delete("/account/keys", headers=headers).status_code == 204
    r = client.delete("/account/keys", headers=headers)
    assert r.status_code == 429


def test_chat_endpoint_validation_and_bad_image_400():
    jwks, make_token = _make_auth()
    store = FakeStore()
    app = create_app(store=store, secret_bytes=os.urandom(32), neon_auth_base_url=ISSUER, jwks_fetcher=lambda: jwks, minute_limit=10, daily_limit=200)
    client = TestClient(app)
    tok = make_token(USER_A)
    headers = {"Authorization": f"Bearer {tok}"}
    assert client.put("/keys/chat/compatible", headers=headers, json={"api_key": "sk-test-demo-1234"}).status_code == 200
    assert client.put("/keys/chat/openai", headers=headers, json={"api_key": "sk-test-demo-1234"}).status_code == 200
    assert client.post("/chat", headers=headers, json={"provider": "compatible", "model": "m", "endpoint": "http://127.0.0.1/v1", "text": "Hi"}).status_code == 400
    assert client.post("/chat", headers=headers, json={"provider": "compatible", "model": "m", "endpoint": "https://169.254.169.254/v1", "text": "Hi"}).status_code == 400
    assert client.post("/chat", headers=headers, json={"provider": "openai", "model": "gpt-4o-mini", "text": "Hi", "images": [{"data": "not-base64!"}]}).status_code == 400
