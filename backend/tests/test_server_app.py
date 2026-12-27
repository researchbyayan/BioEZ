import asyncio
import base64
import datetime as dt
import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from PIL import Image

from bioez.providers import Provider, ProviderError

_SERVER_PATH = Path(__file__).resolve().parents[2] / "server" / "app.py"
_SPEC = importlib.util.spec_from_file_location("bioez_server_app_under_test", _SERVER_PATH)
assert _SPEC is not None and _SPEC.loader is not None
server_app = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = server_app
_SPEC.loader.exec_module(server_app)

USER_A = "11111111-1111-4111-8111-111111111111"
TEST_API_KEY = "sk-test-fake-key-1234"


class FakeStore:
    def __init__(self):
        self.keys = {}
        self.usage = {}
        self.closed = False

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
        today = dt.datetime.now(dt.timezone.utc).date()
        k = (user_id, today)
        self.usage[k] = self.usage.get(k, 0) + 1
        if self.usage[k] > limit:
            raise HTTPException(429, "Daily limit reached.", headers={"Retry-After": "3600"})

    async def close(self):
        self.closed = True


@pytest.fixture
def stub_crypto(monkeypatch):
    async def fake_verify(self, token):
        if token == "valid-token-a":
            return USER_A
        raise HTTPException(401, "Invalid token.")

    def fake_encrypt(secret, user_id, slot, provider, api_key):
        return b"0" * 12, api_key.encode("utf-8"), api_key[-4:]

    def fake_decrypt(secret, user_id, slot, provider, iv, ciphertext):
        return ciphertext.decode("utf-8")

    monkeypatch.setattr(server_app._JWKSVerifier, "verify", fake_verify)
    monkeypatch.setattr(server_app, "encrypt_key", fake_encrypt)
    monkeypatch.setattr(server_app, "decrypt_key", fake_decrypt)


def _make_app(store, *, minute_limit=10, daily_limit=200, provider_factory=None):
    return server_app.create_app(
        store=store,
        secret_bytes=b"0" * 32,
        neon_auth_base_url="https://auth.example.test",
        minute_limit=minute_limit,
        daily_limit=daily_limit,
        provider_factory=provider_factory,
    )


def _png_b64(size=(16, 16), mode="RGB", color="white"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


async def test_server_chat_works_with_real_provider_and_desktop_event_format(stub_crypto):
    store = FakeStore()
    await store.put_key(USER_A, "chat", "openai", b"0" * 12, TEST_API_KEY.encode("utf-8"), "1234")
    seen = []

    def handler(request):
        seen.append(request)
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {TEST_API_KEY}"
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-4o-mini"
        assert "Quick answer mode" in payload["messages"][0]["content"]
        assert "high school" in payload["messages"][0]["content"]
        assert payload["messages"][1]["content"] == "Explain ethanol."
        answer = json.dumps({"blocks": [{"type": "markdown", "text": "Ethanol is a two-carbon alcohol."}]})
        sse = "data: " + json.dumps({"choices": [{"delta": {"content": answer}}]}) + "\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=sse)

    app = _make_app(store, provider_factory=lambda cfg, key: Provider(cfg, key, transport=httpx.MockTransport(handler)))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={
                "provider": "openai",
                "model": "gpt-4o-mini",
                "text": "Explain ethanol.",
                "response_style": "concise",
                "level": "school",
            },
        )
    assert res.status_code == 200
    assert len(seen) == 1
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    assert [e["type"] for e in events if e["type"] != "status"] == ["start", "block", "done", "finished"]
    block = next(e["block"] for e in events if e["type"] == "block")
    assert block["type"] == "markdown" and "Ethanol" in block["text"]
    done = next(e for e in events if e["type"] == "done")
    assert done["response_style"] == "concise" and isinstance(done["follow_ups"], list)


