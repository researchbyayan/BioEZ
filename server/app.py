"""BioEZ Hugging Face server: auth, encrypted API keys, limits, health, and remote chat.

Security rules:
- Never holds a shared AI key; users bring their own keys.
- Never logs request bodies, API keys, bearer tokens, or DATABASE_URL.
- Encrypts user keys with AES-256-GCM, a fresh 12-byte random IV per write,
  and AAD = "{user_id}|{slot}|{provider}".
"""
from __future__ import annotations

import base64
import collections
import datetime as dt
import io
import json
import logging
import os
import re
import time
from typing import Any, Callable
from urllib.parse import urlparse

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

UUID_RE = re.compile(r"^[a-f0-9-]{36}$")
PROVIDER_RE = re.compile(r"^[a-z0-9_-]{2,40}$")
ALLOWED_SLOTS = {"chat", "vision"}
MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_IMAGE_EDGE = 1600
JWKS_TTL_SECONDS = 600  # 10 minutes
RATE_PER_MINUTE = 10
RATE_PER_DAY = 200
NONCE_BYTES = 12


class _RedactAuthFilter(logging.Filter):
    _bearer = re.compile(r"(Bearer\s+)\S+", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            if "authorization" in msg.lower() or "bearer " in msg.lower():
                record.msg = self._bearer.sub(r"\1[REDACTED]", msg)
                record.args = ()
        except Exception:
            pass
        return True


logger = logging.getLogger("bioez.server")
logger.addFilter(_RedactAuthFilter())


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def load_encryption_secret(raw: str | None = None) -> bytes:
    value = raw if raw is not None else os.environ.get("KEY_ENCRYPTION_SECRET", "")
    if not value:
        raise RuntimeError("KEY_ENCRYPTION_SECRET is required.")
    key = base64.b64decode(value)
    if len(key) != 32:
        raise RuntimeError("KEY_ENCRYPTION_SECRET must decode to 32 bytes (AES-256).")
    return key


def encrypt_key(secret: bytes, user_id: str, slot: str, provider: str, api_key: str) -> tuple[bytes, bytes, str]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    iv = os.urandom(NONCE_BYTES)
    aad = f"{user_id}|{slot}|{provider}".encode("utf-8")
    ciphertext = AESGCM(secret).encrypt(iv, api_key.encode("utf-8"), aad)
    last4 = api_key[-4:] if len(api_key) >= 4 else api_key
    return iv, ciphertext, last4


def decrypt_key(secret: bytes, user_id: str, slot: str, provider: str, iv: bytes, ciphertext: bytes) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aad = f"{user_id}|{slot}|{provider}".encode("utf-8")
    plaintext = AESGCM(secret).decrypt(iv, ciphertext, aad)
    return plaintext.decode("utf-8")


def _resize_image_b64(data_b64: str) -> str:
    from PIL import Image

    raw = base64.b64decode(data_b64)
    with Image.open(io.BytesIO(raw)) as img:
        img.load()
        if max(img.size) > MAX_IMAGE_EDGE:
            img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if "A" in img.mode else "RGB")
        out = io.BytesIO()
        img.save(out, format="WEBP", quality=85, method=4)
        return base64.b64encode(out.getvalue()).decode("ascii")


