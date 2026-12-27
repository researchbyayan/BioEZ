"""BioEZ Hugging Face server: auth, encrypted API keys, limits, health, and remote chat.

Security rules:
- Never holds a shared AI key; users bring their own keys.
- Never logs request bodies, API keys, bearer tokens, or DATABASE_URL.
- Encrypts user keys with AES-256-GCM, a fresh 12-byte random IV per write,
  and AAD = "{user_id}|{slot}|{provider}".
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import collections
from contextlib import asynccontextmanager
import datetime as dt
import inspect
import io
import ipaddress
import json
import logging
import os
import re
import time
from typing import Any, Callable, Literal
from urllib.parse import urlparse
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

UUID_RE = re.compile(r"^[a-f0-9-]{36}$")
PROVIDER_RE = re.compile(r"^[a-z0-9_-]{2,40}$")
NUMERIC_HOST_LABEL_RE = re.compile(r"^(?:0x[0-9a-f]+|[0-9]+)$")
ALLOWED_SLOTS = {"chat", "vision"}
MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MB
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB decoded per image
MAX_IMAGE_PIXELS = 24_000_000
MAX_IMAGE_DIM = 12_000
MAX_IMAGE_EDGE = 1600
MAX_RESPONSE_CHARS = 200_000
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
    # Stored unencrypted beside the ciphertext, so it may never be most of the key.
    last4 = api_key[-4:] if len(api_key) >= 12 else ''
    return iv, ciphertext, last4


def decrypt_key(secret: bytes, user_id: str, slot: str, provider: str, iv: bytes, ciphertext: bytes) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    aad = f"{user_id}|{slot}|{provider}".encode("utf-8")
    plaintext = AESGCM(secret).decrypt(iv, ciphertext, aad)
    return plaintext.decode("utf-8")


def _resize_image_b64(data_b64: str) -> str:
    from PIL import Image, UnidentifiedImageError

    if not isinstance(data_b64, str) or not data_b64:
        raise ValueError("Invalid image attachment.")
    max_b64_len = ((MAX_IMAGE_BYTES + 2) // 3) * 4 + 4
    if len(data_b64) > max_b64_len:
        raise ValueError("Image exceeds the 5 MB limit.")
    try:
        raw = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image data.") from exc
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds the 5 MB limit.")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            if img.format not in ("PNG", "JPEG", "WEBP"):
                raise ValueError("Unsupported image format. Use PNG, JPEG, or WebP.")
            width, height = img.size
            if (
                width <= 0
                or height <= 0
                or width * height > MAX_IMAGE_PIXELS
                or max(width, height) > MAX_IMAGE_DIM
            ):
                raise ValueError("Image is too large to process safely (max 24 megapixels).")
            img.load()
            if max(img.size) > MAX_IMAGE_EDGE:
                img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGBA" if "A" in img.mode else "RGB")
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=85, method=4)
            return base64.b64encode(out.getvalue()).decode("ascii")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError("Could not read the attached image.") from exc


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
        self._last_prune: float = 0.0

    def _prune(self, now: float) -> None:
        stale = []
        for uid, dq in self._hits.items():
            while dq and (now - dq[0]) >= self.window:
                dq.popleft()
            if not dq:
                stale.append(uid)
        for uid in stale:
            del self._hits[uid]
        self._last_prune = now

    def check(self, user_id: str) -> None:
        now = time.monotonic()
        if (now - self._last_prune) >= self.window or len(self._hits) > 1000:
            self._prune(now)
        dq = self._hits.get(user_id)
        if dq is not None:
            while dq and (now - dq[0]) >= self.window:
                dq.popleft()
            if not dq:
                del self._hits[user_id]
                dq = None
        if dq is not None and len(dq) >= self.limit:
            retry_after = max(1, int(self.window - (now - dq[0])) + 1)
            raise HTTPException(429, "Too many requests. Please slow down.", headers={"Retry-After": str(retry_after)})
        if dq is None:
            dq = collections.deque()
            self._hits[user_id] = dq
        dq.append(now)


class _BodyTooLarge(Exception):
    pass


class _BodySizeLimitMiddleware:
    def __init__(self, app, max_bytes: int | None = None):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.max_bytes if self.max_bytes is not None else MAX_BODY_BYTES
        headers = {k.lower(): v for k, v in scope.get("headers", ())}
        raw_length = headers.get(b"content-length")
        if raw_length is not None:
            try:
                length = int(raw_length.decode("ascii"))
            except (UnicodeDecodeError, ValueError):
                res = JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)
                await res(scope, receive, send)
                return
            if length < 0:
                res = JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)
                await res(scope, receive, send)
                return
            if length > limit:
                res = JSONResponse({"detail": "Request too large (max 8 MB)."}, status_code=413)
                await res(scope, receive, send)
                return

        received = 0
        response_started = False
        too_large = False

        async def limited_receive():
            nonlocal received, too_large
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                received += len(body)
                if received > limit:
                    too_large = True
                    raise _BodyTooLarge()
            return message

        async def tracked_send(message):
            nonlocal response_started
            if too_large and not response_started:
                return  # FastAPI turns a failed body read into a 400; the 413 below replaces it.
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _BodyTooLarge:
            pass
        if too_large and not response_started:
            res = JSONResponse({"detail": "Request too large (max 8 MB)."}, status_code=413)
            await res(scope, receive, send)


class PostgresStore:
    def __init__(self, database_url: str):
        self.database_url = database_url
        self._pool = None
        self._pool_lock = asyncio.Lock()

    async def pool(self):
        if self._pool is None:
            async with self._pool_lock:
                if self._pool is None:
                    import asyncpg

                    self._pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=4)
        return self._pool

    async def close(self):
        async with self._pool_lock:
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
    level: Literal["school", "undergraduate", "graduate"] = "undergraduate"
    response_style: Literal["balanced", "concise"] = "balanced"

    @field_validator("response_style", mode="before")
    @classmethod
    def legacy_response_style(cls, value):
        return "balanced" if value == "mechanism" else value

    @model_validator(mode="after")
    def has_content(self):
        if not self.text.strip() and not self.images:
            raise ValueError("Enter a question or attach an image.")
        return self


def _validate_slot_provider(slot: str, provider: str) -> None:
    if slot not in ALLOWED_SLOTS:
        raise HTTPException(400, "Invalid key slot.")
    if not PROVIDER_RE.match(provider):
        raise HTTPException(400, "Invalid provider name.")


def _validate_remote_endpoint(endpoint: str) -> None:
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower().rstrip(".")
    if (
        parsed.scheme != "https"
        or not host
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise HTTPException(400, "Endpoint must be an HTTPS URL without credentials or query parameters.")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise HTTPException(400, "Private or local endpoints are not allowed.")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if len(labels) < 2 or all(NUMERIC_HOST_LABEL_RE.match(label) for label in labels):
            raise HTTPException(400, "Private or local endpoints are not allowed.")
        return
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        raise HTTPException(400, "Private or local endpoints are not allowed.")


def _build_provider_config(body: ChatRequest) -> dict[str, Any]:
    from bioez.models import ProviderConfig

    if body.provider == "ollama":
        raise HTTPException(400, "Local Ollama is not available on the remote server.")
    try:
        cfg = ProviderConfig(
            provider=body.provider,
            model=body.model,
            endpoint=body.endpoint or "",
        )
    except ValidationError as exc:
        raise HTTPException(400, "Invalid provider configuration.") from exc
    if cfg.provider == "compatible" and not cfg.endpoint:
        raise HTTPException(400, "A compatible provider requires an HTTPS endpoint.")
    if cfg.endpoint:
        _validate_remote_endpoint(cfg.endpoint)
    return cfg.model_dump(exclude={"api_key"})


def create_app(
    *,
    store: Any | None = None,
    secret_bytes: bytes | None = None,
    neon_auth_base_url: str | None = None,
    jwks_fetcher: Callable[[], dict[str, Any]] | None = None,
    minute_limit: int = RATE_PER_MINUTE,
    daily_limit: int = RATE_PER_DAY,
    provider_factory: Callable[[dict[str, Any], str], Any] | None = None,
) -> FastAPI:
    auth_base = neon_auth_base_url or os.environ.get("NEON_AUTH_BASE_URL", "")
    verifier = _JWKSVerifier(auth_base, fetcher=jwks_fetcher)
    limiter = _MinuteLimiter(limit=minute_limit)
    active_store = store
    if active_store is None:
        db_url = os.environ.get("DATABASE_URL", "")
        if db_url:
            active_store = PostgresStore(db_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if active_store is not None and hasattr(active_store, "close"):
                result = active_store.close()
                if inspect.isawaitable(result):
                    await result

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(_BodySizeLimitMiddleware)
    # Allow no browser origins until the owner specifies allowed origins.
    app.add_middleware(CORSMiddleware, allow_origins=[], allow_methods=["GET", "PUT", "POST", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    def get_secret() -> bytes:
        nonlocal secret_bytes
        if secret_bytes is None:
            secret_bytes = load_encryption_secret()
        return secret_bytes

    def require_store():
        if active_store is None:
            raise HTTPException(503, "Database is not configured.")
        return active_store

    async def authenticated_user(request: Request) -> str:
        auth = request.headers.get("authorization", "")
        match = re.match(r"^Bearer\s+(\S+)$", auth, re.IGNORECASE)
        if not match:
            raise HTTPException(401, "Sign in required.")
        user_id = await verifier.verify(match.group(1))
        limiter.check(user_id)
        return user_id

    async def current_user(user_id: str = Depends(authenticated_user)) -> str:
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
    async def delete_key(slot: str, provider: str, user_id: str = Depends(authenticated_user)):
        _validate_slot_provider(slot, provider)
        db = require_store()
        removed = await db.delete_key(user_id, slot, provider)
        if not removed:
            raise HTTPException(404, "Key not found.")
        return Response(status_code=204)

    @app.delete("/account/keys")
    async def delete_account_keys(user_id: str = Depends(authenticated_user)):
        db = require_store()
        await db.delete_account_keys(user_id)
        return Response(status_code=204)

    @app.post("/chat")
    async def chat(body: ChatRequest, user_id: str = Depends(current_user)):
        _validate_slot_provider("chat", body.provider)
        cfg = _build_provider_config(body)
        db = require_store()
        row = await db.get_key(user_id, "chat", body.provider)
        if not row:
            raise HTTPException(404, "No saved API key for this provider.")
        api_key = decrypt_key(get_secret(), user_id, "chat", body.provider, row[0], row[1])

        processed_images = []
        for img in body.images:
            data = img.get("data") if isinstance(img, dict) else None
            if not isinstance(data, str) or not data:
                raise HTTPException(400, "Invalid image attachment.")
            try:
                resized = await asyncio.to_thread(_resize_image_b64, data)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            processed_images.append({
                "name": str(img.get("name") or "image.webp"),
                "mime": "image/webp",
                "data": resized,
            })

        messages = [{"role": "user", "content": {"text": body.text.strip(), "images": processed_images}}]

        async def event_stream():
            provider_error_types: tuple[type[BaseException], ...] = ()
            try:
                from bioez.answer_format import decode_answer, readable_fallback
                from bioez.answer_policy import move_references, prose as clean_prose
                from bioez.app import error_block
                from bioez.followups import suggest_followups
                from bioez.processing import ProcessingError, process_biology
                from bioez.providers import Provider, ProviderError, SYSTEM
                from bioez.styles import answer_system

                provider_error_types = (ProviderError, ProcessingError)
                factory = provider_factory or Provider
                provider = factory(cfg, api_key)
                system = answer_system(SYSTEM, body.response_style, body.level)

                yield json.dumps({"type": "start"}) + "\n"
                yield json.dumps({"type": "status", "message": "Generating your answer…"}) + "\n"

                chunks: list[str] = []
                size = 0
                async for chunk in provider.stream(messages, system=system):
                    size += len(chunk)
                    if size > MAX_RESPONSE_CHARS:
                        raise ProviderError("The answer exceeded the size limit. Try a narrower question.")
                    chunks.append(chunk)
                raw = "".join(chunks)

                yield json.dumps({"type": "status", "message": "Formatting your answer…"}) + "\n"
                try:
                    blocks, failed = await process_biology("answer", raw, timeout=60)
                except ProcessingError as exc:
                    prose = readable_fallback(raw)
                    blocks = ([{"id": str(uuid4()), "type": "markdown", "text": prose}] if prose else []) + [error_block(str(exc))]
                    failed = True
                if failed and all(block["type"] == "error" for block in blocks):
                    prose = readable_fallback(raw)
                    if prose:
                        blocks = [{"id": str(uuid4()), "type": "markdown", "text": prose}]
                blocks = move_references(clean_prose(blocks))
                follow_ups: list[str] = []
                if any(block["type"] not in ("error", "clarification") for block in blocks):
                    try:
                        proposed = decode_answer(raw).get("follow_ups")
                    except (ValueError, TypeError, AttributeError):
                        proposed = None
                    follow_ups = clean_prose(suggest_followups(blocks, proposed))

                for block in blocks:
                    yield json.dumps({"type": "block", "block": block}) + "\n"
                yield json.dumps({"type": "done", "response_style": body.response_style, "follow_ups": follow_ups}) + "\n"
            except Exception as exc:
                if provider_error_types and isinstance(exc, provider_error_types):
                    message = str(exc)
                    if (api_key and api_key in message) or re.search(r"bearer\s+\S+", message, re.IGNORECASE):
                        message = "The provider reported an error. Check your API key, model, and quota."
                else:
                    logger.error("Remote chat failed (%s)", type(exc).__name__)
                    message = "Could not complete this answer. Please try again."
                yield json.dumps({"type": "error", "message": message}) + "\n"
            finally:
                yield json.dumps({"type": "finished"}) + "\n"

        return StreamingResponse(event_stream(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    return app


app = create_app()