@pytest.mark.parametrize(
    "provider,endpoint",
    [
        ("ollama", "http://127.0.0.1:11434/v1"),
        ("compatible", ""),
        ("compatible", "http://remote.example/v1"),
        ("compatible", "http://127.0.0.1:8000/v1"),
        ("compatible", "https://127.0.0.1/v1"),
        ("compatible", "https://localhost/v1"),
        ("compatible", "https://[::1]/v1"),
        ("compatible", "https://10.0.0.1/v1"),
        ("compatible", "https://192.168.1.10/v1"),
        ("compatible", "https://169.254.169.254/latest/meta-data"),
        ("compatible", "https://[::ffff:127.0.0.1]/v1"),
        ("compatible", "https://service.local/v1"),
        ("compatible", "https://internal/v1"),
        ("compatible", "https://user:pass@openrouter.ai/api/v1"),
        ("compatible", "https://openrouter.ai/api/v1?key=1"),
    ],
)
async def test_server_chat_rejects_non_https_and_private_endpoints(stub_crypto, provider, endpoint):
    store = FakeStore()
    await store.put_key(USER_A, "chat", provider, b"0" * 12, TEST_API_KEY.encode("utf-8"), "1234")
    app = _make_app(store, minute_limit=50)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": provider, "model": "test-model", "endpoint": endpoint, "text": "Hello"},
        )
    assert res.status_code == 400


async def test_server_chat_hides_raw_exceptions_and_secrets(stub_crypto):
    store = FakeStore()
    await store.put_key(USER_A, "chat", "openai", b"0" * 12, TEST_API_KEY.encode("utf-8"), "1234")

    class CrashProvider:
        def __init__(self, cfg, key):
            pass

        async def stream(self, messages, system=None):
            raise RuntimeError(f"internal failure leaking {TEST_API_KEY}")
            yield ""

    app = _make_app(store, provider_factory=CrashProvider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Hello"},
        )
    assert res.status_code == 200
    assert TEST_API_KEY not in res.text
    assert "internal failure" not in res.text
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    err = next(e for e in events if e["type"] == "error")
    assert err["message"] == "Could not complete this answer. Please try again."
    assert events[-1]["type"] == "finished"

    class EchoKeyProvider:
        def __init__(self, cfg, key):
            pass

        async def stream(self, messages, system=None):
            raise ProviderError(f"Upstream said invalid key {TEST_API_KEY}")
            yield ""

    app2 = _make_app(store, provider_factory=EchoKeyProvider)
    async with AsyncClient(transport=ASGITransport(app=app2), base_url="http://test") as client:
        res2 = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Hello"},
        )
    assert TEST_API_KEY not in res2.text


async def test_server_chunked_body_over_limit_returns_413(stub_crypto, monkeypatch):
    monkeypatch.setattr(server_app, "MAX_BODY_BYTES", 256)
    store = FakeStore()
    app = _make_app(store)

    async def chunks():
        yield b'{"api_key":"'
        yield b"a" * 150
        yield b"b" * 150
        yield b'"}'

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.put(
            "/keys/chat/openai",
            headers={"Authorization": "Bearer valid-token-a", "Content-Type": "application/json"},
            content=chunks(),
        )
    assert res.status_code == 413


async def test_server_image_limits_bad_images_400_and_off_loop_decode(stub_crypto, monkeypatch):
    store = FakeStore()
    await store.put_key(USER_A, "chat", "openai", b"0" * 12, TEST_API_KEY.encode("utf-8"), "1234")
    received_images = []

    class CaptureProvider:
        def __init__(self, cfg, key):
            pass

        async def stream(self, messages, system=None):
            received_images.extend(messages[0]["content"]["images"])
            yield json.dumps({"blocks": [{"type": "markdown", "text": "Looks good."}]})

    threaded_funcs = []
    orig_to_thread = asyncio.to_thread

    async def spy_to_thread(func, *args, **kwargs):
        threaded_funcs.append(func)
        return await orig_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", spy_to_thread)
    app = _make_app(store, provider_factory=CaptureProvider)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Invalid base64 -> 400
        bad_b64 = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Look", "images": [{"data": "not-valid-b64!"}]},
        )
        assert bad_b64.status_code == 400

        # Valid base64 but not an image -> 400
        bad_img = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={
                "provider": "openai",
                "model": "gpt-4o-mini",
                "text": "Look",
                "images": [{"data": base64.b64encode(b"plain text").decode("ascii")}],
            },
        )
        assert bad_img.status_code == 400

        # Oversized pixel count (25 MP > 24 MP) -> 400
        big_pixels = _png_b64((5000, 5000), mode="1", color=0)
        too_many_pixels = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Look", "images": [{"data": big_pixels}]},
        )
        assert too_many_pixels.status_code == 400

        # Valid image decodes off the event loop and converts to WebP
        good = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Look", "images": [{"name": "cell.png", "data": _png_b64()}]},
        )
        assert good.status_code == 200
        assert server_app._resize_image_b64 in threaded_funcs
        assert len(received_images) == 1 and received_images[0]["mime"] == "image/webp"