class _JWKSVerifier:
    def __init__(self, issuer_base_url: str, fetcher: Callable[[], dict[str, Any]] | None = None):
        self.base_url = issuer_base_url.rstrip("/")
        parsed = urlparse(self.base_url)
        self.issuer_origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
        self.jwks_url = f"{self.base_url}/.well-known/jwks.json"
        self._fetcher = fetcher
        self._keys: list[dict[str, Any]] = []
        self._fetched_at: float = 0.0

    async def _get_keys(self, force: bool = False) -> list[dict[str, Any]]:
        if not force and self._keys and (time.monotonic() - self._fetched_at) < JWKS_TTL_SECONDS:
            return self._keys
        if self._fetcher is not None:
            data = self._fetcher()
        else:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                res = await client.get(self.jwks_url, headers={"Cache-Control": "no-store"})
                res.raise_for_status()
                data = res.json()
        keys = data.get("keys")
        if not isinstance(keys, list):
            raise HTTPException(401, "Invalid JWKS.")
        self._keys = keys
        self._fetched_at = time.monotonic()
        return self._keys

    async def verify(self, token: str) -> str:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        parts = token.split(".")
        if len(parts) != 3:
            raise HTTPException(401, "Invalid token.")
        try:
            header = json.loads(_b64url_decode(parts[0]))
            claims = json.loads(_b64url_decode(parts[1]))
            signature = _b64url_decode(parts[2])
        except Exception as exc:
            raise HTTPException(401, "Malformed token.") from exc

        if header.get("alg") != "EdDSA":
            raise HTTPException(401, "Unsupported token algorithm.")
        kid = header.get("kid")
        keys = await self._get_keys(force=False)
        jwk = next((k for k in keys if k.get("kid") == kid and k.get("crv") == "Ed25519"), None)
        if not jwk:
            keys = await self._get_keys(force=True)
            jwk = next((k for k in keys if k.get("kid") == kid and k.get("crv") == "Ed25519"), None)
        if not jwk or not isinstance(jwk.get("x"), str):
            raise HTTPException(401, "Unknown signing key.")

        try:
            pub = Ed25519PublicKey.from_public_bytes(_b64url_decode(jwk["x"]))
            pub.verify(signature, f"{parts[0]}.{parts[1]}".encode("ascii"))
        except (InvalidSignature, ValueError) as exc:
            raise HTTPException(401, "Invalid token signature.") from exc

        sub = claims.get("sub")
        exp = claims.get("exp")
        iss = claims.get("iss")
        if not isinstance(sub, str) or not UUID_RE.match(sub):
            raise HTTPException(401, "Invalid subject.")
        if not isinstance(exp, (int, float)) or exp <= time.time():
            raise HTTPException(401, "Session expired.")
        if iss and self.issuer_origin and iss not in (self.issuer_origin, self.base_url):
            raise HTTPException(401, "Invalid issuer.")
        return sub


class _MinuteLimiter:
    def __init__(self, limit: int = RATE_PER_MINUTE, window: float = 60.0):
        self.limit = limit
        self.window = window
        self._hits: dict[str, collections.deque[float]] = {}

    def check(self, user_id: str) -> None:
        now = time.monotonic()
        dq = self._hits.setdefault(user_id, collections.deque())
        while dq and (now - dq[0]) >= self.window:
            dq.popleft()
        if len(dq) >= self.limit:
            retry_after = max(1, int(self.window - (now - dq[0])) + 1)
            raise HTTPException(429, "Too many requests. Please slow down.", headers={"Retry-After": str(retry_after)})
        dq.append(now)


class PostgresStore:
    def __init__(self, database_url: str):
        self.database_url = database_url
        self._pool = None

    async def pool(self):
        if self._pool is None:
            import asyncpg

            self._pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=4)
        return self._pool

    async def close(self):
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def put_key(self, user_id: str, slot: str, provider: str, iv: bytes, ciphertext: bytes, last4: str) -> None:
        p = await self.pool()
        await p.execute(
            """
            INSERT INTO shared.api_keys (user_id, slot, provider, iv, ciphertext, last4, updated_at)
            VALUES ($1, $2, $3, $4, $5, $6, NOW())
            ON CONFLICT (user_id, slot, provider)
            DO UPDATE SET iv = EXCLUDED.iv, ciphertext = EXCLUDED.ciphertext, last4 = EXCLUDED.last4, updated_at = NOW()
            """,
            user_id,
            slot,
            provider,
            iv,
            ciphertext,
            last4,
        )

    async def list_keys(self, user_id: str) -> list[dict[str, Any]]:
        p = await self.pool()
        rows = await p.fetch(
            "SELECT slot, provider, last4, updated_at FROM shared.api_keys WHERE user_id = $1 ORDER BY slot, provider",
            user_id,
        )
        return [
            {
                "slot": r["slot"],
                "provider": r["provider"],
                "last4": r["last4"],
                "updated_at": r["updated_at"].isoformat(),
            }
            for r in rows
        ]

    async def get_key(self, user_id: str, slot: str, provider: str) -> tuple[bytes, bytes] | None:
        p = await self.pool()
        row = await p.fetchrow(
            "SELECT iv, ciphertext FROM shared.api_keys WHERE user_id = $1 AND slot = $2 AND provider = $3",
            user_id,
            slot,
            provider,
        )
        return (bytes(row["iv"]), bytes(row["ciphertext"])) if row else None

    async def delete_key(self, user_id: str, slot: str, provider: str) -> bool:
        p = await self.pool()
        status = await p.execute(
            "DELETE FROM shared.api_keys WHERE user_id = $1 AND slot = $2 AND provider = $3",
            user_id,
            slot,
            provider,
        )
        return status.endswith("1")

    async def delete_account_keys(self, user_id: str) -> int:
        p = await self.pool()
        status = await p.execute("DELETE FROM shared.api_keys WHERE user_id = $1", user_id)
        try:
            return int(status.split()[-1])
        except (ValueError, IndexError):
            return 0

    async def bump_daily_usage(self, user_id: str, limit: int = RATE_PER_DAY) -> None:
        today = dt.datetime.now(dt.timezone.utc).date()
        p = await self.pool()
        row = await p.fetchrow(
            """
            INSERT INTO shared.usage (user_id, day, count)
            VALUES ($1, $2, 1)
            ON CONFLICT (user_id, day)
            DO UPDATE SET count = shared.usage.count + 1
            RETURNING count
            """,
            user_id,
            today,
        )
        if row and row["count"] > limit:
            raise HTTPException(429, "Daily limit reached. Try again tomorrow.", headers={"Retry-After": "3600"})


class KeyBody(BaseModel):
    api_key: str = Field(min_length=1, max_length=512)


class ChatRequest(BaseModel):
    provider: str
    model: str
    endpoint: str | None = None
    text: str = Field(default="", max_length=12000)
    images: list[dict[str, Any]] = Field(default_factory=list, max_length=4)
    level: str = "undergraduate"
    response_style: str = "balanced"


def _validate_slot_provider(slot: str, provider: str) -> None:
    if slot not in ALLOWED_SLOTS:
        raise HTTPException(400, "Invalid key slot.")
    if not PROVIDER_RE.match(provider):
        raise HTTPException(400, "Invalid provider name.")