def test_server_minute_limiter_prunes_stale_entries(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(server_app.time, "monotonic", lambda: now[0])
    limiter = server_app._MinuteLimiter(limit=5, window=10.0)
    limiter.check("user-old")
    assert "user-old" in limiter._hits
    now[0] = 120.0
    limiter.check("user-new")
    assert "user-old" not in limiter._hits
    assert "user-new" in limiter._hits


async def test_server_postgres_pool_locked_and_closed_at_shutdown(monkeypatch):
    created = []

    class FakePool:
        def __init__(self):
            self.closed = False

        async def close(self):
            self.closed = True

    async def fake_create_pool(url, min_size=1, max_size=4):
        await asyncio.sleep(0.01)
        p = FakePool()
        created.append(p)
        return p

    monkeypatch.setitem(sys.modules, "asyncpg", SimpleNamespace(create_pool=fake_create_pool))
    pg = server_app.PostgresStore("postgresql://example.invalid/bioez")
    pools = await asyncio.gather(*(pg.pool() for _ in range(5)))
    assert len(created) == 1
    assert all(p is created[0] for p in pools)

    app = _make_app(pg)
    async with app.router.lifespan_context(app):
        pass
    assert created[0].closed is True
    assert pg._pool is None


async def test_server_delete_keys_not_blocked_by_daily_limit_but_has_minute_limit(stub_crypto):
    store = FakeStore()
    app = _make_app(store, minute_limit=4, daily_limit=1)
    headers = {"Authorization": "Bearer valid-token-a"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1st request uses daily limit (1/1), minute (1/4)
        assert (await client.put("/keys/chat/openai", headers=headers, json={"api_key": TEST_API_KEY})).status_code == 200
        # 2nd request hits daily limit (429), minute (2/4)
        assert (await client.get("/keys", headers=headers)).status_code == 429
        # 3rd request: deleting a key bypasses daily limit, minute (3/4)
        assert (await client.delete("/keys/chat/openai", headers=headers)).status_code == 204
        # 4th request: deleting account keys bypasses daily limit, minute (4/4)
        assert (await client.delete("/account/keys", headers=headers)).status_code == 204
        # 5th request: minute limit still enforced on deletes
        r = await client.delete("/account/keys", headers=headers)
        assert r.status_code == 429
        assert "retry-after" in {k.lower() for k in r.headers}


async def test_server_chat_coerces_legacy_mechanism_style_to_balanced(stub_crypto):
    store = FakeStore()
    await store.put_key(USER_A, "chat", "openai", b"0" * 12, TEST_API_KEY.encode("utf-8"), "1234")
    seen_system = []

    class CaptureProvider:
        def __init__(self, cfg, key):
            pass

        async def stream(self, messages, system=None):
            seen_system.append(system)
            yield json.dumps({"blocks": [{"type": "markdown", "text": "Explained in words."}]})

    app = _make_app(store, provider_factory=CaptureProvider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/chat",
            headers={"Authorization": "Bearer valid-token-a"},
            json={"provider": "openai", "model": "gpt-4o-mini", "text": "Explain ethanol.", "response_style": "mechanism"},
        )
    assert res.status_code == 200
    assert "Explain mode" in seen_system[0]
    events = [json.loads(line) for line in res.text.splitlines() if line.strip()]
    done = next(e for e in events if e["type"] == "done")
    assert done["response_style"] == "balanced"


def test_only_a_long_key_shows_its_last_four_characters():
    pytest.importorskip("cryptography")
    # The last four are stored unencrypted, so for a short value they would be most of the key.
    assert server_app.encrypt_key(bytes(32), "u", "chat", "openai", "example-key-value-cdef")[2] == "cdef"
    assert server_app.encrypt_key(bytes(32), "u", "chat", "openai", "short-key")[2] == ""