def create_app(
    *,
    store: Any | None = None,
    secret_bytes: bytes | None = None,
    neon_auth_base_url: str | None = None,
    jwks_fetcher: Callable[[], dict[str, Any]] | None = None,
    minute_limit: int = RATE_PER_MINUTE,
    daily_limit: int = RATE_PER_DAY,
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # Allow no browser origins until the owner specifies allowed origins.
    app.add_middleware(CORSMiddleware, allow_origins=[], allow_methods=["GET", "PUT", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    auth_base = neon_auth_base_url or os.environ.get("NEON_AUTH_BASE_URL", "")
    verifier = _JWKSVerifier(auth_base, fetcher=jwks_fetcher)
    limiter = _MinuteLimiter(limit=minute_limit)
    active_store = store
    if active_store is None:
        db_url = os.environ.get("DATABASE_URL", "")
        if db_url:
            active_store = PostgresStore(db_url)

    def get_secret() -> bytes:
        nonlocal secret_bytes
        if secret_bytes is None:
            secret_bytes = load_encryption_secret()
        return secret_bytes

    def require_store():
        if active_store is None:
            raise HTTPException(503, "Database is not configured.")
        return active_store

    @app.middleware("http")
    async def limit_body_size(request: Request, call_next):
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return JSONResponse({"detail": "Request too large (max 8 MB)."}, status_code=413)
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)
        return await call_next(request)

    async def current_user(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        match = re.match(r"^Bearer\s+(\S+)$", auth, re.IGNORECASE)
        if not match:
            raise HTTPException(401, "Sign in required.")
        user_id = await verifier.verify(match.group(1))
        limiter.check(user_id)
        if active_store is not None:
            await active_store.bump_daily_usage(user_id, limit=daily_limit)
        return user_id

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.put("/keys/{slot}/{provider}")
    async def put_key(slot: str, provider: str, body: KeyBody, user_id: str = Depends(current_user)):
        _validate_slot_provider(slot, provider)
        db = require_store()
        api_key = body.api_key.strip()
        if not api_key:
            raise HTTPException(400, "API key cannot be empty.")
        iv, ciphertext, last4 = encrypt_key(get_secret(), user_id, slot, provider, api_key)
        await db.put_key(user_id, slot, provider, iv, ciphertext, last4)
        return {"ok": True, "slot": slot, "provider": provider, "last4": last4}

    @app.get("/keys")
    async def list_keys(user_id: str = Depends(current_user)):
        db = require_store()
        return await db.list_keys(user_id)

    @app.get("/keys/{slot}/{provider}/reveal")
    async def reveal_key(slot: str, provider: str, user_id: str = Depends(current_user)):
        _validate_slot_provider(slot, provider)
        db = require_store()
        row = await db.get_key(user_id, slot, provider)
        if not row:
            raise HTTPException(404, "Key not found.")
        api_key = decrypt_key(get_secret(), user_id, slot, provider, row[0], row[1])
        return JSONResponse({"api_key": api_key}, headers={"Cache-Control": "no-store"})

    @app.delete("/keys/{slot}/{provider}")
    async def delete_key(slot: str, provider: str, user_id: str = Depends(current_user)):
        _validate_slot_provider(slot, provider)
        db = require_store()
        removed = await db.delete_key(user_id, slot, provider)
        if not removed:
            raise HTTPException(404, "Key not found.")
        return Response(status_code=204)

    @app.delete("/account/keys")
    async def delete_account_keys(user_id: str = Depends(current_user)):
        db = require_store()
        await db.delete_account_keys(user_id)
        return Response(status_code=204)

    @app.post("/chat")
    async def chat(body: ChatRequest, user_id: str = Depends(current_user)):
        _validate_slot_provider("chat", body.provider)
        db = require_store()
        row = await db.get_key(user_id, "chat", body.provider)
        if not row:
            raise HTTPException(404, "No saved API key for this provider.")
        api_key = decrypt_key(get_secret(), user_id, "chat", body.provider, row[0], row[1])

        processed_images = []
        for img in body.images:
            data = img.get("data")
            if isinstance(data, str) and data:
                processed_images.append({
                    "name": str(img.get("name") or "image.webp"),
                    "mime": "image/webp",
                    "data": _resize_image_b64(data),
                })

        async def event_stream():
            from bioez.models import Config
            from bioez.providers import Provider

            try:
                cfg = Config(provider=body.provider, model=body.model, endpoint=body.endpoint)
                provider = Provider(cfg, api_key)
                yield json.dumps({"type": "start"}) + "\n"
                async for event in provider.stream(body.text, [], images=processed_images, level=body.level, response_style=body.response_style):
                    yield json.dumps(event) + "\n"
                yield json.dumps({"type": "done"}) + "\n"
            except Exception as exc:
                yield json.dumps({"type": "error", "message": str(exc)[:240]}) + "\n"
            finally:
                yield json.dumps({"type": "finished"}) + "\n"

        return StreamingResponse(event_stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    return app


app = create_app()
